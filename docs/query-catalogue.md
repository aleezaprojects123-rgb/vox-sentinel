# Vox Sentinel — Query Catalogue (Phase 3)

**Status:** Phase 3 in progress. Scripts are in `db/queries/` and run with `mongosh` against the `VoxSentinel` database seeded in Phase 2. The schema is unchanged: no field names, collections, embedding, or references were altered.

"Expected" is the number of results on the unmodified Phase 2 seed data (5 users, 10 audio submissions, 10 analyses, 8 scam patterns). Read queries print `[OK]` or `[MISMATCH]` against this number, which will also be reusable for Phase 3 testing.

## How the scripts relate to PyMongo

Every query is built from plain objects: a **filter**, optional **projection**, **sort**, **skip/limit**, or an aggregation **pipeline** (an array of stage objects). These carry over to PyMongo without redesign:

| mongosh | PyMongo |
|---|---|
| `db.analyses.find(filter, projection).sort({created_at: -1}).limit(5)` | `db.analyses.find(filter, projection).sort([("created_at", -1)]).limit(5)` |
| `db.analyses.aggregate(pipeline)` | `db.analyses.aggregate(pipeline)` |
| `ObjectId("…")`, `ISODate("…")` | `bson.ObjectId("…")`, `datetime.datetime(…, tzinfo=timezone.utc)` |
| `/bank/i` | `re.compile("bank", re.I)` |
| `Double(0.87)`, `NumberInt(16000)`, `NumberLong("400044")` | `0.87`, `16000`, `bson.Int64(400044)` |
| `updateOne`, `insertMany`, `deleteMany`, … | `update_one`, `insert_many`, `delete_many`, … |

Operators (`$elemMatch`, `$lookup`, `$in`, …), dotted field names, and stage order are written identically in both.

## 01 — CRUD (`01_crud.js`)

Writes only to isolated demo documents with `_id`s starting `d1` (users), `d2` (audio_submissions), `d3` (analyses), `d4` (scam_patterns). Leftover demo documents are removed at the start, and all demo documents are deleted at the end, so the script can be re-run and the seed data is untouched.

| ID | Operation | Demonstrates |
|---|---|---|
| C1 | `insertOne` into `users` | basic insert |
| C2 | `insertOne` into `audio_submissions` | reference (`user_id`), BSON types, `audio_url` reference instead of audio |
| C3 | `insertMany` into `scam_patterns` | bulk insert, array field `keywords` |
| C4 | `insertOne` into `analyses` | reference (`audio_id`) and the four embedded components |
| R1–R5 | `findOne`, `find` with projection, regex, `countDocuments` | reads by field, reference, regex |
| U1–U4 | `updateOne` with `$set` on nested fields | completing `voice_analysis`, `transcript`, `risk_assessment` |
| U3, U6b | `$push`, `$pull` on `scam_analysis.matched_patterns` | array update |
| U5a/b, U6a | `$addToSet`, `$pull` on `keywords` | idempotent array update |
| U7 | `updateMany` | multi-document update |
| U8 | `findOneAndUpdate` | update and return the new document |
| D1–D5 | `deleteOne`, `deleteMany`, verification | delete of demo documents only |

## 02 — Filtering (`02_filtering.js`)

| ID | Query | Expected |
|---|---|---|
| F1 | Submissions of one user (`user_id`) | 2 |
| F2 | Analyses of that user, reached through `audio_id` (`$in`) | 3 |
| F3a/b, F4, F5 | Status filters: failed scam/transcript, any component not completed (`$or`), pending (`$in`) | 1, 1, 1, 0 |
| F6 | Submissions in a date range (`$gte`, `$lt`) | 3 |
| F7, F8 | Analyses since a date; date + High Risk | 5, 3 |
| F9–F13 | Language: `transcript.language`, `$in`, `$exists: false`, `scam_patterns.language`, language + risk | 9, 9, 1, 8/0, 4 |
| F14–F17 | Risk level: High Risk, Safe, `$in`, `$and` with score | 4, 2, 8, 5 |
| F18 | One user's High Risk analyses | 2 |
| F19, F20 | `$ne`, `$nin` on embedded labels | 5, 4 |

