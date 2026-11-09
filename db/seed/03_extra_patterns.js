// Vox Sentinel - extra scam patterns (OPTIONAL: run only after review by the team, including Aleeza)
//
// Adds NEW documents to the scam_patterns collection so the scam rule engine recognises many more ways scammers phrase things
// than the 8 seed patterns cover: bank and officer impersonation, OTP / PIN / password / access-code / identity-number
// requests, safe-account and advance-fee payments, bitcoin and gift-card payments, arrest / warrant / immigration / legal
// threats, secrecy and family-in-trouble stories, urgency, delivery and refund scams.
//
//   * INSERT ONLY. It never deletes, updates or replaces anything: the 8 seed patterns (_ids a4...01 to a4...08) and any other
//     existing document are left exactly as they are. There is no deleteOne, deleteMany, updateOne, replaceOne or drop here.
//   * SAFE TO RUN TWICE. Every document has a fixed _id (prefix a5, so it can never collide with the seed's a4 ids). A document
//     whose _id already exists is skipped, and so is one whose name already exists under another _id. A second run inserts nothing.
//   * Survives db/seed/01_seed.js: that script only replaces its own a4 documents, so these a5 documents stay.
//   * CHECKED BEFORE ANYTHING IS INSERTED. All documents are first checked against the real scam_patterns validator
//     (db/schemas/validators.js) with a $documents dry run, which writes nothing. If even one fails, nothing is inserted.
//
// How the phrases were chosen: from the common scam types and from general knowledge of how such scams are worded, and tuned
// against the DEV sentences of tests/eval/scam_text_eval.json only. The TEST sentences were not used to choose or tune anything.
//
// How severity works (the engine's weak-phrase rule, app/services/scam_rules.py): a message is flagged only if one match is
// "high", or matches come from two different categories. So:
//   - "high" is for phrases that ask for something or state a threat in a way an honest message almost never does
//     ("tell me your pin", "safe account", "arrest warrant", "pay with bitcoin");
//   - "medium" is for phrases that scammers use but honest messages also use ("your pin", "legal action", "right now"): on
//     their own they do not flag a message, together with a phrase of another category they do.
// The engine also treats is / has been / will be as the same, singular and plural as the same, and allows up to two filler
// words inside a phrase, so keywords are written once, in their plainest form.
//
// Notes on the choices (all of them are the team's to change):
//   - category is an open string in the validator, so "legal_threat" and "secrecy" are allowed. language must be 2 lower-case
//     letters. There is no unique index on scam_patterns (only _id), so several documents may share a category and language.
//   - "don't tell anyone" is NOT repeated here: it is already a keyword of a seed pattern (in the category impersonation).
//
// Run from the repository root:
//   mongosh "mongodb://localhost:27017" --file db/seed/03_extra_patterns.js

load("db/schemas/validators.js"); // only defines VOX_VALIDATORS and friends; changes nothing

const DB_NAME = "VoxSentinel";
const vox = db.getSiblingDB(DB_NAME);

