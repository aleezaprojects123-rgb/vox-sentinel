"""Step 7.1 in the upload path: ffprobe's values are preferred, mutagen's behaviour is the fallback.

The real ffprobe is used (tests are skipped where it is not installed). Everything these tests create in MongoDB and in
app/uploads is removed by the `env` fixture, and conftest.py checks the counts are back to 5 / 10 / 10 / 8 at the end.
"""

from __future__ import annotations

import types

import pytest
from bson import ObjectId

from app.utils import media
from app.utils.db import get_database
from test_upload import env, make_mp3, make_opus, make_wav  # noqa: F401  (env is a pytest fixture)

needs_ffprobe = pytest.mark.skipif(not media.ffprobe_available(), reason="ffprobe is not installed / not on PATH")


# ------------------------------------------------- ffprobe available: preferred ----
@needs_ffprobe
@pytest.mark.real_ffprobe
@pytest.mark.parametrize(("rate", "channels", "seconds"), [(16000, 1, 0.5), (44100, 2, 0.4), (8000, 1, 1.0)])
def test_wav_values_come_from_ffprobe(env, rate, channels, seconds):
    r = env.upload(make_wav(seconds=seconds, rate=rate, channels=channels), name="clip.wav")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["metadata"]["sample_rate_source"] == "ffprobe"
    assert body["sample_rate"] == rate and body["channels"] == channels
    assert body["duration"] == pytest.approx(seconds, abs=0.01)
    doc = get_database().audio_submissions.find_one({"_id": ObjectId(body["_id"])})
    assert type(doc["sample_rate"]) is int and type(doc["channels"]) is int and type(doc["duration"]) is float
    assert doc["metadata"]["codec"] == "pcm_s16le"


@needs_ffprobe
@pytest.mark.real_ffprobe
@pytest.mark.parametrize("name", ["voice.opus", "voice.ogg"])
def test_opus_uses_ffprobes_rate_not_the_48000_assumption(env, name):
    r = env.upload(make_opus(seconds=0.5, channels=2), name=name)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["metadata"]["sample_rate_source"] == "ffprobe"        # no longer "opus_decoder_default"
    assert body["sample_rate"] == 48000                                # a value ffprobe reported, not an assumption
    assert body["channels"] == 2
    assert body["duration"] == pytest.approx(0.5, abs=0.05)


@needs_ffprobe
@pytest.mark.real_ffprobe
def test_mp3_values_come_from_ffprobe(env):
    r = env.upload(make_mp3(frames=40), name="voice.mp3")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["metadata"]["sample_rate_source"] == "ffprobe"
    assert body["sample_rate"] == 44100 and body["channels"] == 2


@needs_ffprobe
@pytest.mark.real_ffprobe
def test_ffprobe_supplies_what_mutagen_cannot_but_the_file_must_still_be_audio(env, monkeypatch):
    """mutagen reports no duration for this Opus file (simulated), but ffprobe reads it: the upload is accepted."""

    class OggOpus:
        info = types.SimpleNamespace(channels=2, bitrate=64000)  # no length

    monkeypatch.setattr("app.utils.audio.mutagen.File", lambda path: OggOpus())
    r = env.upload(make_opus(seconds=0.5, channels=2), name="voice.opus")
    assert r.status_code == 201, r.text
    assert r.json()["metadata"]["sample_rate_source"] == "ffprobe"
    assert r.json()["duration"] == pytest.approx(0.5, abs=0.05)


@needs_ffprobe
@pytest.mark.real_ffprobe
@pytest.mark.parametrize(
    ("content", "name"),
    [(b"this is not audio" * 100, "text.wav"), (make_wav()[:60], "truncated.wav"), (make_wav(), "wrong_extension.mp3")],
)
def test_ffprobe_never_makes_a_bad_file_acceptable(env, content, name):
    r = env.upload(content, name=name)
    assert r.status_code == 422 and r.json()["detail"]["error"] == "unreadable_audio"
    assert env.stored_files() == [] and env.documents() == []


# ------------------------------------------ ffprobe unavailable or failing: as before ----
def test_without_ffprobe_the_step_6_4_behaviour_is_unchanged(env):
    """The default for the whole suite: ffprobe 'unavailable' -> mutagen's values and the old labels."""
    wav = env.upload(make_wav(seconds=0.5, rate=16000), name="a.wav").json()
    assert wav["metadata"]["sample_rate_source"] == "file_header" and wav["sample_rate"] == 16000
    opus = env.upload(make_opus(), name="a.opus").json()
    assert opus["metadata"]["sample_rate_source"] == "opus_decoder_default" and opus["sample_rate"] == 48000


@pytest.mark.parametrize("error", [media.MediaToolFailed("ffprobe could not read it"), media.MediaTimeout("too slow")])
def test_when_ffprobe_fails_on_a_file_mutagens_values_are_used(env, monkeypatch, error):
    def fails(path, *, settings=None, timeout=None):
        raise error

    monkeypatch.setattr("app.utils.media.probe_audio", fails)
    r = env.upload(make_wav(seconds=0.5, rate=16000), name="a.wav")
    assert r.status_code == 201, r.text
    assert r.json()["metadata"]["sample_rate_source"] == "file_header"
    assert r.json()["sample_rate"] == 16000


def test_without_ffprobe_a_file_mutagen_cannot_fully_read_is_still_refused(env, monkeypatch):
    class OggOpus:
        info = types.SimpleNamespace(channels=2)  # no length

    monkeypatch.setattr("app.utils.audio.mutagen.File", lambda path: OggOpus())
    r = env.upload(b"x" * 100, name="voice.opus")
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "audio_metadata_unavailable"
    assert r.json()["detail"]["missing_fields"] == ["duration"]
    assert env.stored_files() == [] and env.documents() == []
