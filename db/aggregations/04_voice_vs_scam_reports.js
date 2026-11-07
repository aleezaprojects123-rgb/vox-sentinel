// Vox Sentinel - Phase 4: voice authenticity vs scam content (read-only)
//
// The two analysis paths are independent dimensions:
//   voice_analysis.label : likely_genuine | likely_synthetic | uncertain
//   scam_analysis.label  : none_detected | possible_scam | likely_scam
// Every report here keeps BOTH labels as separate fields. No pipeline merges
// them into one combined classification: a genuine voice can contain a scam,
// and a synthetic voice can be harmless.
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/04_voice_vs_scam_reports.js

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

print("Phase 4 voice-vs-scam reports on database: " + vox.getName());

// AG-V1 - voice authenticity results alone.
const v1 = [
  { $group: { _id: "$voice_analysis.label", analyses: { $sum: 1 }, avg_confidence: { $avg: "$voice_analysis.confidence" } } },
  { $project: { _id: 0, voice_label: "$_id", analyses: 1, avg_model_score: { $round: ["$avg_confidence", 3] } } },
  { $sort: { analyses: -1, voice_label: 1 } },
];
show("AG-V1", "Voice authenticity labels (path 1 alone)", vox.analyses.aggregate(v1), 3,
  (d) => d[0].voice_label === "likely_genuine" && d[0].analyses === 6 && d[1].voice_label === "likely_synthetic" && d[1].analyses === 3);

// AG-V2 - scam content results alone.
const v2 = [
  { $group: { _id: "$scam_analysis.label", analyses: { $sum: 1 } } },
  { $project: { _id: 0, scam_label: "$_id", analyses: 1 } },
  { $sort: { analyses: -1, scam_label: 1 } },
];
show("AG-V2", "Scam content labels (path 2 alone)", vox.analyses.aggregate(v2), 3,
  (d) => d[0].scam_label === "none_detected" && d[0].analyses === 5 && d[1].scam_label === "likely_scam" && d[1].analyses === 4);

// AG-V3 - cross-tabulation: one row per (voice_label, scam_label) pair. Both labels
// stay separate fields; the risk levels observed in each cell are shown as a list.
const v3 = [
  { $group: {
      _id: { voice_label: "$voice_analysis.label", scam_label: "$scam_analysis.label" },
      analyses: { $sum: 1 },
      avg_risk_score: { $avg: "$risk_assessment.score" },
      risk_levels: { $addToSet: "$risk_assessment.level" },
  } },
  { $project: { _id: 0, voice_label: "$_id.voice_label", scam_label: "$_id.scam_label", analyses: 1,
                avg_risk_score: { $round: ["$avg_risk_score", 1] }, risk_levels: 1 } },
  { $sort: { voice_label: 1, scam_label: 1 } },
];
show("AG-V3", "Voice label x scam label (independent dimensions side by side)", vox.analyses.aggregate(v3), 6,
  (d) => {
    const cell = (v, s) => d.find((r) => r.voice_label === v && r.scam_label === s);
    return cell("likely_genuine", "likely_scam").analyses === 2 && cell("likely_genuine", "likely_scam").avg_risk_score === 83.5 &&
           cell("likely_synthetic", "none_detected").analyses === 1 && cell("likely_genuine", "none_detected").analyses === 3 &&
           d.reduce((n, r) => n + r.analyses, 0) === 10;
  });

// AG-V4 - among analyses WITH scam content, how many voices are genuine vs synthetic?
const v4 = [
  { $match: { "scam_analysis.label": { $in: ["possible_scam", "likely_scam"] } } },
  { $group: { _id: "$voice_analysis.label", analyses_with_scam_content: { $sum: 1 } } },
  { $project: { _id: 0, voice_label: "$_id", analyses_with_scam_content: 1 } },
  { $sort: { analyses_with_scam_content: -1, voice_label: 1 } },
];
show("AG-V4", "Voice labels among analyses that contain scam content", vox.analyses.aggregate(v4), 2,
  (d) => d[0].voice_label === "likely_genuine" && d[0].analyses_with_scam_content === 3 && d[1].analyses_with_scam_content === 2);

// AG-V5 - among SYNTHETIC voices, how many contain scam content and how many are harmless?
const v5 = [
  { $match: { "voice_analysis.label": "likely_synthetic" } },
  { $group: { _id: "$scam_analysis.label", analyses: { $sum: 1 } } },
  { $project: { _id: 0, scam_label: "$_id", analyses: 1 } },
  { $sort: { analyses: -1, scam_label: 1 } },
];
show("AG-V5", "Scam labels among likely-synthetic voices", vox.analyses.aggregate(v5), 2,
  (d) => d[0].scam_label === "likely_scam" && d[0].analyses === 2 && d[1].scam_label === "none_detected" && d[1].analyses === 1);

// AG-V6 - voice label against the (separate) risk decision.
const v6 = [
  { $group: { _id: { voice_label: "$voice_analysis.label", risk_level: "$risk_assessment.level" }, analyses: { $sum: 1 } } },
  { $project: { _id: 0, voice_label: "$_id.voice_label", risk_level: "$_id.risk_level", analyses: 1 } },
  { $sort: { voice_label: 1, risk_level: 1 } },
];
show("AG-V6", "Voice label x risk level", vox.analyses.aggregate(v6), 6);

// AG-V7 - scam label against the (separate) risk decision.
const v7 = [
  { $group: { _id: { scam_label: "$scam_analysis.label", risk_level: "$risk_assessment.level" }, analyses: { $sum: 1 } } },
  { $project: { _id: 0, scam_label: "$_id.scam_label", risk_level: "$_id.risk_level", analyses: 1 } },
  { $sort: { scam_label: 1, risk_level: 1 } },
];
show("AG-V7", "Scam label x risk level", vox.analyses.aggregate(v7), 4);
