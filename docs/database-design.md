# Vox Sentinel — Database Design

**Status:** Phase 1 design (approved). The four collections exist in the `VoxSentinel` database and hold fictional demo data (Phase 2). Schema validators and indexes described below are still a plan, to be implemented in Phase 5.

**Database name:** `VoxSentinel`
**Naming convention:** `snake_case` for all collection names and all field names, including embedded objects and their inner fields (`user_id`, `voice_analysis`, `matched_patterns`, `matched_text`).

**Proposed values:** all enum values, risk levels, and score ranges below are *proposals*. The AI model has not been selected, and the risk thresholds have not been established. Detector outputs express likelihood, never certainty.

---

## 1. Analysis Architecture

Vox Sentinel has **two independent analysis paths** whose results are combined only by a separate risk step:

```
                      ┌───────────────────────────────────────────────┐
  audio file  ───────►│ Path 1: Voice Authenticity Detection          │──► voice_analysis ──┐
  (outside MongoDB)   │ Is the voice likely genuine, likely synthetic │                    │
        │             │ (AI-generated / manipulated), or uncertain?   │                    │
        │             └───────────────────────────────────────────────┘                    ▼
        │             ┌───────────────────────────────────────────────┐          ┌──────────────────┐
        └────────────►│ Path 2: Scam Content Detection                │          │ Risk Assessment  │──► risk_assessment
                      │ Whisper ► transcript ► rule-based detector    │          │ Engine           │
                      │ (uses scam_patterns)                          │──► scam_analysis ─►(combines   │
                      └───────────────────────────────────────────────┘          │  both results)   │
                                                                                 └──────────────────┘
```

- **Voice authenticity** says nothing about what is *said*. It is not a voice-obfuscation or voice-generation feature.
- **Scam content** says nothing about *who or what is speaking*.
- A genuine voice can still contain a scam; a synthetic voice is not automatically a scam. The two results are therefore stored separately and are never merged into one classification.
- **Risk assessment** is the only component that reads both results. It stores the overall level, score, explanation, and recommendation.

The AI components are implemented in a later phase. This phase only defines where their results are stored.

## 2. Collections Overview

| Collection | Purpose | Expected size |
|---|---|---|
| `users` | People who use the system | Small |
| `audio_submissions` | One document per submitted recording (file reference and metadata) | Medium–large |
| `analyses` | One document per analysis, with embedded `voice_analysis`, `transcript`, `scam_analysis`, and `risk_assessment` | Medium–large |
| `scam_patterns` | Independently maintained master catalogue of scam patterns | Small, slowly changing |

Exactly four collections are used. Every collection uses MongoDB's default `_id` (`ObjectId`) as its primary identifier.

## 3. Relationship Diagram

```
                      1                      0..*
       ┌───────────┐ ─────────────────────────► ┌───────────────────┐
       │   users   │   audio_submissions.user_id│ audio_submissions │
       └───────────┘                            └───────────────────┘
                                                          │ 1
                                   analyses.audio_id      │ 0..*
                                                          ▼
                                       ┌─────────────────────────────────┐
                                       │            analyses             │
                                       │  ┌───────────────────────────┐  │
                                       │  │ voice_analysis    {1:1}    │  │  ← embedded
                                       │  │ transcript       {1:1}    │  │  ← embedded
                                       │  │ scam_analysis     {1:1}    │  │  ← embedded
                                       │  │   matched_patterns [ ]     │  │     (snapshots)
                                       │  │ risk_assessment   {1:1}    │  │  ← embedded
                                       │  └───────────────────────────┘  │
                                       └────────────────┬────────────────┘
                                                        ┆ optional matched_patterns[].pattern_id
                                                        ┆ 0..* : 0..1
                                                        ▼
                                       ┌─────────────────────────────────┐
                                       │          scam_patterns          │
                                       └─────────────────────────────────┘

  ───►  reference (stores the ObjectId of another collection)
  ┌─┐   embedded object or array (stored inside the parent document)
  ┆ ┆   optional reference
```

A graphical, editable version is in [ERD.drawio](ERD.drawio).

## 4. Collection Specifications