// The list is strict JSON between the two markers, so a tool can read it without running this script.
/* BEGIN_PATTERNS */
const EXTRA_PATTERNS = [
  { "n": 1, "name": "Bank officer self-introduction", "category": "impersonation", "severity": "high", "language": "en",
    "keywords": ["this is the bank officer", "this is your bank officer", "this is the bank manager", "this is your bank manager",
                 "i am a bank officer", "i am your bank manager", "this is the fraud team", "this is the fraud prevention team",
                 "this is the security department", "this is the security team", "this is your bank",
                 "calling from the bank", "calling from the security team", "calling from the security department",
                 "calling from the fraud team", "calling from the fraud department"] },
  { "n": 2, "name": "Account stated as suspended or blocked", "category": "account_security_threat", "severity": "high", "language": "en",
    "keywords": ["account is suspended", "account is blocked", "account is frozen", "account is locked", "account is on hold",
                 "account is disabled", "account is deactivated", "card is suspended", "card is frozen", "frozen your account",
                 "frozen your funds", "locked your account", "blocked your account", "suspended your account",
                 "funds are frozen", "money is frozen", "savings are frozen"] },
  { "n": 3, "name": "PIN, code or security number mentioned", "category": "credential_request", "severity": "medium", "language": "en",
    "keywords": ["pin code", "pin number", "your pin", "atm pin", "card pin", "your cvv", "security code", "authentication code",
                 "access code", "passcode", "six digit code", "6 digit code", "code we sent", "code you received", "code that was sent",
                 "code sent to your phone"] },
  { "n": 4, "name": "Asking for the PIN", "category": "credential_request", "severity": "high", "language": "en",
    "keywords": ["tell me the pin", "tell me your pin code", "give me your pin", "give me the pin", "need your pin", "send me your pin",
                 "read me your pin", "provide your pin", "i need your pin", "we need your pin"] },
  { "n": 5, "name": "Legal action threat", "category": "legal_threat", "severity": "medium", "language": "en",
    "keywords": ["legal action", "face legal action", "legal proceedings", "legal consequences", "legal trouble", "lawsuit against you",
                 "charges against you", "charges will be filed", "criminal charges", "court summons", "you will be prosecuted",
                 "take you to court", "court order"] },
  { "n": 6, "name": "Arrest, warrant and deportation threat", "category": "legal_threat", "severity": "high", "language": "en",
    "keywords": ["arrest warrant", "warrant has been issued", "warrant against you", "you will be arrested", "face arrest", "facing arrest",
                 "avoid being arrested", "avoid getting arrested", "police will come", "police will arrest", "send the police",
                 "send officers to", "officers will come to", "you will be deported", "visa is cancelled", "visa has been revoked",
                 "go to jail", "jail time"] },
  { "n": 7, "name": "Bank staff mentioned", "category": "impersonation", "severity": "medium", "language": "en",
    "keywords": ["bank officer", "bank manager", "bank representative", "bank official", "fraud officer", "bank security",
                 "security department", "fraud team", "from the security team", "from the security department"] },
  { "n": 8, "name": "Suspicious activity and security alerts", "category": "account_security_threat", "severity": "medium", "language": "en",
    "keywords": ["suspicious activity on your account", "suspicious transaction", "unusual activity on your account",
                 "unauthorized transaction", "unauthorized access", "has been hacked", "is compromised", "has been breached",
                 "security breach", "verify your identity", "verify your account", "verify your details"] },
  { "n": 9, "name": "Asking for a one-time code or OTP", "category": "credential_request", "severity": "high", "language": "en",
    "keywords": ["tell me the otp", "tell me your otp", "read me the otp", "read me your otp", "give me the otp", "give me your otp",
                 "share the otp", "send me the otp", "need the otp", "need your otp", "read me the code", "tell me the code",
                 "give me the code", "send me the code", "share the code"] },
  { "n": 10, "name": "Asking for a password", "category": "credential_request", "severity": "high", "language": "en",
    "keywords": ["tell me your password", "give me your password", "need your password", "send me your password", "read me your password",
                 "i need your password", "we need your password"] },
  { "n": 11, "name": "Password or login mentioned", "category": "credential_request", "severity": "medium", "language": "en",
    "keywords": ["your password", "verify your password", "update your password", "your login credentials", "your login details",
                 "your bank login", "your banking login", "your online banking", "username and password", "login and password"] },
  { "n": 12, "name": "Asking for identity or card numbers", "category": "credential_request", "severity": "high", "language": "en",
    "keywords": ["tell me your social security", "give me your social security", "need your social security", "send me your social security",
                 "provide your social security", "tell me your ssn", "give me your ssn", "need your ssn", "tell me your card number",
                 "give me your card number", "need your card number", "read me your card number", "give me your passport",
                 "send me your passport", "need your passport", "send a photo of your passport"] },
  { "n": 13, "name": "Identity or card numbers mentioned", "category": "credential_request", "severity": "medium", "language": "en",
    "keywords": ["social security number", "social security", "your ssn", "tax identification number", "national id number",
                 "passport number", "your passport", "your card number", "full card number", "credit card number", "debit card number",
                 "code on the back", "number on the back of", "date of birth"] },
  { "n": 14, "name": "Move your money to a safe account", "category": "payment_request", "severity": "high", "language": "en",
    "keywords": ["safe account", "secure account", "protected account", "move your money", "move your funds", "move your savings",
                 "transfer your savings", "transfer your funds", "transfer your money", "transfer the money to", "transfer the funds to"] },
  { "n": 15, "name": "Payment demands and overdue charges", "category": "payment_request", "severity": "medium", "language": "en",
    "keywords": ["transfer the money", "transfer the funds", "wire the money", "wire transfer", "wire me", "send the money", "send the funds",
                 "deposit the money", "pay the fine", "pay a fine", "pay the penalty", "pay today", "pay now", "pay immediately",
                 "pay the outstanding", "clear the debt", "settle the debt", "unpaid taxes", "back taxes", "overdue bill",
                 "outstanding balance", "outstanding amount", "customs charge", "customs fee", "pay the customs", "delivery fee",
                 "redelivery fee", "will be cut off", "will be disconnected"] },
  { "n": 16, "name": "Advance-fee and inheritance schemes", "category": "suspicious_financial_request", "severity": "high", "language": "en",
    "keywords": ["help moving funds", "help me move funds", "help me transfer funds", "send your account details",
                 "send me your account details", "a large share", "share of the funds", "unclaimed funds", "unclaimed inheritance",
                 "inheritance fund", "millions of dollars", "beneficiary of the"] },
  { "n": 17, "name": "Small fees asked in advance", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
    "keywords": ["small fee", "registration fee", "release fee", "clearance fee", "advance fee", "upfront fee", "handling fee",
                 "administration fee"] },
  { "n": 18, "name": "Payment in bitcoin or crypto", "category": "suspicious_financial_request", "severity": "high", "language": "en",
    "keywords": ["pay with bitcoin", "pay in bitcoin", "pay using bitcoin", "pay with crypto", "pay in crypto", "bitcoin atm",
                 "send bitcoin", "send me bitcoin", "bitcoin wallet", "crypto wallet", "wallet address", "pay with ethereum", "pay with usdt"] },
  { "n": 19, "name": "Bitcoin or crypto mentioned", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
    "keywords": ["bitcoin", "crypto", "btc", "ethereum", "usdt"] },
  { "n": 20, "name": "Gift card and wire-service payments", "category": "suspicious_financial_request", "severity": "high", "language": "en",
    "keywords": ["gift card code", "gift card number", "scratch the back", "numbers on the back", "codes on the back", "itunes card",
                 "google play card", "steam card", "moneygram", "money gram", "wire service", "prepaid voucher"] },
  { "n": 21, "name": "Prize, lottery and refund offers", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
    "keywords": ["won the lottery", "lottery winner", "you are the winner", "you have been selected", "you have been chosen",
                 "claim your reward", "claim your refund", "claim your winnings", "free holiday", "free vacation", "free cruise",
                 "unclaimed prize", "release your prize", "tax refund", "refund is waiting"] },
  { "n": 22, "name": "Government and authority impersonation", "category": "impersonation", "severity": "high", "language": "en",
    "keywords": ["this is the immigration office", "this is the immigration department", "this is immigration",
                 "from the immigration office", "from the immigration department", "this is the tax authority", "this is the revenue agency",
                 "this is the internal revenue", "from the tax authority", "from the revenue agency", "from the internal revenue",
                 "this is the social security administration", "this is the police department", "this is the sheriff",
                 "calling from the police", "calling from the court", "this is detective", "this is the federal"] },
  { "n": 23, "name": "Keep it secret", "category": "secrecy", "severity": "medium", "language": "en",
    "keywords": ["do not tell anyone", "do not tell anybody", "do not tell mom", "don't tell mom", "do not tell mum", "don't tell dad",
                 "do not tell dad", "do not tell your family", "don't tell your family", "do not tell the bank", "don't tell the bank",
                 "keep this secret", "keep it secret", "keep this between us", "keep this confidential", "not even your family",
                 "do not hang up", "don't hang up", "do not discuss this with anyone", "do not mention this to anyone",
                 "do not speak to anyone"] },
  { "n": 24, "name": "Relative in trouble", "category": "impersonation", "severity": "medium", "language": "en",
    "keywords": ["it's your nephew", "it's your grandson", "it's your granddaughter", "it's your niece", "it's your son", "it's your daughter",
                 "this is your grandson", "this is your nephew", "stuck abroad", "stranded abroad", "my wallet was stolen",
                 "i lost my wallet", "i was arrested", "i had an accident", "i was in an accident", "i am in the hospital"] },
  { "n": 25, "name": "Emergency money for bail or the hospital", "category": "payment_request", "severity": "medium", "language": "en",
    "keywords": ["need money for bail", "money for bail", "bail money", "need money urgently", "need money right now",
                 "need money for the hospital", "need money for the lawyer", "need money for a lawyer"] },
  { "n": 26, "name": "Time pressure", "category": "urgency", "severity": "medium", "language": "en",
    "keywords": ["right now", "extremely urgent", "very urgent", "urgent message", "urgent matter", "today only", "expires tonight",
                 "expires today", "in one hour", "within one hour", "within the hour", "in thirty minutes", "before midnight",
                 "final notice", "last chance", "do not delay", "without delay", "immediate action", "urgently"] },
  { "n": 27, "name": "Investigation threat", "category": "legal_threat", "severity": "medium", "language": "en",
    "keywords": ["under investigation", "ongoing investigation", "criminal investigation", "investigation will"] },
  { "n": 28, "name": "Delivery problem and link scams", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
    "keywords": ["package could not be delivered", "parcel could not be delivered", "delivery failed", "failed delivery", "missed delivery",
                 "click the link", "use the link", "link in the message"] },
  { "n": 29, "name": "Investment promises", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
    "keywords": ["guaranteed returns", "guaranteed profit", "double your money", "risk free investment", "risk free", "high returns",
                 "trading platform"] }
];
/* END_PATTERNS */

