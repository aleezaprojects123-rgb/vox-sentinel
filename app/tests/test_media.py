"""Step 7.1: app/utils/media.py (ffprobe and ffmpeg helpers).

These tests use the real FFmpeg programs and are skipped on a computer that has none. They write nothing to MongoDB
and nothing inside the repository (audio is generated in pytest's own temporary folders).
"""

from __future__ import annotations

import dataclasses
import subprocess
import wave
from pathlib import Path

import pytest

from app.config import REPO_ROOT, Settings, get_settings
from app.utils import media
from test_upload import make_mp3, make_opus, make_wav

pytestmark = pytest.mark.real_ffprobe

needs_ffprobe = pytest.mark.skipif(not media.ffprobe_available(), reason="ffprobe is not installed / not on PATH")
needs_ffmpeg = pytest.mark.skipif(not media.ffmpeg_available(), reason="ffmpeg is not installed / not on PATH")


def write_wav(path: Path, seconds: float = 1.0, rate: int = 44100, channels: int = 2) -> Path:
    path.write_bytes(make_wav(seconds=seconds, rate=rate, channels=channels))
    return path


# ------------------------------------------------------------------ probing ----
@needs_ffprobe
@pytest.mark.parametrize(("rate", "channels", "seconds"), [(44100, 2, 1.0), (16000, 1, 0.5), (8000, 1, 2.0), (48000, 2, 0.25)])
def test_probe_reads_the_real_values_of_a_wav(tmp_path, rate, channels, seconds):
    result = media.probe_audio(write_wav(tmp_path / "a.wav", seconds, rate, channels))
    assert result.sample_rate == rate and result.channels == channels
    assert result.duration == pytest.approx(seconds, abs=0.01)
    assert type(result.sample_rate) is int and type(result.channels) is int and type(result.duration) is float
    assert result.codec == "pcm_s16le" and result.format_name == "wav"
    assert result.bitrate == rate * 16 * channels


@needs_ffprobe
def test_probe_reads_an_mp3(tmp_path):
    path = tmp_path / "a.mp3"
    path.write_bytes(make_mp3(frames=40))
    result = media.probe_audio(path)
    assert result.sample_rate == 44100 and result.channels == 2 and result.duration > 0
    assert result.codec == "mp3"


@needs_ffprobe
@pytest.mark.parametrize("channels", [1, 2])
def test_probe_reads_opus_with_a_real_sample_rate(tmp_path, channels):
    """For Opus mutagen reports no sample rate; ffprobe does (48000), so the Opus assumption is not needed."""
    path = tmp_path / "a.opus"
    path.write_bytes(make_opus(seconds=0.5, channels=channels))
    result = media.probe_audio(path)
    assert result.sample_rate == 48000
    assert result.channels == channels
    assert result.duration == pytest.approx(0.5, abs=0.05)
    assert result.codec == "opus"


@needs_ffprobe
@pytest.mark.parametrize("content", [b"", b"plain text, not audio" * 20, bytes(range(256)) * 16])
def test_probe_refuses_files_that_are_not_audio(tmp_path, content):
    path = tmp_path / "bad.wav"
    path.write_bytes(content)
    with pytest.raises(media.MediaToolFailed):
        media.probe_audio(path)


@needs_ffprobe
def test_probe_of_a_missing_file_fails_cleanly(tmp_path):
    with pytest.raises(media.MediaToolFailed):
        media.probe_audio(tmp_path / "does_not_exist.wav")


# --------------------------------------------------------------- converting ----
@needs_ffmpeg
def test_convert_gives_a_16k_mono_wav_outside_the_repository(tmp_path):
    source = write_wav(tmp_path / "in.wav", seconds=1.0, rate=44100, channels=2)
    with media.temporary_wav16k_mono(source) as converted:
        assert converted.name == "audio_16k_mono.wav"
        assert REPO_ROOT not in converted.resolve().parents  # never inside the repository
        with wave.open(str(converted), "rb") as handle:
            assert handle.getframerate() == 16000
            assert handle.getnchannels() == 1
            assert handle.getsampwidth() == 2
            assert handle.getnframes() / 16000 == pytest.approx(1.0, abs=0.05)
        folder = converted.parent
        assert folder.exists()
    assert not folder.exists()  # the temporary folder is removed afterwards


@needs_ffmpeg
def test_convert_works_from_other_formats(tmp_path):
    # MP3 frames with an all-zero body are valid silence, so they decode (the random-body frames of make_mp3 only
    # have valid headers, which is enough for ffprobe but not for decoding).
    mp3 = tmp_path / "in.mp3"
    mp3.write_bytes((b"\xff\xfb\x90\x00" + bytes(413)) * 60)
    with media.temporary_wav16k_mono(mp3) as converted:
        with wave.open(str(converted), "rb") as handle:
            assert handle.getframerate() == 16000 and handle.getnchannels() == 1
            assert handle.getnframes() / 16000 == pytest.approx(60 * 1152 / 44100, abs=0.1)


@needs_ffmpeg
def test_convert_refuses_audio_that_cannot_be_decoded(tmp_path):
    """Valid MP3 headers with garbage inside: ffprobe can read the header, ffmpeg cannot decode it."""
    broken = tmp_path / "garbage_body.mp3"
    broken.write_bytes(make_mp3(frames=60))
    with pytest.raises(media.MediaToolFailed):
        with media.temporary_wav16k_mono(broken):
            pass


