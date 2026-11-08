"""POST /submissions  (step 6.4, the upload endpoint)

Audio files are generated in memory with Python's wave module (WAV) or built byte by byte (MP3),
so no audio file is ever committed. These tests write to the real VoxSentinel database and to a
throw-away folder inside app/uploads, and the fixture removes every document and file they create.
The session-level fixture in conftest.py then checks the counts are back to 5 / 10 / 10 / 8.
"""

from __future__ import annotations

import dataclasses
import io
import os
import re
import shutil
import struct
import types
import uuid
import wave
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from bson import ObjectId
from pymongo.errors import PyMongoError

from app.config import REPO_ROOT, Settings, _clean_upload_dir, get_settings
from app.main import app
from app.utils.db import get_database
from conftest import ISO_UTC, OBJECT_ID, SEED_COUNTS

UNKNOWN_ID = "000000000000000000000000"
STORED_NAME = re.compile(r"^[0-9a-f]{32}\.(wav|mp3|opus|ogg)$")


# ------------------------------------------------------------ audio builders ----
def make_wav(seconds: float = 0.2, rate: int = 8000, channels: int = 1, silent: bool = False) -> bytes:
    """A real PCM WAV. Random samples by default, so every file has its own hash."""
    frames = int(seconds * rate)
    size = frames * 2 * channels
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(size) if silent else os.urandom(size))
    return buffer.getvalue()


def make_mp3(frames: int = 20) -> bytes:
    """MPEG-1 Layer III, 128 kbit/s, 44.1 kHz, stereo: valid frame headers with a random body."""
    return b"".join(b"\xff\xfb\x90\x00" + os.urandom(413) for _ in range(frames))


def _ogg_crc_table() -> list[int]:
    table = []
    for i in range(256):
        value = i << 24
        for _ in range(8):
            value = ((value << 1) ^ 0x04C11DB7) if value & 0x80000000 else (value << 1)
            value &= 0xFFFFFFFF
        table.append(value)
    return table


_OGG_CRC = _ogg_crc_table()


def _ogg_page(packet: bytes, header_type: int, granule: int, serial: int, sequence: int) -> bytes:
    """One Ogg page holding one small packet, with a correct CRC (so mutagen accepts it)."""
    assert len(packet) < 255
    page = b"OggS" + struct.pack("<BBqIII", 0, header_type, granule, serial, sequence, 0) + bytes([1, len(packet)]) + packet
    crc = 0
    for byte in page:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _OGG_CRC[((crc >> 24) & 0xFF) ^ byte]
    return page[:22] + struct.pack("<I", crc) + page[26:]


def make_opus(seconds: float = 0.5, channels: int = 1) -> bytes:
    """A minimal Ogg Opus stream (header, tags, one audio packet) whose length is `seconds`.

    mutagen reads length and channels from it but, for Opus, cannot report a sample rate. The
    header's informational "input sample rate" is set to 16000 on purpose: it must NOT be used.
    """
    serial = int.from_bytes(os.urandom(4), "little")
    pre_skip = 312
    head = b"OpusHead" + struct.pack("<BBHIhB", 1, channels, pre_skip, 16000, 0, 0)
    vendor = b"pytest-" + os.urandom(8).hex().encode()  # random, so every file has its own hash
    tags = b"OpusTags" + struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", 0)
    audio = b"\xf8\xff\xfe" + os.urandom(16)
    granule = int(48000 * seconds) + pre_skip
    return _ogg_page(head, 0x02, 0, serial, 0) + _ogg_page(tags, 0x00, 0, serial, 1) + _ogg_page(audio, 0x04, granule, serial, 2)


# ------------------------------------------------------------------ fixture ----
class UploadEnv:
    def __init__(self, client, sub_dir: str, user_id: str):
        self.client = client
        self.sub_dir = sub_dir
        self.user_id = user_id
        self.folder = REPO_ROOT / sub_dir

    def upload(self, content: bytes, name: str = "clip.wav", user_id: str | None = None, **form):
        data = {"user_id": user_id or self.user_id, **form}
        return self.client.post("/submissions", data=data, files={"file": (name, content, "application/octet-stream")})

    def stored_files(self) -> list[str]:
        return sorted(p.name for p in self.folder.glob("*")) if self.folder.exists() else []

    def documents(self, **query):
        return list(get_database().audio_submissions.find({"audio_url": {"$regex": "^" + re.escape(self.sub_dir)}, **query}))