Fields marked *(enum)* use proposed values. "Required" means required in the planned validator.

### 4.1 `users`

**Purpose:** identifies who submitted recordings.

| Field | Type | Required | Notes |
|---|---|---|---|
| `_id` | ObjectId | yes (auto) | Primary identifier |
| `name` | string | yes | Display name |
| `email` | string | yes | Unique, stored lower-case |
| `created_at` | date | yes | Registration time |

### 4.2 `audio_submissions`

**Purpose:** records a reference to each uploaded or recorded audio file, plus its technical metadata. **Raw audio is never stored in MongoDB documents**; the file lives on the file system or object storage and is located through `audio_url`.

| Field | Type | Required | Notes |
|---|---|---|---|
| `_id` | ObjectId | yes (auto) | Primary identifier |
| `user_id` | ObjectId | yes | **Reference** → `users._id` |
| `audio_url` | string | yes | Path or URL of the stored audio file |
| `file_name` | string | yes | Original file name |
| `file_hash` | string | yes | SHA-256 hex digest (64 chars); detects duplicate uploads |
| `duration` | double | yes | Length in seconds, > 0 |
| `file_size` | long | yes | Size in bytes, > 0 |
| `sample_rate` | int | yes | Hz, e.g. 16000 |
| `channels` | int | yes | Number of audio channels, e.g. 1 |
| `metadata` | object | no | Free-form technical details (e.g. original format, codec); embedded, not queried heavily |
| `source_app` | string | yes | Client that submitted the file, e.g. `web` |
| `created_at` | date | yes | Submission time |

### 4.3 `analyses`

**Purpose:** stores the result of analysing one submission. It contains four embedded components: the two independent analysis results, the transcript they depend on, and the combined risk assessment.

| Field | Type | Required | Notes |
|---|---|---|---|
| `_id` | ObjectId | yes (auto) | Primary identifier |
| `audio_id` | ObjectId | yes | **Reference** → `audio_submissions._id` |
| `voice_analysis` | object | yes | **Embedded**: voice authenticity result (path 1) |
| `voice_analysis.label` | string (enum) | yes | Proposed: `likely_genuine`, `likely_synthetic`, `uncertain` |
| `voice_analysis.confidence` | double | no | 0.0–1.0 model score. It is a model-reported value, **not** a guarantee of correctness. Absent when `status` is not `completed` |
| `voice_analysis.model_name` | string | no | Name/version of the model that produced the result (model not yet selected) |
| `voice_analysis.status` | string (enum) | yes | Proposed: `pending`, `completed`, `failed` |
| `transcript` | object | yes | **Embedded**: speech-to-text result |
| `transcript.text` | string | no | Full transcribed text; may be empty if no speech |
| `transcript.language` | string | no | ISO 639-1 code, e.g. `en` |
| `transcript.confidence` | double | no | Optional overall transcription confidence 0.0–1.0, only if the transcription tool provides or derives one |
| `transcript.words` | array of objects | no | Optional word-level detail: `{ word, start_sec, end_sec, confidence }` |
| `transcript.status` | string (enum) | yes | Proposed: `pending`, `completed`, `failed` |
| `scam_analysis` | object | yes | **Embedded**: scam content result (path 2) |
| `scam_analysis.label` | string (enum) | yes | Proposed: `none_detected`, `possible_scam`, `likely_scam` |
| `scam_analysis.matched_patterns` | array of objects | yes | **Embedded** array; empty when nothing matched |
| `scam_analysis.matched_patterns[].pattern_id` | ObjectId | no | Optional **reference** → `scam_patterns._id`, for traceability |
| `scam_analysis.matched_patterns[].category` | string | yes | Snapshot of the pattern's category at analysis time |
| `scam_analysis.matched_patterns[].severity` | string (enum) | yes | Snapshot: `low`, `medium`, `high` |
| `scam_analysis.matched_patterns[].matched_text` | string | yes | The phrase found in the transcript |
| `scam_analysis.matched_patterns[].start_sec` | double | no | Offset (seconds) of the phrase, if word timings are available |
| `scam_analysis.status` | string (enum) | yes | Proposed: `pending`, `completed`, `failed` |
| `risk_assessment` | object | yes | **Embedded**: combined result; kept separate from the two analyses |
| `risk_assessment.level` | string (enum) | yes | Provisional: `Safe`, `Suspicious`, `High Risk` |
| `risk_assessment.score` | double | yes | Provisional 0–100 score |
| `risk_assessment.explanation` | string | yes | Plain-language reasons supporting the level, referring to the voice and/or scam results |
| `risk_assessment.recommendation` | string | yes | Advice shown to the user |
| `created_at` | date | yes | When the analysis document was created |

