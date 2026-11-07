// Vox Sentinel - Phase 2: database setup
//
// Selects the VoxSentinel database and makes sure the four approved collections
// exist. Safe to run repeatedly: existing collections and their data are left
// untouched, and nothing is ever dropped.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/seed/00_setup.js

const DB_NAME = "VoxSentinel";
const APPROVED_COLLECTIONS = ["users", "audio_submissions", "analyses", "scam_patterns"];

const vox = db.getSiblingDB(DB_NAME);
print(`Using database: ${vox.getName()}`);

const existing = vox.getCollectionNames();

for (const name of APPROVED_COLLECTIONS) {
  if (existing.includes(name)) {
    print(`  [exists]  ${name}`);
  } else {
    vox.createCollection(name);
    print(`  [created] ${name}`);
  }
}

// Report (never drop) anything that is not part of the approved design.
const unexpected = vox
  .getCollectionNames()
  .filter((n) => !APPROVED_COLLECTIONS.includes(n) && !n.startsWith("system."));

if (unexpected.length > 0) {
  print(`WARNING: unapproved collection(s) found: ${unexpected.join(", ")}`);
  print("         They were NOT modified. Remove them manually if they are not intended.");
} else {
  print("Collections are exactly the four approved ones.");
}
