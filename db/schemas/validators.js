// Vox Sentinel - Phase 5: JSON Schema validators for the four approved collections
//
// Definitions only, plus two small helpers shared by the apply script and the
// tests (so the tests exercise the same code that is applied to VoxSentinel).
// Loading this file changes nothing: it only defines globals.
//
//   VOX_ENUMS              the allowed values (all PROVISIONAL, kept in one place)
//   VOX_COLLECTIONS        the four approved collection names
//   VOX_VALIDATORS         { collection: { $jsonSchema: ... } }
//   VOX_VALIDATION_OPTIONS { validationLevel, validationAction }
//   voxFindNonConforming(database, collection)
//   voxApplyValidators(database)
//
// Load from the repository root:  load("db/schemas/validators.js")
//
// The structure follows docs/database-design.md exactly: same collections, same
// field names, same embedding/referencing. Rules:
//   - required fields and BSON types are checked;
//   - numbers accept any numeric BSON type (int, long, double, decimal) with
//     range checks, so PyMongo ints and floats both work;
//   - additionalProperties is false for the root and embedded objects, so
//     invented fields are rejected (metadata is deliberately free-form);
//   - optional fields stay optional (transcript.words, transcript.language,
//     transcript.confidence, voice_analysis.confidence, voice_analysis.model_name,
//     matched_patterns[].pattern_id, matched_patterns[].start_sec, metadata);
//   - category, source_app and metadata contents are open by design.
// $jsonSchema cannot express cross-field rules (for example "risk level agrees
// with score"); those remain application logic.