@needs_ffmpeg
def test_convert_cleans_up_when_the_file_is_not_audio(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not audio at all" * 50)
    folders = []
    real_mkdtemp = media.tempfile.mkdtemp

    def spy(*args, **kwargs):
        folders.append(Path(real_mkdtemp(*args, **kwargs)))
        return str(folders[-1])

    media.tempfile.mkdtemp = spy
    try:
        with pytest.raises(media.MediaToolFailed):
            with media.temporary_wav16k_mono(bad):
                pass
    finally:
        media.tempfile.mkdtemp = real_mkdtemp
    assert folders and not folders[0].exists()


@needs_ffmpeg
def test_convert_to_an_explicit_folder_uses_a_fixed_name(tmp_path):
    source = write_wav(tmp_path / "my own name; with spaces.wav", seconds=0.3, rate=22050, channels=1)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    converted = media.convert_to_wav16k_mono(source, out_dir)
    assert converted == out_dir.resolve() / "audio_16k_mono.wav"
    assert sorted(p.name for p in out_dir.iterdir()) == ["audio_16k_mono.wav"]


# ------------------------------------------------------- safe process calls ----
@needs_ffprobe
def test_tools_are_called_with_an_argument_list_and_never_through_a_shell(tmp_path, monkeypatch):
    calls = []
    real_run = subprocess.run

    def spy(args, **kwargs):
        calls.append((args, kwargs))
        return real_run(args, **kwargs)

    monkeypatch.setattr(media.subprocess, "run", spy)
    media.probe_audio(write_wav(tmp_path / "a.wav", 0.2, 8000, 1))
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert isinstance(args, list) and all(isinstance(a, str) for a in args)
    assert kwargs.get("shell") is False
    assert kwargs.get("timeout")
    assert kwargs.get("stdin") == subprocess.DEVNULL


@needs_ffmpeg
@needs_ffprobe
def test_hostile_file_names_cannot_run_commands_or_act_as_options(tmp_path, monkeypatch):
    # Only characters that are legal in Windows file names. If a shell ever interpreted this name, the part after the
    # first "&" would run "copy NUL pwned.txt" in the current folder (which is tmp_path here) and create the marker.
    monkeypatch.chdir(tmp_path)
    marker = tmp_path / "pwned.txt"
    nasty = tmp_path / f"x & copy NUL {marker.name} & echo hi ; (1) $(whoami) `id` %PATH% ^ ! '.wav"
    write_wav(nasty, 0.2, 8000, 1)  # must not be skipped: the name has to be a legal file name
    assert nasty.exists()
    assert media.probe_audio(nasty).sample_rate == 8000
    with media.temporary_wav16k_mono(nasty) as converted:
        assert converted.exists()
    assert not marker.exists()                       # nothing was executed
    assert sorted(p.name for p in tmp_path.iterdir()) == [nasty.name]  # and nothing else was created

    # a name starting with "-" must not be read as an option
    write_wav(tmp_path / "-i.wav", 0.2, 8000, 1)
    assert media.probe_audio(Path("-i.wav")).sample_rate == 8000
    with media.temporary_wav16k_mono(Path("-i.wav")) as converted:
        assert converted.exists()


@needs_ffprobe
def test_a_call_that_takes_too_long_is_stopped(tmp_path):
    path = write_wav(tmp_path / "a.wav", 0.2, 8000, 1)
    with pytest.raises(media.MediaTimeout):
        media.probe_audio(path, timeout=0.001)


# ---------------------------------------------------- finding the programs ----
def test_missing_tools_raise_a_clear_error_and_report_unavailable(tmp_path):
    settings = dataclasses.replace(get_settings(), ffmpeg_path=str(tmp_path / "no_ffmpeg.exe"), ffprobe_path=str(tmp_path / "no_ffprobe.exe"))
    assert media.ffmpeg_available(settings) is False and media.ffprobe_available(settings) is False
    with pytest.raises(media.MediaToolUnavailable):
        media.probe_audio(tmp_path / "a.wav", settings=settings)
    with pytest.raises(media.MediaToolUnavailable):
        media.convert_to_wav16k_mono(tmp_path / "a.wav", tmp_path, settings=settings)


def test_a_path_that_is_not_a_program_is_unavailable_or_fails_cleanly(tmp_path):
    not_a_program = tmp_path / "ffprobe.exe"
    not_a_program.write_text("this is not an executable")
    settings = dataclasses.replace(get_settings(), ffprobe_path=str(not_a_program))
    assert media.ffprobe_available(settings) is True  # the file exists; whether it runs is found out on use
    with pytest.raises(media.MediaError):  # OSError on Windows ("not a valid Win32 application") or a failure exit code elsewhere
        media.probe_audio(tmp_path / "a.wav", settings=settings)


@needs_ffprobe
def test_ffprobe_path_override_is_used(tmp_path):
    real = media.find_tool("ffprobe", None)
    settings = dataclasses.replace(get_settings(), ffprobe_path=real)
    assert media.find_tool("ffprobe", settings.ffprobe_path) == real
    assert media.probe_audio(write_wav(tmp_path / "a.wav", 0.2, 8000, 1), settings=settings).sample_rate == 8000


def test_settings_read_ffmpeg_paths_and_timeout_from_the_environment(monkeypatch):
    monkeypatch.setenv("FFMPEG_PATH", r"C:\tools\ffmpeg.exe")
    monkeypatch.setenv("FFPROBE_PATH", "  ")                      # blank means "look on PATH"
    monkeypatch.setenv("MEDIA_TIMEOUT_SECONDS", "15")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.ffmpeg_path == r"C:\tools\ffmpeg.exe"
        assert settings.ffprobe_path is None
        assert settings.media_timeout_s == 15
        monkeypatch.setenv("MEDIA_TIMEOUT_SECONDS", "0")
        get_settings.cache_clear()
        with pytest.raises(ValueError):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_defaults_when_nothing_is_configured():
    assert Settings("m", "d", 1).ffmpeg_path is None and Settings("m", "d", 1).ffprobe_path is None
    assert Settings("m", "d", 1).media_timeout_s == 60
