// Vox Sentinel - Phase 5: validation tests
//
// Exercises the JSON Schema validators (db/schemas/validators.js) on a TEMPORARY
// database, "VoxSentinelValidationTest", which is dropped when the tests finish.
// The real VoxSentinel database is only READ: it is never written to, no invalid
// test document is ever inserted into it, and its collection options and
// document counts are compared before and after to prove nothing changed.
//
// What is tested
//   A. voxApplyValidators: pre-check abort, collMod on existing collections,
//      idempotent re-run, creation of a missing collection with its validator.
//   B. Valid documents (including every optional-field and numeric-type variant).
//   C. Invalid documents: wrong BSON type, missing required field, invalid
//      enum-like value, invalid nested structure, extra field, out-of-range value.
//   D. Updates that would make a stored document invalid are rejected and leave
//      it unchanged; valid updates succeed.
//   E. Real seeded VoxSentinel documents conform (read-only check plus a copy
//      into the temporary database, which enforces the validators on insert).
//
// Run from the repository root (load() paths are relative to it):
//   mongosh "mongodb://localhost:27017" --file tests/01_validation_tests.js
// Exit code 0 = all tests passed, 1 = at least one failed.

load("db/schemas/validators.js");

const TEST_DB = "VoxSentinelValidationTest";
const REAL_DB = "VoxSentinel";

const T = db.getSiblingDB(TEST_DB);
const REAL = db.getSiblingDB(REAL_DB);

// ------------------------------------------------------------------ harness --
let passed = 0;
const failed = [];
const section = (t) => print(`\n=== ${t} ===`);
function record(ok, name, detail) {
  if (ok) { passed++; print(`  PASS  ${name}`); }
  else { failed.push(name); print(`  FAIL  ${name}${detail ? "  -> " + detail : ""}`); }
}
const VALIDATION_ERROR = 121; // DocumentValidationFailure

function insertOk(coll, doc, name) {
  try {
    const r = T.getCollection(coll).insertOne(doc);
    T.getCollection(coll).deleteOne({ _id: r.insertedId });
    record(true, name);
  } catch (e) { record(false, name, `${e.code} ${e.message}`); }
}
function insertBad(coll, doc, name) {
  try {
    const r = T.getCollection(coll).insertOne(doc);
    T.getCollection(coll).deleteOne({ _id: r.insertedId });
    record(false, name, "document was ACCEPTED");
  } catch (e) { record(e.code === VALIDATION_ERROR, name, e.code === VALIDATION_ERROR ? "" : `error ${e.code}: ${e.message}`); }
}

// Dotted-path helper for removing a field from a valid base document.
function pathParts(path) { return path.split("."); }
function delPath(o, path) { const p = pathParts(path); let c = o; for (const k of p.slice(0, -1)) c = c[k]; delete c[p[p.length - 1]]; return o; }

// ------------------------------------------------------- valid base documents --
const NOW = new Date("2026-11-01T09:00:00Z");
const mkUser = () => ({ name: "Test User", email: "test.user@example.com", created_at: NOW });
const mkSubmission = () => ({
  user_id: ObjectId(), audio_url: "uploads/test/call.wav", file_name: "call.wav", file_hash: "ab".repeat(32),
  duration: Double(12.5), file_size: NumberLong("400044"), sample_rate: NumberInt(16000), channels: NumberInt(1),
  metadata: { original_format: "wav", codec: "pcm_s16le" }, source_app: "web_app", created_at: NOW,
});
const mkAnalysis = () => ({
  audio_id: ObjectId(),
  voice_analysis: { label: "likely_genuine", confidence: Double(0.9), model_name: "demo-voice-detector-v0", status: "completed" },
  transcript: {
    text: "Send money now", language: "en", confidence: Double(0.92),
    words: [
      { word: "Send", start_sec: Double(0.5), end_sec: Double(0.86), confidence: Double(0.95) },
      { word: "money", start_sec: Double(0.92), end_sec: Double(1.28), confidence: Double(0.93) },
    ],
    status: "completed",
  },
  scam_analysis: {
    label: "likely_scam",
    matched_patterns: [{ pattern_id: ObjectId(), category: "payment_request", severity: "high", matched_text: "Send money", start_sec: Double(0.5) }],
    status: "completed",
  },
  risk_assessment: { level: "High Risk", score: Double(80), explanation: "Voice likely genuine; payment request matched.", recommendation: "Do not send money." },
  created_at: NOW,
});
const mkPattern = () => ({ name: "Test pattern", category: "payment_request", keywords: ["send money", "wire the payment"], severity: "high", language: "en" });

