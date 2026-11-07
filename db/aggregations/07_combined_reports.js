// Vox Sentinel - Phase 4: combined reports (read-only)
//
// Reports that combine several collections or several measures. Voice, scam,
// and risk measures are reported as separate columns, never merged into a single
// label. Timestamps in the demo data are fictional, so AG-X6 illustrates the
// technique rather than real system latency.
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/07_combined_reports.js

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

const isLevel = (level) => ({ $cond: [{ $eq: ["$risk_assessment.level", level] }, 1, 0] });

print("Phase 4 combined reports on database: " + vox.getName());

// AG-X1 - monthly dashboard: several independent measures per month.
const x1 = [
  { $group: {
      _id: { $dateToString: { format: "%Y-%m", date: "$created_at" } },
      analyses: { $sum: 1 },
      avg_risk_score: { $avg: "$risk_assessment.score" },
      high_risk: { $sum: isLevel("High Risk") },
      synthetic_voices: { $sum: { $cond: [{ $eq: ["$voice_analysis.label", "likely_synthetic"] }, 1, 0] } },
      likely_scam_content: { $sum: { $cond: [{ $eq: ["$scam_analysis.label", "likely_scam"] }, 1, 0] } },
  } },
  { $project: { _id: 0, month: "$_id", analyses: 1, avg_risk_score: { $round: ["$avg_risk_score", 1] },
                high_risk: 1, synthetic_voices: 1, likely_scam_content: 1 } },
  { $sort: { month: 1 } },
];
show("AG-X1", "Monthly dashboard (voice, scam, and risk counted separately)", vox.analyses.aggregate(x1), 2,
  (d) => d[0].analyses === 5 && d[0].avg_risk_score === 41 && d[0].high_risk === 1 && d[0].synthetic_voices === 1 && d[0].likely_scam_content === 1 &&
         d[1].avg_risk_score === 68.6 && d[1].high_risk === 3 && d[1].synthetic_voices === 2 && d[1].likely_scam_content === 3);

// AG-X2 - one-document summary with three independent breakdowns ($facet).
const x2 = [
  { $facet: {
      by_risk_level: [
        { $group: { _id: "$risk_assessment.level", analyses: { $sum: 1 } } }, { $sort: { _id: 1 } },
      ],
      by_voice_label: [
        { $group: { _id: "$voice_analysis.label", analyses: { $sum: 1 } } }, { $sort: { _id: 1 } },
      ],
      by_scam_label: [
        { $group: { _id: "$scam_analysis.label", analyses: { $sum: 1 } } }, { $sort: { _id: 1 } },
      ],
  } },
];
show("AG-X2", "Summary with three independent breakdowns ($facet)", vox.analyses.aggregate(x2), 1,
  (d) => d[0].by_risk_level.length === 3 && d[0].by_voice_label.length === 3 && d[0].by_scam_label.length === 3);

// AG-X3 - which client apps produce which risk levels (submissions -> analyses).
const x3 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analysis" } },
  { $unwind: "$analysis" },
  { $group: { _id: { source_app: "$source_app", level: "$analysis.risk_assessment.level" }, analyses: { $sum: 1 } } },
  { $project: { _id: 0, source_app: "$_id.source_app", level: "$_id.level", analyses: 1 } },
  { $sort: { source_app: 1, level: 1 } },
];
show("AG-X3", "Risk level per client app (audio_submissions -> analyses)", vox.audio_submissions.aggregate(x3), 7,
  (d) => d.find((r) => r.source_app === "web_app" && r.level === "High Risk").analyses === 2 && d.reduce((n, r) => n + r.analyses, 0) === 10);

// AG-X4 - scam categories per month.
const x4 = [
  { $unwind: "$scam_analysis.matched_patterns" },
  { $group: { _id: { month: { $dateToString: { format: "%Y-%m", date: "$created_at" } },
                     category: "$scam_analysis.matched_patterns.category" }, matches: { $sum: 1 } } },
  { $project: { _id: 0, month: "$_id.month", category: "$_id.category", matches: 1 } },
  { $sort: { month: 1, matches: -1, category: 1 } },
];
show("AG-X4", "Scam categories per month", vox.analyses.aggregate(x4), 8,
  (d) => d.reduce((n, r) => n + r.matches, 0) === 18);

// AG-X5 - submissions versus analyses per submission month (how much is analysed).
const x5 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
  { $group: {
      _id: { $dateToString: { format: "%Y-%m", date: "$created_at" } },
      submissions: { $sum: 1 },
      analyses: { $sum: { $size: "$analyses" } },
      waiting: { $sum: { $cond: [{ $eq: [{ $size: "$analyses" }, 0] }, 1, 0] } },
  } },
  { $project: { _id: 0, month: "$_id", submissions: 1, analyses: 1, waiting: 1 } },
  { $sort: { month: 1 } },
];
show("AG-X5", "Submissions, analyses and waiting submissions per month", vox.audio_submissions.aggregate(x5), 2,
  (d) => d[0].submissions === 5 && d[0].analyses === 6 && d[0].waiting === 0 &&
         d[1].submissions === 5 && d[1].analyses === 4 && d[1].waiting === 1);

// AG-X6 - delay between submission and analysis, using $subtract on two dates.
const x6 = [
  { $lookup: { from: "audio_submissions", localField: "audio_id", foreignField: "_id", as: "submission" } },
  { $unwind: "$submission" },
  { $project: { minutes: { $divide: [{ $subtract: ["$created_at", "$submission.created_at"] }, 60000] } } },
  { $group: { _id: null, analyses: { $sum: 1 }, avg_minutes: { $avg: "$minutes" }, max_minutes: { $max: "$minutes" } } },
  { $project: { _id: 0, analyses: 1, avg_minutes: { $round: ["$avg_minutes", 1] }, max_minutes: { $round: ["$max_minutes", 0] } } },
];
show("AG-X6", "Delay from submission to analysis (demo timestamps)", vox.analyses.aggregate(x6), 1,
  (d) => d[0].analyses === 10);
