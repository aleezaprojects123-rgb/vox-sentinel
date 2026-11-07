// Vox Sentinel - Phase 4: analysis status reports (read-only)
//
// voice_analysis.status, transcript.status, and scam_analysis.status are three
// separate status dimensions, so AG-ST1..ST3 report them one at a time. AG-ST4
// shows the three side by side as separate fields (never merged into one status).
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/06_status_reports.js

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

const countBy = (field) => [
  { $group: { _id: `$${field}`, analyses: { $sum: 1 } } },
  { $project: { _id: 0, status: "$_id", analyses: 1 } },
  { $sort: { analyses: -1, status: 1 } },
];

print("Phase 4 analysis status reports on database: " + vox.getName());

show("AG-ST1", "Voice analysis status", vox.analyses.aggregate(countBy("voice_analysis.status")), 1,
  (d) => d[0].status === "completed" && d[0].analyses === 10);
show("AG-ST2", "Transcript status", vox.analyses.aggregate(countBy("transcript.status")), 2,
  (d) => d[0].status === "completed" && d[0].analyses === 9 && d[1].status === "failed" && d[1].analyses === 1);
show("AG-ST3", "Scam analysis status", vox.analyses.aggregate(countBy("scam_analysis.status")), 2,
  (d) => d[0].status === "completed" && d[0].analyses === 9 && d[1].status === "failed" && d[1].analyses === 1);

// AG-ST4 - status profile: the three statuses side by side as SEPARATE fields.
const st4 = [
  { $group: { _id: { voice_status: "$voice_analysis.status", transcript_status: "$transcript.status", scam_status: "$scam_analysis.status" },
              analyses: { $sum: 1 } } },
  { $project: { _id: 0, voice_status: "$_id.voice_status", transcript_status: "$_id.transcript_status",
                scam_status: "$_id.scam_status", analyses: 1 } },
  { $sort: { analyses: -1 } },
];
show("AG-ST4", "Status profiles (three separate status fields)", vox.analyses.aggregate(st4), 2,
  (d) => d[0].analyses === 9 && d[0].transcript_status === "completed" && d[1].analyses === 1 && d[1].transcript_status === "failed");

// AG-ST5 - how many analyses each submission has (0 = waiting, 2+ = re-analysed).
const st5 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
  { $group: { _id: { $size: "$analyses" }, submissions: { $sum: 1 } } },
  { $project: { _id: 0, analyses_per_submission: "$_id", submissions: 1 } },
  { $sort: { analyses_per_submission: 1 } },
];
show("AG-ST5", "Analyses per submission (0 = waiting, 2 = re-analysed)", vox.audio_submissions.aggregate(st5), 3,
  (d) => d[0].submissions === 1 && d[1].submissions === 8 && d[2].submissions === 1);

// AG-ST6 - transcript language coverage; a missing language means no usable transcript.
const st6 = [
  { $group: { _id: { $ifNull: ["$transcript.language", "(none)"] }, analyses: { $sum: 1 } } },
  { $project: { _id: 0, transcript_language: "$_id", analyses: 1 } },
  { $sort: { analyses: -1, transcript_language: 1 } },
];
show("AG-ST6", "Transcript language coverage", vox.analyses.aggregate(st6), 2,
  (d) => d[0].transcript_language === "en" && d[0].analyses === 9 && d[1].transcript_language === "(none)");

// AG-ST7 - which voice model versions produced the results.
const st7 = [
  { $group: { _id: "$voice_analysis.model_name", analyses: { $sum: 1 }, latest: { $max: "$created_at" } } },
  { $project: { _id: 0, model_name: "$_id", analyses: 1, latest: 1 } },
  { $sort: { analyses: -1, model_name: 1 } },
];
show("AG-ST7", "Results per voice model version", vox.analyses.aggregate(st7), 2,
  (d) => d[0].analyses === 9 && d[1].analyses === 1);