// Runs a table of [name, mutate(doc)] cases against a factory.
function runCases(kind, coll, factory, cases) {
  const run = kind === "valid" ? insertOk : insertBad;
  for (const [name, mutate] of cases) { const d = factory(); mutate(d); run(coll, d, `${coll}: ${name}`); }
}

// ================================================================ preparation ==
section("Preparation");
// Never reuse a database that holds anything but our own leftovers.
if (db.adminCommand({ listDatabases: 1, nameOnly: true }).databases.some((d) => d.name === TEST_DB)) {
  const extra = T.getCollectionNames().filter((n) => !VOX_COLLECTIONS.includes(n));
  if (extra.length > 0) { print(`ABORT: ${TEST_DB} already exists and holds unexpected collections: ${extra.join(", ")}`); quit(1); }
  T.dropDatabase();
  print(`  removed leftover ${TEST_DB} from an earlier run`);
}
const realExists = REAL.getCollectionNames().length > 0;
const snapshot = () => JSON.stringify(VOX_COLLECTIONS.map((c) => [c, REAL.getCollection(c).countDocuments(),
  (REAL.getCollectionInfos({ name: c })[0] || {}).options || null]));
const realBefore = snapshot();
print(`  temporary database: ${TEST_DB}; real database ${REAL_DB} will only be read`);

// ============================================================ A. apply logic ==
section("A. Applying validators (voxApplyValidators)");
const quiet = [];
const capture = (line) => quiet.push(line);
const optionsOf = (c) => (T.getCollectionInfos({ name: c })[0] || {}).options || {};
const hasValidator = (c) => optionsOf(c).validator !== undefined;

// A1 - pre-check abort: an existing non-conforming document blocks the whole apply.
T.users.insertOne({ name: "", email: "not-an-email" });
let r = voxApplyValidators(T, capture);
record(r.applied === false && r.problems.length === 1 && r.problems[0].collection === "users",
  "A1 apply aborts when an existing document would violate the validator");
record(!hasValidator("users"), "A1 aborted apply changed nothing (no validator on users)");
record(quiet.some((l) => l.includes("ABORTED")), "A1 abort message printed");
T.dropDatabase();

// A2 - existing collections (created without validators, as in Compass) get collMod.
for (const c of VOX_COLLECTIONS) T.createCollection(c);
r = voxApplyValidators(T, capture);
record(r.applied === true, "A2 apply succeeds on existing, empty collections");
record(VOX_COLLECTIONS.every((c) => hasValidator(c)), "A2 all four collections now have a validator");
record(VOX_COLLECTIONS.every((c) => optionsOf(c).validationLevel === "strict" && optionsOf(c).validationAction === "error"),
  "A2 validationLevel=strict and validationAction=error on all four");
record(VOX_COLLECTIONS.every((c) => JSON.stringify(optionsOf(c).validator) === JSON.stringify(VOX_VALIDATORS[c])),
  "A2 stored validators equal the definitions");

// A3 - idempotent re-run.
r = voxApplyValidators(T, capture);
record(r.applied === true && VOX_COLLECTIONS.every((c) => hasValidator(c)), "A3 re-running apply is safe");

// A4 - a missing collection is created with its validator.
for (const c of VOX_COLLECTIONS) T.getCollection(c).drop();
r = voxApplyValidators(T, capture);
record(r.applied === true && VOX_COLLECTIONS.every((c) => hasValidator(c)), "A4 missing collections are created with validators");
record(JSON.stringify(T.getCollectionNames().filter((n) => !n.startsWith("system.")).sort()) === JSON.stringify([...VOX_COLLECTIONS].sort()),
  "A4 exactly the four approved collections exist");

