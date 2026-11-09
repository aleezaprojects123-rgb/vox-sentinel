# Vox Sentinel backend (Phase 6)

Python backend for Vox Sentinel: FastAPI + PyMongo, talking to the `VoxSentinel` MongoDB database that was built in Phases 1-5.

**Status: steps 6.1 to 6.6, and Phase 7 steps 7.1 and 7.2.** The Python 3.12 environment, the settings, the MongoDB connection, a `/health` endpoint, the read-only GET endpoints (users, submissions, analyses, scam patterns), the audio upload (`POST /submissions`), a **simulated** analysis (`POST /submissions/{audio_id}/analyses`), and simple **web pages** (Upload, Result, History) exist. Step 7.1 adds FFmpeg/ffprobe helpers (the upload now reads real audio details with ffprobe when it is installed) and step 7.2 adds a Whisper benchmark tool. Step 7.3 adds the voice detector (`app/services/voice_detector.py`), and **step 7.6 connects the real pipeline to the analysis endpoint behind a switch: `ANALYSIS_MODE=simulated` (the default, nothing changes) or `ANALYSIS_MODE=real`** (see "Real analysis" below). Reports are not built yet.

## What you need first

1. MongoDB Community Server running on `localhost:27017` and the `VoxSentinel` database built from the scripts in `db/` (see the main [README](../README.md), "Phase 2" and "Phase 5").
2. Python 3.12 (this project uses 3.12, not 3.14: it has the widest package support for the later Whisper and deepfake-model work). Check with `py -3.12 --version`.

## One-time setup (from the repository root, `C:\vox-sentinel`)

Create the virtual environment (folder `.venv`, ignored by Git):

```bash
py -3.12 -m venv .venv
```

Install the packages (pinned in `requirements.txt` at the repository root):

```bash
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The commands call `.venv\Scripts\python.exe` directly, so you never have to "activate" the environment (PowerShell can block the activation script).

Settings are optional. The defaults work for a local MongoDB. To change them, copy `.env.example` to `.env` and edit it:

```bash
copy .env.example .env
```

| Setting | Default | Meaning |
|---|---|---|
| `MONGODB_URI` | `mongodb://localhost:27017` | MongoDB server |
| `MONGODB_DB_NAME` | `VoxSentinel` | Database name (must stay `VoxSentinel`) |
| `MONGODB_TIMEOUT_MS` | `3000` | How long to wait for MongoDB before reporting it unavailable |
| `MAX_UPLOAD_MB` | `25` | Largest audio file the upload accepts |
| `UPLOAD_DIR` | `app/uploads` | Where raw audio is saved (relative to the repository root) |
| `FFMPEG_PATH` | empty (use PATH) | Full path to `ffmpeg.exe`, only if you want a specific copy |
| `FFPROBE_PATH` | empty (use PATH) | Full path to `ffprobe.exe`, only if you want a specific copy |
| `MEDIA_TIMEOUT_SECONDS` | `60` | How long one ffmpeg / ffprobe call may run before it is stopped |
| `ANALYSIS_MODE` | `simulated` | `simulated` (placeholder results) or `real` (Whisper + voice detector + rules) |
| `PRELOAD_MODELS` | `false` | `true`: in real mode, load Whisper and the voice detector in the background at server start |
| `WHISPER_MODEL` | `small` | Whisper size for real mode (`base` is faster and less accurate) |
| `WHISPER_COMPUTE_TYPE` | `int8` | CTranslate2 compute type |
| `WHISPER_BEAM_SIZE` | `5` | Whisper beam size |
| `WHISPER_LANGUAGE` | empty (detect) | Force a language code such as `en` |
| `VOICE_DETECTOR_MODEL` | `garystafford/wav2vec2-deepfake-voice-detector` | Hugging Face model used by the voice detector |
| `VOICE_MAX_SECONDS` | `15` | Only the first N seconds of a recording are analysed |
| `VOICE_WINDOW_SECONDS` | `10` | Windows are at most this long |
| `VOICE_SYNTHETIC_THRESHOLD` | `0.85` | PROVISIONAL: average fake probability at or above this is `likely_synthetic` |
| `VOICE_GENUINE_THRESHOLD` | `0.15` | PROVISIONAL: at or below this is `likely_genuine` (in between: `uncertain`) |

`.env` is ignored by Git. Never commit passwords or connection strings with credentials.

## Run the API

From the repository root:

```bash
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The API is then at <http://127.0.0.1:8000>, with automatic interactive documentation at <http://127.0.0.1:8000/docs>. Stop it with `Ctrl+C`.

## Check that it works: `GET /health`

Open <http://127.0.0.1:8000/health> in a browser, or run:

```bash
curl http://127.0.0.1:8000/health
```

Expected answer when everything is fine (HTTP 200):

```json
{
  "status": "ok",
  "database": "VoxSentinel",
  "server_version": "9.0.4",
  "collections": { "users": 5, "audio_submissions": 10, "analyses": 10, "scam_patterns": 8 },
  "missing_collections": [],
  "analysis_mode": "simulated",
  "models_ready": true
}
```

`analysis_mode` is `simulated` or `real`. `models_ready` is `true` when no models are needed (simulated mode) or when Whisper and the voice detector are loaded, and `false` while they are loading or have not been loaded yet. Neither field reveals paths or model details.

| `status` | HTTP | Meaning |
|---|---|---|
| `ok` | 200 | MongoDB reachable and all four collections exist |
| `degraded` | 503 | MongoDB reachable, but the database or some collections are missing: run the scripts in `db/seed/` and `db/schemas/` |
| `unavailable` | 503 | MongoDB could not be reached: check that the MongoDB service is running |

The health check is read-only (a ping, a collection listing, and document counts). It never writes, and it never returns the connection string.

## Read-only endpoints (step 6.3)

All are `GET` only. Nothing writes to MongoDB. ObjectIds come back as strings and dates as ISO text (`2026-09-21T20:26:00.000Z`, UTC). Each endpoint's code has a comment naming the `db/queries` script whose filter and projection it reuses.

| Endpoint | Returns | Mirrors |
|---|---|---|
| `GET /users` (`?email=`) | all users, oldest first | `02_filtering.js` F1, `01_crud.js` R1 |
| `GET /users/{user_id}` | one user | `01_crud.js` R1 |
| `GET /users/{user_id}/submissions` | that user's submission history | `02_filtering.js` F1 |
| `GET /submissions/{audio_id}` | one submission | `01_crud.js` R1 |
| `GET /submissions/{audio_id}/analyses` | the analysis (or analyses) of a submission | `01_crud.js` R2, `02_filtering.js` F2 |
| `GET /analyses` | search, paged with `skip` / `limit` | `02_filtering.js` F6-F8, F14-F15, `04_nested_queries.js` N1-N8, `05_array_queries.js` A1, `03_projection_sort_limit.js` G1-G2 |
| `GET /scam-patterns` (`?language=`, `?category=`, `?severity=`) | the pattern catalogue | `02_filtering.js` F12a, `05_array_queries.js` A18 |

`GET /analyses` filters (all optional, combined with AND): `risk_level` (`Safe`, `Suspicious`, `High Risk`), `voice_label`, `scam_label`, `scam_category`, `date_from` (inclusive), `date_to` (exclusive). Answers: `404` for an unknown id, `422` for a malformed id or an invalid value. Interactive documentation is at `/docs`.

## Upload an audio file (step 6.4): `POST /submissions`

The only endpoint that writes. It creates **one `audio_submissions` document and nothing else** (no analysis). Send a multipart form with `user_id` and `file`:

```bash
curl -X POST http://127.0.0.1:8000/submissions -F "user_id=<24-character user id>" -F "file=@recording.wav"
```

What it checks and does:

- `user_id` must be a valid id (422) of an existing user (404).
- Only `wav`, `mp3`, `m4a`, `ogg`, `opus` and `flac` (415). The extension must match what the file really is, and mutagen must be able to read it as audio. Empty files (400), unreadable or corrupt audio and truncated WAVs (422), and files over `MAX_UPLOAD_MB` (413, default 25) are rejected.
- The original file name is never trusted: it is only kept for display (`file_name`, directory parts removed). The audio is saved under `app/uploads/<random>.<ext>` and `audio_url` stores that relative path. Raw audio never goes into MongoDB. `app/uploads/` is ignored by Git.
- `file_hash` is the SHA-256 hex digest; `duration`, `file_size`, `sample_rate` and `channels` are plain float / int values, `created_at` is a timezone-aware date, `source_app` is `web_app`, and extras (`original_format`, `sample_rate_source`, `bitrate`, `codec`) live only inside `metadata`. `duration` and `channels` always come from the file: if they cannot be read, the upload is rejected (422, `audio_metadata_unavailable`). `sample_rate` comes from the file header too, with one documented exception: Opus (see below).
- **Duplicates:** the design (`docs/requirements.md` FR-3, `docs/database-design.md` section 4.2) says `file_hash` is used to detect duplicate uploads, but not what to do. The rule used is: an identical file is answered with `409` and the id of the existing submission, and nothing is stored. There is no index on `file_hash` yet (deferred in `docs/validation-index-performance.md`), so the lookup scans the collection, and the duplicate check is only safe against two uploads at the same moment within one server process.
- If the database insert fails, the saved file is deleted. If saving the file fails, nothing is inserted.

**Formats and what can be read** (checked with mutagen 1.48.1 on generated files):

| Format | duration | sample_rate | channels | `metadata.sample_rate_source` | Notes |
|---|---|---|---|---|---|
| wav | file | file | file | `file_header` | PCM WAV is also checked for truncation |
| mp3 | file | file | file | `file_header` | length is derived from the stream header and bitrate |
| m4a | file | file | file | `file_header` | only a hand-built m4a could be tested, no real encoder was available |
| ogg (Vorbis) | file | file | file | `file_header` | |
| flac | file | file | file | `file_header` | |
| **opus** (and `.ogg` holding Opus) | file | **48000 (assumed)** | file | `opus_decoder_default` | see the assumption below |

### The Opus sample-rate assumption

mutagen does not give a sample rate for Opus, but `audio_submissions.sample_rate` is required. Opus audio is decoded at 48000 Hz by default (RFC 7845), so for Opus (including `.ogg` files that hold Opus) the upload stores **`sample_rate: 48000`** and records **`metadata.sample_rate_source: "opus_decoder_default"`**. The sample rate in the Opus header is only the original recording rate (informational), so it is not used. `duration` and `channels` are still read from the file, and an Opus file without them is rejected. Every other format stores `sample_rate_source: "file_header"`.

This 48000 is an assumption about decoding, not a value read from the file. Anything that later reads `sample_rate` should check `metadata.sample_rate_source` first.

**Since step 7.1 the assumption is only a fallback.** When ffprobe is available, the upload stores the sample rate, duration and channels that ffprobe reports and sets `metadata.sample_rate_source: "ffprobe"` for every format, Opus included (see "FFmpeg and ffprobe" below). The Opus default of 48000 (`opus_decoder_default`) is now used only when ffprobe is missing or cannot read the file. Once FFmpeg is a required part of the setup, the Opus rule and this note can be removed.

`mutagen` checks the header and structure, not a full decode. Real decoding also comes with FFmpeg in Phase 7.

## Simulated analysis (step 6.5): `POST /submissions/{audio_id}/analyses`

**This is a simulation, not an analysis.** No audio is read, nothing is transcribed, and no voice detection runs. The endpoint stores one complete, clearly labelled placeholder `analyses` document so the rest of the system (reports, the web page, searches) has realistic data to work with until Phase 7.

```bash
curl -X POST http://127.0.0.1:8000/submissions/<submission id>/analyses
```

- **404** if the submission does not exist, **422** for a malformed id or an unknown `scenario`, **201** with the stored document otherwise.
- **How the result is chosen:** deterministically from the submission's `file_hash` (nothing else is used, the audio file is not opened). The same file always gets the same result, apart from `created_at`. The confidence and score also come from the hash, inside a range per scenario.
- **`?scenario=` is DEMO ONLY.** It forces one of the five outcomes below, for demos and tests. It does not exist in a real analysis and will be removed when Phase 7 replaces the simulation.
- **Re-analysis:** `docs/database-design.md` section 5 says a submission can be re-analysed "without overwriting the earlier result" (the seed data has a submission with two analyses). So every call adds a **new** analysis document and never changes an earlier one. Because the result comes from the hash, re-running the same file adds an identical result with a new `_id` and `created_at`.
- **Failure:** if the simulation or the insert fails, nothing is saved and an error is returned (`500`, `analysis_failed` or `database_error`). There is no rule for partial results yet.

| Scenario | Voice (`voice_analysis.label`) | Scam (`scam_analysis.label`) | `risk_assessment.level` | Provisional score range |
|---|---|---|---|---|
| `genuine_harmless` | `likely_genuine` | `none_detected` | `Safe` | 5-15 |
| `genuine_scam` | `likely_genuine` | `likely_scam` (4 matches) | `High Risk` | 80-90 |
| `synthetic_harmless` | `likely_synthetic` | `none_detected` | `Suspicious` | 40-50 |
| `synthetic_scam` | `likely_synthetic` | `likely_scam` (4 matches) | `High Risk` | 90-98 |
| `uncertain` | `uncertain` (status `completed`) | `none_detected` | `Suspicious` | 30-40 |

Project rules the scenarios follow: voice and scam content are independent results and only `risk_assessment` combines them. A **synthetic voice alone never means scam** (`synthetic_harmless` has no matches and is not High Risk), and a **genuine voice never hides scam indicators** (`genuine_scam` keeps its matches and is High Risk). The levels match the seed data.

What every simulated document says about itself:

- `risk_assessment.explanation` (and the recommendation) start with **`[SIMULATED]`** and say that no audio was analysed.
- `transcript.text` starts with `[SIMULATED SAMPLE TEXT - fictional, not a real transcript]` and is made-up text. No word timings or transcript confidence are stored, because nothing was transcribed.
- `voice_analysis.model_name` is `simulated-voice-detector-v0`. The confidence is a fictional number.
- `matched_patterns` are snapshots (`category`, `severity`, `matched_text`) with categories and severities taken from the seed catalogue. They carry no `pattern_id` and no `start_sec` (both optional in the design), because the simulation does not read the `scam_patterns` collection or any timings.

**Provisional values.** Risk levels, scores and labels are provisional, exactly as in `docs/database-design.md`: the real thresholds are decided after the detector and rule engine exist (Phase 7). In the simulation Safe is below 20, Suspicious is 20-79 and High Risk is 80 and above, only to be consistent with the seed data.

**Phase 7.** All of this lives in one function, `analyze_audio(submission)` in `app/services/analysis_service.py`. It does not touch the database, so Phase 7 can replace its inside (FFmpeg, Whisper, the voice model, the rule engine) without changing the endpoint or any database code.

## Web pages (step 6.6)

Start the server (see "Run the API" above) and open **<http://127.0.0.1:8000/>** in a browser. The pages are plain HTML, CSS and JavaScript in `app/static/` and are served by the same FastAPI server: `/` serves the page and `/static/` serves its files. There is no framework, no CDN, no external font or script, so it works offline at the demo (it still needs the local server and MongoDB).

| Screen | Address | What it does |
|---|---|---|
| **Upload** | `#/upload` (the start page) | Pick a user (from `GET /users`), choose an audio file, upload. Each refusal has a plain-language message: 415 unsupported type, 413 too large, 422 unreadable or damaged audio, 404 unknown user, 400 empty file, and 409 duplicate, which links to the existing submission. After an upload, a **Run analysis** button appears. The `?scenario=` choice sits in a clearly labelled **Demo only** box. |
| **Result** | `#/result/<submission id>` (and `/<analysis id>`) | Four separate sections, never merged: voice analysis, transcript, scam analysis (matched patterns in a table) and risk assessment (level, score, why, what to do). A bold banner **SIMULATED RESULT - the AI is not connected yet** appears whenever the explanation starts with `[SIMULATED]`. Pending, failed and uncertain statuses are written out in plain words (a failed scam check says the recording has NOT been checked, it never looks like "clean"). A recording with several analyses shows the latest and lists the others. |
| **History** | `#/history` (and `/<user id>`) | Pick a user: their recordings, newest first, with file name, date, length and the risk level of the latest analysis, each linking to its result. |

