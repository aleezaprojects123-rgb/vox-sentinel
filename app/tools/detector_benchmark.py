"""Voice detector benchmark (Phase 7, step 7.3).

For every audio file in a folder it:
  1. takes the expected label from the file name prefix: real_ (a human voice) or fake_ (a synthetic voice);
  2. converts the file to a 16 kHz mono WAV with the ffmpeg helper (in a temporary folder outside the repo, deleted afterwards);
  3. runs the voice detector and prints: file, expected, fake probability, label, seconds;
and ends with counts of correct, wrong and uncertain results.

Run from the repository root:
    .venv\\Scripts\\python.exe -m app.tools.detector_benchmark
    .venv\\Scripts\\python.exe -m app.tools.detector_benchmark --audio-dir D:\\clips --max-seconds 30

Files without a real_ / fake_ prefix are still run and timed, but have no expected label and are left out of the counts.
Use --speed-only when the clips were generated for timing (for example all synthetic): the table is printed but NO
accuracy summary is, and a warning says so.

It never writes to MongoDB or into the repository. The model (about 1.2 GB) goes to the normal Hugging Face cache, never
into the repo; the script refuses to run if that cache is inside the repository. Everything it prints is measured with
time.perf_counter; the process memory comes from Windows (working set, sampled every 50 ms).
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import time
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.services import voice_detector as vd
from app.tools.whisper_benchmark import AUDIO_EXTENSIONS, MemorySampler, find_audio_files, power_state, working_set_mb
from app.utils import media
from app.utils.model_cache import cache_dir_inside_repo

DEFAULT_AUDIO_DIR = r"C:\vox-sentinel-testaudio"


def expected_label(name: str) -> str | None:
    """'real' or 'fake' from the file name prefix (case-insensitive), else None."""
    lowered = name.lower()
    if lowered.startswith("real_"):
        return "real"
    if lowered.startswith("fake_"):
        return "fake"
    return None


def outcome(expected: str | None, label: str) -> str:
    """'correct', 'wrong', 'uncertain' (the detector did not decide), or '-' (no expected label)."""
    if expected is None:
        return "-"
    if label == "uncertain":
        return "uncertain"
    return "correct" if (expected == "real") == (label == "likely_genuine") else "wrong"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the voice detector on a folder of real_*/fake_* audio files.")
    parser.add_argument("--audio-dir", default=DEFAULT_AUDIO_DIR, help=f"folder with audio files (default {DEFAULT_AUDIO_DIR})")
    parser.add_argument("--max-seconds", type=float, default=None, help="analyse only the first N seconds (default: the VOICE_MAX_SECONDS setting, 15)")
    parser.add_argument("--window-seconds", type=float, default=None, help="window length (default: the VOICE_WINDOW_SECONDS setting, 10)")
    parser.add_argument("--speed-only", action="store_true", help="the clips were generated for timing: print no accuracy summary")
    parser.add_argument("--no-warmup", action="store_true", help="skip the warm-up call before the file timings")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    folder = Path(args.audio_dir)
    if not folder.is_dir():
        print(f"The audio folder does not exist: {folder}\nCreate it and copy short voice recordings into it, named real_*.wav / fake_*.wav "
              f"({', '.join(sorted(AUDIO_EXTENSIONS))}), or pass --audio-dir. Nothing was downloaded.")
        return 2
    files = find_audio_files(folder)
    if not files:
        print(f"No audio files ({', '.join(sorted(AUDIO_EXTENSIONS))}) were found in {folder}. Nothing was downloaded.")
        return 2
    inside = cache_dir_inside_repo()
    if inside is not None:
        print(f"Refusing to run: the Hugging Face cache ({inside}) is inside the repository. Unset HF_HOME / HF_HUB_CACHE or point them outside it.")
        return 3
    if not media.ffmpeg_available():
        print("ffmpeg was not found (set FFMPEG_PATH or add it to PATH, then open a NEW terminal). Nothing was run.")
        return 4

    settings = get_settings()
    changes = {}
    if args.max_seconds is not None:
        changes["voice_max_seconds"] = args.max_seconds
    if args.window_seconds is not None:
        changes["voice_window_seconds"] = args.window_seconds
    settings = dataclasses.replace(settings, **changes)

    print("Voice detector benchmark (step 7.3). Writes nothing to MongoDB or to the repository.")
    print(f"model {settings.voice_model} | first {settings.voice_max_seconds:g} s in windows of at most {settings.voice_window_seconds:g} s | "
          f"thresholds (PROVISIONAL): fake >= {settings.voice_synthetic_threshold} synthetic, <= {settings.voice_genuine_threshold} genuine")
    print(f"logical CPUs {os.cpu_count()} | power: {power_state()} | audio folder: {folder} ({len(files)} file(s))")
    if args.speed_only:
        print("SPEED ONLY: these clips were generated for timing. This run does NOT measure accuracy.")
    if len(files) < 3:
        print(f"NOTE: only {len(files)} audio file(s) found, which is fewer than 3. Using only what is there.")

    # ---- the one-off download, then the load (timed separately)
    from huggingface_hub import snapshot_download

    start = time.perf_counter()
    snapshot_download(settings.voice_model)  # downloads only if the model is not in the cache yet
    download_s = time.perf_counter() - start
    print(f"\ndownload / cache check : {download_s:8.2f} s   (a cache hit takes well under a second)")

    baseline = working_set_mb()
    with MemorySampler() as sampler:
        start = time.perf_counter()
        detector = vd.get_detector(settings)
        load_s = time.perf_counter() - start
        after_load = working_set_mb()
        print(f"model load             : {load_s:8.2f} s   ({detector.model_name})")

        warmup_s = 0.0
        if not args.no_warmup:  # the first inference has one-off start-up costs; keep them out of the file timings
            noise = (np.random.default_rng(0).standard_normal(3 * vd.SAMPLE_RATE) * 0.05).astype(np.float32)
            start = time.perf_counter()
            detector.fake_probability(noise)
            warmup_s = time.perf_counter() - start
            print(f"warm-up (3 s of noise) : {warmup_s:8.2f} s   (not included in the file timings)")

        rows = []
        for path in files:
            expected = expected_label(path.name)
            start = time.perf_counter()
            try:
                with media.temporary_wav16k_mono(path, settings=None) as wav:
                    convert_s = time.perf_counter() - start
                    start = time.perf_counter()
                    scored = vd.score_audio(wav, settings)
                    detect_s = time.perf_counter() - start
            except (media.MediaError, vd.VoiceDetectorError) as exc:
                rows.append((path.name, expected, None, "FAILED", 0.0, 0.0, 0.0, 0.0, str(exc)[:70]))
                continue
            label, _ = vd.label_for_probability(scored.fake_probability, settings)
            rows.append((path.name, expected, scored.fake_probability, label, detect_s, convert_s, scored.seconds_in_file, scored.seconds_analysed, ""))

    # ---- the table
    print("\n================ RESULTS (measured on this computer) ================")
    print(f"{'file':<30}{'expected':>9}{'fake prob':>11}  {'label':<17}{'detect s':>9}{'convert s':>10}{'audio s':>9}{'used s':>8}  outcome")
    counts = {"correct": 0, "wrong": 0, "uncertain": 0}
    for name, expected, p, label, detect_s, convert_s, in_file, used, error in rows:
        result = "FAILED" if p is None else outcome(expected, label)
        if result in counts:
            counts[result] += 1
        prob = f"{p:.4f}" if p is not None else "-"
        print(f"{name[:29]:<30}{(expected or '?'):>9}{prob:>11}  {label:<17}{detect_s:>9.2f}{convert_s:>10.2f}{in_file:>9.1f}{used:>8.1f}  {result} {error}")

    print("\n================ PER RUN (measured) ================")
    added = (after_load - baseline) if after_load and baseline else None
    print(f"download {download_s:.2f} s | load {load_s:.2f} s | warm-up {warmup_s:.2f} s | "
          f"RAM added by loading {added:,.0f} MB | RAM peak of the whole process {sampler.peak:,.0f} MB" if added is not None else
          f"download {download_s:.2f} s | load {load_s:.2f} s | warm-up {warmup_s:.2f} s")

    if args.speed_only:
        print("\nSPEED ONLY: no accuracy summary (the clips are not a valid test set).")
    else:
        judged = sum(counts.values())
        print(f"\ncorrect {counts['correct']} | wrong {counts['wrong']} | uncertain {counts['uncertain']}  (of {judged} files with a real_ / fake_ prefix)")
    print(f"power state at the end: {power_state()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