// ============================================================= B. valid docs ==
section("B. Valid documents are accepted");
insertOk("users", mkUser(), "users: base document");
runCases("valid", "users", mkUser, [
  ["name of 100 characters", (d) => (d.name = "x".repeat(100))],
]);
insertOk("audio_submissions", mkSubmission(), "audio_submissions: base document");
runCases("valid", "audio_submissions", mkSubmission, [
  ["no metadata (optional)", (d) => delPath(d, "metadata")],
  ["free-form metadata keys", (d) => (d.metadata = { anything: [1, 2], nested: { ok: true } })],
  ["duration as int", (d) => (d.duration = NumberInt(12))],
  ["duration as plain JS number (double)", (d) => (d.duration = 12.5)],
  ["file_size as int", (d) => (d.file_size = NumberInt(1000))],
  ["sample_rate as long", (d) => (d.sample_rate = NumberLong("44100"))],
  ["source_app with a new value", (d) => (d.source_app = "crud_demo")],
]);
insertOk("analyses", mkAnalysis(), "analyses: base document");
runCases("valid", "analyses", mkAnalysis, [
  ["transcript.words omitted (optional)", (d) => delPath(d, "transcript.words")],
  ["failed transcript with only text and status", (d) => (d.transcript = { text: "", status: "failed" })],
  ["empty matched_patterns array", (d) => { d.scam_analysis.matched_patterns = []; d.scam_analysis.label = "none_detected"; }],
  ["matched pattern without pattern_id and start_sec", (d) => { delPath(d, "scam_analysis.matched_patterns.0.pattern_id"); delPath(d, "scam_analysis.matched_patterns.0.start_sec"); }],
  ["voice_analysis without confidence and model_name", (d) => { delPath(d, "voice_analysis.confidence"); delPath(d, "voice_analysis.model_name"); }],
  ["pending components", (d) => { d.voice_analysis = { label: "uncertain", status: "pending" }; d.transcript = { text: "", status: "pending" }; d.scam_analysis = { label: "none_detected", matched_patterns: [], status: "pending" }; }],
  ["voice label likely_synthetic with harmless scam label", (d) => { d.voice_analysis.label = "likely_synthetic"; d.scam_analysis = { label: "none_detected", matched_patterns: [], status: "completed" }; }],
  ["confidence as int (1)", (d) => (d.voice_analysis.confidence = NumberInt(1))],
  ["score as int", (d) => (d.risk_assessment.score = NumberInt(50))],
  ["score as long", (d) => (d.risk_assessment.score = NumberLong("100"))],
  ["score boundaries 0 and 100", (d) => (d.risk_assessment.score = Double(0))],
  ["transcript language other than en", (d) => (d.transcript.language = "ur")],
  ["matched pattern severity low", (d) => (d.scam_analysis.matched_patterns[0].severity = "low")],
  ["risk level Safe", (d) => (d.risk_assessment.level = "Safe")],
  ["risk level Suspicious", (d) => (d.risk_assessment.level = "Suspicious")],
]);
insertOk("scam_patterns", mkPattern(), "scam_patterns: base document");
runCases("valid", "scam_patterns", mkPattern, [
  ["severity low", (d) => (d.severity = "low")],
  ["language ur", (d) => (d.language = "ur")],
  ["single keyword", (d) => (d.keywords = ["act now"])],
]);

