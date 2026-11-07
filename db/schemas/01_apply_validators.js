// Vox Sentinel - Phase 5: apply JSON Schema validators to VoxSentinel
//
// 1. Checks that every EXISTING document in the four collections already
//    satisfies its validator (read-only).
// 2. Only if all of them do, applies the validators with collMod (or creates a
//    missing collection with its validator).
// No document is modified or deleted, and nothing is dropped. If any document
// would fail, the script stops without changing anything. Safe to run again.
//
// Run from the repository root (the load() path is relative to it):
//   mongosh "mongodb://localhost:27017" --file db/schemas/01_apply_validators.js

load("db/schemas/validators.js");

const DB_NAME = "VoxSentinel";
const vox = db.getSiblingDB(DB_NAME);

print(`Applying validators to database: ${vox.getName()}`);
const result = voxApplyValidators(vox);

if (result.applied) {
  print("\nResulting collection options:");
  for (const info of vox.getCollectionInfos({ name: { $in: VOX_COLLECTIONS } }).sort((a, b) => a.name.localeCompare(b.name))) {
    const o = info.options || {};
    print(`  ${info.name.padEnd(18)} validationLevel=${o.validationLevel} validationAction=${o.validationAction} ` +
          `validator=${o.validator ? "present" : "MISSING"}`);
  }
  print("\nDone. Run tests/01_validation_tests.js to exercise the validators on a temporary database.");
} else {
  print("\nValidators were NOT applied.");
  quit(1);
}
