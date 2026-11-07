// Vox Sentinel - Phase 4: scam content reports (read-only)
//
// Reports on analyses.scam_analysis.matched_patterns, which stores a snapshot of
// each match (category, severity, matched_text, start_sec) plus an optional
// pattern_id reference to the master scam_patterns collection. These reports
// concern scam CONTENT only; they say nothing about whether the voice is genuine.
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/03_scam_reports.js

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

const MP = "scam_analysis.matched_patterns";

print("Phase 4 scam content reports on database: " + vox.getName());

// AG-S1 - scam category frequency: matches and the number of distinct analyses.
const s1 = [
  { $unwind: `$${MP}` },
  { $group: { _id: `$${MP}.category`, matches: { $sum: 1 }, analyses: { $addToSet: "$_id" } } },
  { $project: { _id: 0, category: "$_id", matches: 1, analyses: { $size: "$analyses" } } },
  { $sort: { matches: -1, category: 1 } },
];
show("AG-S1", "Scam category frequency (matches and distinct analyses)", vox.analyses.aggregate(s1), 6,
  (d) => d[0].category === "impersonation" && d[0].matches === 6 && d[0].analyses === 4 &&
         d.reduce((n, r) => n + r.matches, 0) === 18);

// AG-S2 - matches by severity snapshot.
const s2 = [
  { $unwind: `$${MP}` },
  { $group: { _id: `$${MP}.severity`, matches: { $sum: 1 } } },
  { $project: { _id: 0, severity: "$_id", matches: 1 } },
  { $sort: { matches: -1 } },
];
show("AG-S2", "Matches by severity", vox.analyses.aggregate(s2), 2,
  (d) => d[0].severity === "high" && d[0].matches === 10 && d[1].severity === "medium" && d[1].matches === 8);

// AG-S3 - category and severity together.
const s3 = [
  { $unwind: `$${MP}` },
  { $group: { _id: { category: `$${MP}.category`, severity: `$${MP}.severity` }, matches: { $sum: 1 } } },
  { $project: { _id: 0, category: "$_id.category", severity: "$_id.severity", matches: 1 } },
  { $sort: { category: 1, severity: 1 } },
];
show("AG-S3", "Matches per category and severity", vox.analyses.aggregate(s3), 8);

// AG-S4 - most frequently matched master patterns: group on the pattern_id
// reference, then $lookup the master scam_patterns document for its name.
const s4 = [
  { $unwind: `$${MP}` },
  { $group: { _id: `$${MP}.pattern_id`, matches: { $sum: 1 }, analyses: { $addToSet: "$_id" } } },
  { $lookup: { from: "scam_patterns", localField: "_id", foreignField: "_id", as: "pattern" } },
  { $unwind: "$pattern" },
  { $project: { _id: 0, pattern: "$pattern.name", category: "$pattern.category", matches: 1, analyses: { $size: "$analyses" } } },
  { $sort: { matches: -1, pattern: 1 } },
];
show("AG-S4", "Most frequently matched master patterns (pattern_id -> scam_patterns)", vox.analyses.aggregate(s4), 8,
  (d) => d[0].matches === 3 && d.reduce((n, r) => n + r.matches, 0) === 18);

// AG-S5 - how many patterns each analysis matched (distribution).
const s5 = [
  { $project: { matched: { $size: `$${MP}` } } },
  { $group: { _id: "$matched", analyses: { $sum: 1 } } },
  { $project: { _id: 0, matched_patterns: "$_id", analyses: 1 } },
  { $sort: { matched_patterns: 1 } },
];
show("AG-S5", "Distribution of matched-pattern counts per analysis", vox.analyses.aggregate(s5), 4,
  (d) => d[0].matched_patterns === 0 && d[0].analyses === 5 && d[3].matched_patterns === 5 && d[3].analyses === 1);

// AG-S6 - most common matched phrases (case-insensitive).
const s6 = [
  { $unwind: `$${MP}` },
  { $group: { _id: { $toLower: `$${MP}.matched_text` }, matches: { $sum: 1 } } },
  { $project: { _id: 0, matched_text: "$_id", matches: 1 } },
  { $sort: { matches: -1, matched_text: 1 } },
  { $limit: 5 },
];
show("AG-S6", "Top 5 matched phrases", vox.analyses.aggregate(s6), 5,
  (d) => d[0].matched_text === "this is the fraud department" && d[0].matches === 2);

// AG-S7 - master patterns that were never matched ($lookup into analyses on an array path).
const s7 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: `${MP}.pattern_id`, as: "matched_in" } },
  { $match: { matched_in: { $size: 0 } } },
  { $project: { _id: 0, name: 1, category: 1 } },
];
show("AG-S7", "Master patterns never matched by any analysis", vox.scam_patterns.aggregate(s7), 0);

// AG-S8 - how early in a recording each category tends to appear.
const s8 = [
  { $unwind: `$${MP}` },
  { $group: { _id: `$${MP}.category`, earliest_sec: { $min: `$${MP}.start_sec` }, avg_start_sec: { $avg: `$${MP}.start_sec` } } },
  { $project: { _id: 0, category: "$_id", earliest_sec: 1, avg_start_sec: { $round: ["$avg_start_sec", 2] } } },
  { $sort: { earliest_sec: 1, category: 1 } },
];
show("AG-S8", "Earliest and average match time per category", vox.analyses.aggregate(s8), 6);
