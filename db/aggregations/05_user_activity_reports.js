// Vox Sentinel - Phase 4: user activity reports (read-only)
//
// Connects users -> audio_submissions -> analyses with $lookup. An analysis has
// no user_id: the user is reached through analyses.audio_id ->
// audio_submissions.user_id, exactly as in the approved design.
//
// "expected" is the number of result rows on the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/aggregations/05_user_activity_reports.js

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

// Reusable join: analyses -> audio_submissions -> users (adds the field "user").
const analysesWithUser = [
  { $lookup: { from: "audio_submissions", localField: "audio_id", foreignField: "_id", as: "submission" } },
  { $unwind: "$submission" },
  { $lookup: { from: "users", localField: "submission.user_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
];

print("Phase 4 user activity reports on database: " + vox.getName());

// AG-U1 - submissions per user: counts, total duration, first and last upload.
const u1 = [
  { $group: { _id: "$user_id", submissions: { $sum: 1 }, total_duration_sec: { $sum: "$duration" },
              first_upload: { $min: "$created_at" }, last_upload: { $max: "$created_at" } } },
  { $lookup: { from: "users", localField: "_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
  { $project: { _id: 0, user: "$user.name", submissions: 1, total_duration_sec: 1, first_upload: 1, last_upload: 1 } },
  { $sort: { submissions: -1, user: 1 } },
];
show("AG-U1", "Submissions per user", vox.audio_submissions.aggregate(u1), 5,
  (d) => d[0].user === "Amina Rahman" && d[0].submissions === 3 && d.reduce((n, r) => n + r.submissions, 0) === 10);

// AG-U2 - submissions AND analyses per user, starting from users ($lookup twice).
// localField "submissions._id" is an array: $lookup matches any of its elements.
const u2 = [
  { $lookup: { from: "audio_submissions", localField: "_id", foreignField: "user_id", as: "submissions" } },
  { $lookup: { from: "analyses", localField: "submissions._id", foreignField: "audio_id", as: "analyses" } },
  { $project: { _id: 0, user: "$name", submissions: { $size: "$submissions" }, analyses: { $size: "$analyses" } } },
  { $sort: { analyses: -1, user: 1 } },
];
show("AG-U2", "Submissions and analyses per user (users -> audio_submissions -> analyses)", vox.users.aggregate(u2), 5,
  (d) => d[0].user === "Daniel Okafor" && d[0].analyses === 3 && d.reduce((n, r) => n + r.analyses, 0) === 10);

// AG-U3 - risk level distribution per user.
const u3 = [
  ...analysesWithUser,
  { $group: { _id: { user: "$user.name", level: "$risk_assessment.level" }, analyses: { $sum: 1 } } },
  { $project: { _id: 0, user: "$_id.user", level: "$_id.level", analyses: 1 } },
  { $sort: { user: 1, level: 1 } },
];
show("AG-U3", "Risk level distribution per user", vox.analyses.aggregate(u3), 6,
  (d) => d.find((r) => r.user === "Daniel Okafor" && r.level === "High Risk").analyses === 2);

// AG-U4 - average and maximum risk score per user.
const u4 = [
  ...analysesWithUser,
  { $group: { _id: "$user.name", analyses: { $sum: 1 }, avg_score: { $avg: "$risk_assessment.score" },
              max_score: { $max: "$risk_assessment.score" } } },
  { $project: { _id: 0, user: "$_id", analyses: 1, avg_score: { $round: ["$avg_score", 2] }, max_score: 1 } },
  { $sort: { avg_score: -1, user: 1 } },
];
show("AG-U4", "Average and maximum risk score per user", vox.analyses.aggregate(u4), 5,
  (d) => d[0].user === "Sofia Marino" && d[0].avg_score === 88 && d[1].user === "Daniel Okafor" && d[1].avg_score === 77.33 &&
         d[4].user === "Amina Rahman" && d[4].avg_score === 10);

// AG-U5 - submissions still waiting for an analysis, counted per user.
const u5 = [
  { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
  { $match: { analyses: { $size: 0 } } },
  { $group: { _id: "$user_id", waiting_submissions: { $sum: 1 } } },
  { $lookup: { from: "users", localField: "_id", foreignField: "_id", as: "user" } },
  { $unwind: "$user" },
  { $project: { _id: 0, user: "$user.name", waiting_submissions: 1 } },
];
show("AG-U5", "Unanalysed submissions per user", vox.audio_submissions.aggregate(u5), 1,
  (d) => d[0].user === "Amina Rahman" && d[0].waiting_submissions === 1);

// AG-U6 - registered users who have never submitted a recording.
const u6 = [
  { $lookup: { from: "audio_submissions", localField: "_id", foreignField: "user_id", as: "submissions" } },
  { $match: { submissions: { $size: 0 } } },
  { $project: { _id: 0, name: 1, email: 1 } },
];
show("AG-U6", "Users with no submissions", vox.users.aggregate(u6), 0);

// AG-U7 - users ranked by number of High Risk analyses.
const u7 = [
  { $match: { "risk_assessment.level": "High Risk" } },
  ...analysesWithUser,
  { $group: { _id: "$user.name", high_risk_analyses: { $sum: 1 }, latest: { $max: "$created_at" } } },
  { $project: { _id: 0, user: "$_id", high_risk_analyses: 1, latest: 1 } },
  { $sort: { high_risk_analyses: -1, user: 1 } },
];
show("AG-U7", "Users ranked by High Risk analyses", vox.analyses.aggregate(u7), 2,
  (d) => d[0].user === "Daniel Okafor" && d[0].high_risk_analyses === 2 && d[1].user === "Sofia Marino" && d[1].high_risk_analyses === 2);
