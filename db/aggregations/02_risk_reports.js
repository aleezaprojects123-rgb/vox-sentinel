// Vox Sentinel - Phase 4: risk reports (read-only)
//
// Reports on analyses.risk_assessment. Risk levels and scores are provisional
// values from the demo data; the reports describe them, they do not define
// thresholds.
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/02_risk_reports.js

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

print("Phase 4 risk reports on database: " + vox.getName());

// AG-R1 - analyses grouped by risk level, with score statistics.
const r1 = [
  { $group: {
      _id: "$risk_assessment.level",
      analyses: { $sum: 1 },
      avg_score: { $avg: "$risk_assessment.score" },
      min_score: { $min: "$risk_assessment.score" },
      max_score: { $max: "$risk_assessment.score" },
  } },
  { $project: { _id: 0, level: "$_id", analyses: 1, avg_score: { $round: ["$avg_score", 2] }, min_score: 1, max_score: 1 } },
  { $sort: { avg_score: -1 } },
];
show("AG-R1", "Analyses per risk level with score statistics", vox.analyses.aggregate(r1), 3,
  (d) => d[0].level === "High Risk" && d[0].analyses === 4 && d[0].avg_score === 88.25 &&
         d[1].level === "Suspicious" && d[1].avg_score === 43.75 && d[2].level === "Safe" && d[2].avg_score === 10);

// AG-R2 - risk level per month (two-field group key).
const r2 = [
  { $group: { _id: { month: { $dateToString: { format: "%Y-%m", date: "$created_at" } }, level: "$risk_assessment.level" },
              analyses: { $sum: 1 } } },
  { $project: { _id: 0, month: "$_id.month", level: "$_id.level", analyses: 1 } },
  { $sort: { month: 1, level: 1 } },
];
show("AG-R2", "Analyses per month and risk level", vox.analyses.aggregate(r2), 5,
  (d) => d.find((r) => r.month === "2026-10" && r.level === "High Risk").analyses === 3);

// AG-R3 - share of each risk level in percent (group, regroup for the total, unwind).
const r3 = [
  { $group: { _id: "$risk_assessment.level", count: { $sum: 1 } } },
  { $group: { _id: null, total: { $sum: "$count" }, levels: { $push: { level: "$_id", count: "$count" } } } },
  { $unwind: "$levels" },
  { $project: { _id: 0, level: "$levels.level", count: "$levels.count",
                percent: { $round: [{ $multiply: [{ $divide: ["$levels.count", "$total"] }, 100] }, 1] } } },
  { $sort: { count: -1, level: 1 } },
];
show("AG-R3", "Share of each risk level (percent)", vox.analyses.aggregate(r3), 3,
  (d) => d[0].level === "High Risk" && d[0].percent === 40 && d[2].level === "Safe" && d[2].percent === 20);

// AG-R4 - overall score statistics.
const r4 = [
  { $group: { _id: null, analyses: { $sum: 1 }, avg_score: { $avg: "$risk_assessment.score" },
              min_score: { $min: "$risk_assessment.score" }, max_score: { $max: "$risk_assessment.score" },
              std_dev: { $stdDevPop: "$risk_assessment.score" } } },
  { $project: { _id: 0, analyses: 1, avg_score: { $round: ["$avg_score", 2] }, min_score: 1, max_score: 1,
                std_dev: { $round: ["$std_dev", 2] } } },
];
show("AG-R4", "Overall risk score statistics", vox.analyses.aggregate(r4), 1,
  (d) => d[0].analyses === 10 && d[0].avg_score === 54.8 && d[0].min_score === 8 && d[0].max_score === 95);

// AG-R5 - highest-scoring analysis in each risk level ($sort then $first per group).
const r5 = [
  { $sort: { "risk_assessment.score": -1, _id: 1 } },
  { $group: { _id: "$risk_assessment.level", top_score: { $first: "$risk_assessment.score" },
              analysis_id: { $first: "$_id" }, recommendation: { $first: "$risk_assessment.recommendation" } } },
  { $project: { _id: 0, level: "$_id", top_score: 1, analysis_id: 1, recommendation: 1 } },
  { $sort: { top_score: -1 } },
];
show("AG-R5", "Highest-scoring analysis per risk level", vox.analyses.aggregate(r5), 3,
  (d) => d[0].top_score === 95 && d[0].level === "High Risk" && d[1].top_score === 55 && d[2].top_score === 12);
