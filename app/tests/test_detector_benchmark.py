"""Step 7.3: app/tools/detector_benchmark.py - the parts that need no model and no network."""

from __future__ import annotations

import pytest

from app.tools import detector_benchmark as bench


@pytest.mark.parametrize(("name", "expected"), [("real_alice.wav", "real"), ("REAL_bob.mp3", "real"), ("fake_tts.opus", "fake"), ("Fake_x.flac", "fake"),
                                               ("recording.wav", None), ("not_real_x.wav", None), ("realistic.wav", None)])
def test_expected_label_comes_from_the_file_name_prefix(name, expected):
    assert bench.expected_label(name) == expected


@pytest.mark.parametrize(("expected", "label", "result"), [
    ("real", "likely_genuine", "correct"), ("real", "likely_synthetic", "wrong"), ("real", "uncertain", "uncertain"),
    ("fake", "likely_synthetic", "correct"), ("fake", "likely_genuine", "wrong"), ("fake", "uncertain", "uncertain"),
    (None, "likely_genuine", "-"),
])
def test_outcome_counts(expected, label, result):
    assert bench.outcome(expected, label) == result


def test_a_missing_folder_is_reported_and_nothing_is_downloaded(tmp_path, capsys):
    assert bench.main(["--audio-dir", str(tmp_path / "nope")]) == 2
    assert "does not exist" in capsys.readouterr().out


def test_an_empty_folder_is_reported_and_nothing_is_downloaded(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("x")
    assert bench.main(["--audio-dir", str(tmp_path)]) == 2
    assert "No audio files" in capsys.readouterr().out


def test_it_refuses_to_run_if_the_model_cache_would_be_inside_the_repository(tmp_path, capsys, monkeypatch):
    (tmp_path / "real_a.wav").write_bytes(b"x")
    from app.config import REPO_ROOT

    monkeypatch.setattr(bench, "cache_dir_inside_repo", lambda: REPO_ROOT / ".cache" / "huggingface")
    assert bench.main(["--audio-dir", str(tmp_path)]) == 3
    assert "inside the repository" in capsys.readouterr().out


def test_it_stops_when_ffmpeg_is_missing(tmp_path, capsys, monkeypatch):
    (tmp_path / "real_a.wav").write_bytes(b"x")
    monkeypatch.setattr(bench.media, "ffmpeg_available", lambda settings=None: False)
    assert bench.main(["--audio-dir", str(tmp_path)]) == 4
    assert "ffmpeg was not found" in capsys.readouterr().out


def test_the_script_never_writes_to_mongodb_or_files():
    from pathlib import Path

    text = Path(bench.__file__).read_text(encoding="utf-8")
    assert "pymongo" not in text and "MongoClient" not in text
    assert "open(" not in text and ".write_text(" not in text and ".write_bytes(" not in text
