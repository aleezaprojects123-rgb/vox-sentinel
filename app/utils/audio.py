"""Reading real audio metadata with mutagen.

mutagen reads the audio file's own header. Duration and channels always come from the file;
if they cannot be read, the file is rejected instead of being filled in. Note that this checks
the header and basic structure, not a full decode (decoding comes with FFmpeg in Phase 7).

One documented exception (decided for Phase 6): mutagen exposes no sample rate for Opus.
Opus audio is always decoded at 48000 Hz by default (RFC 7845), so for Opus (also inside .ogg)
sample_rate is set to 48000 and the source is recorded as "opus_decoder_default". Every other
format gets its sample rate from the file header ("file_header"). Phase 7 (FFmpeg/ffprobe)
is meant to replace this assumption with values read by a decoder.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import mutagen

# Extension -> mutagen classes whose content is acceptable for that extension.
FORMAT_CLASSES: dict[str, frozenset[str]] = {
    "wav": frozenset({"WAVE"}),
    "mp3": frozenset({"MP3"}),
    "m4a": frozenset({"MP4"}),
    "ogg": frozenset({"OggVorbis", "OggOpus"}),
    "opus": frozenset({"OggOpus"}),
    "flac": frozenset({"FLAC"}),
}
ALLOWED_EXTENSIONS = tuple(FORMAT_CLASSES)

# Where audio_submissions.metadata.sample_rate_source says the sample rate came from.
SOURCE_FILE_HEADER = "file_header"
SOURCE_OPUS_DECODER_DEFAULT = "opus_decoder_default"
OPUS_DECODER_SAMPLE_RATE = 48000


class AudioReadError(Exception):
    """The file is not readable audio (corrupt, wrong type, or content does not match the extension)."""


class AudioMetadataMissing(Exception):
    """The file is audio, but mutagen cannot give these required values for this format."""

    def __init__(self, fields: list[str], format_name: str):
        super().__init__(f"{format_name}: {', '.join(fields)} not available")
        self.fields = fields
        self.format_name = format_name


@dataclass(frozen=True)
class AudioInfo:
    format_name: str      # mutagen class name, e.g. "WAVE", "MP3"
    duration: float       # seconds
    sample_rate: int      # Hz
    sample_rate_source: str  # SOURCE_FILE_HEADER or SOURCE_OPUS_DECODER_DEFAULT
    channels: int
    bitrate: int | None   # bits per second, only if mutagen reports a real (non-zero) value
    codec: str | None     # only if mutagen reports one


def _check_pcm_wav_complete(path: Path) -> None:
    """mutagen trusts a WAV header's length. For PCM WAV, confirm the audio data is really all there."""
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            expected = frames * handle.getsampwidth() * handle.getnchannels()
            actual = len(handle.readframes(frames))
    except wave.Error:
        return  # not plain PCM (for example float or compressed WAV): nothing more can be verified here
    except (EOFError, OSError) as exc:
        raise AudioReadError("the WAV file is truncated or damaged") from exc
    if actual != expected:
        raise AudioReadError("the WAV file is truncated: it holds less audio than its header says")


def inspect_audio(path: Path, extension: str) -> AudioInfo:
    """Return real metadata for the file at `path`, or raise AudioReadError / AudioMetadataMissing."""
    try:
        parsed = mutagen.File(str(path))
    except Exception as exc:  # mutagen can raise many error types on damaged input
        raise AudioReadError("the file could not be read as audio") from exc
    if parsed is None:
        raise AudioReadError("the file is not a recognised audio file")

    format_name = type(parsed).__name__
    if format_name not in FORMAT_CLASSES[extension]:
        raise AudioReadError(f"the file content is {format_name} audio, which does not match the .{extension} extension")

    info = parsed.info
    if getattr(info, "sketchy", False):
        raise AudioReadError("the file does not look like valid audio")
    if extension == "wav":
        _check_pcm_wav_complete(path)

    duration = getattr(info, "length", None)
    channels = getattr(info, "channels", None)
    if format_name == "OggOpus":
        # mutagen has no sample rate for Opus; the decoder default is used (see the module docstring).
        sample_rate, sample_rate_source = OPUS_DECODER_SAMPLE_RATE, SOURCE_OPUS_DECODER_DEFAULT
    else:
        sample_rate, sample_rate_source = getattr(info, "sample_rate", None), SOURCE_FILE_HEADER

    missing = []
    if not duration or duration <= 0:
        missing.append("duration")
    if not sample_rate or sample_rate <= 0:
        missing.append("sample_rate")
    if not channels or channels <= 0:
        missing.append("channels")
    if missing:
        raise AudioMetadataMissing(missing, format_name)

    bitrate = getattr(info, "bitrate", None)
    codec = getattr(info, "codec", None)
    return AudioInfo(
        format_name=format_name,
        duration=float(duration),
        sample_rate=int(sample_rate),
        sample_rate_source=sample_rate_source,
        channels=int(channels),
        bitrate=int(bitrate) if bitrate else None,
        codec=str(codec) if codec else None,
    )
