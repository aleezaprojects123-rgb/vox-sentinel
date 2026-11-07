// Vox Sentinel - Phase 2: fictional demo seed data
//
// Fills the four approved collections with FICTIONAL data so that later phases
// (CRUD, queries, $lookup, aggregation, validation, indexes, explain()) have
// something realistic to work on. Nothing here is real: names are invented,
// e-mails use the reserved example.com domain, audio files do not exist, file
// hashes are SHA-256 digests of demo labels, and every model name, score, and
// risk level is an illustrative placeholder, not a validated result.
//
// Re-runnable (idempotent): every demo document has a fixed, deterministic
// _id. On each run the script first deletes exactly those demo _ids and then
// re-inserts them, so repeated runs never create duplicates. Documents you
// added yourself (different _ids) are never touched.
//
// Structure follows docs/database-design.md exactly (field names, types,
// embedded objects, references). Raw audio is NOT stored in MongoDB;
// audio_submissions only holds an audio_url reference plus metadata.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/seed/01_seed.js

const DB_NAME = "VoxSentinel";
const vox = db.getSiblingDB(DB_NAME);

// ---------------------------------------------------------------- helpers ---
// Deterministic ObjectIds: 2-hex-digit collection prefix + zero-padded counter.
const oid = (prefix, n) => ObjectId(prefix + n.toString(16).padStart(22, "0"));
const userId = (n) => oid("a1", n);
const audioId = (n) => oid("a2", n);
const analysisId = (n) => oid("a3", n);
const patternId = (n) => oid("a4", n);

const round2 = (x) => Math.round(x * 100) / 100;
const when = (iso) => new Date(iso);
const minutesAfter = (iso, m) => new Date(new Date(iso).getTime() + m * 60000);

// ---------------------------------------------------------------- users -----
// Fields per design: name, email, created_at.
const users = [
  { _id: userId(1), name: "Amina Rahman",  email: "amina.rahman@example.com",  created_at: when("2026-08-12T08:30:00Z") },
  { _id: userId(2), name: "Daniel Okafor", email: "daniel.okafor@example.com", created_at: when("2026-08-14T13:05:00Z") },
  { _id: userId(3), name: "Sofia Marino",  email: "sofia.marino@example.com",  created_at: when("2026-08-20T17:45:00Z") },
  { _id: userId(4), name: "Haruto Tanaka", email: "haruto.tanaka@example.com", created_at: when("2026-09-01T10:10:00Z") },
  { _id: userId(5), name: "Priya Nair",    email: "priya.nair@example.com",    created_at: when("2026-09-03T19:20:00Z") },
];

// ---------------------------------------------------------- scam_patterns ---
// Fields per design: name, category, keywords, severity, language.
const patternDefs = [
  { key: "urgency",      name: "Urgent action demanded",          category: "urgency",                   severity: "medium",
    keywords: ["act now", "immediately", "right away", "last warning", "within 24 hours"] },
  { key: "payment",      name: "Immediate payment request",       category: "payment_request",           severity: "high",
    keywords: ["send money", "transfer the amount", "pay the fee", "wire the payment"] },
  { key: "acct_threat",  name: "Account suspension or compromise threat", category: "account_security_threat", severity: "high",
    keywords: ["account has been compromised", "account will be suspended", "your card is blocked", "unauthorized login"] },
  { key: "bank_imp",     name: "Bank or fraud department impersonation",  category: "impersonation",     severity: "high",
    keywords: ["this is the fraud department", "bank security department", "calling from your bank"] },
  { key: "family_imp",   name: "Family member in trouble",        category: "impersonation",             severity: "medium",
    keywords: ["it's me, I'm in trouble", "I lost my phone", "don't tell anyone"] },
  { key: "credentials",  name: "OTP, PIN, or code request",       category: "credential_request",        severity: "high",
    keywords: ["tell me your PIN", "verification code", "one-time password", "read out the code"] },
  { key: "gift_cards",   name: "Payment by gift card or crypto",  category: "suspicious_financial_request", severity: "high",
    keywords: ["gift cards", "cryptocurrency", "prepaid card", "western union"] },
  { key: "prize_fee",    name: "Prize that requires a fee",       category: "suspicious_financial_request", severity: "medium",
    keywords: ["you have won", "processing fee", "claim your prize"] },
];
const patternByKey = {};
const scam_patterns = patternDefs.map((p, i) => {
  const doc = {
    _id: patternId(i + 1),
    name: p.name,
    category: p.category,
    keywords: p.keywords,
    severity: p.severity,
    language: "en",
  };
  patternByKey[p.key] = doc;
  return doc;
});