Design rules followed by the pages:

- **Risk colours** are green (Safe), amber (Suspicious) and red (High Risk), but the level is always also written as text, never colour alone.
- **Server text is never treated as HTML.** File names and transcripts are user-controlled, so everything from the server is put on the page as text only (`textContent` / text nodes), and links are built only from ids that pass a 24-hex check. The test suite scans the static files for HTML-injection calls and external URLs (see below).
- **Same-origin only.** `/` is sent with a Content-Security-Policy that allows scripts, styles and data only from this server.
- **No change to the API.** The pages only use the existing endpoints. Unknown paths still get the same JSON "Not Found". To show the length of each recording, the History screen asks `GET /submissions/{id}` once per recording (and `GET /submissions/{id}/analyses` for its latest analysis); that is fine for a few recordings and would need a dedicated endpoint for many.

## FFmpeg and ffprobe (step 7.1)

Install FFmpeg once (a per-user install, no administrator rights were needed), then open a **new** terminal so it is on `PATH`:

```bash
winget install --id Gyan.FFmpeg.Essentials --exact
```

```bash
ffmpeg -version
```

```bash
ffprobe -version
```

If a server was already running when you installed FFmpeg, restart it (and its terminal): a running program does not see a changed `PATH`. To use a specific copy instead of the one on `PATH`, set `FFMPEG_PATH` / `FFPROBE_PATH` in `.env`.

