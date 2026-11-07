# Vox Sentinel — Validation, Indexing & Performance (Phase 5)

**Status:** Phase 5 work is complete and applied to the real `VoxSentinel` database (JSON Schema validators and 7 indexes). Final review pending.

| Part | Scripts | State |
|---|---|---|
| 1. Schema validation | `db/schemas/validators.js`, `db/schemas/01_apply_validators.js`, `tests/01_validation_tests.js` | applied and verified on the real database |
| 2. Indexing | `db/schemas/02_create_indexes.js` | applied and verified on the real database |
| 3. Performance (`explain("executionStats")`) | `db/queries/07_explain_comparison.js` | run; results below |

The schema, collections, field names, embedding and references are unchanged by this work. No document was modified by any Phase 5 step.

---

## 1. Schema validation

### 1.1 Approach
- One JSON Schema (`$jsonSchema`) validator per collection, defined in `db/schemas/validators.js` with all allowed values kept in a single block (`VOX_ENUMS`).
- Applied with `collMod` (the collections already existed), using `validationLevel: "strict"` and `validationAction: "error"`, as planned in `docs/database-design.md`. A write that violates a validator fails with error code 121.
- `01_apply_validators.js` first checks (read-only) that **every existing document already conforms**. If any document would fail, it stops and changes nothing. It is idempotent and never modifies or deletes documents.
- Numbers accept any numeric BSON type (int, long, double, decimal) with range checks, so values written from PyMongo (Python ints and floats) are accepted as well as the doubles stored by the seed.
- `additionalProperties: false` on the root and embedded objects, so invented fields are rejected. This is why `analyses.user_id` (deliberately absent from the design), `password_hash` and a raw-audio field are refused. `audio_submissions.metadata` is free-form.
- `$jsonSchema` cannot express rules that compare fields (for example "the risk level agrees with the score", "`end_sec` ≥ `start_sec`"). Those remain application logic.

### 1.2 Rules
| Collection | Rules |
|---|---|
| `users` | `name` (1–100 characters), `email` (basic pattern), `created_at` (date) required. |
| `audio_submissions` | `user_id` objectId; `audio_url`, `file_name`, `source_app` non-empty strings; `file_hash` 64 lower-case hex characters; `duration` number > 0; `file_size`, `sample_rate`, `channels` integers (int or long) ≥ 1; `created_at` date. `metadata` optional free-form object. |
| `analyses` | `audio_id` objectId and four required embedded objects plus `created_at`. **`voice_analysis`:** `label` and `status` required; `confidence` (0–1) and `model_name` optional. **`transcript`:** `text` (may be empty) and `status` required; `language` (2 letters), `confidence` (0–1) and `words` optional; each word needs `word`, `start_sec`, `end_sec` (≥ 0), `confidence` optional. **`scam_analysis`:** `label`, `matched_patterns` (array, may be empty) and `status` required; each item needs `category`, `severity`, `matched_text`, with optional `pattern_id` (objectId) and `start_sec` (≥ 0). **`risk_assessment`:** `level`, `score` (0–100), `explanation`, `recommendation` required. |
| `scam_patterns` | `name`, `category`, `keywords` (non-empty array of unique non-empty strings), `severity`, `language` (2 letters) required. |

### 1.3 Allowed values (all provisional)
| Field | Values |
|---|---|
| `*.status` (voice, transcript, scam) | `pending`, `completed`, `failed` |
| `voice_analysis.label` | `likely_genuine`, `likely_synthetic`, `uncertain` |
| `scam_analysis.label` | `none_detected`, `possible_scam`, `likely_scam` |
| `risk_assessment.level` | `Safe`, `Suspicious`, `High Risk` |
| `severity` (pattern and matched pattern) | `low`, `medium`, `high` |
| `language` | any 2-letter lower-case code (not restricted to `en`) |

`category` and `source_app` are open strings by design. `pending` and `low` are in the design and used by the Phase 3 CRUD demo, although the seed data does not use them.

