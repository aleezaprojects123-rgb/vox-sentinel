# Vox Sentinel — Aggregation Catalogue (Phase 4)

**Status:** Phase 4 in progress. Scripts are in `db/aggregations/` and run with `mongosh` against the `VoxSentinel` database seeded in Phase 2. All pipelines are read-only. The schema is unchanged: no collections, fields, embedding, or references were altered.

"Expected" is the number of result rows on the unmodified Phase 2 seed data (5 users, 10 audio submissions, 10 analyses, 8 scam patterns). Each script prints `[OK]` when the row count matches and `[VALUES OK]` when selected values match too.

## Design rules for the reports

- **Voice authenticity and scam content stay separate.** `voice_analysis.label` and `scam_analysis.label` are never merged into a single classification. Cross-reports (file 04) show both as separate fields, so a *genuine voice with scam content* and a *synthetic voice with harmless content* remain visible.
- **Risk is its own dimension.** `risk_assessment` is reported next to the other two, never derived inside a report. Risk levels and scores are provisional demo values; the reports describe them and define no thresholds.
- **The three statuses stay separate.** `voice_analysis.status`, `transcript.status`, and `scam_analysis.status` are reported one by one.
- **User reached through the submission.** `analyses` has no `user_id`; user reports join `analyses.audio_id → audio_submissions.user_id → users._id` with `$lookup`.
- **PyMongo-ready.** Each pipeline is an array of stage objects: `db.analyses.aggregate(pipeline)` in both mongosh and PyMongo. Dates use `$dateToString`, so no client-side date logic is needed.

Stages used across the phase: `$match`, `$group`, `$sort`, `$project`, `$unwind`, `$lookup`, `$limit`, `$facet`, `$setWindowFields`. Accumulators and operators include `$sum`, `$avg`, `$min`, `$max`, `$first`, `$push`, `$addToSet`, `$stdDevPop`, `$size`, `$cond`, `$ifNull`, `$round`, `$subtract`, `$divide`, `$multiply`, `$dateToString`, `$hour`, and `$toLower`.

## 01 — Submission and time reports (`01_submission_time_reports.js`, collection `audio_submissions`)

| ID | Purpose | Main stages | Expected | Why it is useful |
|---|---|---|---|---|
| AG-T1 | Submissions per month | `$group` (`$dateToString`), `$sort`, `$project` | 2 rows (5, 5) | Growth and usage trend |
| AG-T2 | Submissions per day | same, daily format | 10 rows | Spot busy days |
| AG-T3 | Submissions and average duration per `source_app` | `$group`, `$project` (`$round`), `$sort` | 3 rows | Which client produces the most recordings |
| AG-T4 | Submissions per audio format (`metadata.original_format`) | `$group`, `$sort` | 3 rows | Formats the audio pipeline must support |
| AG-T5 | Total and average duration, total bytes per month | `$group` (`$sum`, `$avg`), `$sort` | 2 rows (60 s, 77 s) | Storage and processing load |
| AG-T6 | Cumulative submissions over time | `$group`, `$setWindowFields`, `$sort` | 2 rows (5, 10) | Running total for a growth chart |
| AG-T7 | Submissions by hour of day (UTC) | `$group` (`$hour`), `$sort` | 9 rows | Usage peaks |

## 02 — Risk reports (`02_risk_reports.js`, collection `analyses`)

| ID | Purpose | Main stages | Expected | Why it is useful |
|---|---|---|---|---|
| AG-R1 | Analyses per risk level with average, min, max score | `$group`, `$project`, `$sort` | 3 rows (High Risk 4, avg 88.25) | Core risk overview |
| AG-R2 | Analyses per month and risk level | `$group` (two-field key), `$sort` | 5 rows | Risk trend over time |
| AG-R3 | Share of each level in percent | `$group` twice, `$unwind`, `$project`, `$sort` | 3 rows (40 / 40 / 20) | Proportions for a pie chart |
| AG-R4 | Overall score statistics | `$group` (`$stdDevPop`) | 1 row (avg 54.8) | Distribution summary |
| AG-R5 | Highest-scoring analysis per level | `$sort`, `$group` (`$first`) | 3 rows (95, 55, 12) | Worst case per level |

## 03 — Scam content reports (`03_scam_reports.js`, collections `analyses`, `scam_patterns`)

| ID | Purpose | Main stages | Expected | Why it is useful |
|---|---|---|---|---|
| AG-S1 | Category frequency: matches and distinct analyses | `$unwind` `matched_patterns`, `$group` (`$addToSet`), `$sort` | 6 rows (impersonation 6 matches in 4 analyses; 18 in total) | Most common scam types |
| AG-S2 | Matches by severity | `$unwind`, `$group` | 2 rows (high 10, medium 8) | Severity mix |
| AG-S3 | Matches per category and severity | `$unwind`, `$group` | 8 rows | Detailed breakdown |
| AG-S4 | Most frequently matched master patterns | `$unwind`, `$group` on `pattern_id`, `$lookup` `scam_patterns`, `$unwind`, `$sort` | 8 rows | Which catalogue patterns matter most |
| AG-S5 | Matched-pattern count per analysis | `$project` (`$size`), `$group` | 4 rows | How many signals a typical scam shows |
| AG-S6 | Top 5 matched phrases | `$unwind`, `$group` (`$toLower`), `$sort`, `$limit` | 5 rows | Real-world phrasing to add to patterns |
| AG-S7 | Master patterns never matched | `$lookup` on an array path, `$match` | 0 rows | Dead or unused patterns |
| AG-S8 | Earliest and average match time per category | `$unwind`, `$group` (`$min`, `$avg`) | 6 rows | How early a scam shows its hand |