What the code does with it (`app/utils/media.py`):

- **`probe_audio(path)`** reads the real duration, sample rate and channel count of a file with ffprobe.
- **`convert_to_wav16k_mono(path, folder)`** and **`temporary_wav16k_mono(path)`** convert any audio file to a 16 kHz mono WAV, the form speech models want. The converted file always has the fixed name `audio_16k_mono.wav` and, with `temporary_wav16k_mono`, lives in a temporary folder in the system temp location (refused if that were inside the repository) that is deleted afterwards, also when something fails. Nothing uses the conversion yet; it is for Whisper and the voice detector later.
- **Safe process calls.** Both programs are started with an argument list and never through a shell, with a timeout and no input, and file paths are made absolute first. A hostile file name cannot run a command or act as an option (the test suite checks this with real programs).
- **In the upload:** mutagen still checks that the file really is the claimed type of audio. Then, if ffprobe is available, its duration, sample rate and channels are stored and `metadata.sample_rate_source` is `"ffprobe"` (also for Opus, so the 48000 assumption is not used). If ffprobe is not installed, or cannot read a file mutagen accepted, the upload behaves exactly as in step 6.4 (`file_header` / `opus_decoder_default`). ffprobe never makes a bad file acceptable.

## Whisper benchmark (step 7.2)

`requirements-ai.txt` (repository root) holds the AI packages, kept apart from `requirements.txt`. For now it only pins `faster-whisper` (about 82 MB to download, 17 packages). `torch`, `torchaudio` and `librosa` are not installed.

```bash
.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
```

