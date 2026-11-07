// Vox Sentinel - Phase 3: projection, sorting, limiting, pagination (read-only)
//
// In PyMongo the same objects are used as:
//   db.analyses.find(filter, projection).sort([("created_at", -1)]).skip(n).limit(n)
// (sort is a list of (field, direction) pairs there; direction 1 / -1 is unchanged.)
//
// "expected" is the result count for the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/03_projection_sort_limit.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected) {
  const docs = Array.isArray(result) ? result : result.toArray();
  const flag = expected === undefined ? "" : docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected}]`;
  print(`\n[${id}] ${title}  =>  ${docs.length} result(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

print("Phase 3 projection / sort / limit queries on database: " + vox.getName());

// ------------------------------------------------------------ projection -----
print("\n------ PROJECTION ------");

// P1 - inclusion projection (_id is included unless excluded).
show("P1", "Include only risk_assessment and created_at",
  vox.analyses.find({}, { risk_assessment: 1, created_at: 1 }).limit(2), 2);

// P2 - exclusion projection on a nested array: hide the bulky word list.
show("P2", "Exclude transcript.words (keeps everything else)",
  vox.analyses.find({ "risk_assessment.level": "Safe" }, { "transcript.words": 0 }), 2);

// P3 - dotted inclusion of nested fields, _id suppressed.
show("P3", "Only voice_analysis.label and risk_assessment.level (no _id)",
  vox.analyses.find({}, { _id: 0, "voice_analysis.label": 1, "risk_assessment.level": 1 }).limit(3), 3);

// P4 - $slice projection returns only the first N array elements.
show("P4", "First 3 transcript words only ($slice)",
  vox.analyses.find({ "transcript.status": "completed" }, { _id: 0, "transcript.words": { $slice: 3 } }).limit(1), 1);

// P5 - projection on submissions: hide technical metadata.
show("P5", "Submissions: file name, duration and source only",
  vox.audio_submissions.find({}, { _id: 0, file_name: 1, duration: 1, source_app: 1 }).limit(3), 3);

// --------------------------------------------------------------- sorting -----
print("\n------ SORTING ------");

// S1 - highest risk scores first.
show("S1", "Sorted by risk_assessment.score descending",
  vox.analyses.find({}, { "risk_assessment.level": 1, "risk_assessment.score": 1 }).sort({ "risk_assessment.score": -1 }), 10);

// S2 - sort by two keys: level, then newest first inside each level.
show("S2", "Sorted by risk_assessment.level asc, then created_at desc",
  vox.analyses.find({}, { "risk_assessment.level": 1, created_at: 1 }).sort({ "risk_assessment.level": 1, created_at: -1 }), 10);

// ---------------------------------------------------------------- limiting ---
print("\n------ LIMITING ------");

// L1 - top 3 riskiest analyses.
show("L1", "Top 3 highest risk scores (sort + limit)",
  vox.analyses.find({}, { "risk_assessment.level": 1, "risk_assessment.score": 1 }).sort({ "risk_assessment.score": -1 }).limit(3), 3);

// L2 - five most recent analyses.
show("L2", "5 most recent analyses",
  vox.analyses.find({}, { audio_id: 1, "risk_assessment.level": 1, created_at: 1 }).sort({ created_at: -1 }).limit(5), 5);

// L3 - filter + sort + limit: 3 most recent High Risk analyses.
show("L3", "3 most recent High Risk analyses",
  vox.analyses.find({ "risk_assessment.level": "High Risk" }, { audio_id: 1, "risk_assessment.score": 1, created_at: 1 })
    .sort({ created_at: -1 }).limit(3), 3);

// L4 - newest submission first.
show("L4", "Most recent submission", vox.audio_submissions.find({}, { file_name: 1, created_at: 1 }).sort({ created_at: -1 }).limit(1), 1);

// ------------------------------------------------------------ pagination -----
print("\n------ PAGINATION (skip + limit) ------");

const pageSize = 3;
for (const page of [1, 2]) {
  show(`G${page}`, `Page ${page} (size ${pageSize}) of analyses, oldest first`,
    vox.analyses.find({}, { "risk_assessment.level": 1, created_at: 1 })
      .sort({ created_at: 1, _id: 1 }) // _id breaks ties so pages are stable
      .skip((page - 1) * pageSize).limit(pageSize), 3);
}

// ----------------------------------------------- counting and distinct -------
print("\n------ COUNT AND DISTINCT ------");

print(`\n[K1] countDocuments High Risk analyses: ${vox.analyses.countDocuments({ "risk_assessment.level": "High Risk" })}  (expected 4)`);
print(`[K2] estimatedDocumentCount of analyses: ${vox.analyses.estimatedDocumentCount()}  (expected 10)`);
show("K3", "distinct risk_assessment.level", vox.analyses.distinct("risk_assessment.level").sort(), 3);
show("K4", "distinct transcript.language", vox.analyses.distinct("transcript.language"), 1);
show("K5", "distinct source_app in audio_submissions", vox.audio_submissions.distinct("source_app").sort(), 3);
