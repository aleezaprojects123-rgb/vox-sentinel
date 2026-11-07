// Vox Sentinel - Phase 3: array queries (read-only)
//
// Arrays covered:
//   analyses.scam_analysis.matched_patterns   (array of embedded snapshot objects)
//   analyses.transcript.words                 (see 04_nested_queries.js)
//   scam_patterns.keywords                    (array of strings)
//
// The central point of this file: A2 vs A3. With plain dot notation the
// conditions may be satisfied by DIFFERENT array elements; $elemMatch forces
// them to be satisfied by the SAME element.
//
// "expected" is the result count for the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/05_array_queries.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected) {
  const docs = Array.isArray(result) ? result : result.toArray();
  const flag = expected === undefined ? "" : docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected}]`;
  print(`\n[${id}] ${title}  =>  ${docs.length} result(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

const MP = "scam_analysis.matched_patterns";
const view = { audio_id: 1, "scam_analysis.label": 1, "risk_assessment.level": 1 };

print("Phase 3 array queries on database: " + vox.getName());

// ------------------------------------------------ matched_patterns ----------
print("\n------ scam_analysis.matched_patterns ------");

// A1 - match any element's field with dot notation.
show("A1", "Any matched pattern of category credential_request", vox.analyses.find({ [`${MP}.category`]: "credential_request" }, view), 3);

// A2 - dot notation: the two conditions may come from DIFFERENT elements.
show("A2", "category = impersonation AND severity = high  (dot notation - may mix elements)",
  vox.analyses.find({ [`${MP}.category`]: "impersonation", [`${MP}.severity`]: "high" }, view), 4);

// A3 - $elemMatch: both conditions must hold for the SAME element.
show("A3", "category = impersonation AND severity = high  ($elemMatch - same element)",
  vox.analyses.find({ [MP]: { $elemMatch: { category: "impersonation", severity: "high" } } }, view), 3);

// A4 - $elemMatch with a numeric range: early, high-severity match.
show("A4", "A high-severity pattern matched in the first 5 seconds ($elemMatch + $lt)",
  vox.analyses.find({ [MP]: { $elemMatch: { severity: "high", start_sec: { $lt: 5 } } } }, view), 3);

// A5 - array size.
show("A5", "No matched patterns at all ($size: 0)", vox.analyses.find({ [MP]: { $size: 0 } }, view), 5);
show("A6", "Exactly 4 matched patterns ($size: 4)", vox.analyses.find({ [MP]: { $size: 4 } }, view), 3);

// A7 - "at least N elements": test that index N-1 exists.
show("A7", "At least 3 matched patterns (element at index 2 exists)",
  vox.analyses.find({ [`${MP}.2`]: { $exists: true } }, view), 4);

// A8 - $all: array must contain every listed value.
show("A8", "Matched categories include BOTH impersonation and urgency ($all)",
  vox.analyses.find({ [`${MP}.category`]: { $all: ["impersonation", "urgency"] } }, view), 2);

// A9 - $in over an array: at least one of several categories.
show("A9", "Matched any of payment_request / suspicious_financial_request ($in)",
  vox.analyses.find({ [`${MP}.category`]: { $in: ["payment_request", "suspicious_financial_request"] } }, view), 3);

// A10 - reference inside the array: matched_patterns[].pattern_id -> scam_patterns._id.
const otp = vox.scam_patterns.findOne({ name: "OTP, PIN, or code request" });
show("A10", "Analyses that matched one specific master pattern (by pattern_id)",
  vox.analyses.find({ [`${MP}.pattern_id`]: otp._id }, view), 3);

// A11 - positional projection: return only the first matching array element.
show("A11", "Return only the matched element(s) of category urgency (positional $ projection)",
  vox.analyses.find({ [`${MP}.category`]: "urgency" }, { [`${MP}.$`]: 1 }), 2);

// A12 - snapshot text lookup with regex on an array of objects.
show("A12", "Matched text starts with 'tell me' (regex on array element field)",
  vox.analyses.find({ [`${MP}.matched_text`]: /^tell me/i }, { [`${MP}.matched_text`]: 1 }), 1);

// ------------------------------------------------ scam_patterns.keywords -----
print("\n------ scam_patterns.keywords (array of strings) ------");

const pview = { name: 1, category: 1, severity: 1, keywords: 1 };
show("A13", "Patterns containing the keyword 'gift cards'", vox.scam_patterns.find({ keywords: "gift cards" }, pview), 1);
show("A14", "Patterns containing BOTH 'processing fee' and 'you have won' ($all)",
  vox.scam_patterns.find({ keywords: { $all: ["processing fee", "you have won"] } }, pview), 1);
show("A15", "Patterns with a keyword starting with 'tell' (regex)", vox.scam_patterns.find({ keywords: /^tell/ }, pview), 1);
show("A16", "Patterns with exactly 3 keywords ($size)", vox.scam_patterns.find({ keywords: { $size: 3 } }, pview).sort({ name: 1 }), 3);
show("A17", "Patterns with at least one keyword of 'immediately' or 'act now' ($in)",
  vox.scam_patterns.find({ keywords: { $in: ["immediately", "act now"] } }, pview), 1);
show("A18", "High-severity impersonation patterns ($and on plain fields)",
  vox.scam_patterns.find({ category: "impersonation", severity: "high" }, pview), 1);
