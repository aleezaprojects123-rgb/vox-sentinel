// Vox Sentinel - Phase 4: submission and time reports (read-only)
//
// How many recordings are submitted, when, from where, and in what form.
// Collection: audio_submissions. Pipelines are plain arrays of stage objects, so
// the identical arrays run in PyMongo: db.audio_submissions.aggregate(pipeline).
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
// The optional check function asserts specific values from that seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/01_submission_time_reports.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected, check) {
  const docs = Array.isArray(result) ? result : result.toArray();
  let flag = "";
  if (expected !== undefined) flag += docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected} rows]`;
  if (check !== undefined) flag += check(docs) ? "  [VALUES OK]" : "  [VALUES MISMATCH]";
  print(`\n[${id}] ${title}  =>  ${docs.length} row(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

print("Phase 4 submission/time reports on database: " + vox.getName());

// AG-T1 - submissions per month, in chronological order.
const t1 = [
  { $group: { _id: { $dateToString: { format: "%Y-%m", date: "$created_at" } }, submissions: { $sum: 1 } } },
  { $sort: { _id: 1 } },
  { $project: { _id: 0, month: "$_id", submissions: 1 } },
];
show("AG-T1", "Submissions per month", vox.audio_submissions.aggregate(t1), 2,
  (d) => d[0].month === "2026-09" && d[0].submissions === 5 && d[1].submissions === 5);

// AG-T2 - submissions per day.
const t2 = [
  { $group: { _id: { $dateToString: { format: "%Y-%m-%d", date: "$created_at" } }, submissions: { $sum: 1 } } },
  { $sort: { _id: 1 } },
  { $project: { _id: 0, day: "$_id", submissions: 1 } },
];
show("AG-T2", "Submissions per day", vox.audio_submissions.aggregate(t2), 10);

// AG-T3 - submissions per client application, with average duration.
const t3 = [
  { $group: { _id: "$source_app", submissions: { $sum: 1 }, avg_duration: { $avg: "$duration" } } },
  { $project: { _id: 0, source_app: "$_id", submissions: 1, avg_duration_sec: { $round: ["$avg_duration", 1] } } },
  { $sort: { submissions: -1, source_app: 1 } },
];
show("AG-T3", "Submissions per source_app", vox.audio_submissions.aggregate(t3), 3,
  (d) => d[0].source_app === "mobile_app" && d[0].submissions === 4 && d[2].source_app === "api_client");

// AG-T4 - submissions per original audio format (embedded metadata object).
const t4 = [
  { $group: { _id: "$metadata.original_format", submissions: { $sum: 1 } } },
  { $project: { _id: 0, original_format: "$_id", submissions: 1 } },
  { $sort: { submissions: -1, original_format: 1 } },
];
show("AG-T4", "Submissions per audio format (metadata.original_format)", vox.audio_submissions.aggregate(t4), 3,
  (d) => d[0].original_format === "wav" && d[0].submissions === 5);

// AG-T5 - volume per month: total and average duration, total file size.
const t5 = [
  { $group: {
      _id: { $dateToString: { format: "%Y-%m", date: "$created_at" } },
      submissions: { $sum: 1 },
      total_duration: { $sum: "$duration" },
      avg_duration: { $avg: "$duration" },
      total_bytes: { $sum: "$file_size" },
  } },
  { $sort: { _id: 1 } },
  { $project: { _id: 0, month: "$_id", submissions: 1, total_duration_sec: "$total_duration",
                avg_duration_sec: { $round: ["$avg_duration", 1] }, total_bytes: 1 } },
];
show("AG-T5", "Recording volume per month", vox.audio_submissions.aggregate(t5), 2,
  (d) => d[0].total_duration_sec === 60 && d[1].total_duration_sec === 77);

// AG-T6 - running (cumulative) total of submissions over time ($setWindowFields).
const t6 = [
  { $group: { _id: { $dateToString: { format: "%Y-%m", date: "$created_at" } }, submissions: { $sum: 1 } } },
  { $setWindowFields: {
      sortBy: { _id: 1 },
      output: { cumulative_submissions: { $sum: "$submissions", window: { documents: ["unbounded", "current"] } } },
  } },
  { $project: { _id: 0, month: "$_id", submissions: 1, cumulative_submissions: 1 } },
  { $sort: { month: 1 } },
];
show("AG-T6", "Cumulative submissions by month", vox.audio_submissions.aggregate(t6), 2,
  (d) => d[0].cumulative_submissions === 5 && d[1].cumulative_submissions === 10);

// AG-T7 - submissions by hour of day (UTC), useful for spotting usage peaks.
const t7 = [
  { $group: { _id: { $hour: "$created_at" }, submissions: { $sum: 1 } } },
  { $project: { _id: 0, hour_utc: "$_id", submissions: 1 } },
  { $sort: { hour_utc: 1 } },
];
show("AG-T7", "Submissions by hour of day (UTC)", vox.audio_submissions.aggregate(t7), 9,
  (d) => d.find((r) => r.hour_utc === 9).submissions === 2);