// =========================================================== C. invalid docs ==
section("C. Invalid documents are rejected (error 121)");
runCases("invalid", "users", mkUser, [
  ["missing email (required)", (d) => delPath(d, "email")],
  ["missing name (required)", (d) => delPath(d, "name")],
  ["missing created_at (required)", (d) => delPath(d, "created_at")],
  ["created_at is a string (wrong type)", (d) => (d.created_at = "2026-11-01")],
  ["name is a number (wrong type)", (d) => (d.name = 42)],
  ["email without @ (pattern)", (d) => (d.email = "not-an-email")],
  ["empty name", (d) => (d.name = "")],
  ["name longer than 100 characters", (d) => (d.name = "x".repeat(101))],
  ["extra field password_hash (not in the design)", (d) => (d.password_hash = "x")],
]);
runCases("invalid", "audio_submissions", mkSubmission, [
  ["missing user_id (required)", (d) => delPath(d, "user_id")],
  ["missing audio_url (required)", (d) => delPath(d, "audio_url")],
  ["missing source_app (required)", (d) => delPath(d, "source_app")],
  ["user_id is a string (wrong type)", (d) => (d.user_id = "a1000000000000000000000001")],
  ["file_hash too short", (d) => (d.file_hash = "abc123")],
  ["file_hash upper case", (d) => (d.file_hash = "AB".repeat(32))],
  ["file_hash not hex", (d) => (d.file_hash = "zz".repeat(32))],
  ["duration is 0 (must be > 0)", (d) => (d.duration = Double(0))],
  ["duration is a string", (d) => (d.duration = "12.5")],
  ["file_size is a fractional double", (d) => (d.file_size = Double(1.5))],
  ["file_size is 0", (d) => (d.file_size = NumberLong("0"))],
  ["sample_rate is a fractional double", (d) => (d.sample_rate = 16000.5)],
  ["channels is 0", (d) => (d.channels = NumberInt(0))],
  ["metadata is a string instead of an object", (d) => (d.metadata = "wav")],
  ["empty audio_url", (d) => (d.audio_url = "")],
  ["created_at is a string", (d) => (d.created_at = "2026-11-01")],
  ["extra field raw_audio (audio must stay outside MongoDB)", (d) => (d.raw_audio = BinData(0, "AAAA"))],
]);
runCases("invalid", "analyses", mkAnalysis, [
  // required fields
  ["missing audio_id", (d) => delPath(d, "audio_id")],
  ["missing voice_analysis", (d) => delPath(d, "voice_analysis")],
  ["missing transcript", (d) => delPath(d, "transcript")],
  ["missing scam_analysis", (d) => delPath(d, "scam_analysis")],
  ["missing risk_assessment", (d) => delPath(d, "risk_assessment")],
  ["missing created_at", (d) => delPath(d, "created_at")],
  ["missing voice_analysis.label", (d) => delPath(d, "voice_analysis.label")],
  ["missing voice_analysis.status", (d) => delPath(d, "voice_analysis.status")],
  ["missing transcript.text", (d) => delPath(d, "transcript.text")],
  ["missing scam_analysis.matched_patterns", (d) => delPath(d, "scam_analysis.matched_patterns")],
  ["missing risk_assessment.score", (d) => delPath(d, "risk_assessment.score")],
  ["missing risk_assessment.explanation", (d) => delPath(d, "risk_assessment.explanation")],
  // wrong BSON types
  ["audio_id is a string", (d) => (d.audio_id = "a2000000000000000000000001")],
  ["voice_analysis.confidence is a string", (d) => (d.voice_analysis.confidence = "0.9")],
  ["risk_assessment.score is a string", (d) => (d.risk_assessment.score = "80")],
  ["created_at is a string", (d) => (d.created_at = "2026-11-01")],
  ["voice_analysis is an array instead of an object", (d) => (d.voice_analysis = [])],
  // enum-like values
  ["voice_analysis.label invalid value", (d) => (d.voice_analysis.label = "human")],
  ["voice_analysis.status invalid value", (d) => (d.voice_analysis.status = "done")],
  ["transcript.status invalid value", (d) => (d.transcript.status = "ok")],
  ["scam_analysis.label invalid value", (d) => (d.scam_analysis.label = "scam")],
  ["scam_analysis.status invalid value", (d) => (d.scam_analysis.status = "running")],
  ["risk_assessment.level invalid value", (d) => (d.risk_assessment.level = "Critical")],
  ["risk_assessment.level wrong case", (d) => (d.risk_assessment.level = "safe")],
  ["matched_patterns[].severity invalid value", (d) => (d.scam_analysis.matched_patterns[0].severity = "critical")],
  // ranges and formats
  ["voice_analysis.confidence above 1", (d) => (d.voice_analysis.confidence = Double(1.5))],
  ["voice_analysis.confidence below 0", (d) => (d.voice_analysis.confidence = Double(-0.1))],
  ["risk_assessment.score above 100", (d) => (d.risk_assessment.score = Double(100.5))],
  ["risk_assessment.score below 0", (d) => (d.risk_assessment.score = Double(-1))],
  ["transcript.language is not 2 letters", (d) => (d.transcript.language = "english")],
  ["transcript.language upper case", (d) => (d.transcript.language = "EN")],
  ["empty risk_assessment.recommendation", (d) => (d.risk_assessment.recommendation = "")],
  // nested structures
  ["transcript.words is not an array", (d) => (d.transcript.words = "Send money")],
  ["transcript.words item missing start_sec", (d) => delPath(d, "transcript.words.0.start_sec")],
  ["transcript.words item missing word", (d) => delPath(d, "transcript.words.1.word")],
  ["transcript.words item start_sec is a string", (d) => (d.transcript.words[0].start_sec = "0.5")],
  ["transcript.words item start_sec negative", (d) => (d.transcript.words[0].start_sec = Double(-1))],
  ["transcript.words item has an extra field", (d) => (d.transcript.words[0].speaker = "A")],
  ["transcript.words item confidence above 1", (d) => (d.transcript.words[0].confidence = Double(2))],
  ["matched_patterns is not an array", (d) => (d.scam_analysis.matched_patterns = { category: "x" })],
  ["matched_patterns item missing category", (d) => delPath(d, "scam_analysis.matched_patterns.0.category")],
  ["matched_patterns item missing matched_text", (d) => delPath(d, "scam_analysis.matched_patterns.0.matched_text")],
  ["matched_patterns item missing severity", (d) => delPath(d, "scam_analysis.matched_patterns.0.severity")],
  ["matched_patterns item pattern_id is a string", (d) => (d.scam_analysis.matched_patterns[0].pattern_id = "a4000000000000000000000001")],
  ["matched_patterns item start_sec negative", (d) => (d.scam_analysis.matched_patterns[0].start_sec = Double(-2))],
  ["matched_patterns item has an extra field", (d) => (d.scam_analysis.matched_patterns[0].confidence = Double(0.5))],
  ["matched_patterns item is a string", (d) => (d.scam_analysis.matched_patterns = ["urgency"])],
  // extra fields
  ["extra root field user_id (user is reached through audio_id)", (d) => (d.user_id = ObjectId())],
  ["extra root field combined_label", (d) => (d.combined_label = "scam_voice")],
  ["extra field inside voice_analysis", (d) => (d.voice_analysis.notes = "x")],
  ["extra field inside risk_assessment", (d) => (d.risk_assessment.reasons = ["x"])],
  ["extra field inside scam_analysis", (d) => (d.scam_analysis.score = Double(1))],
]);
runCases("invalid", "scam_patterns", mkPattern, [
  ["missing name", (d) => delPath(d, "name")],
  ["missing category", (d) => delPath(d, "category")],
  ["missing keywords", (d) => delPath(d, "keywords")],
  ["missing severity", (d) => delPath(d, "severity")],
  ["missing language", (d) => delPath(d, "language")],
  ["empty keywords array", (d) => (d.keywords = [])],
  ["duplicate keywords", (d) => (d.keywords = ["act now", "act now"])],
  ["keyword is not a string", (d) => (d.keywords = ["act now", 7])],
  ["keywords is a string instead of an array", (d) => (d.keywords = "act now")],
  ["severity invalid value", (d) => (d.severity = "critical")],
  ["language is 3 letters", (d) => (d.language = "eng")],
  ["language upper case", (d) => (d.language = "EN")],
  ["extra field pattern_id", (d) => (d.pattern_id = ObjectId())],
]);

