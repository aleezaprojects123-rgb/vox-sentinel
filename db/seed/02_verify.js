// Vox Sentinel - Phase 2: verification (read-only)
//
// Confirms the database name, the exact set of collections, document counts,
// and that the ObjectId references line up. Changes nothing.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/seed/02_verify.js
// Exit code is 0 when every check passes, 1 otherwise.

const DB_NAME = "VoxSentinel";
const APPROVED_COLLECTIONS = ["users", "audio_submissions", "analyses", "scam_patterns"];
const EMBEDDED = ["voice_analysis", "transcript", "scam_analysis", "risk_assessment"];

const vox = db.getSiblingDB(DB_NAME);
let failures = 0;
const check = (ok, message) => {
  print(`  ${ok ? "PASS" : "FAIL"}  ${message}`);
  if (!ok) failures++;
};

print(`Database: ${vox.getName()}`);
check(vox.getName() === DB_NAME, `database name is ${DB_NAME}`);

// --- collections ---------------------------------------------------------------
print("\nCollections");
const names = vox.getCollectionNames().filter((n) => !n.startsWith("system.")).sort();
check(
  JSON.stringify(names) === JSON.stringify([...APPROVED_COLLECTIONS].sort()),
  `exactly the four approved collections (found: ${names.join(", ")})`
);

// --- counts --------------------------------------------------------------------
print("\nDocument counts");
for (const name of APPROVED_COLLECTIONS) {
  print(`  ${name.padEnd(18)} ${vox.getCollection(name).countDocuments()}`);
}

// --- references ----------------------------------------------------------------
print("\nReferences");
const idSet = (coll) => new Set(vox.getCollection(coll).find({}, { _id: 1 }).toArray().map((d) => d._id.toString()));
const userIds = idSet("users");
const audioIds = idSet("audio_submissions");
const patternIds = idSet("scam_patterns");

const subs = vox.audio_submissions.find().toArray();
const analyses = vox.analyses.find().toArray();

const orphanSubs = subs.filter((s) => !userIds.has(String(s.user_id)));
check(orphanSubs.length === 0, `every audio_submissions.user_id exists in users (orphans: ${orphanSubs.length})`);

const orphanAnalyses = analyses.filter((a) => !audioIds.has(String(a.audio_id)));
check(orphanAnalyses.length === 0, `every analyses.audio_id exists in audio_submissions (orphans: ${orphanAnalyses.length})`);

let badPatternRefs = 0;
for (const a of analyses) {
  for (const m of (a.scam_analysis && a.scam_analysis.matched_patterns) || []) {
    if (m.pattern_id !== undefined && !patternIds.has(String(m.pattern_id))) badPatternRefs++;
  }
}
check(badPatternRefs === 0, `every matched_patterns[].pattern_id exists in scam_patterns (broken: ${badPatternRefs})`);

// --- structure -----------------------------------------------------------------
print("\nStructure");
const missing = analyses.filter((a) => EMBEDDED.some((f) => typeof a[f] !== "object" || a[f] === null));
check(missing.length === 0, `every analysis has ${EMBEDDED.join(", ")} (missing: ${missing.length})`);

const withUserId = analyses.filter((a) => "user_id" in a);
check(withUserId.length === 0, "no analyses.user_id (user is reached through audio_id)");

const noAudioRef = subs.filter((s) => typeof s.audio_url !== "string");
check(noAudioRef.length === 0, "every audio_submissions document has an audio_url string (audio stays outside MongoDB)");

const resubmitted = vox.analyses.aggregate([{ $group: { _id: "$audio_id", n: { $sum: 1 } } }, { $match: { n: { $gt: 1 } } }]).toArray();
print(`  info  submissions with more than one analysis (re-analysis): ${resubmitted.length}`);

const noAnalysis = subs.filter((s) => !analyses.some((a) => String(a.audio_id) === String(s._id)));
print(`  info  submissions with no analysis yet: ${noAnalysis.length}`);

print(failures === 0 ? "\nAll checks passed." : `\n${failures} check(s) FAILED.`);
quit(failures === 0 ? 0 : 1);
