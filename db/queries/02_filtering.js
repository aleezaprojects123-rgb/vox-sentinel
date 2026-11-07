// Vox Sentinel - Phase 3: filtering queries (read-only)
//
// Filters by user, status, date, language, and risk level. Each query is a
// named filter / projection / sort object, so the same objects can be passed
// unchanged to PyMongo, e.g. db.analyses.find(filter, projection).sort(sort).
//
// "expected" is the result count for the unmodified Phase 2 seed data. A
// mismatch only means the data has changed since seeding.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/02_filtering.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected) {
  const docs = Array.isArray(result) ? result : result.toArray();
  const flag = expected === undefined ? "" : docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected}]`;
  print(`\n[${id}] ${title}  =>  ${docs.length} result(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

const riskView = { audio_id: 1, "voice_analysis.label": 1, "scam_analysis.label": 1, "risk_assessment.level": 1, "risk_assessment.score": 1, created_at: 1 };

print("Phase 3 filtering queries on database: " + vox.getName());

// ------------------------------------------------------------- by user -------
print("\n------ FILTER BY USER ------");

// F1 - find the user, then that user's submissions.
const daniel = vox.users.findOne({ email: "daniel.okafor@example.com" });
const f1Filter = { user_id: daniel._id };
const f1 = show("F1", "Submissions of one user (audio_submissions.user_id)",
  vox.audio_submissions.find(f1Filter, { file_name: 1, source_app: 1, created_at: 1 }).sort({ created_at: 1 }), 2);

// F2 - analyses for that user THROUGH the audio reference (analyses has no user_id).
const f2Filter = { audio_id: { $in: f1.map((s) => s._id) } };
show("F2", "Analyses of one user, reached through audio_id", vox.analyses.find(f2Filter, riskView).sort({ created_at: 1 }), 3);

// ----------------------------------------------------------- by status -------
print("\n------ FILTER BY STATUS ------");

// F3 - one component failed.
show("F3a", "scam_analysis.status = failed", vox.analyses.find({ "scam_analysis.status": "failed" }, riskView), 1);
show("F3b", "transcript.status = failed", vox.analyses.find({ "transcript.status": "failed" }, riskView), 1);

// F4 - any component not completed ($or across three embedded objects).
const incomplete = {
  $or: [
    { "voice_analysis.status": { $ne: "completed" } },
    { "transcript.status": { $ne: "completed" } },
    { "scam_analysis.status": { $ne: "completed" } },
  ],
};
show("F4", "Failed or incomplete analyses ($or on the three statuses)", vox.analyses.find(incomplete, riskView), 1);

// F5 - $in on status: still waiting to be processed.
show("F5", "Any component pending ($in)", vox.analyses.find({ "voice_analysis.status": { $in: ["pending"] } }, riskView), 0);

// -------------------------------------------------------------- by date ------
print("\n------ FILTER BY DATE ------");

// F6 - submissions in a date range (half-open interval: >= start, < end).
show("F6", "Submissions created 2026-09-15 .. 2026-09-30",
  vox.audio_submissions.find(
    { created_at: { $gte: ISODate("2026-09-15T00:00:00Z"), $lt: ISODate("2026-10-01T00:00:00Z") } },
    { file_name: 1, created_at: 1 }).sort({ created_at: 1 }), 3);

// F7 - analyses created since a date.
show("F7", "Analyses created on or after 2026-10-01",
  vox.analyses.find({ created_at: { $gte: ISODate("2026-10-01T00:00:00Z") } }, riskView).sort({ created_at: 1 }), 5);

// F8 - date AND risk level combined.
show("F8", "High Risk analyses created on or after 2026-10-01",
  vox.analyses.find({ created_at: { $gte: ISODate("2026-10-01T00:00:00Z") }, "risk_assessment.level": "High Risk" }, riskView)
    .sort({ created_at: 1 }), 3);

// ----------------------------------------------------------- by language -----
print("\n------ FILTER BY LANGUAGE ------");

// F9 - transcript language.
show("F9", "Analyses whose transcript.language = en", vox.analyses.find({ "transcript.language": "en" }, riskView), 9);
show("F10", "transcript.language in [en, ur] ($in)", vox.analyses.find({ "transcript.language": { $in: ["en", "ur"] } }, riskView), 9);

// F11 - missing field: failed transcripts have no language.
show("F11", "Analyses with NO transcript.language ($exists: false)",
  vox.analyses.find({ "transcript.language": { $exists: false } }, riskView), 1);

// F12 - scam pattern language.
show("F12a", "scam_patterns with language = en", vox.scam_patterns.find({ language: "en" }, { name: 1, category: 1, severity: 1 }).sort({ name: 1 }), 8);
show("F12b", "scam_patterns with language other than en ($ne)", vox.scam_patterns.find({ language: { $ne: "en" } }), 0);

// F13 - language AND risk level.
show("F13", "English transcripts with High Risk",
  vox.analyses.find({ "transcript.language": "en", "risk_assessment.level": "High Risk" }, riskView), 4);

// ----------------------------------------------------------- by risk level ---
print("\n------ FILTER BY RISK LEVEL ------");

show("F14", "risk_assessment.level = High Risk", vox.analyses.find({ "risk_assessment.level": "High Risk" }, riskView), 4);
show("F15", "risk_assessment.level = Safe", vox.analyses.find({ "risk_assessment.level": "Safe" }, riskView), 2);
show("F16", "level in [Suspicious, High Risk] ($in)", vox.analyses.find({ "risk_assessment.level": { $in: ["Suspicious", "High Risk"] } }, riskView), 8);
show("F17", "level in [Suspicious, High Risk] AND score >= 50 ($and)",
  vox.analyses.find({ $and: [
    { "risk_assessment.level": { $in: ["Suspicious", "High Risk"] } },
    { "risk_assessment.score": { $gte: 50 } },
  ] }, riskView).sort({ "risk_assessment.score": -1 }), 5);

// ------------------------------------------------------------- combined ------
print("\n------ COMBINED: USER + RISK LEVEL ------");

// F18 - one user's High Risk analyses (two steps: user -> submissions -> analyses).
const sofia = vox.users.findOne({ email: "sofia.marino@example.com" });
const sofiaAudio = vox.audio_submissions.find({ user_id: sofia._id }, { _id: 1 }).toArray().map((s) => s._id);
show("F18", "High Risk analyses of one user",
  vox.analyses.find({ audio_id: { $in: sofiaAudio }, "risk_assessment.level": "High Risk" }, riskView), 2);

// F19 - $ne / $nin on an embedded label.
show("F19", "scam_analysis.label is not none_detected ($ne)", vox.analyses.find({ "scam_analysis.label": { $ne: "none_detected" } }, riskView), 5);
show("F20", "voice_analysis.label not in [likely_genuine] ($nin)", vox.analyses.find({ "voice_analysis.label": { $nin: ["likely_genuine"] } }, riskView), 4);