@pytest.fixture
def env(client, users_by_email):
    real = get_settings()
    sub_dir = f"{real.upload_dir}/_pytest_{uuid.uuid4().hex[:10]}"
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(real, upload_dir=sub_dir)
    parent = REPO_ROOT / real.upload_dir
    parent_existed = parent.exists()
    try:
        yield UploadEnv(client, sub_dir, users_by_email["daniel.okafor@example.com"]["_id"])
    finally:
        app.dependency_overrides.pop(get_settings, None)
        # Remove every document and file this test created (identified by its own unique folder name).
        get_database().audio_submissions.delete_many({"audio_url": {"$regex": "^" + re.escape(sub_dir)}})
        shutil.rmtree(REPO_ROOT / sub_dir, ignore_errors=True)
        if not parent_existed and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()


def nothing_was_stored(env: UploadEnv):
    assert env.stored_files() == []
    assert env.documents() == []


# ------------------------------------------------------------- valid uploads ----
def test_valid_wav_is_stored_with_real_metadata(env, client):
    content = make_wav(seconds=0.5, rate=16000, channels=1)
    before = datetime.now(timezone.utc)
    r = env.upload(content, name="My Recording.wav")
    assert r.status_code == 201, r.text
    body = r.json()

    assert OBJECT_ID.match(body["_id"]) and OBJECT_ID.match(body["user_id"])
    assert r.headers["location"] == f"/submissions/{body['_id']}"
    assert body["file_name"] == "My Recording.wav"                      # original name kept for display
    assert body["file_hash"] == sha256(content).hexdigest()
    assert body["file_size"] == len(content)
    assert body["sample_rate"] == 16000 and body["channels"] == 1
    assert body["duration"] == pytest.approx(0.5)
    assert body["source_app"] == "web_app"
    assert body["metadata"]["original_format"] == "wav"
    assert body["metadata"]["sample_rate_source"] == "file_header"
    assert ISO_UTC.match(body["created_at"])
    created =datetime.strptime(body["created_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    assert before - timedelta(seconds=2) <= created <= datetime.now(timezone.utc) + timedelta(seconds=2)

    # The file sits under a generated name; the user's name is nowhere in the path.
    [stored] = env.stored_files()
    assert STORED_NAME.match(stored)
    assert body["audio_url"] == f"{env.sub_dir}/{stored}"
    assert (REPO_ROOT / body["audio_url"]).read_bytes() == content
    assert "Recording" not in body["audio_url"]

    # The stored document: plain int / float types, a real date, and exactly the validator's fields.
    doc = get_database().audio_submissions.find_one({"_id": ObjectId(body["_id"])})
    assert type(doc["duration"]) is float
    assert all(type(doc[f]) is int for f in ("file_size", "sample_rate", "channels"))
    assert isinstance(doc["created_at"], datetime)
    assert set(doc) == {"_id", "user_id", "audio_url", "file_name", "file_hash", "duration", "file_size",
                        "sample_rate", "channels", "metadata", "source_app", "created_at"}
    assert get_database().audio_submissions.count_documents({}) == SEED_COUNTS["audio_submissions"] + 1


def test_upload_is_visible_through_the_read_endpoints(env, client):
    sub_id = env.upload(make_wav()).json()["_id"]
    assert client.get(f"/submissions/{sub_id}").json()["_id"] == sub_id
    history = client.get(f"/users/{env.user_id}/submissions").json()["items"]
    assert sub_id in {s["_id"] for s in history}


def test_valid_stereo_mp3_is_stored(env):
    content = make_mp3()
    r = env.upload(content, name="voice.mp3")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["sample_rate"] == 44100 and body["channels"] == 2
    assert body["duration"] > 0
    assert body["metadata"]["original_format"] == "mp3"
    assert body["metadata"]["sample_rate_source"] == "file_header"
    assert body["metadata"]["bitrate"] == 128000
    assert body["file_hash"] == sha256(content).hexdigest()
    assert STORED_NAME.match(env.stored_files()[0])


def test_extension_is_case_insensitive_and_name_is_kept(env):
    r = env.upload(make_wav(), name="CLIP.WAV")
    assert r.status_code == 201
    assert r.json()["file_name"] == "CLIP.WAV"
    assert r.json()["metadata"]["original_format"] == "wav"
    assert env.stored_files()[0].endswith(".wav")


def test_upload_creates_no_analysis(env, client):
    assert env.upload(make_wav()).status_code == 201
    assert get_database().analyses.count_documents({}) == SEED_COUNTS["analyses"]
    sub_id = env.documents()[0]["_id"]
    assert client.get(f"/submissions/{sub_id}/analyses").json()["count"] == 0


@pytest.mark.parametrize(
    ("sent_name", "expected_name"),
    [
        ("../../evil.wav", "evil.wav"),
        ("..\\..\\evil.wav", "evil.wav"),
        ("C:\\Users\\someone\\voice.wav", "voice.wav"),
        ("/etc/passwd.wav", "passwd.wav"),
    ],
)
def test_original_file_name_is_never_trusted_in_a_path(env, sent_name, expected_name):
    r = env.upload(make_wav(), name=sent_name)
    assert r.status_code == 201, r.text
    assert r.json()["file_name"] == expected_name
    assert all(STORED_NAME.match(name) for name in env.stored_files())
    assert not (REPO_ROOT / "evil.wav").exists() and not (REPO_ROOT.parent / "evil.wav").exists()


# ----------------------------------------------------------- rejected files ----
@pytest.mark.parametrize("name", ["notes.txt", "malware.exe", "clip.wav.exe", "clip", ".wav", "clip.aac", "clip.wma", "clip."])
def test_bad_extension_is_rejected_with_415(env, name):
    r = env.upload(make_wav(), name=name)
    assert r.status_code == 415
    assert r.json()["detail"]["error"] == "unsupported_file_type"
    assert "wav" in r.json()["detail"]["allowed"]
    nothing_was_stored(env)


def test_empty_file_is_rejected_with_400(env):
    r = env.upload(b"", name="empty.wav")
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "empty_file"
    nothing_was_stored(env)


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (os.urandom(4096), "noise.wav"),
        (os.urandom(4096), "noise.mp3"),
        (b"this is plain text, not audio" * 20, "text.flac"),
        (make_wav()[:60], "truncated.wav"),     # header says more audio than the file holds
        (make_wav(), "wrong_extension.mp3"),     # real WAV content with an .mp3 name
        (make_mp3(), "wrong_extension.wav"),     # real MP3 content with a .wav name
    ],
)
def test_corrupt_or_mismatched_audio_is_rejected_with_422(env, content, name):
    r = env.upload(content, name=name)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "unreadable_audio"
    nothing_was_stored(env)


