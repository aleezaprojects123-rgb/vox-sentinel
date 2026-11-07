// Vox Sentinel - Phase 3: CRUD operations (Create, Read, Update, Delete)
//
// Every write in this script touches ONLY isolated demo documents whose _ids
// start with d1 / d2 / d3 / d4 (users / audio_submissions / analyses /
// scam_patterns). The Phase 2 seed data (_ids starting a1..a4) is never
// modified. The script starts by removing any leftover demo documents and ends
// by deleting them again, so it can be run any number of times.
//
// Query logic is written as plain filter / update objects so the same objects
// can be passed unchanged to PyMongo (insert_one, update_one, delete_many, ...).
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/01_crud.js

const vox = db.getSiblingDB("VoxSentinel");

const oid = (prefix, n) => ObjectId(prefix + n.toString(16).padStart(22, "0"));
const DEMO = {
  user: oid("d1", 1),
  submission: oid("d2", 1),
  analysis: oid("d3", 1),
  patterns: [oid("d4", 1), oid("d4", 2), oid("d4", 3)],
};
const DEMO_FILTERS = {
  users: { _id: DEMO.user },
  audio_submissions: { _id: DEMO.submission },
  analyses: { _id: DEMO.analysis },
  scam_patterns: { _id: { $in: DEMO.patterns } },
};

const section = (t) => print(`\n=== ${t} ===`);
const report = (id, what, r) => {
  const bits = Object.entries(r)
    .filter(([k]) => ["matchedCount", "modifiedCount", "deletedCount", "upsertedCount"].includes(k))
    .map(([k, v]) => `${k}=${v}`);
  if (r.insertedId !== undefined) bits.unshift("insertedCount=1");                       // insertOne
  if (r.insertedIds !== undefined) bits.unshift(`insertedCount=${Object.keys(r.insertedIds).length}`); // insertMany
  print(`[${id}] ${what}  ${bits.join(" ")}`);
};
const showDoc = (id, what, d) => print(`[${id}] ${what}\n  ${JSON.stringify(d)}`);

function removeDemoDocs() {
  let n = 0;
  for (const [coll, filter] of Object.entries(DEMO_FILTERS)) {
    n += vox.getCollection(coll).deleteMany(filter).deletedCount;
  }
  return n;
}

print("Phase 3 CRUD demo on database: " + vox.getName());
print(`Cleanup of leftover demo documents: ${removeDemoDocs()} removed`);

// ============================================================ CREATE ========
section("CREATE");

// C1 - insertOne: a demo user.
report("C1", "insertOne into users", vox.users.insertOne({
  _id: DEMO.user,
  name: "Demo CRUD User",
  email: "demo.crud@example.com",
  created_at: ISODate("2026-11-01T09:00:00Z"),
}));

// C2 - insertOne: a demo submission that references the demo user (user_id).
report("C2", "insertOne into audio_submissions (reference: user_id)", vox.audio_submissions.insertOne({
  _id: DEMO.submission,
  user_id: DEMO.user,
  audio_url: "uploads/demo/crud_demo_call.wav", // fictional reference; no audio is stored in MongoDB
  file_name: "crud_demo_call.wav",
  file_hash: "de".repeat(32),                    // placeholder 64-char hex string
  duration: Double(12.5),
  file_size: NumberLong("400044"),
  sample_rate: NumberInt(16000),
  channels: NumberInt(1),
  metadata: { original_format: "wav", codec: "pcm_s16le", is_demo_data: true },
  source_app: "crud_demo",
  created_at: ISODate("2026-11-01T09:05:00Z"),
}));

// C3 - insertMany: three demo scam patterns (array field: keywords).
report("C3", "insertMany into scam_patterns", vox.scam_patterns.insertMany([
  { _id: DEMO.patterns[0], name: "Demo - Courier fee request", category: "suspicious_financial_request",
    keywords: ["courier fee"], severity: "low", language: "en" },
  { _id: DEMO.patterns[1], name: "Demo - Parcel customs charge", category: "payment_request",
    keywords: ["customs charge", "parcel is held"], severity: "low", language: "en" },
  { _id: DEMO.patterns[2], name: "Demo - Subscription renewal threat", category: "urgency",
    keywords: ["renew today"], severity: "low", language: "en" },
]));

// C4 - insertOne: a demo analysis that is still pending. It references the demo
// submission (audio_id) and holds all four embedded components. Values for
// risk_assessment are a provisional placeholder while analysis is pending.
report("C4", "insertOne into analyses (reference: audio_id, embedded components)", vox.analyses.insertOne({
  _id: DEMO.analysis,
  audio_id: DEMO.submission,
  voice_analysis: { label: "uncertain", model_name: "demo-voice-detector-v0", status: "pending" },
  transcript: { text: "", status: "pending" },
  scam_analysis: { label: "none_detected", matched_patterns: [], status: "pending" },
  risk_assessment: {
    level: "Suspicious",
    score: Double(50),
    explanation: "Analysis pending; provisional placeholder.",
    recommendation: "Wait for the analysis to complete.",
  },
  created_at: ISODate("2026-11-01T09:06:00Z"),
}));

// ============================================================== READ ========
section("READ");

// R1 - findOne by a unique-looking field.
showDoc("R1", "findOne user by email", vox.users.findOne({ email: "demo.crud@example.com" }));

// R2 - find by reference field (audio_id) with projection.
showDoc("R2", "find analysis by audio_id (projection: nested statuses only)",
  vox.analyses.find({ audio_id: DEMO.submission },
    { "voice_analysis.status": 1, "transcript.status": 1, "scam_analysis.status": 1 }).toArray());

