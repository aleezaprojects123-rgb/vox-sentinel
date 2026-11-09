"""Step 7.2: app/tools/whisper_benchmark.py - the parts that need no model and no network.

The benchmark itself (which downloads Whisper models and takes minutes) is run by hand, not by the test suite.
These tests only check the file handling and the refusals, so they run in about a second and touch nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.tools import whisper_benchmark as bench


def test_only_supported_audio_files_are_listed_and_sorted(tmp_path):
    for name in ["b.mp3", "a.WAV", "c.flac", "notes.txt", "d.m4a", "e.ogg", "f.opus", "g.aac", "h.wma", "no_extension"]:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inside.wav").write_bytes(b"x")  # sub-folders are not searched
    assert [p.name for p in bench.find_audio_files(tmp_path)] == ["a.WAV", "b.mp3", "c.flac", "d.m4a", "e.ogg", "f.opus"]


def test_a_missing_folder_is_reported_and_nothing_is_downloaded(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("the benchmark must not start without audio"))
    assert bench.main(["--audio-dir", str(tmp_path / "does_not_exist")]) == 2
    assert "does not exist" in capsys.readouterr().out


def test_an_empty_folder_is_reported_and_nothing_is_downloaded(tmp_path, capsys, monkeypatch):
    (tmp_path / "readme.txt").write_text("not audio")
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("the benchmark must not start without audio"))
    assert bench.main(["--audio-dir", str(tmp_path)]) == 2
    assert "No audio files" in capsys.readouterr().out


def test_fewer_than_three_files_are_said_out_loud_and_used(tmp_path, capsys, monkeypatch):
    (tmp_path / "one.wav").write_bytes(b"x")
    (tmp_path / "two.mp3").write_bytes(b"x")
    seen = {}

    def fake_run(folder, models, *rest):
        seen["files"] = [p.name for p in bench.find_audio_files(folder)]
        return [], []

    monkeypatch.setattr(bench, "run", fake_run)
    monkeypatch.setattr(bench, "print_report", lambda *a, **k: None)
    assert bench.main(["--audio-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "only 2 audio file(s) found, which is fewer than 3" in out
    assert seen["files"] == ["one.wav", "two.mp3"]


def test_it_refuses_to_run_if_the_model_cache_would_be_inside_the_repository(tmp_path, capsys, monkeypatch):
    (tmp_path / "one.wav").write_bytes(b"x")
    monkeypatch.setattr(bench, "cache_is_inside_repo", lambda: bench.REPO_ROOT / ".cache" / "huggingface")
    monkeypatch.setattr(bench, "run", lambda *a, **k: pytest.fail("must not run with a cache inside the repository"))
    assert bench.main(["--audio-dir", str(tmp_path)]) == 3
    assert "inside the repository" in capsys.readouterr().out


def test_the_real_cache_location_is_outside_the_repository():
    assert bench.cache_is_inside_repo() is None


def test_defaults_are_the_requested_ones():
    assert bench.DEFAULT_AUDIO_DIR == r"C:\vox-sentinel-testaudio"
    import inspect

    source = inspect.getsource(bench.main)
    assert 'default=["small", "base"]' in source and 'default="int8"' in source


def test_the_script_never_mentions_mongodb_or_writes_files():
    text = Path(bench.__file__).read_text(encoding="utf-8")
    assert "pymongo" not in text and "MongoClient" not in text
    assert "open(" not in text and ".write_text(" not in text and ".write_bytes(" not in text