`app/tools/whisper_benchmark.py` transcribes every audio file (WAV, MP3, M4A, OGG, OPUS, FLAC) in a folder with Whisper **small** and then **base** (int8, CPU) and prints, per file, the seconds taken, the detected language and the transcript, plus the model load time (separately), the one-off download time, the real-time factor and the RAM used. The default folder is `C:\vox-sentinel-testaudio`; use `--audio-dir` for another one.

```bash
.venv\Scripts\python.exe -m app.tools.whisper_benchmark
```

- It **never writes to MongoDB or into the repository** and never copies your audio. If the folder is missing or has no audio it says so and downloads nothing. With fewer than 3 files it says so and uses what is there.
- **Model files go to the normal Hugging Face cache** (`C:\Users\<you>\.cache\huggingface\hub`, about 461 MB for small and 138 MB for base), never into the repo. The script refuses to run if that cache is set to a folder inside the repository.
- It is not part of the test suite (it downloads models and takes minutes). Its file handling and refusals are tested in `app/tests/test_whisper_benchmark.py`.

## Scam rule engine and risk engine (steps 7.4 and 7.5)

Two pure-Python building blocks for the real analysis. They use **no AI model and no network**, the engines themselves write nothing to MongoDB, and they are used by the real analysis mode (step 7.6). All labels, severities and field names are those of `docs/database-design.md`, the analyses validator and the seed data. **Every threshold, score and band below is provisional**, like the labels in the design document.

### Scam rule engine: `app/services/scam_rules.py`
`analyze_scam_content(text, patterns, segments=None, language=None)` returns a `scam_analysis` (`label`, `matched_patterns`, `status`). `app/services/scam_pattern_loader.py` is a separate, read-only loader (`load_scam_patterns(db)`) that reads the catalogue from the `scam_patterns` collection, so unit tests never need the database.

- **Whole words and phrases, any capitalisation.** The text and every keyword are cut into words; a keyword matches only when all its words appear in the same order, with **at most two filler words** between neighbouring words (and never across `. ! ? ;` or a new line). `prize` does not match inside `surprised`, and `pin` not inside `spinning`.
- **Tolerant forms (tuning step).** `is`, `are`, `was`, `has been`, `will be`, `may be` and similar count as the same word, so "you may be arrested" matches the keyword "you will be arrested". Singular and plural are the same word (`gift card` = `gift cards`, `prize` = `prizes`); `access`, `business`, `this` are left alone and `arrest` is still not `arrested`. No machine learning.
- **Weak-phrase rule (tuning step).** A message is flagged only if some match is **high** severity, or its matches come from **two different categories**. A low or medium match on its own gives `none_detected` with no matches listed. (`find_scam_matches` still returns every match, weak ones included.)
- **Punctuation and spacing are ignored.** "claim... your   prize!!!" matches "claim your prize". Apostrophes (also curly ones) stay inside words.
- **Spelled-out letters as Whisper writes them.** A run of **3 or more** single letters separated only by spaces, dots, hyphens or commas is read as one word: "O T P", "O.T.P.", "o-t-p" and "P. I. N." match the keywords `OTP` and `PIN`. Runs of one or two letters are left alone, so "I saw a cat" is never merged.
- **`matched_text` is the transcript's own text** (original capitalisation and punctuation). Each distinct phrase is reported once, at its first occurrence, in the order said.
- **`pattern_id`** is included when the pattern has an `_id`. **`start_sec`** is included when Whisper segments are given: the start of the first segment that contains the phrase (a segment start, not the exact word time; a phrase split across two segments gets none).
- **The label rule (provisional, follows the seed).** Each distinct match earns points by severity: high 3, medium 2, low 1. **0 points: `none_detected`; 1 to 5: `possible_scam`; 6 or more: `likely_scam`.** One high match (3) is `possible_scam`, like the seed's first bank-call analysis; the seed's four-match results (9 to 11 points) are `likely_scam`. Two high matches, or three medium ones, reach `likely_scam`.
- **No transcript** (`None`): status `failed`, label `none_detected`, no matches, which, as in the seed data, means *nothing was checked*. **An empty transcript** (no speech): status `completed`, `none_detected`.
- On the seed transcripts the engine finds the same labels as the seed analyses and sometimes one more phrase (a second keyword of the same pattern, e.g. "your card is blocked" and "immediately"), which is intended.

### Risk engine: `app/services/risk_engine.py`
`assess_risk(voice_analysis, scam_analysis)` returns the `risk_assessment` (`level`, `score` 0-100, a plain-language `explanation` naming the evidence, and a `recommendation`). Only this function combines the two independent results. **Score bands (provisional, same as the simulation): Safe below 20, Suspicious 20 to 79, High Risk 80 and above.**

