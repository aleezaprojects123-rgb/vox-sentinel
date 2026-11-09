"""FFmpeg and ffprobe helpers (Phase 7, step 7.1).

Two jobs:
  * probe_audio(): read the REAL duration, sample rate and channel count of an audio file with ffprobe;
  * convert_to_wav16k_mono() / temporary_wav16k_mono(): turn any audio file into a 16 kHz mono WAV in a
    temporary folder outside the repository (the form speech models want).

Safety rules for every call:
  * the programs are started with an argument LIST and never through a shell (shell=False), so a file
    name can never be interpreted as a command;
  * every call has a timeout and no stdin;
  * file paths are made absolute first, so a name that starts with "-" can never be read as an option;
  * the converted file always gets a fixed name inside a fresh temporary folder, never a name taken from
    the user's file.

The executables are found through FFMPEG_PATH / FFPROBE_PATH (see .env.example) or, if those are empty, on
PATH. When they are missing, a MediaToolUnavailable error is raised and callers fall back to what they had.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.config import REPO_ROOT, Settings, get_settings

log = logging.getLogger("app.media")

WAV_NAME = "audio_16k_mono.wav"  # fixed output name; never derived from user input
STDERR_LIMIT = 400               # characters of the tool's error text kept in an exception


class MediaError(Exception):
    """Base class for every problem with ffmpeg / ffprobe."""


class MediaToolUnavailable(MediaError):
    """The program could not be found or started (not installed, wrong path, not allowed to run)."""


class MediaToolFailed(MediaError):
    """The program ran but could not handle the file, or gave unusable output."""


class MediaTimeout(MediaError):
    """The program ran longer than the timeout and was stopped."""


@dataclass(frozen=True)
class ProbeResult:
    """What ffprobe reports for the first audio stream of a file. All values are real, positive numbers."""

    duration: float          # seconds
    sample_rate: int         # Hz
    channels: int
    codec: str | None        # e.g. "pcm_s16le", "mp3", "opus"
    bitrate: int | None      # bits per second, only if ffprobe reports a real value
    format_name: str | None  # container, e.g. "wav", "mp3", "ogg"


# ------------------------------------------------------------ finding the tools ----
def find_tool(name: str, override: str | None) -> str | None:
    """The full path of `name` ("ffmpeg" or "ffprobe"): the override if given, otherwise PATH. None if not found."""
    if override:
        candidate = Path(override)
        return str(candidate) if candidate.is_file() else None
    return shutil.which(name)


def ffmpeg_available(settings: Settings | None = None) -> bool:
    return find_tool("ffmpeg", (settings or get_settings()).ffmpeg_path) is not None


def ffprobe_available(settings: Settings | None = None) -> bool:
    return find_tool("ffprobe", (settings or get_settings()).ffprobe_path) is not None


# ---------------------------------------------------------------- running them ----
def _run(arguments: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Run one program. `arguments` is a list (never a shell string). Raises a MediaError on any problem."""
    try:
        completed = subprocess.run(
            arguments,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaTimeout(f"{Path(arguments[0]).name} did not finish within {timeout:g} seconds") from exc
    except OSError as exc:  # not found, not executable, access denied
        raise MediaToolUnavailable(f"{Path(arguments[0]).name} could not be started: {exc}") from exc
    if completed.returncode != 0:
        text = completed.stderr.decode("utf-8", errors="replace").strip()[:STDERR_LIMIT]
        raise MediaToolFailed(f"{Path(arguments[0]).name} failed (exit code {completed.returncode}): {text}")
    return completed


def _absolute(path: Path | str) -> str:
    return str(Path(path).resolve())  # absolute, so it can never start with "-"


def _positive_number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 and number != float("inf") else None


# ------------------------------------------------------------------- probing ----
def probe_audio(path: Path | str, *, settings: Settings | None = None, timeout: float | None = None) -> ProbeResult:
    """Read the real duration, sample rate and channels of an audio file with ffprobe.

    Raises MediaToolUnavailable (no ffprobe), MediaTimeout, or MediaToolFailed (not audio, damaged, or
    ffprobe could not give a positive duration, sample rate and channel count).
    """
    settings = settings or get_settings()
    executable = find_tool("ffprobe", settings.ffprobe_path)
    if executable is None:
        raise MediaToolUnavailable("ffprobe was not found (set FFPROBE_PATH or add it to PATH)")

    arguments = [
        executable, "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,duration,bit_rate:format=duration,format_name,bit_rate",
        "-of", "json", "-i", _absolute(path),
    ]
    completed = _run(arguments, timeout if timeout is not None else settings.media_timeout_s)
    try:
        data = json.loads(completed.stdout.decode("utf-8", errors="replace"))
        streams = data.get("streams") or []
        container = data.get("format") or {}
    except (ValueError, AttributeError) as exc:
        raise MediaToolFailed("ffprobe gave output that could not be read") from exc
    if not streams:
        raise MediaToolFailed("ffprobe found no audio stream in the file")

    stream = streams[0]
    duration = _positive_number(stream.get("duration")) or _positive_number(container.get("duration"))
    sample_rate = _positive_number(stream.get("sample_rate"))
    channels = _positive_number(stream.get("channels"))
    missing = [name for name, value in (("duration", duration), ("sample_rate", sample_rate), ("channels", channels)) if value is None]
    if missing:
        raise MediaToolFailed(f"ffprobe could not report: {', '.join(missing)}")

    bitrate = _positive_number(stream.get("bit_rate")) or _positive_number(container.get("bit_rate"))
    return ProbeResult(
        duration=float(duration),
        sample_rate=int(sample_rate),
        channels=int(channels),
        codec=str(stream["codec_name"]) if stream.get("codec_name") else None,
        bitrate=int(bitrate) if bitrate else None,
        format_name=str(container["format_name"]) if container.get("format_name") else None,
    )


# ---------------------------------------------------------------- converting ----
def convert_to_wav16k_mono(path: Path | str, output_dir: Path | str, *, settings: Settings | None = None,
                           timeout: float | None = None) -> Path:
    """Convert any audio file to a 16 kHz mono 16-bit WAV inside `output_dir`; return the new file's path.

    The output always has the fixed name audio_16k_mono.wav. Raises MediaToolUnavailable, MediaTimeout or
    MediaToolFailed (for example when the file holds no audio).
    """
    settings = settings or get_settings()
    executable = find_tool("ffmpeg", settings.ffmpeg_path)
    if executable is None:
        raise MediaToolUnavailable("ffmpeg was not found (set FFMPEG_PATH or add it to PATH)")

    output = Path(output_dir).resolve() / WAV_NAME
    arguments = [
        executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", _absolute(path),
        "-vn", "-map", "0:a:0",          # the first audio stream only
        "-ac", "1", "-ar", "16000",       # mono, 16 kHz
        "-c:a", "pcm_s16le", "-f", "wav",
        str(output),
    ]
    _run(arguments, timeout if timeout is not None else settings.media_timeout_s)
    if not output.is_file() or output.stat().st_size <= 44:  # 44 bytes = a WAV header with no audio
        raise MediaToolFailed("ffmpeg produced no audio")
    return output


@contextmanager
def temporary_wav16k_mono(path: Path | str, *, settings: Settings | None = None,
                          timeout: float | None = None) -> Iterator[Path]:
    """Yield the path of a 16 kHz mono WAV copy of `path`; the temporary folder is deleted afterwards (also on errors).

    The folder is created in the system temp location and refused if that location is inside the repository.
    """
    folder = Path(tempfile.mkdtemp(prefix="voxsentinel-audio-")).resolve()
    try:
        if folder == REPO_ROOT or REPO_ROOT in folder.parents:
            raise MediaError("the temporary folder would be inside the repository; check the TEMP / TMP settings")
        yield convert_to_wav16k_mono(path, folder, settings=settings, timeout=timeout)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
