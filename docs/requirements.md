# Vox Sentinel — Requirements Analysis

**Course:** Advanced Database Management Systems (ADBMS) — Project-Based Learning
**Database:** MongoDB
**Phase:** 1 — Requirements & Database Design (documentation only)

---

## 1. Introduction

Vox Sentinel is an AI-driven acoustic intelligence system. A user submits a voice recording, and the system assesses it for:

- voice authenticity: whether the voice is likely genuine, likely synthetic (AI-generated or manipulated), or uncertain,
- what was said (speech transcription),
- scam-related language and suspicious phrases,
- an overall risk level (**Safe**, **Suspicious**, or **High Risk**),
- a recommendation on what the user should do next.

All users, submissions, analysis results, and reusable scam detection patterns are stored in MongoDB. The primary academic goal of the project is to demonstrate sound MongoDB design and usage. The AI components are secondary and will be integrated in later phases.

## 2. Problem Statement

Voice-based fraud is increasing. Attackers use phone calls, voice messages, and now AI voice cloning to impersonate relatives, bank officers, or company executives and pressure victims into sending money or sharing credentials. Ordinary people cannot reliably tell a cloned voice from a real one, and they rarely have a way to check a suspicious recording.

There is also a data problem. A system that analyses audio produces semi-structured, nested results (labels, scores, transcripts, lists of flagged phrases with timestamps) whose shape varies between recordings. This data must be stored, searched, and summarised for reporting. This type of data fits a document database better than a rigid relational schema.

## 3. Proposed Solution

Vox Sentinel lets a user submit a recording and receive a structured risk assessment. The database design is built around four MongoDB collections:

| Collection | Role |
|---|---|
| `users` | People who use the system |
| `audio_submissions` | Metadata of each submitted recording |
| `analyses` | The result of analysing a submission (voice authenticity result, transcript, scam content result, risk assessment) |
| `scam_patterns` | Reusable scam keywords/phrases grouped by category, used for detection |

Voice authenticity detection and scam content detection are two **independent** analysis paths; their results are stored separately and combined only by a risk assessment step. A genuine voice can still contain a scam, and a synthetic voice is not automatically a scam. Analysis results embed their closely related components (`voice_analysis`, `transcript`, `scam_analysis`, `risk_assessment`) in a single document, while users, submissions, and analyses are linked by references. Scam patterns are kept separate because they are shared reference data that changes independently. The full justification is in [database-design.md](database-design.md).

## 4. Project Objectives

1. Analyse the requirements of a voice-fraud detection domain and derive a data model from them.
2. Design MongoDB collections using justified embedding and referencing decisions.
3. Demonstrate CRUD operations and advanced queries on the designed collections.
4. Produce management-style reports using aggregation pipelines.
5. Enforce data quality with JSON Schema validation and support performance with indexes.
6. Measure and compare query performance with and without indexes using `explain()`.
7. Test the database and document the full design and results.

## 5. Functional Requirements

These describe what the finished system should do. Only the database design is covered in Phase 1; the remaining items are planned for later phases.

| ID | Requirement |
|---|---|
| FR-1 | The system shall store user accounts (name, email, registration date). |
| FR-2 | The system shall store metadata for each uploaded or recorded audio file (owner, audio file reference, file name, content hash, duration, file size, sample rate, channels, metadata, source application, creation time). The audio itself is stored outside MongoDB. |
| FR-3 | The system shall detect duplicate submissions using the file hash. |
| FR-4 | The system shall store an analysis result for each submission, including the voice authenticity result (a likelihood label with a model score, never a certainty). |
| FR-5 | The system shall store the speech transcript, its language, and optionally word-level detail. |
| FR-6 | The system shall store the scam content result separately from the voice result, including each matched pattern as a snapshot (category, severity, matched text, optional time offset). A reference to the master pattern is optional. |
| FR-7 | The system shall combine the voice and scam results into a separate risk assessment with a provisional risk level (Safe, Suspicious, High Risk), a numeric score, and an explanation. Thresholds are to be defined in a later phase. |
| FR-8 | The system shall store a recommendation for the user with each analysis. |
| FR-9 | The system shall maintain a catalogue of scam patterns (category, keywords, severity, language) that can be added, updated, and retired. |
| FR-10 | Users shall be able to view their own submissions and analysis history. |
| FR-11 | An administrator shall be able to produce summary reports (e.g. risk distribution, most common scam categories, activity over time). |
| FR-12 | The system shall support searching analyses by risk level, voice authenticity label, scam category, and date range. |

## 6. Non-Functional Requirements