| Voice \ Scam | `none_detected` | `possible_scam` | `likely_scam` |
|---|---|---|---|
| `likely_genuine` | Safe 10 | Suspicious 55 | High Risk 80-90 |
| `likely_synthetic` | Suspicious 45 | Suspicious 70 | High Risk 87-97 |
| `uncertain` | Suspicious 35 | Suspicious 60 | High Risk 80-90 |

(For `likely_scam` the score rises by 1 for each scam point above 6, at most +10.)

- **A synthetic voice alone is never High Risk**: High Risk needs a likely scam in the transcript.
- **A genuine voice never hides scam indicators**: any matched pattern makes the level at least Suspicious.
- **An uncertain voice stays uncertain**: it counts as no evidence either way, and the explanation says so.
- Matches listed under the label `none_detected` are treated cautiously (at least `possible_scam`).

**Partial failure: PROPOSAL, Aleeza must review this rule.** It is not in the design documents, so it is a proposal and not a decision. A check counts as *not checked* when its status is anything other than `completed` (failed, or still pending).

- **Both checks not completed:** `assess_risk` raises `RiskAssessmentError`. The caller must save **nothing** and return an error.
- **One check not completed:** the other result is used alone, the explanation says clearly which part was **NOT checked**, and the level is **never Safe** (at least Suspicious), because an unchecked recording is not a clean one.
  - scam checked alone: `none_detected` Suspicious 30, `possible_scam` Suspicious 55, `likely_scam` High Risk 80-90.
  - voice checked alone: `likely_genuine` Suspicious 30, `uncertain` Suspicious 40, `likely_synthetic` Suspicious 50 (a voice result alone is never High Risk).
- The recommendation then also says that the missing check should be run again.

## Voice detector (step 7.3)

`app/services/voice_detector.py` has `detect_voice(wav16k_path)`, which returns a `voice_analysis` (`label`, `confidence`, `model_name`, `status`, and nothing else, because the validator allows nothing else). It is used by the real analysis mode (step 7.6) and never touches MongoDB.

- **Model:** `garystafford/wav2vec2-deepfake-voice-detector` (Apache-2.0), a wav2vec2 classifier with about 0.3 billion parameters (label 0 = real, 1 = fake), 16 kHz mono input, best on clips of about 2.5 to 13 s. Its training data is small (1,866 clips from 14 source videos and 6 text-to-speech services), so **how well it works on other voices, phone audio or newer voice cloning is unknown**, and a model score is a likelihood, not a certainty.
- **Packages:** `torch` (CPU build), `transformers` and `numpy` in `requirements-ai.txt` (about 144 MB). `torchaudio`, `librosa` and `soundfile` are not used: the converted audio is a plain 16-bit WAV, read with Python's `wave` module. The **model weights (1,204 MB) download on first use** into the normal Hugging Face cache (`C:\Users\<you>\.cache\huggingface\hub`), never into the repository; the code refuses to load if that cache is configured inside the repository.
- **Input:** a 16 kHz mono 16-bit WAV, made with `temporary_wav16k_mono()` from `app/utils/media.py`.
- **What it does:** reads only the **first N seconds** (`VOICE_MAX_SECONDS`, default 15), cuts them into **equal windows of at most `VOICE_WINDOW_SECONDS`** (default 10; so 15 s gives 2 windows of 7.5 s), asks the model for each window's fake probability and **averages** them.
- **Label thresholds (PROVISIONAL, to be evaluated on real recordings):** average fake probability **>= 0.85: `likely_synthetic`**, **<= 0.15: `likely_genuine`**, anything in between **`uncertain`**. `confidence` is how strongly the model leans the way the label says (the probability for synthetic, 1 minus it for genuine, the larger of the two for uncertain).
- **Failure never guesses.** If the model cannot be loaded or run, the file is not a 16 kHz mono 16-bit WAV, it is shorter than 1 s, it is silent, or the model returns an invalid number, the result is `status: "failed"` with the placeholder label `uncertain` and **no confidence**. The validator requires some label, but the label of a failed result must never be used as evidence; `assess_risk()` ignores it and treats the voice as *not checked*.
- **Loaded once, lazily:** the model is loaded on the first call (not at import) and reused. The first load also downloads the weights, so the very first analysis on a new computer takes minutes.

**Benchmark:** `app/tools/detector_benchmark.py` runs the detector on a folder (default `C:\vox-sentinel-testaudio`) using the file name prefix `real_` or `fake_` as the expected label, converts each file with the ffmpeg helper, and prints file, expected label, fake probability, label and seconds, ending with counts of correct, wrong and uncertain. `--speed-only` suppresses the accuracy summary for generated clips. It never writes to MongoDB or the repository.

```bash
.venv\Scripts\python.exe -m app.tools.detector_benchmark
```

## Real analysis (step 7.6): `ANALYSIS_MODE=real`

`POST /submissions/{audio_id}/analyses` works in two modes, chosen by `ANALYSIS_MODE` (in `.env`, copied from `.env.example`, or in the environment). **The default is `simulated`, so nothing changes unless you switch**: the simulation, its `[SIMULATED]` prefix and the `?scenario=` demo option behave exactly as before, and no AI package is needed.

