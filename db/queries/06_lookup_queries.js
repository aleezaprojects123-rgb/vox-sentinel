// Vox Sentinel - Phase 3: $lookup queries across referenced collections (read-only)
//
//   users.\_id <- audio_submissions.user_id
//   audio_submissions._id <- analyses.audio_id
//   scam_patterns._id <- analyses.scam_analysis.matched_patterns[].pattern_id
//
// $lookup is MongoDB's join. These are JOIN queries only: they use
// $match / $lookup / $unwind / $project / $sort / $limit. Grouping, counting,
// and report-style statistics ($group, $facet, ...) belong to Phase 4.
//
// A pipeline is a plain array of stage objects, so the identical array is
// passed to PyMongo: db.analyses.aggregate(pipeline).
//
// "expected" is the result count for the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/06_lookup_queries.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected) {
  const docs = Array.isArray(result) ? result : result.toArray();
  const flag = expected === undefined ? "" : docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected}]`;
  print(`\n[${id}] ${title}  =>  ${docs.length} result(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

print("Phase 3 $lookup queries on database: " + vox.getName());

// W1 - submissions with their owner (many-to-one join).
const w1 = [
  { $lookup: { from: "users", localField: "user_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
  { $project: { _id: 0, file_name: 1, created_at: 1, "user.name": 1, "user.email": 1 } },
  { $sort: { created_at: 1 } },
];
show("W1", "Each submission with its user (audio_submissions -> users)", vox.audio_submissions.aggregate(w1), 10);

// W2 - analysis -> submission -> user (two chained joins).
const w2 = [
  { $lookup: { from: "audio_submissions", localField: "audio_id", foreignField: "_id", as: "submission" } },
  { $unwind: "$submission" },
  { $lookup: { from: "users", localField: "submission.user_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
  { $project: { _id: 0, user: "$user.name", file: "$submission.file_name", level: "$risk_assessment.level",
                score: "$risk_assessment.score", created_at: 1 } },
  { $sort: { created_at: 1 } },
];
show("W2", "Analysis with its submission and user (analyses -> audio_submissions -> users)", vox.analyses.aggregate(w2), 10);

// W3 - filter first, then join: High Risk analyses with the owner, newest first.
const w3 = [
  { $match: { "risk_assessment.level": "High Risk" } },
  { $lookup: { from: "audio_submissions", localField: "audio_id", foreignField: "_id", as: "submission" } },
  { $unwind: "$submission" },
  { $lookup: { from: "users", localField: "submission.user_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
  { $project: { _id: 0, user: "$user.email", file: "$submission.file_name", score: "$risk_assessment.score", created_at: 1 } },
  { $sort: { created_at: -1 } },
  { $limit: 10 },
];
show("W3", "High Risk analyses with user email, newest first", vox.analyses.aggregate(w3), 4);

// W4 - all analyses of one user, starting from the user (reverse direction).
const w4 = [
  { $match: { email: "daniel.okafor@example.com" } },
  { $lookup: { from: "audio_submissions", localField: "_id", foreignField: "user_id", as: "submission" } },
  { $unwind: "$submission" },
  { $lookup: { from: "analyses", localField: "submission._id", foreignField: "audio_id", as: "analysis" } },
  { $unwind: "$analysis" },
  { $project: { _id: 0, name: 1, file: "$submission.file_name", level: "$analysis.risk_assessment.level",
                created_at: "$analysis.created_at" } },
  { $sort: { created_at: 1 } },
];
show("W4", "All analyses of one user (users -> audio_submissions -> analyses)", vox.users.aggregate(w4), 3);

// W5 - submissions that have NO analysis yet (join + empty-array test).
const w5 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
  { $match: { analyses: { $size: 0 } } },
  { $project: { _id: 0, file_name: 1, created_at: 1 } },
];
show("W5", "Submissions with no analysis yet", vox.audio_submissions.aggregate(w5), 1);

// W6 - submissions with MORE than one analysis (re-analysis): element at index 1 exists.
const w6 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
  { $match: { "analyses.1": { $exists: true } } },
  { $project: { _id: 0, file_name: 1, "analyses.created_at": 1, "analyses.voice_analysis.model_name": 1,
                "analyses.risk_assessment.level": 1 } },
];
show("W6", "Submissions analysed more than once (re-analysis)", vox.audio_submissions.aggregate(w6), 1);

// W7 - snapshot vs master: join each matched_patterns item to scam_patterns via pattern_id.
const w7 = [
  { $unwind: "$scam_analysis.matched_patterns" },
  { $lookup: { from: "scam_patterns", localField: "scam_analysis.matched_patterns.pattern_id", foreignField: "_id", as: "master" } },
  { $unwind: "$master" },
  { $project: { _id: 0, analysis: "$_id",
                matched_text: "$scam_analysis.matched_patterns.matched_text",
                snapshot_category: "$scam_analysis.matched_patterns.category",
                master_name: "$master.name",
                master_category: "$master.category",
                snapshot_equals_master: { $eq: ["$scam_analysis.matched_patterns.category", "$master.category"] } } },
  { $sort: { analysis: 1 } },
];
show("W7", "Each matched pattern joined to its master pattern (snapshot vs master)", vox.analyses.aggregate(w7), 18);

// W8 - $lookup with a sub-pipeline: attach only the High Risk analyses to each submission.
const w8 = [
  { $lookup: {
      from: "analyses",
      let: { submissionId: "$_id" },
      pipeline: [
        { $match: { $expr: { $eq: ["$audio_id", "$$submissionId"] }, "risk_assessment.level": "High Risk" } },
        { $project: { _id: 0, level: "$risk_assessment.level", score: "$risk_assessment.score", created_at: 1 } },
      ],
      as: "high_risk_analyses",
  } },
  { $match: { high_risk_analyses: { $ne: [] } } },
  { $project: { _id: 0, file_name: 1, high_risk_analyses: 1 } },
  { $sort: { file_name: 1 } },
];
show("W8", "Submissions with their High Risk analyses ($lookup with let + pipeline)", vox.audio_submissions.aggregate(w8), 4);