def test_file_slightly_over_the_limit_is_rejected_by_the_service(env):
    # 26,240,000 bytes: just over the 26,214,400-byte (25 MB) limit, but under the early Content-Length guard
    # (limit + 1 MB of envelope), so it is the service's byte count that rejects it.
    r = env.upload(make_wav(seconds=1640, rate=8000, silent=True), name="big.wav")
    assert r.status_code == 413
    assert r.json()["detail"]["error"] == "file_too_large"
    nothing_was_stored(env)


def test_file_far_over_the_limit_is_rejected_before_it_is_read(env):
    r = env.upload(make_wav(seconds=1875, rate=8000, silent=True), name="huge.wav")  # about 30 MB
    assert r.status_code == 413
    assert r.json()["detail"]["error"] == "file_too_large"
    nothing_was_stored(env)


def _fake_mutagen(monkeypatch, class_name: str, **info):
    """Make mutagen.File return an object of a class with the given name and info attributes."""
    fake = type(class_name, (), {"info": types.SimpleNamespace(**info)})
    monkeypatch.setattr("app.utils.audio.mutagen.File", lambda path: fake())


# --------------------------------------------------- Opus: documented 48000 Hz ----
@pytest.mark.parametrize("name", ["voice.opus", "voice.ogg"])  # .ogg here holds Opus, not Vorbis
@pytest.mark.parametrize("channels", [1, 2])
def test_opus_gets_the_decoder_default_sample_rate_and_says_so(env, name, channels):
    content = make_opus(seconds=0.5, channels=channels)
    r = env.upload(content, name=name)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["sample_rate"] == 48000                                    # the documented Opus default
    assert body["metadata"]["sample_rate_source"] == "opus_decoder_default"
    assert body["duration"] == pytest.approx(0.5)                         # duration still comes from the file
    assert body["channels"] == channels                                   # channels still come from the file
    assert body["file_hash"] == sha256(content).hexdigest()
    doc = get_database().audio_submissions.find_one({"_id": ObjectId(body["_id"])})
    assert type(doc["sample_rate"]) is int and type(doc["duration"]) is float


def test_opus_header_input_rate_is_not_used_as_the_sample_rate(env):
    # make_opus writes an informational "input sample rate" of 16000 into the Opus header.
    body = env.upload(make_opus(), name="voice.opus").json()
    assert body["sample_rate"] == 48000