Notes:

- **No `user_id` in `analyses`.** See section 6.4.
- **No separate `reasons` array.** The reasons behind the risk level are carried in `risk_assessment.explanation`, which avoids an extra structure that no planned query needs. If a later phase needs to query reasons individually, a `reasons` array of `{ source, description }` could be added inside `risk_assessment`; this is not part of the current design.
- **Risk thresholds are not defined.** How `voice_analysis` and `scam_analysis` map to `level` and `score` is decided with the Risk Assessment Engine in a later phase. The labels `Safe`, `Suspicious`, and `High Risk` and the 0–100 range are provisional.
- Component `status` values allow an analysis to be stored while one path is still `pending` or has `failed`, without breaking the other path.

### 4.4 `scam_patterns`

**Purpose:** the independently maintained **master catalogue** of scam patterns used by the rule-based detector.

| Field | Type | Required | Notes |
|---|---|---|---|
| `_id` | ObjectId | yes (auto) | Primary identifier |
| `name` | string | yes | Human-readable pattern name, e.g. "Bank OTP request" |
| `category` | string | yes | e.g. `otp_request`, `bank_impersonation`, `urgent_payment` |
| `keywords` | array of strings | yes | Keywords/phrases to match, at least one |
| `severity` | string (enum) | yes | `low`, `medium`, `high` |
| `language` | string | yes | ISO 639-1 code the keywords are written in |

## 5. Relationships

| Relationship | Cardinality | Mechanism |
|---|---|---|
| `users` → `audio_submissions` | one-to-many (1 : 0..*) | Reference: `audio_submissions.user_id → users._id` |
| `audio_submissions` → `analyses` | one-to-many (1 : 0..*) | Reference: `analyses.audio_id → audio_submissions._id` |
| `analyses` → `voice_analysis` | one-to-one | Embedded object |
| `analyses` → `transcript` | one-to-one | Embedded object |
| `analyses` → `scam_analysis` | one-to-one | Embedded object |
| `scam_analysis` → `matched_patterns` | one-to-many (bounded) | Embedded array of snapshots |
| `analyses` → `risk_assessment` | one-to-one | Embedded object |
| `matched_patterns[]` → `scam_patterns` | many-to-one, optional | Optional reference: `matched_patterns[].pattern_id → scam_patterns._id` |

A submission normally has one analysis. The relationship is modelled as one-to-many so that a recording can be re-analysed (for example with a newer model or updated patterns) without overwriting the earlier result.

## 6. Embedding vs Referencing Justification

### 6.1 Embedded: `voice_analysis`, `transcript`, `scam_analysis`, `risk_assessment`

- **Belong to one analysis result.** They are created for one analysis and have no meaning outside it. Their life-cycle is the analysis's life-cycle.
- **Bounded.** Each is a fixed-shape object. The only variable parts (`matched_patterns`, `transcript.words`) are limited by the length of a single recording, and do not grow after creation.
- **Normally retrieved together.** Showing a result needs the voice verdict, transcript, flagged phrases, and risk assessment at once. One read returns everything with no `$lookup`.
- **Atomic writes.** A single-document write is atomic, so a stored analysis is consistent without a multi-document transaction.
- **Still queryable.** Embedded objects and arrays support dot-notation queries, `$elemMatch`, `$unwind`, and multikey indexes.
- **Kept logically separate.** Although they live in one document, each is its own sub-document, so the independent architecture is preserved: `voice_analysis` and `scam_analysis` never share fields, and `risk_assessment` is a distinct sub-document.