// Deterministic _ids: "a5" + the number in hex, zero-padded to 24 characters (the seed uses the prefix "a4").
const oid = (n) => ObjectId("a5" + n.toString(16).padStart(22, "0"));
const docs = EXTRA_PATTERNS.map((p) => ({ _id: oid(p.n), name: p.name, category: p.category, keywords: p.keywords, severity: p.severity, language: p.language }));

print(`Extra scam patterns for database: ${vox.getName()}`);
print(`  scam_patterns before: ${vox.scam_patterns.countDocuments()} document(s)`);

// ---- 1. dry run: validate every document against the real validator (writes nothing)
const invalid = vox.aggregate([{ $documents: docs }, { $match: { $nor: [VOX_VALIDATORS.scam_patterns] } }]).toArray();
if (invalid.length > 0) {
  print(`ABORTED: ${invalid.length} document(s) would be rejected by the scam_patterns validator. Nothing was inserted.`);
  invalid.forEach((d) => print(`  invalid: ${d.name}`));
  quit(1);
}
print(`  validator dry run: all ${docs.length} document(s) pass`);

// ---- 2. insert only what is missing
let inserted = 0;
let skipped = 0;
for (const doc of docs) {
  if (vox.scam_patterns.countDocuments({ _id: doc._id }) > 0) {
    print(`  [exists]   ${doc.name}  (_id ${doc._id})`);
    skipped++;
  } else if (vox.scam_patterns.countDocuments({ name: doc.name }) > 0) {
    print(`  [skipped]  ${doc.name}  (a pattern with this name already exists under another _id)`);
    skipped++;
  } else {
    vox.scam_patterns.insertOne(doc);
    print(`  [inserted] ${doc.name}  (_id ${doc._id}, ${doc.category}, ${doc.severity}, ${doc.keywords.length} keyword(s))`);
    inserted++;
  }
}

print(`\nDone: ${inserted} inserted, ${skipped} already present. scam_patterns now holds ${vox.scam_patterns.countDocuments()} document(s).`);
print("Nothing existing was changed or deleted.");