| ID | Requirement |
|---|---|
| NFR-1 | **Data integrity:** documents shall conform to a defined schema (required fields, types, allowed values) enforced by MongoDB validation. |
| NFR-2 | **Performance:** frequent queries (submissions by user, analyses by risk level and date) shall be supported by indexes, and the improvement shall be measurable with `explain()`. |
| NFR-3 | **Uniqueness:** user emails shall be unique. |
| NFR-4 | **Scalability:** the design shall not rely on unbounded arrays in frequently updated documents, and shall allow collections to grow independently. |
| NFR-5 | **Privacy:** audio files themselves are not stored in the database; only metadata and derived results are. Sensitive files and credentials must not be committed to Git. |
| NFR-6 | **Maintainability:** the project shall follow a consistent folder structure, naming convention (snake_case for collection and field names), and shall be documented. |
| NFR-7 | **Reproducibility:** schema, seed data, queries, and tests shall be scripted so a new developer can rebuild the database from the repository. |
| NFR-8 | **Simplicity:** the project shall use only the tools required to demonstrate the ADBMS requirements. |

## 7. Project Scope

### In scope (whole project)

- MongoDB database design for the four collections.
- Schema validation, indexes, seed data, CRUD scripts, advanced queries, aggregation reports, `explain()` comparisons, tests, and documentation.
- A simple analysis pipeline and API in later phases, sufficient to produce realistic data.

### Out of scope

- Production-grade deepfake detection accuracy.
- Real-time call interception.
- Storing raw audio inside MongoDB.
- Authentication and authorisation beyond a basic user record.
- Multi-region deployment, sharding, and replica-set administration (these may be mentioned in documentation only).

### Phase 1 scope

Phase 1 delivers the repository structure, requirements analysis, database design documentation, ERD, and README. **No collections, data, queries, validation, indexes, API, AI pipeline, or frontend are created in this phase.**

## 8. Main Users and System Operations

| User | Main operations |
|---|---|
| **End user** | Register; submit a recording; view the analysis result and recommendation; view personal history. |
| **Administrator / analyst** | Manage scam patterns; review high-risk analyses; generate summary reports. |
| **System (analysis service)** | Read scam patterns; write analysis results for a submission. |

## 9. ADBMS PBL Requirements and How Vox Sentinel Fulfils Them

| # | PBL requirement | How Vox Sentinel fulfils it | Phase |
|---|---|---|---|
| 1 | Project domain selection and requirements analysis | Voice-fraud / deepfake-voice detection domain; this document provides the problem statement, objectives, and functional and non-functional requirements. | **1 (complete)** |
| 2 | MongoDB collection design with justified embedding and referencing | Four collections. `voice_analysis`, `transcript`, `scam_analysis` (with `matched_patterns` snapshots), and `risk_assessment` are embedded in `analyses`; `user_id` and `audio_id` are references; `scam_patterns` is a separate master collection with an optional `pattern_id` link. Justification in `database-design.md`; diagram in `ERD.drawio`. | **1 (complete)** |
| 3 | CRUD operations and advanced queries | Scripts in `db/queries/`: insert/read/update/delete for every collection; advanced queries using operators such as `$in`, `$gte`, `$elemMatch`, projection, sorting, and pagination, plus `$lookup` joins. | 3 |
| 4 | Aggregation pipelines for reports | Scripts in `db/aggregations/`: risk distribution, top scam categories, synthetic-voice rate over time, per-user risk summary, high-risk submissions with user details. | 4 |
| 5 | Schema validation and indexes | `$jsonSchema` validators in `db/schemas/` for all four collections; single, compound, unique, and multikey indexes matching the query patterns documented in `database-design.md`. | 5 |
| 6 | Query performance comparison using `explain()` | The same queries run before and after index creation; `executionStats` compared (`COLLSCAN` vs `IXSCAN`, documents examined, execution time) on a larger seeded dataset. | 5 |
| 7 | Database testing and documentation | Test scripts in `tests/` (validation rejects bad documents, unique indexes enforced, query results match expectations); final documentation in `docs/` and `README.md`. | Progressive: 3 (CRUD/query tests), 4 (aggregation tests), 5 (validation, index, performance tests), 8 (integration/end-to-end); final report consolidates results |

## 10. Assumptions and Constraints

- MongoDB Community Server is used locally; no cloud service is required.
- Planned technology stack: Python, MongoDB (Compass, mongosh), FastAPI, PyMongo, HTML/CSS/JavaScript, FFmpeg, OpenAI Whisper, a pretrained audio deepfake model, and a Python rule engine. No other database or framework is used. See the README for each technology's responsibility.
- Audio files are stored outside the database (file system or object storage); the database holds metadata and a content hash.
- The AI analysis may initially produce simulated results so database work is not blocked by model development.
- The project is developed by a student team within a single academic term.