Separate `voice_results`, `transcripts`, `scam_results`, and `risk_results` collections would add joins and consistency problems without benefit, and would violate the four-collection design.

### 6.2 Referenced: `audio_submissions.user_id → users._id`

A user can have many submissions, so embedding them would create an unbounded array in the user document. Submissions are also queried independently (by date, hash, source) and are written far more often than users.

### 6.3 Referenced: `analyses.audio_id → audio_submissions._id`

Submission metadata is written at upload time; the analysis is produced afterwards, possibly asynchronously, and possibly more than once. Analyses are larger documents; embedding them in submissions would make every metadata read heavier. Separation also supports re-analysis.

### 6.4 `analyses.user_id` is deliberately omitted

The user can always be determined through `analyses.audio_id → audio_submissions.user_id`. Keeping a second `user_id` in `analyses` would duplicate data and could become inconsistent. The cost is that "analyses for a user" needs a join (`$lookup`) or two queries: first the user's submission ids, then the analyses with `audio_id` in that list. For this project's data volume, that cost is acceptable, and the planned indexes (`audio_submissions.user_id` and `analyses.audio_id`) support both steps. If measurements in Phase 5 show this to be a real bottleneck, `user_id` could be added deliberately and documented as denormalisation. That decision is not part of the current design.

### 6.5 Separate collection and snapshot: `scam_patterns` and `matched_patterns`

- `scam_patterns` is **shared reference data** used by many analyses and changed independently (patterns are added, edited, and retired). Embedding it in every analysis would duplicate it.
- Each item in `scam_analysis.matched_patterns` stores a **snapshot** of the information that mattered at analysis time: `category`, `severity`, and `matched_text`. Historical results therefore remain understandable even if the master pattern is later edited or deleted.
- `pattern_id` is an **optional reference** kept only for traceability (which master pattern produced the match). Nothing depends on it resolving, so a deleted pattern does not break an old analysis.

### 6.6 Trade-offs accepted

| Decision | Cost | Why acceptable |
|---|---|---|
| Embedded analysis components | Cross-analysis reports on matched patterns need `$unwind` | Aggregation handles this; single-result reads are fast |
| Referenced `user_id` / `audio_id` | Showing user + submission + result together needs `$lookup` | Only reports and admin views need it |
| No `analyses.user_id` | "Analyses by user" needs a two-step lookup | Avoids duplicated data; see 6.4 |
| Snapshot in `matched_patterns` | Small duplication of category/severity | Preserves history |
| Optional `pattern_id` | May point to a changed or deleted pattern | Used only for traceability |
| References not enforced by MongoDB | Orphans are possible | Application logic and tests check them |
| `transcript.words` embedded | Longer recordings give larger documents | Bounded by recording length; the field is optional and can be omitted for long files |

## 7. Proposed Validation Requirements

*Plan only — not implemented yet (Phase 5).* Validation will use `$jsonSchema` validators (`validationLevel: "strict"`, `validationAction: "error"`).

| Collection | Planned rules |
|---|---|
| `users` | `name`, `email`, `created_at` required; `name` string, 1–100 chars; `email` string matching a basic email pattern; `created_at` date. |
| `audio_submissions` | `user_id`, `audio_url`, `file_name`, `file_hash`, `duration`, `file_size`, `sample_rate`, `channels`, `source_app`, `created_at` required; `user_id` objectId; `file_hash` 64 hex characters; `duration` number > 0; `file_size` integer > 0; `sample_rate` integer > 0; `channels` integer ≥ 1; `metadata` object if present; `created_at` date. |
| `analyses` | `audio_id`, `voice_analysis`, `transcript`, `scam_analysis`, `risk_assessment`, `created_at` required; `voice_analysis.label` and `.status` in their enums, `.confidence` number 0–1; `transcript.status` in enum, `.language` 2 letters, `.confidence` number 0–1, `.words` array of objects; `scam_analysis.label` and `.status` in their enums; `scam_analysis.matched_patterns` array of objects each requiring `category`, `severity` (enum), `matched_text`, with `pattern_id` objectId and `start_sec` number ≥ 0 optional; `risk_assessment.level` in enum, `.score` number 0–100, `.explanation` and `.recommendation` strings. |
| `scam_patterns` | `name`, `category`, `keywords`, `severity`, `language` required; `keywords` array of strings, at least 1 item, unique items; `severity` in enum; `language` 2 letters. |