// Everything below runs inside a function so loading the file twice never
// causes "already declared" errors; only the VOX_* names above are global.
(function () {
// ------------------------------------------------------------------ enums ----
// Provisional values from docs/database-design.md. Thresholds and final label
// sets are NOT decided in Phase 5; change them here if they are revised later.
globalThis.VOX_ENUMS = {
  status: ["pending", "completed", "failed"],
  voice_label: ["likely_genuine", "likely_synthetic", "uncertain"],
  scam_label: ["none_detected", "possible_scam", "likely_scam"],
  risk_level: ["Safe", "Suspicious", "High Risk"],
  severity: ["low", "medium", "high"],
};

globalThis.VOX_COLLECTIONS = ["users", "audio_submissions", "analyses", "scam_patterns"];

globalThis.VOX_VALIDATION_OPTIONS = { validationLevel: "strict", validationAction: "error" };

// ---------------------------------------------------------------- building blocks
const E = VOX_ENUMS;
const str = (extra) => Object.assign({ bsonType: "string" }, extra);
const nonEmptyStr = () => str({ minLength: 1 });
const enumOf = (values) => ({ bsonType: "string", enum: values });
const objectId = () => ({ bsonType: "objectId" });
const date = () => ({ bsonType: "date" });
// "number" accepts int, long, double, and decimal.
const num = (min, max, exclusiveMin) => {
  const s = { bsonType: "number" };
  if (min !== undefined) s.minimum = min;
  if (max !== undefined) s.maximum = max;
  if (exclusiveMin) s.exclusiveMinimum = true;
  return s;
};
const wholeNumber = (min) => ({ bsonType: ["int", "long"], minimum: min });
const lang = () => str({ pattern: "^[a-z]{2}$", description: "ISO 639-1 code, lower case" });

// ------------------------------------------------------------------ validators
globalThis.VOX_VALIDATORS = {
  users: { $jsonSchema: {
    bsonType: "object",
    required: ["name", "email", "created_at"],
    additionalProperties: false,
    properties: {
      _id: objectId(),
      name: str({ minLength: 1, maxLength: 100 }),
      email: str({ pattern: "^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$" }),
      created_at: date(),
    },
  } },

  audio_submissions: { $jsonSchema: {
    bsonType: "object",
    required: ["user_id", "audio_url", "file_name", "file_hash", "duration", "file_size",
               "sample_rate", "channels", "source_app", "created_at"],
    additionalProperties: false,
    properties: {
      _id: objectId(),
      user_id: objectId(),
      audio_url: nonEmptyStr(),
      file_name: nonEmptyStr(),
      file_hash: str({ pattern: "^[a-f0-9]{64}$", description: "SHA-256, lower-case hex" }),
      duration: num(0, undefined, true),          // seconds, > 0
      file_size: wholeNumber(1),                  // bytes
      sample_rate: wholeNumber(1),                // Hz
      channels: wholeNumber(1),
      metadata: { bsonType: "object" },           // free-form
      source_app: nonEmptyStr(),
      created_at: date(),
    },
  } },

  analyses: { $jsonSchema: {
    bsonType: "object",
    required: ["audio_id", "voice_analysis", "transcript", "scam_analysis", "risk_assessment", "created_at"],
    additionalProperties: false,
    properties: {
      _id: objectId(),
      audio_id: objectId(),

      // Path 1: voice authenticity
      voice_analysis: {
        bsonType: "object",
        required: ["label", "status"],
        additionalProperties: false,
        properties: {
          label: enumOf(E.voice_label),
          confidence: num(0, 1),
          model_name: nonEmptyStr(),
          status: enumOf(E.status),
        },
      },

      transcript: {
        bsonType: "object",
        required: ["text", "status"],
        additionalProperties: false,
        properties: {
          text: str(),                            // may be empty
          language: lang(),
          confidence: num(0, 1),
          words: {
            bsonType: "array",
            items: {
              bsonType: "object",
              required: ["word", "start_sec", "end_sec"],
              additionalProperties: false,
              properties: {
                word: nonEmptyStr(),
                start_sec: num(0),
                end_sec: num(0),
                confidence: num(0, 1),
              },
            },
          },
          status: enumOf(E.status),
        },
      },

      // Path 2: scam content
      scam_analysis: {
        bsonType: "object",
        required: ["label", "matched_patterns", "status"],
        additionalProperties: false,
        properties: {
          label: enumOf(E.scam_label),
          matched_patterns: {
            bsonType: "array",
            items: {
              bsonType: "object",
              required: ["category", "severity", "matched_text"],
              additionalProperties: false,
              properties: {
                pattern_id: objectId(),           // optional reference to scam_patterns._id
                category: nonEmptyStr(),
                severity: enumOf(E.severity),
                matched_text: nonEmptyStr(),
                start_sec: num(0),
              },
            },
          },
          status: enumOf(E.status),
        },
      },

      // Combined decision, kept separate from the two paths
      risk_assessment: {
        bsonType: "object",
        required: ["level", "score", "explanation", "recommendation"],
        additionalProperties: false,
        properties: {
          level: enumOf(E.risk_level),
          score: num(0, 100),
          explanation: nonEmptyStr(),
          recommendation: nonEmptyStr(),
        },
      },

      created_at: date(),
    },
  } },

  scam_patterns: { $jsonSchema: {
    bsonType: "object",
    required: ["name", "category", "keywords", "severity", "language"],
    additionalProperties: false,
    properties: {
      _id: objectId(),
      name: nonEmptyStr(),
      category: nonEmptyStr(),
      keywords: { bsonType: "array", minItems: 1, uniqueItems: true, items: nonEmptyStr() },
      severity: enumOf(E.severity),
      language: lang(),
    },
  } },
};

// ---------------------------------------------------------------------- helpers
// Documents of one collection that do NOT satisfy its validator (read-only).
globalThis.voxFindNonConforming = function (database, collection) {
  const filter = { $nor: [VOX_VALIDATORS[collection]] };
  const coll = database.getCollection(collection);
  return {
    count: coll.countDocuments(filter),
    sample_ids: coll.find(filter, { _id: 1 }).limit(5).toArray().map((d) => d._id),
  };
};

// Applies the validators to every approved collection of `database`.
//   1. Checks that every existing document already conforms; if any does not,
//      NOTHING is changed and { applied: false, problems } is returned.
//   2. Existing collections get collMod; missing ones are created with the validator.
// Safe to run repeatedly. Never touches documents and never drops anything.
globalThis.voxApplyValidators = function (database, log) {
  log = log || print;
  const existing = database.getCollectionNames();
  const problems = [];

  log("Pre-check: do existing documents conform?");
  for (const name of VOX_COLLECTIONS) {
    if (!existing.includes(name)) { log(`  ${name.padEnd(18)} (collection does not exist yet)`); continue; }
    const r = voxFindNonConforming(database, name);
    const total = database.getCollection(name).countDocuments();
    log(`  ${name.padEnd(18)} ${total} document(s), ${r.count} non-conforming`);
    if (r.count > 0) problems.push({ collection: name, count: r.count, sample_ids: r.sample_ids });
  }
  if (problems.length > 0) {
    log("ABORTED: some documents would violate the validators. Nothing was changed.");
    problems.forEach((p) => log(`  ${p.collection}: ${p.count} document(s), e.g. _id ${p.sample_ids.map(String).join(", ")}`));
    return { applied: false, problems };
  }

  log("Applying validators:");
  for (const name of VOX_COLLECTIONS) {
    const spec = Object.assign({ validator: VOX_VALIDATORS[name] }, VOX_VALIDATION_OPTIONS);
    if (existing.includes(name)) {
      database.runCommand(Object.assign({ collMod: name }, spec));
      log(`  [collMod]  ${name}`);
    } else {
      database.createCollection(name, spec);
      log(`  [created]  ${name} (with validator)`);
    }
  }
  return { applied: true, problems: [] };
};
})();