// R3 - find by regex on a string field.
showDoc("R3", "find demo scam patterns by name prefix",
  vox.scam_patterns.find({ name: /^Demo - / }, { name: 1, keywords: 1, severity: 1 }).sort({ name: 1 }).toArray());

// R4 - countDocuments.
print(`[R4] countDocuments of demo scam patterns: ${vox.scam_patterns.countDocuments(DEMO_FILTERS.scam_patterns)}`);

// ============================================================ UPDATE ========
section("UPDATE");

// U1 - updateOne with $set on nested fields: voice analysis finished.
report("U1", "updateOne: complete voice_analysis ($set on nested fields)", vox.analyses.updateOne(
  { _id: DEMO.analysis },
  { $set: {
      "voice_analysis.label": "likely_genuine",
      "voice_analysis.confidence": Double(0.87),
      "voice_analysis.status": "completed",
  } }
));

// U2 - updateOne: transcript finished.
report("U2", "updateOne: complete transcript", vox.analyses.updateOne(
  { _id: DEMO.analysis },
  { $set: {
      "transcript.text": "Your courier fee is due, please send money today.",
      "transcript.language": "en",
      "transcript.confidence": Double(0.93),
      "transcript.status": "completed",
  } }
));

// U3 - updateOne: $push into the embedded matched_patterns array and $set the label.
report("U3", "updateOne: $push a matched_patterns item, $set scam_analysis fields", vox.analyses.updateOne(
  { _id: DEMO.analysis },
  {
    $push: { "scam_analysis.matched_patterns": {
      pattern_id: DEMO.patterns[0],
      category: "suspicious_financial_request",
      severity: "low",
      matched_text: "courier fee",
      start_sec: Double(1.34),
    } },
    $set: { "scam_analysis.label": "possible_scam", "scam_analysis.status": "completed" },
  }
));

// U4 - updateOne: controlled change of risk-related fields (nested object).
report("U4", "updateOne: update risk_assessment (controlled demo case)", vox.analyses.updateOne(
  { _id: DEMO.analysis },
  { $set: {
      "risk_assessment.level": "Suspicious",
      "risk_assessment.score": Double(52),
      "risk_assessment.explanation": "Voice appears likely genuine; one low-severity payment pattern matched.",
      "risk_assessment.recommendation": "Do not pay any fee before confirming the sender.",
  } }
));

// U5 - $addToSet adds a keyword only if missing; the second call changes nothing.
report("U5a", "updateOne: $addToSet keyword (adds)", vox.scam_patterns.updateOne(
  { _id: DEMO.patterns[0] }, { $addToSet: { keywords: "delivery fee" } }));
report("U5b", "updateOne: $addToSet same keyword again (no change, modifiedCount=0)", vox.scam_patterns.updateOne(
  { _id: DEMO.patterns[0] }, { $addToSet: { keywords: "delivery fee" } }));

// U6 - $pull removes array elements that match a condition.
report("U6a", "updateOne: $pull keyword from scam_patterns", vox.scam_patterns.updateOne(
  { _id: DEMO.patterns[0] }, { $pull: { keywords: "delivery fee" } }));
report("U6b", "updateOne: $pull a matched_patterns item by category", vox.analyses.updateOne(
  { _id: DEMO.analysis }, { $pull: { "scam_analysis.matched_patterns": { category: "suspicious_financial_request" } } }));

// U7 - updateMany: several demo documents at once (filter keeps it inside demo ids).
report("U7", "updateMany: raise severity of demo patterns low -> medium", vox.scam_patterns.updateMany(
  { _id: { $in: DEMO.patterns }, severity: "low" }, { $set: { severity: "medium" } }));

// U8 - findOneAndUpdate returns the document after the change.
showDoc("U8", "findOneAndUpdate: rename demo user, return the new document", vox.users.findOneAndUpdate(
  { _id: DEMO.user },
  { $set: { name: "Demo CRUD User (renamed)" } },
  { returnDocument: "after", projection: { name: 1, email: 1 } }
));

showDoc("R5", "findOne analysis after updates (words/ids hidden by projection)",
  vox.analyses.findOne({ _id: DEMO.analysis }, { audio_id: 0 }));

// ============================================================ DELETE ========
section("DELETE (demo documents only)");

// D1..D4 - every delete filters on the deterministic demo _ids.
report("D1", "deleteOne analysis", vox.analyses.deleteOne(DEMO_FILTERS.analyses));
report("D2", "deleteOne audio_submission", vox.audio_submissions.deleteOne(DEMO_FILTERS.audio_submissions));
report("D3", "deleteMany demo scam_patterns", vox.scam_patterns.deleteMany(DEMO_FILTERS.scam_patterns));
report("D4", "deleteOne user", vox.users.deleteOne(DEMO_FILTERS.users));

// D5 - confirm nothing demo-related remains and show collection totals.
let leftover = 0;
for (const [coll, filter] of Object.entries(DEMO_FILTERS)) leftover += vox.getCollection(coll).countDocuments(filter);
print(`[D5] demo documents remaining: ${leftover}`);
print("[D5] collection totals (Phase 2 seed: users 5, audio_submissions 10, analyses 10, scam_patterns 8): " +
  ["users", "audio_submissions", "analyses", "scam_patterns"].map((c) => `${c} ${vox.getCollection(c).countDocuments()}`).join(", "));