def test_opus_duration_and_channels_must_still_come_from_the_file(env, monkeypatch):
    _fake_mutagen(monkeypatch, "OggOpus", channels=2)                    # no length
    r = env.upload(b"x" * 100, name="voice.opus")
    assert r.status_code == 422
    assert r.json()["detail"]["missing_fields"] == ["duration"]

    _fake_mutagen(monkeypatch, "OggOpus", length=2.0)                    # no channels
    r = env.upload(b"y" * 100, name="voice.opus")
    assert r.status_code == 422
    assert r.json()["detail"]["missing_fields"] == ["channels"]

    _fake_mutagen(monkeypatch, "OggOpus", length=0.0, channels=2)        # zero length is not a duration
    r = env.upload(b"z" * 100, name="voice.opus")
    assert r.status_code == 422
    assert r.json()["detail"]["missing_fields"] == ["duration"]
    nothing_was_stored(env)


def test_the_default_applies_only_to_opus_other_formats_still_need_a_real_sample_rate(env, monkeypatch):
    _fake_mutagen(monkeypatch, "FLAC", length=2.0, channels=2)           # a FLAC result without sample_rate
    r = env.upload(b"x" * 100, name="voice.flac")
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["error"] == "audio_metadata_unavailable"
    assert detail["missing_fields"] == ["sample_rate"]
    nothing_was_stored(env)


def test_ogg_vorbis_style_files_use_the_file_header_not_the_opus_default(env, monkeypatch):
    _fake_mutagen(monkeypatch, "OggVorbis", length=1.5, channels=1, sample_rate=22050, bitrate=48000)
    r = env.upload(b"x" * 100, name="voice.ogg")
    assert r.status_code == 201, r.text
    assert r.json()["sample_rate"] == 22050
    assert r.json()["metadata"]["sample_rate_source"] == "file_header"


# ------------------------------------------------------------------- the user ----
def test_unknown_user_is_404(env):
    r = env.upload(make_wav(), user_id=UNKNOWN_ID)
    assert r.status_code == 404
    nothing_was_stored(env)


@pytest.mark.parametrize("bad_id", ["not-an-id", "123", "g" * 24, "0" * 23])
def test_malformed_user_id_is_422(env, bad_id):
    r = env.upload(make_wav(), user_id=bad_id)
    assert r.status_code == 422
    nothing_was_stored(env)


def test_missing_file_or_user_id_is_422(env, client):
    assert client.post("/submissions", data={"user_id": env.user_id}).status_code == 422
    assert client.post("/submissions", files={"file": ("a.wav", make_wav(), "audio/wav")}).status_code == 422
    nothing_was_stored(env)


# ----------------------------------------------------------------- duplicates ----
def test_duplicate_upload_is_409_with_the_existing_id_and_inserts_nothing(env):
    content = make_wav()
    first = env.upload(content, name="first.wav")
    assert first.status_code == 201
    second = env.upload(content, name="same_audio_other_name.wav")
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["error"] == "duplicate_upload"
    assert detail["existing_submission_id"] == first.json()["_id"]
    assert len(env.documents()) == 1
    assert len(env.stored_files()) == 1  # the second copy was deleted


# ----------------------------------------------------------- failure cleanup ----
def test_insert_failure_deletes_the_saved_file(env, monkeypatch):
    def boom(db, document):
        assert (REPO_ROOT / document["audio_url"]).exists()  # the file was saved before the insert was tried
        raise PyMongoError("simulated insert failure")

    monkeypatch.setattr("app.services.submission_service._insert_document", boom)
    r = env.upload(make_wav(), name="clip.wav")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "database_error"
    nothing_was_stored(env)


def test_file_save_failure_inserts_nothing_and_leaves_no_partial_file(env, monkeypatch):
    def partial_write(stream, destination, max_bytes):
        destination.write_bytes(b"partial")  # something reached the disk before the failure
        raise OSError("simulated disk full")

    monkeypatch.setattr("app.services.submission_service._write_stream", partial_write)
    r = env.upload(make_wav(), name="clip.wav")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "save_failed"
    nothing_was_stored(env)


# ------------------------------------------------------------------- settings ----
def test_upload_dir_setting_must_stay_inside_the_repository():
    assert _clean_upload_dir("app/uploads") == "app/uploads"
    assert _clean_upload_dir(".\\app\\uploads") == "app/uploads"
    for bad in ("../outside", "/absolute", "C:/Users/x", "", "a/../../b"):
        with pytest.raises(ValueError):
            _clean_upload_dir(bad)


def test_default_limit_is_25_mb():
    assert Settings("m", "d", 1).max_upload_bytes == 25 * 1024 * 1024