## 04 — Voice authenticity vs scam content (`04_voice_vs_scam_reports.js`, collection `analyses`)

| ID | Purpose | Main stages | Expected | Why it is useful |
|---|---|---|---|---|
| AG-V1 | Voice labels with average model score | `$group`, `$sort` | 3 rows (likely_genuine 6, likely_synthetic 3, uncertain 1) | Path 1 on its own |
| AG-V2 | Scam labels | `$group`, `$sort` | 3 rows (none_detected 5, likely_scam 4, possible_scam 1) | Path 2 on its own |
| AG-V3 | **Cross-tab:** one row per voice label and scam label pair, with average score and risk levels observed | `$group` (two-field key, `$addToSet`), `$sort` | 6 rows | Shows the paths are independent: genuine+likely_scam 2, synthetic+none_detected 1 |
| AG-V4 | Voice labels among analyses with scam content | `$match`, `$group` | 2 rows (genuine 3, synthetic 2) | A genuine voice is not automatically safe |
| AG-V5 | Scam labels among synthetic voices | `$match`, `$group` | 2 rows (likely_scam 2, none_detected 1) | A synthetic voice is not automatically a scam |
| AG-V6 | Voice label × risk level | `$group`, `$sort` | 6 rows | How risk relates to the voice result |
| AG-V7 | Scam label × risk level | `$group`, `$sort` | 4 rows | How risk relates to the scam result |

## 05 — User activity reports (`05_user_activity_reports.js`)

| ID | Purpose | Collection | Main stages | Expected | Why it is useful |
|---|---|---|---|---|---|
| AG-U1 | Submissions, total duration, first and last upload per user | `audio_submissions` | `$group`, `$lookup` users, `$unwind`, `$sort` | 5 rows | Activity per user |
| AG-U2 | Submissions and analyses per user | `users` | `$lookup` twice, `$project` (`$size`) | 5 rows (Daniel 3 analyses) | users → submissions → analyses |
| AG-U3 | Risk level distribution per user | `analyses` | `$lookup` ×2, `$group` | 6 rows | Per-user risk profile |
| AG-U4 | Average and maximum risk score per user | `analyses` | `$lookup` ×2, `$group`, `$sort` | 5 rows | Rank users by exposure |
| AG-U5 | Unanalysed submissions per user | `audio_submissions` | `$lookup`, `$match` (`$size: 0`), `$group` | 1 row | Work queue |
| AG-U6 | Users with no submissions | `users` | `$lookup`, `$match` | 0 rows | Inactive accounts |
| AG-U7 | Users ranked by High Risk analyses | `analyses` | `$match`, `$lookup` ×2, `$group`, `$sort` | 2 rows (2, 2) | Who is most targeted |

## 06 — Status reports (`06_status_reports.js`, `analyses` and `audio_submissions`)

| ID | Purpose | Main stages | Expected | Why it is useful |
|---|---|---|---|---|
| AG-ST1 | `voice_analysis.status` counts | `$group` | 1 row (completed 10) | Voice pipeline health |
| AG-ST2 | `transcript.status` counts | `$group` | 2 rows (completed 9, failed 1) | Transcription health |
| AG-ST3 | `scam_analysis.status` counts | `$group` | 2 rows (completed 9, failed 1) | Scam engine health |
| AG-ST4 | Status profiles: the three statuses as separate fields | `$group` (three-field key) | 2 rows | Spot partial failures |
| AG-ST5 | Analyses per submission (0 = waiting, 2 = re-analysed) | `$lookup`, `$group` (`$size`) | 3 rows (1, 8, 1) | Backlog and re-analysis |
| AG-ST6 | Transcript language coverage | `$group` (`$ifNull`) | 2 rows (en 9, none 1) | Language support gaps |
| AG-ST7 | Results per voice model version | `$group` | 2 rows (9, 1) | Compare model versions |

## 07 — Combined reports (`07_combined_reports.js`)

| ID | Purpose | Collection | Main stages | Expected | Why it is useful |
|---|---|---|---|---|---|
| AG-X1 | Monthly dashboard: analyses, average score, High Risk, synthetic voices, likely-scam content as separate columns | `analyses` | `$group` (`$cond`), `$sort` | 2 rows | One-table overview that keeps the dimensions apart |
| AG-X2 | Three independent breakdowns in one document | `analyses` | `$facet` | 1 row | Single-call dashboard payload |
| AG-X3 | Risk level per client app | `audio_submissions` | `$lookup`, `$unwind`, `$group` | 7 rows | Where risky recordings come from |
| AG-X4 | Scam categories per month | `analyses` | `$unwind`, `$group`, `$sort` | 8 rows | Emerging scam types |
| AG-X5 | Submissions, analyses, and waiting submissions per month | `audio_submissions` | `$lookup`, `$group` (`$size`, `$cond`) | 2 rows | Analysis coverage |
| AG-X6 | Delay from submission to analysis | `analyses` | `$lookup`, `$project` (`$subtract`), `$group` | 1 row | Technique for latency; demo timestamps are fictional |

## Counts

- **47 pipelines** in 7 scripts: 7 time, 5 risk, 8 scam, 7 voice-vs-scam, 7 user, 7 status, 6 combined.
- All 47 match their expected row counts on the Phase 2 seed data, and 40 also assert specific values.

## Not part of Phase 4

No schema validators, `collMod`, indexes, `explain()`, or `executionStats` (Phase 5), and no application, audio, or AI code (later phases). The pipelines never write: there is no `$out` or `$merge`.
