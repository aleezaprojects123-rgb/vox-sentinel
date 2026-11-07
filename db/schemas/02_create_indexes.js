// Vox Sentinel - Phase 5: indexes
//
// Creates the indexes justified by the actual Phase 3 queries (db/queries) and
// Phase 4 aggregation pipelines (db/aggregations). The reasoning for each index,
// and for every candidate that was rejected or deferred, is in
// docs/validation-index-performance.md.
//
// Safe to run repeatedly:
//   - an index that already exists with the same key (and uniqueness) is left alone;
//   - an index that exists under the same name or key but with a DIFFERENT definition
//     is reported as a conflict and nothing is dropped or changed;
//   - collections and documents are never modified or dropped.
// The unique email index is only created if no duplicate emails exist.
//
// The _id index exists automatically and is not listed here.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/schemas/02_create_indexes.js
// Exit code is 0 when every index is present and correct, 1 otherwise.

const DB_NAME = "VoxSentinel";
const vox = db.getSiblingDB(DB_NAME);

const INDEXES = [
  // users: user lookup by email (Phase 3 F1, F18, W4; Phase 4 pipelines that $match an email).
  { collection: "users", name: "users_email_unique",
    key: { email: 1 }, unique: true, kind: "single-field, unique" },

  // audio_submissions: a user's submissions in time order (F1), and the foreign-field
  // side of every users -> audio_submissions $lookup (W4, AG-U2). The user_id prefix
  // also serves equality lookups on user_id alone, so no separate user_id index.
  { collection: "audio_submissions", name: "audio_submissions_user_id_created_at",
    key: { user_id: 1, created_at: -1 }, kind: "compound" },

  // analyses: the foreign-field side of every audio_submissions -> analyses $lookup
  // (W4-W6, W8, AG-U2, AG-U5, AG-ST5, AG-X3, AG-X5) and the $in lookup in F2/F18.
  { collection: "analyses", name: "analyses_audio_id",
    key: { audio_id: 1 }, kind: "single-field" },

  // analyses: risk-level filters, optionally with a time range or newest-first sort
  // (F8, F14-F17, L3, AG-U7). Equality on level first, then created_at for range/sort.
  { collection: "analyses", name: "analyses_risk_level_created_at",
    key: { "risk_assessment.level": 1, created_at: -1 }, kind: "compound" },

  // analyses: scam-category lookups on the matched_patterns array (A1, A8, A9; A3 uses
  // the same path). matched_patterns is an array, so this is a multikey index.
  { collection: "analyses", name: "analyses_matched_category",
    key: { "scam_analysis.matched_patterns.category": 1 }, kind: "single-field, multikey" },

  // analyses: which analyses matched a given master pattern (A10) and the $lookup from
  // scam_patterns into analyses on this path (AG-S7). Multikey (array path).
  { collection: "analyses", name: "analyses_matched_pattern_id",
    key: { "scam_analysis.matched_patterns.pattern_id": 1 }, kind: "single-field, multikey" },

  // analyses: voice label alone or voice label + scam label (N1, N4, N6, N7, N8, AG-V5).
  // Both fields are scalars, so this is an ordinary compound index. It does not serve
  // queries that filter only on scam_analysis.label (F19, AG-V4): see the doc.
  { collection: "analyses", name: "analyses_voice_label_scam_label",
    key: { "voice_analysis.label": 1, "scam_analysis.label": 1 }, kind: "compound" },
];

const APPROVED = ["users", "audio_submissions", "analyses", "scam_patterns"];
const sameKey = (a, b) => JSON.stringify(a) === JSON.stringify(b);

print(`Creating indexes in database: ${vox.getName()}`);

// -- preconditions ----------------------------------------------------------------
const existing = vox.getCollectionNames();
const missing = [...new Set(INDEXES.map((i) => i.collection))].filter((c) => !existing.includes(c));
if (missing.length > 0) {
  print(`ABORTED: missing collection(s): ${missing.join(", ")}. Run db/seed/00_setup.js first. Nothing was changed.`);
  quit(1);
}
const unexpected = existing.filter((n) => !APPROVED.includes(n) && !n.startsWith("system."));
if (unexpected.length > 0) print(`WARNING: unapproved collection(s) present (not touched): ${unexpected.join(", ")}`);

const dupEmails = vox.users.aggregate([
  { $group: { _id: "$email", n: { $sum: 1 } } },
  { $match: { n: { $gt: 1 } } },
]).toArray();
if (dupEmails.length > 0) {
  print(`ABORTED: duplicate email(s) in users, so a unique index cannot be built: ${dupEmails.map((d) => d._id).join(", ")}`);
  quit(1);
}

// -- create ------------------------------------------------------------------------
let created = 0, present = 0, conflicts = 0;
for (const spec of INDEXES) {
  const coll = vox.getCollection(spec.collection);
  const current = coll.getIndexes();
  const label = `${spec.collection}.${spec.name}`;

  const sameName = current.find((i) => i.name === spec.name);
  const sameKeyIdx = current.find((i) => sameKey(i.key, spec.key));
  const found = sameName || sameKeyIdx;

  if (found) {
    const identical = sameKey(found.key, spec.key) && (found.unique === true) === (spec.unique === true);
    if (identical) {
      print(`  [exists]    ${label}${found.name !== spec.name ? ` (present as "${found.name}")` : ""}`);
      present++;
    } else {
      print(`  [CONFLICT]  ${label}: an index "${found.name}" exists with a different definition ` +
            `(key ${JSON.stringify(found.key)}, unique=${found.unique === true}). Not changed.`);
      conflicts++;
    }
    continue;
  }

  const options = { name: spec.name };
  if (spec.unique) options.unique = true;
  coll.createIndex(spec.key, options);
  print(`  [created]   ${label}  ${JSON.stringify(spec.key)}${spec.unique ? " unique" : ""}  (${spec.kind})`);
  created++;
}

// -- report ------------------------------------------------------------------------
print("\nIndexes now present:");
for (const c of APPROVED) {
  for (const i of vox.getCollection(c).getIndexes()) {
    print(`  ${c.padEnd(18)} ${i.name.padEnd(40)} ${JSON.stringify(i.key)}${i.unique ? " unique" : ""}`);
  }
}
print(`\n${created} created, ${present} already present, ${conflicts} conflict(s).`);
if (conflicts > 0) { print("Resolve the conflict(s) manually; the script never drops indexes."); quit(1); }