### 1.4 Validation test results
`tests/01_validation_tests.js` runs on a temporary database (`VoxSentinelValidationTest`, dropped afterwards) and only reads the real database.

**151 passed, 0 failed.**

| Group | What it covers |
|---|---|
| A. Applying | pre-check abort leaves the collection unchanged; `collMod` on existing collections; idempotent re-run; a missing collection is created with its validator |
| B. Valid documents | every optional-field and numeric-type variant is accepted (failed transcript without language, empty `matched_patterns`, int/long/double numbers, free-form metadata, pending components) |
| C. Invalid documents | rejected with error 121: wrong BSON types, missing required fields, invalid enum values, out-of-range numbers, malformed nested `words` and `matched_patterns` items, extra fields (`user_id`, `password_hash`, `raw_audio`, `combined_label`, extra embedded fields) |
| D. Updates | updates that would make a stored document invalid are rejected and leave it unchanged; valid updates succeed |
| E. Real data | all 33 real documents have 0 non-conforming; a copy of them is accepted by the validators in the temporary database |

### 1.5 Real database
- Before applying: all 5 / 10 / 10 / 8 documents conformed (0 non-conforming).
- All four collections now have the validator with `strict` / `error`, and the stored validators equal the definitions.
- Document fingerprints of every collection were identical before and after applying, and again after the checks.
- A valid insert and update on a one-off verification document were accepted, then the document was removed. Invalid inserts (missing email, wrong type, invalid label, extra `user_id`) and invalid updates were rejected with error 121, including an attempt to set a seeded analysis to an invalid risk level (document protected).
- Re-running the apply script is safe.

---

## 2. Indexing

Script: `db/schemas/02_create_indexes.js` (run with `mongosh`). Every index is justified by an actual query in `db/queries/` (Phase 3) or `db/aggregations/` (Phase 4). The automatic `_id` index exists on every collection and is not listed.

### 2.1 Selected indexes (applied to the real database)

| # | Collection | Name | Key | Type |
|---|---|---|---|---|
| 1 | `users` | `users_email_unique` | `{ email: 1 }` | single-field, **unique** |
| 2 | `audio_submissions` | `audio_submissions_user_id_created_at` | `{ user_id: 1, created_at: -1 }` | compound |
| 3 | `analyses` | `analyses_audio_id` | `{ audio_id: 1 }` | single-field |
| 4 | `analyses` | `analyses_risk_level_created_at` | `{ "risk_assessment.level": 1, created_at: -1 }` | compound |
| 5 | `analyses` | `analyses_matched_category` | `{ "scam_analysis.matched_patterns.category": 1 }` | single-field, **multikey** |
| 6 | `analyses` | `analyses_matched_pattern_id` | `{ "scam_analysis.matched_patterns.pattern_id": 1 }` | single-field, **multikey** |
| 7 | `analyses` | `analyses_voice_label_scam_label` | `{ "voice_analysis.label": 1, "scam_analysis.label": 1 }` | compound (both fields are scalars, so not multikey) |

Seven indexes in addition to the `_id` indexes. `scam_patterns` has none.

### 2.2 Why each index exists

1. **`users.email` (unique).** User lookups by email: Phase 3 F1, F18, W4 and the CRUD read R1. It also enforces the Phase 1 rule that emails are unique, which the validator cannot. The check is case-sensitive; the design stores emails in lower case.
2. **`audio_submissions.{user_id, created_at}`.** F1 filters `user_id` and sorts by `created_at`. W4, AG-U2 and AG-U6 use `user_id` as the foreign field of a `$lookup` from `users`; the `user_id` prefix serves that equality lookup. A separate `user_id` index would be redundant, so that candidate was **rejected**. The descending `created_at` also serves ascending sorts (an index can be read backwards).
3. **`analyses.audio_id`.** The foreign field of every `audio_submissions → analyses` join: W4, W5, W6, W8, AG-U2, AG-U5, AG-ST5, AG-X3, AG-X5. It also serves the `$in` lookup in F2 and F18 and the CRUD read R2.
4. **`analyses.{risk_assessment.level, created_at}`.** Level equality or `$in`, optionally with a time range or newest-first sort: F8, F14–F17, L3, AG-U7. Level comes first because every one of these queries filters on it.
5. **`analyses.…matched_patterns.category` (multikey).** Category filters on the `matched_patterns` array: A1, A8, A9, and the category condition of A2, A3 and A11. Because `matched_patterns` is an array, MongoDB indexes one key per element.
6. **`analyses.…matched_patterns.pattern_id` (multikey).** A10 (analyses that matched one master pattern) and the `$lookup` from `scam_patterns` into `analyses` in AG-S7.
7. **`analyses.{voice_analysis.label, scam_analysis.label}`.** Voice-first filters: N1, N3, N4, N6, N7, N8, AG-V5. It does not serve queries that filter only on the scam label (F19, AG-V4); see 3.4.