## 03 — Projection, sort, limit (`03_projection_sort_limit.js`)

| ID | Query | Expected |
|---|---|---|
| P1–P5 | Inclusion, exclusion, nested dotted projection, `$slice` on `transcript.words`, submissions projection | 2, 2, 3, 1, 3 |
| S1, S2 | Sort by score; sort by two keys | 10, 10 |
| L1–L4 | Top 3 by score; 5 most recent; 3 most recent High Risk; newest submission | 3, 5, 3, 1 |
| G1, G2 | Pagination with `skip` and `limit` and a stable tie-breaker | 3, 3 |
| K1–K5 | `countDocuments`, `estimatedDocumentCount`, `distinct` | 4, 10, 3, 1, 3 |

## 04 — Nested fields (`04_nested_queries.js`)

| ID | Query | Expected |
|---|---|---|
| N1–N5 | `voice_analysis`: label, score threshold, combined, uncertain, model version regex | 3, 5, 2, 1, 1 |
| N6–N8 | **Independence of the two paths:** genuine voice with scam content; synthetic voice without scam; synthetic and likely scam | 3, 1, 2 |
| N9–N11 | `risk_assessment`: score range, regex on recommendation and explanation | 3, 3, 1 |
| N12–N14 | `transcript`: text regex, array index in path (`words.0.word`), `$elemMatch` on `words` | 3, 3, 2 |
| N15, N16 | `$exists: false`, `$type: "double"` | 1, 10 |
| N17–N19 | `audio_submissions.metadata` and numeric filters | 3, 10, 2 |

## 05 — Arrays (`05_array_queries.js`)

| ID | Query | Expected |
|---|---|---|
| A1 | Any matched pattern of one category | 3 |
| A2 vs A3 | Impersonation **and** high severity: dot notation (may mix elements) vs `$elemMatch` (same element) | 4 vs 3 |
| A4 | `$elemMatch` with a numeric range on `start_sec` | 3 |
| A5–A7 | `$size: 0`, `$size: 4`, "at least 3 elements" via index existence | 5, 3, 4 |
| A8, A9 | `$all`, `$in` over `matched_patterns.category` | 2, 3 |
| A10 | Query by the `pattern_id` reference inside the array | 3 |
| A11 | Positional `$` projection returning only the matching element | 2 |
| A12 | Regex on `matched_text` | 1 |
| A13–A18 | `scam_patterns.keywords`: value, `$all`, regex, `$size`, `$in`, plus a category/severity filter | 1, 1, 1, 3, 1, 1 |

## 06 — `$lookup` (`06_lookup_queries.js`)

Join queries only. They use `$match`, `$lookup`, `$unwind`, `$project`, `$sort`, and `$limit`. Grouping and report statistics (`$group`, `$facet`, …) are Phase 4.

| ID | Join | Expected |
|---|---|---|
| W1 | `audio_submissions` → `users` | 10 |
| W2 | `analyses` → `audio_submissions` → `users` | 10 |
| W3 | Filter High Risk first, then join, newest first | 4 |
| W4 | `users` → `audio_submissions` → `analyses` (reverse direction) | 3 |
| W5 | Submissions with no analysis (`$size: 0`) | 1 |
| W6 | Submissions with more than one analysis (re-analysis) | 1 |
| W7 | Each `matched_patterns` item joined to its master `scam_patterns` document (snapshot vs master) | 18 |
| W8 | `$lookup` with `let` and a sub-pipeline | 4 |

## Query count

About 105 queries and operations: 83 read queries with expected counts (22 filtering, 16 projection/sort/limit, 19 nested, 18 array, 8 lookup) plus the CRUD demonstration (about 24 write and read operations).

## Not part of Phase 3

No `$group` / `$facet` reports (Phase 4), no schema validation, indexes, `explain()`, or optimisation (Phase 5), and no application code.
