# Vox Sentinel

**To run this project on your laptop, follow [SETUP.md](SETUP.md).**

**An AI-driven acoustic intelligence system, built as an Advanced Database Management Systems (ADBMS) project on MongoDB.**

> **Project status: Phase 5 — Schema Validation, Indexing & Optimization (complete, final review pending).**
> Phases 1–4 are complete: requirements and design, the `VoxSentinel` setup and demo data, CRUD and advanced queries, and aggregation reports. Phase 5 adds JSON Schema validators, 7 indexes, and an `explain()` comparison; they are applied to the `VoxSentinel` database. The backend, the web application, and AI analysis are not implemented yet.

## Overview

Vox Sentinel lets a user submit a voice recording and receive an assessment of whether the voice is likely genuine or likely synthetic (AI-generated or manipulated), what was said, whether the speech contains scam language, and an overall risk level of **Safe**, **Suspicious**, or **High Risk** with a recommendation. Users, submissions, analysis results, and scam patterns are stored in MongoDB.

The main academic goal is to demonstrate MongoDB database design and usage. AI analysis is added in later phases.

## Problem Being Solved

Voice scams and AI voice cloning make it hard for people to trust what they hear on calls and voice messages. Vox Sentinel provides a structured way to check a recording and keep a searchable history of results. The analysis output (nested, variable-length, semi-structured) is a good fit for a document database.

## Key Planned Features

- Store users and audio submission metadata (audio files stay outside the database).
- Voice authenticity detection: label a voice as likely genuine, likely synthetic, or uncertain, with a model score (a likelihood, not a certainty).
- Store transcripts and the language of the speech.
- Scam content detection, independent of the voice result: check the transcript against a reusable pattern catalogue and store each match.
- Risk assessment that combines both independent results into a level, score, explanation, and recommendation.
- Compute a risk level, risk score, and recommendation.
- Report on risk distribution, scam categories, synthetic-voice rates, and per-user activity.

*These are planned; none are implemented yet.*

## Technology Stack

This is the **planned** stack. So far only the design tools (Draw.io, VS Code, Git, GitHub) and MongoDB with `mongosh` (for the Phase 2 scripts) have been used. No Python package has been installed and no application code has been written.