**Switching:**

1. One-off setup: `.venv\Scripts\python.exe -m pip install -r requirements-ai.txt`, and FFmpeg installed (see "FFmpeg and ffprobe"; open a new terminal so `PATH` has it). The first real analysis downloads the models into the Hugging Face cache (Whisper small 461 MB, voice detector 1,204 MB), outside the repository.
2. Set `ANALYSIS_MODE=real` in `.env`, or for one run only: `$env:ANALYSIS_MODE = "real"` in PowerShell before starting the server.
3. Restart the server. Back to the placeholder results: set it to `simulated` (or remove the line) and restart.

**What a real analysis does**, in order: finds the stored audio file; converts it to a 16 kHz mono WAV in a temporary folder that is always deleted afterwards; transcribes it with faster-whisper; runs the voice detector on the same WAV; runs the scam rules on the transcript with the patterns read (read-only) from `scam_patterns` and the Whisper segment start times; combines voice and scam with the risk engine; and the endpoint saves **one** `analyses` document through the same path as the simulation, so the validator still checks it. Real results never start with `[SIMULATED]` and the web page shows no "simulated" banner for them. `?scenario=` is **refused with HTTP 400** in real mode.

**Speed on this laptop (measured on battery, a 13 s recording).** The **first real analysis after the server starts took about 62 s**: it loads Whisper (about 1.5 s) and the voice detector (about 13 to 15 s, more when the model file is not in the operating system's cache). After that, **an analysis took about 19 s** (conversion, Whisper and detection, one after the other). The web page shows "Running the analysis…" until it finishes. Plugged in, expect it to be faster. Only one analysis runs at a time (a lock), so two simultaneous uploads wait for each other instead of loading the models twice or running out of memory.

**Preloading the models (step 7.8): `PRELOAD_MODELS=true`.** With `ANALYSIS_MODE=real` and `PRELOAD_MODELS=true`, the server loads Whisper and the voice detector **in the background when it starts**, so the first analysis does not have to wait about a minute for them. The server answers straight away (measured: `/health` answered in 0.4 s), and `GET /health` shows `"models_ready": false` until both are loaded (measured: `true` after about 31 s here, with the models already downloaded), then `true`. Simulated mode, or `PRELOAD_MODELS=false` (the default), loads nothing at start-up. If a model cannot be loaded the server **still starts**: the failure is logged by exception type only (never a path), each model is tried on its own, and the first analysis tries to load it again and, if that fails too, reports that part as failed. A request that arrives while a model is still loading waits for that same load; a model is never loaded twice.

**What you see in the browser.** In real mode the Demo-only box is hidden (the server has no demo scenarios). While an analysis runs the button is off and the page says "Analyzing… This can take about 20 seconds (about a minute the first time)" with a clock showing how long it has been working. The page never sets a timeout on that request, so a slow analysis is not cut off. If it fails, a plain message says "The analysis could not be completed. Nothing was saved." with the server's generic reason (never a file path); if the connection is lost it says the analysis may still be running and to check History. The result page shows the voice label (likely genuine, likely synthetic or uncertain) with **"This is an estimate, not proof."**, the transcript, the matched scam patterns, the risk level and score, the explanation and the recommendation. If a part was not completed, a notice at the top says which parts were **NOT** checked, and each section says so too.

**Run one real analysis by hand** (server in real mode, from the repository root):

```bash
.venv\Scripts\python.exe -m uvicorn app.main:app
```

Upload a recording (any supported type) and analyse it; the `id` is `_id` in the upload's answer:

```bash
curl -X POST http://127.0.0.1:8000/submissions -F "user_id=<24-character user id>" -F "file=@recording.wav"
```

```bash
curl -X POST http://127.0.0.1:8000/submissions/<submission id>/analyses
```

Then open <http://127.0.0.1:8000/> and choose History, or `GET /submissions/<id>/analyses`.

**The two paths stay independent, and failures are never guessed.**

- If the **voice check** fails, the scam check still runs and is stored (and the other way round: if transcription fails, the voice check still runs). A failed part is stored with `status: "failed"`; the risk engine then uses the other part alone, says in the explanation which part was **NOT checked**, and never rates it Safe (the partial-failure rule below is a **proposal that Aleeza must review**).
- If **both** fail, **nothing is saved** and the endpoint answers `500` with a generic message. This includes a **missing audio file** (the seed submissions have none) and a failed FFmpeg conversion. Messages never contain file paths or transcript text, and failures are logged by exception type only.
- **Decisions taken in step 7.6 (please review):**
  1. **An empty transcript** (silence, music, no speech). The validator allows `transcript.text` to be empty and requires a status, and Whisper did run, so it is recorded as `{"text": "", "status": "completed"}` (no language: it cannot be detected from nothing), and the scam check as `completed` / `none_detected`. But "nothing said" is not "nothing suspicious", so such a recording is **never rated Safe**: a Safe result becomes Suspicious (score 30) and the explanation says that no speech was found.
  2. **A language with no patterns.** The seed patterns are English. If Whisper detects another language, or the catalogue is empty or cannot be read, the scam check is recorded as **failed**, never as "clean".
  3. **What is recorded.** The validator allows no extra fields, so only the voice model name (with its revision) is stored in `voice_analysis.model_name`. The Whisper model and the settings used are not stored. The transcript has no `confidence` or `words` (Whisper's language probability is not a transcription confidence, and word timings are not requested).
  4. **No transcript timing beyond segments.** `start_sec` of a match is the start of the Whisper segment that contains it, not the exact word.

## Run the tests

The tests call the real API against the seeded `VoxSentinel` database. The read tests only send `GET` requests. The upload and analysis tests do write, to the real database and to a throw-away folder inside `app/uploads/`, using audio generated in memory (nothing is committed), and they remove every document and file they create. The analysis tests check every simulated document against the real `analyses` validator read from MongoDB. The web-page tests (`test_static.py`) only read: they check that the page and its files are served with the right headers, that nothing in the API changed, and that no static file contains an HTML-injection call (`innerHTML` and similar) or an external URL. **ffprobe in the tests:** since step 7.1 the upload prefers ffprobe, so by default every test runs with ffprobe treated as "unavailable" (the older tests describe the mutagen-only behaviour and must give the same result on a computer without FFmpeg). Tests marked `real_ffprobe` use the real programs (`test_media.py`, `test_upload_ffprobe.py`) and are skipped if FFmpeg is not installed. Open a new terminal after installing FFmpeg so that `PATH` includes it. When the suite ends it checks that the counts are back to 5 users / 10 submissions / 10 analyses / 8 or 37 scam patterns (the 8 from the Phase 2 seed, or those 8 plus the 29 extras from `db/seed/03_extra_patterns.js`). The clean database after the extras script is 5 / 10 / 10 / 37. If MongoDB is down or the data is not that clean seed (plus optionally the extras), the tests are skipped. Install the test packages, then run from the repository root:

```bash
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

```bash
.venv\Scripts\python.exe -m pytest app/tests
```

## Folder layout

```
app/
├── main.py        FastAPI application and the /health endpoint
├── config.py      settings (environment variables / .env)
├── api/           routers: users, submissions, analyses, scam_patterns
├── services/
│   ├── analysis_service.py     analyze_audio(): the simulated analysis (Phase 7 replaces its inside)
│   ├── real_analysis.py        analyze_real(): the real pipeline (FFmpeg, Whisper, detector, rules, risk) for ANALYSIS_MODE=real
│   ├── risk_engine.py          assess_risk(): voice + scam -> risk_assessment (pure Python)
│   ├── scam_pattern_loader.py  read-only loader of the scam_patterns catalogue
│   ├── scam_rules.py           analyze_scam_content(): the scam rule engine (pure Python)
│   ├── submission_service.py   saving an upload and creating its submission
│   ├── transcriber.py          faster-whisper, loaded once lazily
│   └── voice_detector.py       detect_voice(): the wav2vec2 voice detector, loaded once lazily
├── utils/
│   ├── audio.py     reading real audio metadata with mutagen
│   ├── db.py        MongoDB connection and the health check
│   ├── ids.py       safe conversion of id strings to ObjectId
│   ├── media.py     ffprobe / ffmpeg helpers: real audio details, conversion to 16 kHz mono WAV
│   └── serialize.py ObjectId -> string, datetime -> ISO text
├── tools/         developer tools, e.g. the Whisper benchmark (not used by the web app)
├── static/        the web pages: index.html, app.css, app.js (plain, no external resources)
├── uploads/       raw audio saved by the upload (created when needed, ignored by Git)
└── tests/         pytest tests for every endpoint
```

## Rules this backend must follow (decided for Phase 6)

- **Validators decide what can be saved.** The collections reject unknown fields and wrong types (error 121). Dates must be real dates, numbers real numbers, ids real `ObjectId`s. See `db/schemas/validators.js`.
- **Upload creates only the submission.** An analysis document is saved only when a result exists. If analysis fails completely, no analysis is saved. Partial failures are not decided yet.
- **Simulated results are labelled.** Every simulated analysis must start `risk_assessment.explanation` with `[SIMULATED]`.
- **No `user_id` in `analyses`.** A user's analyses are found through `audio_id` (a `$lookup` or two steps).

## Python versions on this computer

Python 3.12.10 was installed next to the existing Python 3.14.10 (3.14 was not changed or removed). The Python 3.12 installer put its folders at the front of the user `PATH`, so a **new** terminal may now answer `python --version` with 3.12 instead of 3.14. The project does not depend on this: the commands above always use `py -3.12` or `.venv\Scripts\python.exe`.