### 2.3 Candidates rejected or deferred
| Candidate | Decision | Reason |
|---|---|---|
| `audio_submissions.user_id` (single) | **Rejected** | Redundant: index 2's `user_id` prefix serves every query on `user_id` alone. |
| `analyses.created_at` (alone) | **Deferred (kept deferred after explain)** | Real queries would use it: F7 (date range), L2 (5 most recent), G1/G2 (pagination), S1/S2. Index 4 starts with the risk level and cannot serve them. Checked with `explain()` on the real database: L2 and F7 run as `SORT > COLLSCAN` over 10 documents in 0–1 ms. With this data there is no measurable benefit to justify the write cost; revisit when `analyses` grows. |
| `audio_submissions.file_hash` (unique) | **Deferred** | No Phase 3 or Phase 4 query uses it. It belongs to duplicate-upload detection (requirement FR-3), implemented with the upload pipeline. |
| `scam_patterns` indexes | **Deferred** | 8 documents; the only joins use `_id` (already indexed). Reconsider when the rule engine loads patterns by language from a larger catalogue. |
| Indexes on `transcript.language`, any `status`, `risk_assessment.score`, `voice_analysis.confidence` | **Not proposed** | Low cardinality or used only in whole-collection scans. |

### 2.4 Script behaviour
- **Idempotent.** An index that already exists with the same key and uniqueness is reported as `[exists]`; a re-run creates nothing.
- **Conflict-safe.** An index with the same name or key but a different definition is reported as `[CONFLICT]`; nothing is changed, the exit code is 1, and indexes are never dropped.
- **Unique-email pre-check.** If duplicate emails exist, it aborts before building the unique index.
- **Precondition.** All four collections must exist (it never creates collections, so validators cannot be bypassed). Documents are never touched.

### 2.5 Temporary-database tests
On a temporary database seeded with Phase 2 data and the Phase 5 validators: 7 indexes created; second run 0 created / 7 present; a duplicate email was rejected with error 11000 while a distinct email was accepted; invalid documents were still rejected with 121; a conflicting index was reported without being changed; the duplicate-email pre-check aborted before building the index; all Phase 2–4 scripts (83 reads, 47 aggregations, the CRUD demo, seed and verify) still passed.

### 2.6 Applied to the real database
Applied to `VoxSentinel`: 7 created, 0 conflicts. Verification: all 7 keys correct (including `unique` on email); `_id_` present on all four collections; validators unchanged (identical definition hashes); document counts 5 / 10 / 10 / 8; document fingerprints identical before and after; re-running created 0 new indexes.

---

## 3. Performance: `explain("executionStats")`

Script: `db/queries/07_explain_comparison.js`. It is read-only: `explain()` never writes, and no index is dropped from the real database.

### 3.1 Method
For every representative query the **same logical query** (filter, sort, limit) is run three ways:

| Variant | How | Meaning |
|---|---|---|
| COLLSCAN | `hint({ $natural: 1 })` | the plan without the index (a forced collection scan) |
| PLANNER | no hint | what MongoDB actually chooses |
| INDEX | `hint(<index name>)` | the plan and work the index does, even where the planner would not choose it |

