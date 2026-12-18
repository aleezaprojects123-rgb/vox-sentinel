"""Creating an audio submission from an uploaded file (step 6.4).

Order of work, with cleanup on every failure path:
  1. check the file name and extension (the name is never used in a path);
  2. stream the upload into app/uploads under a generated unique name, counting bytes
     (size limit) and computing the SHA-256 on the way;
  3. reject empty files, then check with mutagen that the file really is audio. The real
     duration / sample rate / channels are read with ffprobe when it is available
     (metadata.sample_rate_source = "ffprobe", step 7.1); otherwise mutagen's values are used
     exactly as in step 6.4 (nothing is guessed);
  4. duplicate check by file_hash, then insert (under a lock, so two simultaneous uploads
     of the same file cannot both pass);
  5. if anything fails after the file was saved, the file is deleted;
     if saving the file fails, nothing is inserted.

No analysis is created here (decided for Phase 6).
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO

from bson import ObjectId
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.config import REPO_ROOT, Settings
from app.utils import media
from app.utils.audio import ALLOWED_EXTENSIONS, AudioMetadataMissing, AudioReadError, inspect_audio

log = logging.getLogger("app.upload")

SOURCE_APP = "web_app"
CHUNK_SIZE = 1024 * 1024
MAX_NAME_LENGTH = 255

# One lock for "look for a duplicate, then insert". It protects a single server process; a unique
# index on audio_submissions.file_hash would be needed to protect several processes (not in the design yet).
_INSERT_LOCK = threading.Lock()


class UploadError(Exception):
    """A rejected upload. The router turns it into an HTTP error."""

    def __init__(self, status_code: int, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra


# ----------------------------------------------------------------- file name ----
def clean_original_name(raw: str | None) -> str:
    """The original name for display (audio_submissions.file_name). Never used in a path.

    Keeps only the last path component, drops control characters, and limits the length.
    """
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".").strip()
    if not name:
        raise UploadError(422, "invalid_file_name", "The uploaded file has no usable name.")
    if len(name) > MAX_NAME_LENGTH:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: MAX_NAME_LENGTH - len(ext) - 1] + "." + ext) if dot else name[:MAX_NAME_LENGTH]
    return name


def allowed_extension(name: str) -> str:
    ext = name.rpartition(".")[2].lower() if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(
            415,
            "unsupported_file_type",
            f"Only these audio types are accepted: {', '.join(ALLOWED_EXTENSIONS)}.",
            allowed=list(ALLOWED_EXTENSIONS),
        )
    return ext


# ------------------------------------------------------------------ file I/O ----
def _write_stream(stream: BinaryIO, destination: Path, max_bytes: int) -> tuple[str, int]:
    """Copy the upload to `destination`; return (sha256 hex digest, size in bytes).

    Stops as soon as the size limit is exceeded. Raises UploadError(413) or OSError.
    """
    digest = hashlib.sha256()
    size = 0
    with open(destination, "xb") as out:  # "x": never overwrite an existing file
        while True:
            chunk = stream.read(CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise UploadError(413, "file_too_large", f"The file is larger than the {max_bytes // (1024 * 1024)} MB limit.")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest(), size


def _remove_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.exception("could not delete uploaded file %s", path)


def _insert_document(db, document: dict[str, Any]) -> ObjectId:
    return db.audio_submissions.insert_one(document).inserted_id


def _probe(path: Path, settings: Settings) -> media.ProbeResult | None:
    """ffprobe's reading of the file, or None when ffprobe is unavailable or cannot read it (then mutagen's values are used)."""
    try:
        return media.probe_audio(path, settings=settings)
    except media.MediaToolUnavailable:
        return None
    except media.MediaError as exc:
        log.warning("ffprobe could not read an upload, using mutagen's values instead: %s", exc)
        return None


# -------------------------------------------------------------------- main ----
def create_submission(*, db, settings: Settings, user_id: ObjectId, original_name: str | None, stream: BinaryIO,
                      source_app: str = SOURCE_APP) -> dict[str, Any]:
    """Store an uploaded audio file and its audio_submissions document; return the stored document."""
    display_name = clean_original_name(original_name)
    extension = allowed_extension(display_name)

    upload_dir = REPO_ROOT / settings.upload_dir
    stored_name = f"{uuid.uuid4().hex}.{extension}"  # generated; the user's file name is not in the path
    destination = upload_dir / stored_name
    audio_url = f"{settings.upload_dir}/{stored_name}"

    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
        file_hash, file_size = _write_stream(stream, destination, settings.max_upload_bytes)
    except UploadError:
        _remove_file(destination)
        raise
    except OSError as exc:
        log.exception("could not save the uploaded file")
        _remove_file(destination)
        raise UploadError(500, "save_failed", "The file could not be saved. Nothing was stored.") from exc

    try:
        if file_size == 0:
            raise UploadError(400, "empty_file", "The uploaded file is empty.")
        # 1. mutagen: is it really audio of the claimed type? (a damaged or mismatched file is always refused)
        audio = None
        metadata_missing: AudioMetadataMissing | None = None
        try:
            audio = inspect_audio(destination, extension)
        except AudioReadError as exc:
            raise UploadError(422, "unreadable_audio", f"The file is not valid audio: {exc}.") from exc
        except AudioMetadataMissing as exc:
            metadata_missing = exc  # not final: ffprobe may be able to read what mutagen could not

        # 2. ffprobe (step 7.1): the real duration, sample rate and channels, when ffprobe is available.
        probed = _probe(destination, settings)
        if probed is None and metadata_missing is not None:
            raise UploadError(
                422,
                "audio_metadata_unavailable",
                f"The {metadata_missing.format_name} file is readable, but its {', '.join(metadata_missing.fields)} cannot be read reliably, "
                "and these values are required. Nothing was stored.",
                missing_fields=metadata_missing.fields,
            ) from metadata_missing

        if probed is not None:
            duration, sample_rate, channels = probed.duration, probed.sample_rate, probed.channels
            sample_rate_source = "ffprobe"  # a decoder-side reading: the Opus 48000 assumption is not used
            bitrate = (audio.bitrate if audio else None) or probed.bitrate
            codec = (audio.codec if audio else None) or probed.codec
        else:  # ffprobe unavailable or failed: exactly the behaviour of step 6.4
            duration, sample_rate, channels = audio.duration, audio.sample_rate, audio.channels
            sample_rate_source = audio.sample_rate_source
            bitrate, codec = audio.bitrate, audio.codec

        # Extras live only inside metadata (the validator rejects unknown top-level fields).
        metadata: dict[str, Any] = {"original_format": extension, "sample_rate_source": sample_rate_source}
        if codec:
            metadata["codec"] = codec
        if bitrate:
            metadata["bitrate"] = bitrate

        document: dict[str, Any] = {
            "user_id": user_id,
            "audio_url": audio_url,
            "file_name": display_name,
            "file_hash": file_hash,               # SHA-256, lower-case hex
            "duration": duration,                 # float, seconds
            "file_size": file_size,               # int, bytes
            "sample_rate": sample_rate,           # int, Hz
            "channels": channels,                 # int
            "metadata": metadata,
            "source_app": source_app,
            "created_at": datetime.now(timezone.utc),
        }

        with _INSERT_LOCK:
            existing = db.audio_submissions.find_one({"file_hash": file_hash}, {"_id": 1})
            if existing is not None:
                raise UploadError(
                    409,
                    "duplicate_upload",
                    "This exact file has already been uploaded. Nothing was stored.",
                    existing_submission_id=str(existing["_id"]),
                )
            try:
                document["_id"] = _insert_document(db, document)
            except DuplicateKeyError as exc:  # only possible if a unique file_hash index is added later
                again = db.audio_submissions.find_one({"file_hash": file_hash}, {"_id": 1})
                raise UploadError(
                    409,
                    "duplicate_upload",
                    "This exact file has already been uploaded. Nothing was stored.",
                    existing_submission_id=str(again["_id"]) if again else None,
                ) from exc
            except PyMongoError as exc:
                log.exception("database insert failed")
                raise UploadError(500, "database_error", "The submission could not be saved. The file was removed.") from exc
        return document
    except Exception:
        _remove_file(destination)  # any failure after the file was saved: delete it
        raise
