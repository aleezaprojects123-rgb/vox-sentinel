# Vox Sentinel backend (Phase 6)

Python backend for Vox Sentinel: FastAPI + PyMongo, talking to the `VoxSentinel` MongoDB database that was built in Phases 1-5.

**Status: steps 6.1 to 6.3.** The Python 3.12 environment, the settings, the MongoDB connection, a `/health` endpoint, and the read-only GET endpoints (users, submissions, analyses, scam patterns) exist. Upload, creating analyses, reports, and the web page are not built yet.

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
  "missing_collections": []
}
```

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

## Run the tests

The tests call the real API against the seeded `VoxSentinel` database. They only send `GET` requests, so nothing is written. If MongoDB is down or the data is not the unmodified Phase 2 seed, they are skipped. Install the test packages, then run from the repository root:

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
├── services/      business rules and analysis services (later steps)
├── utils/
│   ├── db.py        MongoDB connection and the health check
│   ├── ids.py       safe conversion of id strings to ObjectId
│   └── serialize.py ObjectId -> string, datetime -> ISO text
└── tests/         pytest tests for every endpoint
```

## Rules this backend must follow (decided for Phase 6)

- **Validators decide what can be saved.** The collections reject unknown fields and wrong types (error 121). Dates must be real dates, numbers real numbers, ids real `ObjectId`s. See `db/schemas/validators.js`.
- **Upload creates only the submission.** An analysis document is saved only when a result exists. If analysis fails completely, no analysis is saved. Partial failures are not decided yet.
- **Simulated results are labelled.** Every simulated analysis must start `risk_assessment.explanation` with `[SIMULATED]`.
- **No `user_id` in `analyses`.** A user's analyses are found through `audio_id` (a `$lookup` or two steps).

## Python versions on this computer

Python 3.12.10 was installed next to the existing Python 3.14.10 (3.14 was not changed or removed). The Python 3.12 installer put its folders at the front of the user `PATH`, so a **new** terminal may now answer `python --version` with 3.12 instead of 3.14. The project does not depend on this: the commands above always use `py -3.12` or `.venv\Scripts\python.exe`.