Each variant is explained 5 times; `executionTimeMillis` is the median. `totalDocsExamined`, `totalKeysExamined`, `nReturned` and the winning plan are from the last run. The script also checks that all variants return the same number of documents (they did for every query).

Two sources of evidence were collected:
1. **A temporary database with no indexes** (`VoxSentinelExplainTest`, seeded with Phase 2 data and the validators): the true "before" state. After creating the 7 indexes in the same database: the "after" state. The temporary database was dropped afterwards.
2. **The real database** (indexes present, read-only): COLLSCAN via `$natural`, planner, and forced index. The results are identical to the temporary database's "after" state.

### 3.2 Results

Docs / keys = `totalDocsExamined` / `totalKeysExamined`. All timings were 0 ms (median) for every find query, so time is not reported as a difference.

| ID | Query (Phase 3/4 source) | Expected index | Without index: plan, docs/keys | With index (planner): plan, docs/keys | Returned | Planner used the expected index |
|---|---|---|---|---|---|---|
| EX-A | analyses by `audio_id` (F2, R2) | `analyses_audio_id` | `COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 2/2 | 2 | **Yes** |
| EX-B1 | 3 most recent High Risk (L3) | `analyses_risk_level_created_at` | `SORT > COLLSCAN`, 10/0 | `LIMIT > FETCH > IXSCAN`, 3/3 (no sort stage) | 3 | **Yes** |
| EX-B2 | High Risk since 2026-10-01, sorted (F8) | `analyses_risk_level_created_at` | `SORT > COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 3/3 (no sort stage) | 3 | **Yes** |
| EX-C | one user's submissions, sorted (F1) | `audio_submissions_user_id_created_at` | `SORT > COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 2/2 (no sort stage) | 2 | **Yes** |
| EX-D | matched scam category (A1) | `analyses_matched_category` | `COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 3/3 | 3 | **Yes** |
| EX-E | matched master pattern (A10) | `analyses_matched_pattern_id` | `COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 3/3 | 3 | **Yes** |
| EX-F1 | genuine voice with scam content (N6) | `analyses_voice_label_scam_label` | `COLLSCAN`, 10/0 | `FETCH > IXSCAN`, 3/5 | 3 | **Yes** |
| EX-F2 | scam label only (AG-V4 `$match`, F19) | `analyses_voice_label_scam_label` | `COLLSCAN`, 10/0 | `COLLSCAN`, 10/0 (planner ignores the index) | 5 | **No** |
| EX-G | user lookup by email (F1, F18, W4, R1) | `users_email_unique` | `COLLSCAN`, 5/0 | `FETCH > IXSCAN`, 1/1 | 1 | **Yes** |
| EX-A2 | `$lookup` submissions → analyses (W5, AG-U5, AG-ST5) | `analyses_audio_id` | `HashJoin`, 20 docs, 0 keys | `IndexedLoopJoin` via the index, 20 docs, 10 keys | 10 | **Yes** |

Forced-index run for EX-F2: `FETCH > IXSCAN`, **10 documents and 10 keys examined**, the same documents as a collection scan, i.e. the index gives no narrowing for a query that does not constrain the voice label.

### 3.3 What each comparison shows
- **EX-A, EX-D, EX-E, EX-G (equality lookups).** A collection scan examined every document (10, or 5 users); the index examined exactly the matching documents (2, 3, 3, 1). The planner chose the index without a hint.
- **EX-B1, EX-B2, EX-C (filter plus sort).** Besides reading fewer documents, the index plans have **no `SORT` stage**: the index already returns the entries in `created_at` order, and for EX-B1 the `LIMIT` stops after 3 documents. Without the index MongoDB must read and sort the whole matching set in memory.
- **EX-F1.** The compound index narrowed 10 documents to 3 fetched documents, at a cost of 5 index keys examined. It is used and it does reduce documents examined.
- **EX-F2.** The compound index leads with the voice label, so a filter on the scam label alone cannot use it: the planner chose a collection scan, and forcing the index scanned all 10 keys.
- **EX-A2 (`$lookup`).** Before the index the join used `HashJoin`, reading both collections once (20 documents). With the index the planner chose `IndexedLoopJoin`: it probes `analyses_audio_id` once per submission (10 keys). The documents examined are the same (20). The elapsed time was about 2 ms without the index and 4–5 ms with it; at this size that is noise, and if anything the indexed join was not faster. The join method changed as designed, but on this data the index does **not** make the join cheaper, and a hash join is just as good. It matters when a small outer set is joined to a large `analyses` collection.

