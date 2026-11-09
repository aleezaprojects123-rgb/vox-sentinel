"""Whisper benchmark (Phase 7, step 7.2).

Transcribes every audio file in a folder with the Whisper "small" model and then with "base" (int8, CPU) and prints,
for each file: how long it took, the detected language, and the transcript. The time to load each model is printed
separately, and so is the one-off download of a model that is not in the cache yet.

Run from the repository root:
    .venv\\Scripts\\python.exe -m app.tools.whisper_benchmark
    .venv\\Scripts\\python.exe -m app.tools.whisper_benchmark --audio-dir D:\\some\\folder --models small base

What it does NOT do: it never writes to MongoDB, never writes into the repository, and never copies your audio.
Model files go to the normal Hugging Face cache (C:\\Users\\<you>\\.cache\\huggingface\\hub); the script refuses to
run if that cache is configured to be inside the repository.

What is measured (all of it, with time.perf_counter):
  decode     reading the file and converting it to 16 kHz mono audio (PyAV, which ships with faster-whisper)
  transcribe speech to text for that audio (the model call, including language detection)
  RTF        "real-time factor" = transcribe seconds / audio seconds (below 1.0 is faster than real time)
  RAM        the process's working set, sampled every 50 ms while a model is loaded and transcribing
"""

from __future__ import annotations

import argparse
import ctypes
import gc
import os
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUDIO_DIR = r"C:\vox-sentinel-testaudio"
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac"}  # the same six types the upload accepts
SAMPLE_RATE = 16000

# Hugging Face prints a symlink warning on Windows that is irrelevant here.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


# ----------------------------------------------------------------- Windows facts ----
class _ProcessMemory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def working_set_mb() -> float | None:
    """This process's current working set in MB (Windows only; None elsewhere)."""
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE  # declare the types: a 64-bit handle is truncated otherwise
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemory), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = _ProcessMemory()
    counters.cb = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return counters.WorkingSetSize / (1024 * 1024)


class MemorySampler:
    """Records the highest working set seen while it runs (sampling every 50 ms)."""

    def __init__(self) -> None:
        self.peak = working_set_mb() or 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(0.05):
            self.peak = max(self.peak, working_set_mb() or 0.0)

    def __enter__(self) -> "MemorySampler":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, working_set_mb() or 0.0)


def power_state() -> str:
    """'on AC power' / 'on battery (NN%)' (Windows only)."""
    if os.name != "nt":
        return "unknown"

    class _Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                    ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    status = _Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return "unknown"
    percent = f" ({status.BatteryLifePercent}%)" if status.BatteryLifePercent <= 100 else ""
    return "on AC power" + percent if status.ACLineStatus == 1 else "on battery" + percent


# ----------------------------------------------------------------- the files ----
def find_audio_files(folder: Path) -> list[Path]:
    """Audio files directly inside `folder` (the six supported types), sorted by name."""
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS)


def cache_is_inside_repo() -> Path | None:
    """The Hugging Face cache folder if it would be inside the repository (it must never be), else None."""
    from huggingface_hub import constants

    cache = Path(constants.HF_HUB_CACHE).resolve()
    return cache if cache == REPO_ROOT or REPO_ROOT in cache.parents else None


# --------------------------------------------------------------------- results ----
@dataclass
class Row:
    file: str
    model: str
    audio_s: float
    decode_s: float
    transcribe_s: float
    language: str
    language_probability: float
    text: str

    @property
    def rtf(self) -> float:
        return self.transcribe_s / self.audio_s if self.audio_s else float("nan")


@dataclass
class ModelFacts:
    name: str
    download_s: float
    load_s: float
    warmup_s: float
    ram_after_load_mb: float | None
    ram_peak_mb: float | None


# ------------------------------------------------------------------- the run ----
def run(audio_dir: Path, model_names: list[str], compute_type: str, beam_size: int, cpu_threads: int,
        language: str | None, warmup: bool) -> tuple[list[Row], list[ModelFacts]]:
    import numpy as np
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    from faster_whisper.utils import download_model

    files = find_audio_files(audio_dir)

    # Decode every file once (the audio is the same for every model).
    print(f"\nDecoding {len(files)} file(s) to 16 kHz mono ...")
    decoded = []
    for path in files:
        start = time.perf_counter()
        samples = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
        decode_s = time.perf_counter() - start
        decoded.append((path, samples, len(samples) / SAMPLE_RATE, decode_s))
        print(f"  {path.name:<40} {len(samples) / SAMPLE_RATE:7.2f} s of audio   decoded in {decode_s:6.3f} s")

    rows: list[Row] = []
    facts: list[ModelFacts] = []
    for name in model_names:
        print(f"\n=== model: {name}  (device cpu, compute_type {compute_type}, beam_size {beam_size}) ===")

        start = time.perf_counter()
        download_model(name)  # downloads only if the model is not in the cache yet (then this is the one-off download)
        download_s = time.perf_counter() - start
        print(f"  download / cache check : {download_s:7.2f} s   (a cache hit takes well under a second)")

        baseline = working_set_mb()
        with MemorySampler() as sampler:
            start = time.perf_counter()
            model = WhisperModel(name, device="cpu", compute_type=compute_type, cpu_threads=cpu_threads)
            load_s = time.perf_counter() - start
            ram_after_load = working_set_mb()
            print(f"  model load             : {load_s:7.2f} s")

            warmup_s = 0.0
            if warmup:  # the first call of a new model has one-off start-up costs; keep them out of the file timings
                start = time.perf_counter()
                list(model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), beam_size=beam_size)[0])
                warmup_s = time.perf_counter() - start
                print(f"  warm-up (1 s of silence): {warmup_s:6.2f} s   (not included in the file timings)")

            for path, samples, audio_s, decode_s in decoded:
                start = time.perf_counter()
                segments, info = model.transcribe(samples, beam_size=beam_size, language=language, vad_filter=False)
                text = " ".join(segment.text.strip() for segment in segments)  # the generator does the work while it is read
                transcribe_s = time.perf_counter() - start
                rows.append(Row(path.name, name, audio_s, decode_s, transcribe_s, info.language, info.language_probability, text))
                print(f"  {path.name:<40} {transcribe_s:7.2f} s   language {info.language} ({info.language_probability:.2f})   RTF {transcribe_s / audio_s:.2f}")

        facts.append(ModelFacts(name, download_s, load_s, warmup_s,
                                (ram_after_load - baseline) if ram_after_load and baseline else None, sampler.peak))
        del model
        gc.collect()
    return rows, facts