| Layer | Technology | Responsibility | Phase |
|---|---|---|---|
| Language | Python | Main language for the backend, database interaction, audio processing, and AI integration | 6+ |
| Database | MongoDB Community Server | Central database; stores all project records | 2+ |
| Database tools | MongoDB Compass | GUI to view and manage databases, collections, documents, indexes, and aggregation pipelines | 2+ |
| Database tools | mongosh | Shell for commands, CRUD, advanced queries, and aggregation pipelines (Compass's integrated mongosh may be used) | 2+ |
| Backend | FastAPI | Python framework for the backend API | 6 |
| Backend | PyMongo | Python driver connecting the application to MongoDB | 6 |
| Frontend | HTML | Page structure | 6 |
| Frontend | CSS | Styling and layout | 6 |
| Frontend | JavaScript | Frontend interactions and communication with the backend API | 6 |
| Audio / AI | FFmpeg | Audio conversion and preprocessing | 7 |
| Audio / AI | OpenAI Whisper | Speech transcription | 7 |
| Audio / AI | Pretrained audio deepfake detection model (to be selected) | Real vs AI-generated voice classification | 7 |
| Audio / AI | Python rule engine | Scam phrase detection and risk assessment using patterns stored in `scam_patterns` | 7 |
| Design | Draw.io | Editable database relationship diagram (`docs/ERD.drawio`) | 1 |
| Development | VS Code | Writing and managing code and documentation | 1+ |
| Version control | Git | Tracks local changes and version history | 1+ |
| Version control | GitHub | Hosts the remote repository and shares project work: <https://github.com/aleezaprojects123-rgb/vox-sentinel> | 1+ |

MongoDB remains the only database. The project deliberately does not use React, Node.js, PostgreSQL, Firebase, or any other database or frontend framework.

### Which tools are used for what

| Purpose | Tools |
|---|---|
| **Database design** | Draw.io (ERD), VS Code (Markdown design documents) |
| **Database implementation** | MongoDB Community Server, mongosh (schemas, indexes, queries, aggregations), PyMongo (from Python) |
| **Database management and inspection** | MongoDB Compass (browse data, indexes, visual `explain()` plans, aggregation builder), mongosh |
| **Application development** | Python, FastAPI, PyMongo, HTML/CSS/JavaScript, FFmpeg, Whisper, deepfake model, rule engine |
| **Version control and collaboration** | Git (local), GitHub (remote) |

## Database Collection Overview

| Collection | Description | Relationships |
|---|---|---|
| `users` | name, email, created_at | Referenced by `audio_submissions.user_id` |
| `audio_submissions` | user_id, audio_url, file_name, file_hash, duration, file_size, sample_rate, channels, metadata, source_app, created_at | References `users`; referenced by `analyses.audio_id` |
| `analyses` | audio_id, voice_analysis, transcript, scam_analysis, risk_assessment, created_at | References `audio_submissions`; **embeds** `voice_analysis`, `transcript`, `scam_analysis`, `risk_assessment` |
| `scam_patterns` | name, category, keywords, severity, language | Master catalogue; `scam_analysis.matched_patterns` stores snapshots with an optional `pattern_id` reference |

Full details and the embedding vs referencing justification are in [docs/database-design.md](docs/database-design.md). The diagram is in [docs/ERD.drawio](docs/ERD.drawio).

## Project Folder Structure

```
vox-sentinel/
├── db/
│   ├── schemas/        # Phase 5: JSON Schema validators and indexes
│   ├── queries/        # Phase 3: CRUD and advanced query scripts
│   ├── seed/           # Phase 2: setup, demo seed data, verification
│   └── aggregations/   # Phase 4: aggregation and reporting pipelines
├── app/
│   ├── api/            # Backend API (Phase 6)
│   ├── services/       # Analysis services (Phases 6–7)
│   └── utils/          # Helpers (Phase 6 onward)
├── docs/
│   ├── requirements.md
│   ├── database-design.md
│   └── ERD.drawio
├── tests/              # Database tests (Phase 5: validation tests)
├── .gitignore
└── README.md
```

Empty folders contain a `.gitkeep` placeholder so Git tracks them. The HTML/CSS/JavaScript frontend has no folder yet; its location will be decided when the frontend is built.

## Development Phases

| Phase | Focus | PBL requirement(s) | Status |
|---|---|---|---|
| 1 | Requirements & Database Design: structure, requirements, design docs, ERD | 1, 2 | Complete |
| 2 | MongoDB Foundation: setup script, fictional seed data, verification | — | Complete |
| 3 | CRUD & Advanced Queries | 3 | Complete |
| 4 | Aggregation & Reporting | 4 | Complete |
| 5 | Schema Validation, Indexing & Optimization (including `explain()` comparison) | 5, 6 | Complete (final review pending) |
| 6 | Python Backend & Web Application (FastAPI, PyMongo, HTML/CSS/JavaScript) | — | Planned |
| 7 | Audio Processing & AI Intelligence (FFmpeg, Whisper, deepfake model, rule engine) | — | Planned |
| 8 | Complete Integration | — | Planned |

Database testing and documentation (PBL requirement 7) are built progressively:

- Phase 3: CRUD and query testing
- Phase 4: aggregation and report testing
- Phase 5: schema validation, index, and performance testing
- Phase 8: complete integration and end-to-end testing
- Final documentation/report: consolidates the database testing evidence and results

## Setup Prerequisites

For Phase 2 you need Git, MongoDB Community Server (running), and `mongosh` (items 1–3). The rest is for later phases:

1. [Git](https://git-scm.com/) and a GitHub account
2. [MongoDB Community Server](https://www.mongodb.com/try/download/community) (running locally on the default port 27017)
3. [MongoDB Compass](https://www.mongodb.com/products/tools/compass) (includes the integrated mongosh) or a standalone mongosh
4. [Visual Studio Code](https://code.visualstudio.com/), optionally with the Draw.io Integration extension
5. [Draw.io Desktop](https://www.drawio.com/) or the VS Code extension to edit `docs/ERD.drawio`
6. Python 3 (Phase 6 will list Python packages: FastAPI, PyMongo, Whisper, and others)
7. [FFmpeg](https://ffmpeg.org/) (Phase 7)

Clone the repository:

```bash
git clone https://github.com/aleezaprojects123-rgb/vox-sentinel.git
```

## Phase 2 — Database Setup and Demo Data

The database is named **`VoxSentinel`** and contains exactly four collections: `users`, `audio_submissions`, `analyses`, `scam_patterns`. Scripts are in `db/seed/` and run with `mongosh` from the repository root:

```bash
mongosh "mongodb://localhost:27017" --file db/seed/00_setup.js
```

```bash
mongosh "mongodb://localhost:27017" --file db/seed/01_seed.js
```

```bash
mongosh "mongodb://localhost:27017" --file db/seed/02_verify.js
```

| Script | What it does |
|---|---|
| `00_setup.js` | Uses `VoxSentinel` and creates any of the four approved collections that are missing. Never drops anything. Warns about unapproved collections but does not touch them. |
| `01_seed.js` | Inserts fictional demo data. It first deletes only the demo documents it owns (fixed, deterministic `_id`s) and then re-inserts them, so running it again does not create duplicates. Your own documents are not touched. |
| `02_verify.js` | Read-only. Checks the database name, that the collections are exactly the four approved ones, prints document counts, and checks that every `user_id`, `audio_id`, and `pattern_id` reference resolves. Exits with code 1 if a check fails. |

**Demo data (all fictional):** 5 users, 10 audio submissions, 10 analyses, 8 scam patterns. Audio files do not exist and are not stored in MongoDB; `audio_url` is only a reference string. Model names, scores, and risk levels are illustrative placeholders, not validated results.

| Scenario | Voice authenticity | Scam content | Example |
|---|---|---|---|
| A | likely genuine | none detected | Library pickup notice, dinner plans |
| B | likely genuine | scam indicators | Fake bank call, "grandchild" message |
| C | likely synthetic | none detected | Automated clinic reminder |
| D | likely synthetic | scam indicators | Prize voicemail, fake security alert |
| E | uncertain or incomplete | — | Noisy call; upload whose transcript failed |

Two further cases are included on purpose: one recording has two analyses (re-analysis), and one submission has no analysis yet.

References: `audio_submissions.user_id → users._id`, `analyses.audio_id → audio_submissions._id`, and the optional `analyses.scam_analysis.matched_patterns[].pattern_id → scam_patterns._id`.

## Phase 3 — CRUD & Advanced Queries (complete)

Query scripts are in `db/queries/` and run with `mongosh` against the seeded `VoxSentinel` database. Each query is written as plain filter / projection / sort / pipeline objects so the same logic can later be executed unchanged through PyMongo. The full list of queries is in [docs/query-catalogue.md](docs/query-catalogue.md).

| Script | Content |
|---|---|
| `01_crud.js` | Insert, find, update, and delete on isolated demo documents (`_id`s starting `d1`–`d4`); the Phase 2 seed data is never modified |
| `02_filtering.js` | Filter by user, status, date, language, and risk level |
| `03_projection_sort_limit.js` | Projection, sorting, limiting, pagination, count, distinct |
| `04_nested_queries.js` | Dot-notation queries into `voice_analysis`, `transcript`, `risk_assessment`, and `metadata` |
| `05_array_queries.js` | `matched_patterns` and `keywords` arrays: `$elemMatch`, `$size`, `$all`, `$in`, positional projection |
| `06_lookup_queries.js` | `$lookup` joins across the referenced collections (join queries only; reports belong to Phase 4) |

```bash
mongosh "mongodb://localhost:27017" --file db/queries/02_filtering.js
```

Scripts 02–06 are read-only. Script 01 writes, but only to its own demo documents, and it deletes them again before it finishes. Each read query prints `[OK]` when its result count matches the unmodified Phase 2 seed data.

## Phase 4 — Aggregation & Reporting (complete)

Aggregation pipelines are in `db/aggregations/` and run with `mongosh` against the seeded `VoxSentinel` database. All of them are read-only. Voice authenticity (`voice_analysis`), scam content (`scam_analysis`), and risk (`risk_assessment`) are always reported as separate dimensions. The full list is in [docs/aggregation-catalogue.md](docs/aggregation-catalogue.md).

| Script | Reports |
|---|---|
| `01_submission_time_reports.js` | Submissions per month, day, hour, app, and format; volume; cumulative totals |
| `02_risk_reports.js` | Analyses by risk level, level per month, shares, score statistics |
| `03_scam_reports.js` | Scam category, severity, pattern, and phrase frequency; unused patterns |
| `04_voice_vs_scam_reports.js` | Voice label vs scam label cross-tab, kept as separate fields |
| `05_user_activity_reports.js` | Submissions, analyses, and risk per user (users → submissions → analyses) |
| `06_status_reports.js` | Voice, transcript, and scam analysis statuses; re-analysis; language coverage |
| `07_combined_reports.js` | Monthly dashboard, `$facet` summary, risk per client app, scam categories per month |

```bash
mongosh "mongodb://localhost:27017" --file db/aggregations/04_voice_vs_scam_reports.js
```

Each report prints `[OK]` when its row count matches the unmodified Phase 2 seed data.

## Phase 5 — Schema Validation, Indexing & Optimization (complete, final review pending)

All scripts are `mongosh` scripts and are run from the repository root (they use `load()` with paths relative to it). Full details, rules, test results, and explain results are in [docs/validation-index-performance.md](docs/validation-index-performance.md).

| Script | Purpose |
|---|---|
| `db/schemas/validators.js` | The four `$jsonSchema` validators and their provisional enum values; definitions only |
| `db/schemas/01_apply_validators.js` | Checks that existing documents conform, then applies the validators (`strict`, action `error`) with `collMod`; idempotent |
| `tests/01_validation_tests.js` | 151 validation tests on a temporary database; the real database is only read |
| `db/schemas/02_create_indexes.js` | Creates the 7 justified indexes; idempotent and conflict-safe |
| `db/queries/07_explain_comparison.js` | Read-only `explain("executionStats")` comparison of representative queries |

```bash
mongosh "mongodb://localhost:27017" --file db/schemas/01_apply_validators.js
```

```bash
mongosh "mongodb://localhost:27017" --file db/schemas/02_create_indexes.js
```

```bash
mongosh "mongodb://localhost:27017" --file tests/01_validation_tests.js
```

```bash
mongosh "mongodb://localhost:27017" --file db/queries/07_explain_comparison.js
```

The dataset is intentionally small, so the explain results show index use (collection scan vs index scan, documents and keys examined), not large speed-ups. The voice, scam, and risk labels and the risk score are still **provisional**; final thresholds are to be evaluated after the AI detector and rule engine exist (Phase 7).

## Documentation

- [Requirements analysis](docs/requirements.md)
- [Database design](docs/database-design.md)
- [ERD (Draw.io)](docs/ERD.drawio)
- [Query catalogue (Phase 3)](docs/query-catalogue.md)
- [Aggregation catalogue (Phase 4)](docs/aggregation-catalogue.md)
- [Validation, indexing and performance (Phase 5)](docs/validation-index-performance.md)