### 3.4 Evaluation of the low-cardinality index
`analyses_voice_label_scam_label` has two fields with three possible values each.
- It **is** chosen by the planner for voice-first queries (EX-F1) and reduced documents examined from 10 to 3.
- It is **not** useful for scam-label-only queries (EX-F2), and no second index was added for them.
- With a handful of documents, timings are identical (0 ms) so there is no measurable gain.

**Recommendation: keep it for now; do not remove it automatically.** It is justified only if voice-first filters (genuine vs synthetic) stay common once the collection grows and synthetic voices are a minority. Re-evaluate in Phase 7 with real data; drop it if the voice-label queries turn out to be rare. If scam-label-only filters (AG-V4 style) become frequent on a large collection, a separate `scam_analysis.label` index would be the right addition, not a change to this one.

### 3.5 Final index recommendation
Keep all 7 indexes. In the representative queries, every index except the voice/scam compound for scam-only filters was chosen by the planner and examined only the matching documents. Keep the deferrals in 2.3 (`created_at` alone, `file_hash`, `scam_patterns`).

### 3.6 Caveats on the evidence
- **The dataset is intentionally small** (10 analyses, 10 submissions, 5 users, 8 patterns). Every find query ran in 0–1 ms with or without the index, so the evidence is the **plan** (COLLSCAN vs IXSCAN, the missing SORT stage), **documents examined** and **keys examined**. No speed-up is claimed.
- The ratio of documents examined (10 vs 2–3) will grow with the data; it is not a measure of how much faster a large database would be.
- Timings from `explain()` include noise at this scale and are shown only to demonstrate that they are not a meaningful difference.
- Only representative queries were explained; not all 130 Phase 3/4 queries. Queries with `$ne`, `$nin`, unanchored regular expressions, or that read the whole collection (the grouping reports) cannot use these indexes and were not included.
- The "no index" plans for finds use `hint({ $natural: 1 })`; the `$lookup` baseline comes from the temporary database that had no indexes.

### 3.7 How to run
```bash
mongosh "mongodb://localhost:27017" --file db/queries/07_explain_comparison.js
```
Read-only. It requires the Phase 2 seed data, and shows "index not present" for any variant whose index is missing.

---

## 4. Provisional labels, statuses and thresholds

The values used by the validators are the **provisional** values from the Phase 1 design, and Phase 5 does not finalize them:
- the voice labels (`likely_genuine`, `likely_synthetic`, `uncertain`) and `voice_analysis.confidence`;
- the scam labels (`none_detected`, `possible_scam`, `likely_scam`);
- the risk levels (`Safe`, `Suspicious`, `High Risk`) and the 0–100 `risk_assessment.score`;
- the status values and the severity values.

The demo data's model names, scores and levels are illustrative, not validated results. No scientific threshold has been chosen, and the validators do not tie a risk level to a score. Voice authenticity, scam content and risk assessment remain three separate objects.

Final labels and thresholds should be evaluated **after the real AI detector and rule engine exist (Phase 7)**, using representative test audio and evaluation data. If they change, update `VOX_ENUMS` in `db/schemas/validators.js` (one place) and re-run `01_apply_validators.js`; existing documents are checked before the change is applied.

## 5. Limitations
- Index and plan evidence comes from a very small dataset, as described in 3.6.
- Indexes add storage and write cost; the set was kept deliberately small.
- Validators cannot enforce cross-field rules or referential integrity (a `user_id` or `audio_id` pointing to a missing document); those remain application logic and are checked by `db/seed/02_verify.js`.
- Email uniqueness is case-sensitive.