// ------------------------------------------------- transcript construction --
// Builds a transcript sub-document with word-level timings (fictional, evenly
// spaced). Returns the object used for analyses.transcript.
function buildTranscript(text) {
  const tokens = text.split(/\s+/).filter(Boolean);
  const words = tokens.map((t, i) => {
    const start = 0.5 + i * 0.42;
    return {
      word: t.replace(/[.,?!"]/g, ""),
      start_sec: Double(round2(start)),
      end_sec: Double(round2(start + 0.36)),
      confidence: Double(round2(0.9 + ((i * 7) % 10) / 100)),
    };
  });
  const avg = words.reduce((s, w) => s + w.confidence, 0) / words.length;
  return {
    transcript: {
      text: text,
      language: "en",
      confidence: Double(round2(avg)),
      words: words,
      status: "completed",
    },
    durationSec: Math.ceil(words[words.length - 1].end_sec + 1.5),
  };
}

// Builds one matched_patterns item (a SNAPSHOT of the master pattern at analysis
// time) for a phrase that really occurs in the transcript text.
function matchItem(patternKey, text, transcript, phrase) {
  const p = patternByKey[patternKey];
  if (!p.keywords.some((k) => k.toLowerCase() === phrase.toLowerCase())) throw new Error(`"${phrase}" is not a keyword of ${patternKey}`);
  const off = text.toLowerCase().indexOf(phrase.toLowerCase());
  if (off === -1) throw new Error(`"${phrase}" not found in transcript text`);
  const wordIndex = text.slice(0, off).split(/\s+/).filter(Boolean).length;
  return {
    pattern_id: p._id,
    category: p.category,
    severity: p.severity,
    matched_text: text.substr(off, phrase.length),
    start_sec: transcript.words[wordIndex].start_sec,
  };
}

// ----------------------------------------------------- audio submissions ----
const SHA256 = [
  "9f9d872c10cff27c904c0fcbf1f9863c941cc4edc814304411bc60b0f526e812",
  "2807ec8179d7c5a99ab62f5801234cedc3f9c5925eb4e89f8926e7136ad8c7ce",
  "2488bd9b67d0fa365cd61634f5f38b9b2b0cda73e7cb06a37f750064877c1cce",
  "71ea75b0f06736cc3b4b56bd513a21c681c006da495fd0551a56e29431070d75",
  "9a6d7ae5ff28bf45d88aa22237d8b2138443462d0823768cb626d0ff238d3270",
  "7138753a5ee04582acf16eb0cf8e11b4f9c69945e3783918b07c229942539090",
  "ecc8006615b3cd888ba9d50b76aeb361ffae8ec4db5a084c0d9916686601a32c",
  "28537d7e7612053f383836278ecc86abb8e45e6b3c10e8b18f42565a84e3794a",
  "e349a94032ed0ca328575f3b2a7a8a3be00ca5ca2de15b77e68988d12967d451",
  "429e80e329c91163ffcd4c94c1efd677df4822a92027cc315bcc324a6696362b",
];

const FORMATS = {
  wav: { codec: "pcm_s16le", bytesPerSec: (sr, ch) => sr * 2 * ch, header: 44 },
  mp3: { codec: "mp3",       bytesPerSec: () => 16000,             header: 0 },
  m4a: { codec: "aac",       bytesPerSec: () => 12000,             header: 0 },
};

// Scenario letters: A genuine+harmless, B genuine+scam, C synthetic+harmless,
// D synthetic+scam, E uncertain/incomplete.
const subDefs = [
  { n: 1,  scenario: "A", user: 1, file: "library_pickup_notice.wav",  app: "web_app",    at: "2026-09-02T09:15:00Z", fmt: "wav", sr: 16000, ch: 1,
    text: "Hi, this is Sam from the community library. Your reserved book is ready for pickup any time this week. Have a great day." },
  { n: 2,  scenario: "A", user: 1, file: "dinner_plans.m4a",           app: "mobile_app", at: "2026-09-09T18:40:00Z", fmt: "m4a", sr: 44100, ch: 1,
    text: "Hey, just confirming dinner at seven on Friday. Let me know if you want me to book a table for four." },
  { n: 3,  scenario: "B", user: 2, file: "bank_call_recording.wav",    app: "web_app",    at: "2026-09-15T11:05:00Z", fmt: "wav", sr: 16000, ch: 1,
    text: "Hello, this is the fraud department of your bank. Your account has been compromised and your card is blocked. Please tell me your PIN so we can fix it right away." },
  { n: 4,  scenario: "B", user: 3, file: "message_from_grandchild.mp3", app: "mobile_app", at: "2026-09-21T20:25:00Z", fmt: "mp3", sr: 22050, ch: 1,
    text: "Hi grandma, it's me, I'm in trouble. I lost my phone and I need you to send money today. Please don't tell anyone." },
  { n: 5,  scenario: "C", user: 4, file: "clinic_reminder_call.wav",   app: "api_client", at: "2026-09-27T08:00:00Z", fmt: "wav", sr: 16000, ch: 1,
    text: "Welcome to Northside Clinic. Your appointment is confirmed for Tuesday at ten thirty. Press one to repeat this message." },
  { n: 6,  scenario: "D", user: 2, file: "prize_winner_voicemail.mp3", app: "mobile_app", at: "2026-10-03T14:50:00Z", fmt: "mp3", sr: 22050, ch: 1,
    text: "Congratulations, you have won a prize. To claim your prize you must pay a processing fee today by buying gift cards and then read out the code." },
  { n: 7,  scenario: "D", user: 3, file: "urgent_security_alert.wav",  app: "web_app",    at: "2026-10-08T07:35:00Z", fmt: "wav", sr: 16000, ch: 1,
    text: "Act now. This is the bank security department. Transfer the amount immediately to protect your funds, then share the verification code." },
  { n: 8,  scenario: "E", user: 5, file: "noisy_street_call.m4a",      app: "mobile_app", at: "2026-10-12T16:20:00Z", fmt: "m4a", sr: 44100, ch: 1,
    text: "Hello? Can you hear me? The line is really bad. I will call you back later." },
  { n: 9,  scenario: "E", user: 4, file: "corrupted_upload.wav",       app: "web_app",    at: "2026-10-16T12:00:00Z", fmt: "wav", sr: 16000, ch: 1,
    text: null, fixedDuration: 18 },
  // Submission 10 deliberately has NO analysis yet (analysis still to be run).
  { n: 10, scenario: "-", user: 1, file: "voicemail_waiting_analysis.mp3", app: "api_client", at: "2026-10-22T09:00:00Z", fmt: "mp3", sr: 22050, ch: 1,
    text: null, fixedDuration: 25 },
];

const transcriptBySub = {}; // submission n -> { transcript, text }
const audio_submissions = subDefs.map((s) => {
  let duration;
  if (s.text) {
    const built = buildTranscript(s.text);
    transcriptBySub[s.n] = { transcript: built.transcript, text: s.text };
    duration = built.durationSec;
  } else {
    duration = s.fixedDuration;
  }
  const f = FORMATS[s.fmt];
  const size = Math.round(duration * f.bytesPerSec(s.sr, s.ch)) + f.header;
  return {
    _id: audioId(s.n),
    user_id: userId(s.user),
    audio_url: `uploads/demo/2026-${s.at.slice(5, 7)}/${s.file}`, // fictional reference; file does not exist
    file_name: s.file,
    file_hash: SHA256[s.n - 1],
    duration: Double(duration),
    file_size: NumberLong(String(size)),
    sample_rate: NumberInt(s.sr),
    channels: NumberInt(s.ch),
    metadata: { original_format: s.fmt, codec: f.codec, is_demo_data: true },
    source_app: s.app,
    created_at: when(s.at),
  };
});

// ---------------------------------------------------------------- analyses --
// voice_analysis and scam_analysis are produced independently of each other;
// risk_assessment is the only component that combines them.
const analysisDefs = [
  // Scenario A: genuine voice + harmless content
  { n: 1, sub: 1,
    voice: ["likely_genuine", 0.94, "demo-voice-detector-v0"], scam: "none_detected", matches: [],
    risk: ["Safe", 8,
      "Voice appears likely genuine and the transcript contains no scam indicators.",
      "No action needed."] },
  { n: 2, sub: 2,
    voice: ["likely_genuine", 0.91, "demo-voice-detector-v0"], scam: "none_detected", matches: [],
    risk: ["Safe", 12,
      "Voice appears likely genuine and no scam patterns were matched in the transcript.",
      "No action needed."] },

  // Scenario B: genuine voice + scam indicators (a genuine voice is not automatically safe)
  { n: 3, sub: 3,
    voice: ["likely_genuine", 0.88, "demo-voice-detector-v0"], scam: "possible_scam",
    matches: [["bank_imp", "this is the fraud department"]],
    risk: ["Suspicious", 55,
      "Voice appears likely genuine, but the transcript matched one impersonation pattern (first analysis, earlier pattern set).",
      "Do not share personal details. Verify the caller by contacting your bank on its official number."] },
  { n: 4, sub: 3, reanalysis: true, at: "2026-10-20T10:00:00Z",
    voice: ["likely_genuine", 0.90, "demo-voice-detector-v1"], scam: "likely_scam",
    matches: [["bank_imp", "this is the fraud department"], ["acct_threat", "account has been compromised"],
              ["credentials", "tell me your PIN"], ["urgency", "right away"]],
    risk: ["High Risk", 82,
      "Voice appears likely genuine, but the transcript matched impersonation, account-threat, credential-request, and urgency patterns. Re-analysis of the same recording with a newer model version and pattern set.",
      "Do not share your PIN or any codes. End the call and contact your bank using the number on your card."] },
  { n: 5, sub: 4,
    voice: ["likely_genuine", 0.83, "demo-voice-detector-v0"], scam: "likely_scam",
    matches: [["family_imp", "it's me, I'm in trouble"], ["family_imp", "I lost my phone"], ["payment", "send money"], ["family_imp", "don't tell anyone"]],
    risk: ["High Risk", 85,
      "Voice appears likely genuine, but the transcript combines a family-emergency story, a request to send money, and a request for secrecy.",
      "Do not send money. Call the family member on a number you already know to confirm."] },

  // Scenario C: synthetic voice + harmless content (synthetic is not automatically a scam)
  { n: 6, sub: 5,
    voice: ["likely_synthetic", 0.92, "demo-voice-detector-v0"], scam: "none_detected", matches: [],
    risk: ["Suspicious", 45,
      "Voice appears likely synthetic, but no scam patterns were matched. An automated reminder system could explain this.",
      "No scam content found. If you were not expecting an automated call, verify the sender."] },

  // Scenario D: synthetic voice + scam indicators
  { n: 7, sub: 6,
    voice: ["likely_synthetic", 0.96, "demo-voice-detector-v0"], scam: "likely_scam",
    matches: [["prize_fee", "you have won"], ["prize_fee", "claim your prize"], ["prize_fee", "processing fee"],
              ["gift_cards", "gift cards"], ["credentials", "read out the code"]],
    risk: ["High Risk", 95,
      "Voice appears likely synthetic and the transcript asks for a fee paid in gift cards plus a code, which are common scam traits.",
      "Do not pay or share any codes. Delete the message and report it."] },
  { n: 8, sub: 7,
    voice: ["likely_synthetic", 0.89, "demo-voice-detector-v0"], scam: "likely_scam",
    matches: [["urgency", "Act now"], ["bank_imp", "bank security department"], ["payment", "Transfer the amount"],
              ["credentials", "verification code"]],
    risk: ["High Risk", 91,
      "Voice appears likely synthetic and the transcript matched urgency, impersonation, payment, and credential-request patterns.",
      "Do not transfer money or share codes. Contact your bank through its official channel."] },

  // Scenario E: uncertain or incomplete analysis
  { n: 9, sub: 8,
    voice: ["uncertain", 0.52, "demo-voice-detector-v0"], scam: "none_detected", matches: [],
    risk: ["Suspicious", 35,
      "Voice result is uncertain, most likely because of heavy background noise. No scam patterns were matched, but the transcript is very short.",
      "Result is inconclusive. Re-record in a quieter place if the content matters."] },
  { n: 10, sub: 9, incomplete: true,
    voice: ["likely_genuine", 0.71, "demo-voice-detector-v0"], scam: "none_detected", matches: [],
    risk: ["Suspicious", 40,
      "The transcript could not be produced, so the scam content check could not run. 'none_detected' here means nothing was checked, not that the recording is clean.",
      "Upload the recording again. Treat the content as unchecked until the analysis succeeds."] },
];

const subByN = {};
audio_submissions.forEach((a, i) => (subByN[subDefs[i].n] = a));

const analyses = analysisDefs.map((a) => {
  const sub = subByN[a.sub];
  const created = a.at ? when(a.at) : minutesAfter(sub.created_at.toISOString(), 1);
  const t = transcriptBySub[a.sub];

  const transcript = t ? t.transcript : { text: "", status: "failed" };
  const matched = a.matches
    .map(([key, phrase]) => matchItem(key, t.text, t.transcript, phrase))
    .sort((x, y) => x.start_sec - y.start_sec);

  return {
    _id: analysisId(a.n),
    audio_id: sub._id,
    voice_analysis: {
      label: a.voice[0],
      confidence: Double(a.voice[1]),
      model_name: a.voice[2],
      status: "completed",
    },
    transcript: transcript,
    scam_analysis: {
      label: a.scam,
      matched_patterns: matched,
      status: a.incomplete ? "failed" : "completed",
    },
    risk_assessment: {
      level: a.risk[0],
      score: Double(a.risk[1]),
      explanation: a.risk[2],
      recommendation: a.risk[3],
    },
    created_at: created,
  };
});

// ------------------------------------------------------------ load (idempotent)
function replaceDemoDocs(collectionName, docs) {
  const coll = vox.getCollection(collectionName);
  const del = coll.deleteMany({ _id: { $in: docs.map((d) => d._id) } });
  const ins = coll.insertMany(docs);
  print(`  ${collectionName.padEnd(18)} replaced ${del.deletedCount} existing demo doc(s), inserted ${Object.keys(ins.insertedIds).length}`);
}

print(`Seeding demo data into database: ${vox.getName()}`);
// Insert parents before children so references always resolve.
replaceDemoDocs("users", users);
replaceDemoDocs("scam_patterns", scam_patterns);
replaceDemoDocs("audio_submissions", audio_submissions);
replaceDemoDocs("analyses", analyses);
print("Seed complete. Run db/seed/02_verify.js to check the result.");