// ================================================================ D. updates ==
section("D. Updates are validated too");
const analysisId = T.analyses.insertOne(mkAnalysis()).insertedId;
const patternId = T.scam_patterns.insertOne(mkPattern()).insertedId;
const levelNow = () => T.analyses.findOne({ _id: analysisId }).risk_assessment.level;

function updateBad(coll, id, update, name, verify) {
  try {
    T.getCollection(coll).updateOne({ _id: id }, update);
    record(false, name, "update was ACCEPTED");
  } catch (e) { record(e.code === VALIDATION_ERROR && (!verify || verify()), name, e.code === VALIDATION_ERROR ? "document changed" : `error ${e.code}`); }
}
function updateOk(coll, id, update, name, verify) {
  try {
    T.getCollection(coll).updateOne({ _id: id }, update);
    record(!verify || verify(), name, "update accepted but result not as expected");
  } catch (e) { record(false, name, `${e.code} ${e.message}`); }
}

updateBad("analyses", analysisId, { $set: { "risk_assessment.level": "Critical" } }, "update: invalid risk level rejected", () => levelNow() === "High Risk");
updateBad("analyses", analysisId, { $set: { "voice_analysis.confidence": Double(3) } }, "update: confidence out of range rejected");
updateBad("analyses", analysisId, { $set: { user_id: ObjectId() } }, "update: adding analyses.user_id rejected");
updateBad("analyses", analysisId, { $unset: { risk_assessment: "" } }, "update: removing a required embedded object rejected");
updateBad("analyses", analysisId, { $push: { "scam_analysis.matched_patterns": { category: "urgency", severity: "critical", matched_text: "now" } } },
  "update: $push of an invalid matched_patterns item rejected",
  () => T.analyses.findOne({ _id: analysisId }).scam_analysis.matched_patterns.length === 1);
