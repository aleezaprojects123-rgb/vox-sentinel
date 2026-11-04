# Vox Sentinel

**An AI-driven acoustic intelligence system, built as an Advanced Database Management Systems (ADBMS) project on MongoDB.**

> **Project status: Phase 1 — Foundation and Database Design.**
> The repository structure, requirements, database design, and ERD are complete. No database, code, or AI functionality has been implemented yet.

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

This is the **planned** stack. Phase 1 contains documentation only: no package has been installed and no application code has been written. Only the design tools (Draw.io, VS Code, Git, GitHub) have been used so far.

| Layer | Technology | Responsibility | Phase |
|---|---|---|---|
| Language | Python | Main language for the backend, database interaction, audio processing, and AI integration | 2+ |
| Database | MongoDB Community Server | Central database; stores all project records | 2+ |
| Database tools | MongoDB Compass | GUI to view and manage databases, collections, documents, indexes, and aggregation pipelines | 2+ |
| Database tools | mongosh | Shell for commands, CRUD, advanced queries, and aggregation pipelines (Compass's integrated mongosh may be used) | 2+ |
| Backend | FastAPI | Python framework for the backend API | 7 |
| Backend | PyMongo | Python driver connecting the application to MongoDB | 7 |
| Frontend | HTML | Page structure | 7 |
| Frontend | CSS | Styling and layout | 7 |
| Frontend | JavaScript | Frontend interactions and communication with the backend API | 7 |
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
│   ├── schemas/        # Schema validation scripts (Phase 2)
│   ├── queries/        # CRUD and advanced queries (Phase 3)
│   ├── seed/           # Sample data (Phase 2)
│   └── aggregations/   # Aggregation pipelines (Phase 4)
├── app/
│   ├── api/            # Backend API (Phase 7)
│   ├── services/       # Analysis services (Phase 7)
│   └── utils/          # Helpers (Phase 7)
├── docs/
│   ├── requirements.md
│   ├── database-design.md
│   └── ERD.drawio
├── tests/              # Database tests (Phase 6)
├── .gitignore
└── README.md
```

Empty folders contain a `.gitkeep` placeholder so Git tracks them. The HTML/CSS/JavaScript frontend has no folder yet; its location will be decided in Phase 7.

## Development Phases

| Phase | Focus | PBL requirement(s) | Status |
|---|---|---|---|
| 1 | Foundation and database design: structure, requirements, design docs, ERD | 1, 2 | **Current** |
| 2 | Create collections, schema validation, indexes, seed data | 5 | Planned |
| 3 | CRUD operations and advanced queries | 3 | Planned |
| 4 | Aggregation pipelines and reports | 4 | Planned |
| 5 | Query performance comparison using `explain()` | 6 | Planned |
| 6 | Database testing and final documentation | 7 | Planned |
| 7 | FastAPI backend, HTML/CSS/JS frontend, and AI integration (FFmpeg, Whisper, deepfake model, rule engine) | — | Planned |

## Setup Prerequisites

Nothing needs to be installed or run in Phase 1. For later phases, install:

1. [Git](https://git-scm.com/) and a GitHub account
2. [MongoDB Community Server](https://www.mongodb.com/try/download/community) (running locally on the default port 27017)
3. [MongoDB Compass](https://www.mongodb.com/products/tools/compass) (includes the integrated mongosh) or a standalone mongosh
4. [Visual Studio Code](https://code.visualstudio.com/), optionally with the Draw.io Integration extension
5. [Draw.io Desktop](https://www.drawio.com/) or the VS Code extension to edit `docs/ERD.drawio`
6. Python 3 (Phase 7 will list Python packages: FastAPI, PyMongo, Whisper, and others)
7. [FFmpeg](https://ffmpeg.org/) (Phase 7)

Clone the repository:

```bash
git clone https://github.com/aleezaprojects123-rgb/vox-sentinel.git
```

## Documentation

- [Requirements analysis](docs/requirements.md)
- [Database design](docs/database-design.md)
- [ERD (Draw.io)](docs/ERD.drawio)