Rules `$jsonSchema` cannot express — for example "the referenced user or submission exists", or "`risk_assessment.level` is consistent with `score`" — will be checked by application logic and tests.

## 8. Planned Indexes

*Plan only — not implemented yet (Phase 5).* Each index is justified by an expected query.

| Collection | Index | Type | Supports |
|---|---|---|---|
| `users` | `{ email: 1 }` | Unique | Enforcing unique emails; lookup by email |
| `audio_submissions` | `{ user_id: 1, created_at: -1 }` | Compound | A user's submission history, newest first; first step of "analyses by user" |
| `audio_submissions` | `{ file_hash: 1 }` | Single (unique candidate) | Duplicate detection |
| `analyses` | `{ audio_id: 1 }` | Single | Finding the analysis for a submission; `$lookup` joins |
| `analyses` | `{ "risk_assessment.level": 1, created_at: -1 }` | Compound | Filtering by risk level over time |
| `analyses` | `{ "scam_analysis.matched_patterns.category": 1 }` | Multikey | Searching and grouping by scam category |
| `analyses` | `{ "voice_analysis.label": 1 }` | Single | Voice-authenticity reports and filters |
| `scam_patterns` | `{ category: 1, language: 1 }` | Compound | Loading patterns by language and category |

Phase 5 will compare each query with and without its index using `explain("executionStats")`. Indexes may be adjusted if measurement shows they are not useful.

## 9. Example Future Queries and Reports

*Descriptions only. No executable scripts exist yet.*

### 9.1 CRUD and advanced queries (Phase 3)

1. Register a user; find a user by email.
2. List a user's last 10 submissions, newest first.
3. Find a submission by `file_hash` to detect a duplicate upload.
4. Find all analyses with `risk_assessment.level: "High Risk"` created in the last 7 days.
5. Find analyses where `voice_analysis.label` is `likely_synthetic` and `confidence` ≥ 0.9.
6. Find analyses where the voice is `likely_genuine` **but** `scam_analysis.label` is `likely_scam` (shows the independence of the two paths).
7. Find analyses with a matched pattern of category `otp_request` and severity `high` (`$elemMatch`).
8. Update a `scam_patterns` entry (`$addToSet` a keyword) and confirm old analyses keep their snapshots.
9. Show an analysis with its submission and user details (`$lookup`).
10. Find analyses where any component `status` is `failed` or `pending`.

### 9.2 Aggregation reports (Phase 4)

1. Number of analyses per `risk_assessment.level`.
2. Top 5 scam categories by number of matched patterns (`$unwind` + `$group`).
3. Share of analyses labelled `likely_synthetic` per month.
4. Cross-tab of `voice_analysis.label` against `scam_analysis.label`.
5. Per-user summary: submission count, average risk score, number of High Risk results (`$lookup` through `audio_submissions`).
6. Average recording `duration` by `source_app`.
7. Matched patterns per category and severity.

### 9.3 Performance comparisons (Phase 5)

1. Analyses by `risk_assessment.level` and date range: `COLLSCAN` vs compound index.
2. Submissions by `user_id`, sorted by `created_at`: effect of the compound index.
3. Analyses by `scam_analysis.matched_patterns.category`: effect of the multikey index.
4. Duplicate lookup by `file_hash`.
5. "Analyses by user" through `audio_submissions`: cost of the two-step lookup (supports the decision in 6.4).

## 10. Known Limitations of the Design

- MongoDB does not enforce foreign keys; referential integrity is the application's responsibility.
- Risk levels, score range, and the mapping from the two analysis results to the risk assessment are provisional.
- The voice-authenticity model has not been selected; its labels and `confidence` semantics may need adjusting. A model score is a likelihood estimate, not proof.
- Snapshots in `matched_patterns` intentionally do not follow later changes to `scam_patterns`.