updateBad("scam_patterns", patternId, { $addToSet: { keywords: 7 } }, "update: non-string keyword rejected");
updateBad("scam_patterns", patternId, { $set: { severity: "critical" } }, "update: invalid pattern severity rejected");

updateOk("analyses", analysisId, { $set: { "risk_assessment.level": "Suspicious", "risk_assessment.score": Double(55) } },
  "update: valid risk change accepted", () => levelNow() === "Suspicious");
updateOk("analyses", analysisId, { $push: { "scam_analysis.matched_patterns": { category: "urgency", severity: "medium", matched_text: "right away" } } },
  "update: $push of a valid matched_patterns item accepted",
  () => T.analyses.findOne({ _id: analysisId }).scam_analysis.matched_patterns.length === 2);
updateOk("scam_patterns", patternId, { $addToSet: { keywords: "delivery fee" } }, "update: valid keyword added",
  () => T.scam_patterns.findOne({ _id: patternId }).keywords.includes("delivery fee"));

// ====================================================== E. real seeded data ===
section("E. Existing VoxSentinel documents (read-only)");
if (!realExists) {
  print("  skipped: VoxSentinel has no collections (run db/seed/00_setup.js and 01_seed.js first)");
} else {
  const realCounts = {};
  for (const c of VOX_COLLECTIONS) {
    if (!REAL.getCollectionNames().includes(c)) { record(false, `real ${c}: collection missing`); continue; }
    realCounts[c] = REAL.getCollection(c).countDocuments();
    const bad = voxFindNonConforming(REAL, c);
    record(bad.count === 0, `real ${c}: ${realCounts[c]} document(s), ${bad.count} non-conforming`, bad.sample_ids.map(String).join(", "));
  }
  // Copy every real document into the temporary database: the validators are
  // enforced on insert there, so this also proves the stored BSON types pass.
  for (const c of VOX_COLLECTIONS) {
    T.getCollection(c).deleteMany({});
    const docs = REAL.getCollection(c).find().toArray();
    if (docs.length === 0) { record(true, `copy ${c}: nothing to copy`); continue; }
    try {
      T.getCollection(c).insertMany(docs);
      record(T.getCollection(c).countDocuments() === docs.length, `copy ${c}: all ${docs.length} real document(s) accepted by the validator`);
    } catch (e) { record(false, `copy ${c}: real documents rejected`, `${e.code} ${e.message}`.slice(0, 200)); }
  }
}

// ================================================================== cleanup ==
section("Cleanup and safety");
T.dropDatabase();
const stillThere = db.adminCommand({ listDatabases: 1, nameOnly: true }).databases.some((d) => d.name === TEST_DB);
record(!stillThere, "temporary database dropped");
record(snapshot() === realBefore, "real VoxSentinel unchanged (counts and collection options identical before and after)");

// =================================================================== summary ==
print(`\n${passed} passed, ${failed.length} failed.`);
if (failed.length > 0) { failed.forEach((n) => print(`  FAILED: ${n}`)); quit(1); }
print("All validation tests passed.");
quit(0);