def print_report(rows: list[Row], facts: list[ModelFacts], models: list[str]) -> None:
    print("\n\n================ TIMINGS (seconds; measured on this computer) ================")
    print(f"{'file':<34}{'audio':>8}{'decode':>8} | " + " | ".join(f"{m + ' transcribe':>16}{'RTF':>6}" for m in models))
    for file in dict.fromkeys(r.file for r in rows):
        mine = {r.model: r for r in rows if r.file == file}
        first = next(iter(mine.values()))
        cells = " | ".join(f"{mine[m].transcribe_s:>16.2f}{mine[m].rtf:>6.2f}" if m in mine else f"{'-':>16}{'-':>6}" for m in models)
        print(f"{file[:33]:<34}{first.audio_s:>8.1f}{first.decode_s:>8.2f} | {cells}")

    print("\n================ PER MODEL (measured) ================")
    print(f"{'model':<8}{'download s':>12}{'load s':>9}{'warm-up s':>11}{'RAM added by load MB':>22}{'RAM peak MB':>13}")
    for f in facts:
        added = f"{f.ram_after_load_mb:,.0f}" if f.ram_after_load_mb is not None else "n/a"
        peak = f"{f.ram_peak_mb:,.0f}" if f.ram_peak_mb is not None else "n/a"
        print(f"{f.name:<8}{f.download_s:>12.2f}{f.load_s:>9.2f}{f.warmup_s:>11.2f}{added:>22}{peak:>13}")

    print("\n================ TRANSCRIPTS ================")
    for file in dict.fromkeys(r.file for r in rows):
        print(f"\n--- {file}")
        for row in (r for r in rows if r.file == file):
            print(f"[{row.model}] language {row.language} ({row.language_probability:.2f}): {row.text or '(no speech found)'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark faster-whisper on a folder of audio files (CPU, int8).")
    parser.add_argument("--audio-dir", default=DEFAULT_AUDIO_DIR, help=f"folder with audio files (default {DEFAULT_AUDIO_DIR})")
    parser.add_argument("--models", nargs="+", default=["small", "base"], help="Whisper model names, in this order (default: small base)")
    parser.add_argument("--compute-type", default="int8", help="CTranslate2 compute type (default int8)")
    parser.add_argument("--beam-size", type=int, default=5, help="beam size (default 5, the faster-whisper default)")
    parser.add_argument("--cpu-threads", type=int, default=0, help="CPU threads, 0 = let the library choose (default)")
    parser.add_argument("--language", default=None, help="force a language code such as en; default: detect it")
    parser.add_argument("--no-warmup", action="store_true", help="skip the 1-second warm-up call before the file timings")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    folder = Path(args.audio_dir)
    if not folder.is_dir():
        print(f"The audio folder does not exist: {folder}\nCreate it and copy a few short voice recordings into it "
              f"({', '.join(sorted(AUDIO_EXTENSIONS))}), or pass --audio-dir. Nothing was downloaded.")
        return 2
    files = find_audio_files(folder)
    if not files:
        print(f"No audio files ({', '.join(sorted(AUDIO_EXTENSIONS))}) were found in {folder}. Nothing was downloaded.")
        return 2

    inside = cache_is_inside_repo()
    if inside is not None:
        print(f"Refusing to run: the Hugging Face cache ({inside}) is inside the repository. Model files must never be "
              "stored there. Unset HF_HOME / HF_HUB_CACHE or point them outside the repository.")
        return 3

    import ctranslate2
    import faster_whisper

    print("Whisper benchmark (step 7.2). Reads audio files only; writes nothing to MongoDB or to the repository.")
    print(f"faster-whisper {faster_whisper.__version__} | ctranslate2 {ctranslate2.__version__} | logical CPUs {os.cpu_count()} | power: {power_state()}")
    print(f"audio folder: {folder}   ({len(files)} file(s))")
    if len(files) < 3:
        print(f"NOTE: only {len(files)} audio file(s) found, which is fewer than 3. Using only what is there.")

    rows, facts = run(folder, args.models, args.compute_type, args.beam_size, args.cpu_threads, args.language, not args.no_warmup)
    print_report(rows, facts, args.models)
    print(f"\npower state at the end: {power_state()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
