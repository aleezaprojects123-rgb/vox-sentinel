// Vox Sentinel - Phase 3: nested-field queries (read-only)
//
// Queries into the embedded objects of analyses (voice_analysis, transcript,
// scam_analysis, risk_assessment) and audio_submissions.metadata using dot
// notation. Dotted field names are plain strings, so the filters work
// unchanged in PyMongo, e.g. {"voice_analysis.label": "likely_synthetic"}.
//
// Several queries deliberately combine voice_analysis and scam_analysis to show
// that the two analysis paths are independent: a genuine voice can still carry
// scam content, and a synthetic voice is not automatically a scam.
//
// "expected" is the result count for the unmodified Phase 2 seed data.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/04_nested_queries.js

const vox = db.getSiblingDB("VoxSentinel");

function show(id, title, result, expected) {
  const docs = Array.isArray(result) ? result : result.toArray();
  const flag = expected === undefined ? "" : docs.length === expected ? "  [OK]" : `  [MISMATCH: expected ${expected}]`;
  print(`\n[${id}] ${title}  =>  ${docs.length} result(s)${flag}`);
  docs.forEach((d) => print("  " + JSON.stringify(d)));
  return docs;
}

const view = { audio_id: 1, "voice_analysis.label": 1, "voice_analysis.confidence": 1, "scam_analysis.label": 1, "risk_assessment.level": 1 };

print("Phase 3 nested-field queries on database: " + vox.getName());

// --------------------------------------------------------- voice_analysis ----
print("\n------ voice_analysis ------");

show("N1", "Voice labelled likely_synthetic", vox.analyses.find({ "voice_analysis.label": "likely_synthetic" }, view), 3);
show("N2", "Voice model score >= 0.9 (any label)", vox.analyses.find({ "voice_analysis.confidence": { $gte: 0.9 } }, view), 5);
show("N3", "Synthetic AND score >= 0.9",
  vox.analyses.find({ "voice_analysis.label": "likely_synthetic", "voice_analysis.confidence": { $gte: 0.9 } }, view), 2);
show("N4", "Uncertain voice results", vox.analyses.find({ "voice_analysis.label": "uncertain" }, view), 1);
show("N5", "Results from model version v1 (regex on model_name)", vox.analyses.find({ "voice_analysis.model_name": /v1$/ }, view), 1);

// --------------------------------------------------------- independence ------
print("\n------ voice_analysis vs scam_analysis (independent paths) ------");

show("N6", "GENUINE voice but scam content found",
  vox.analyses.find({ "voice_analysis.label": "likely_genuine", "scam_analysis.label": { $in: ["possible_scam", "likely_scam"] } }, view), 3);
show("N7", "SYNTHETIC voice but no scam content",
  vox.analyses.find({ "voice_analysis.label": "likely_synthetic", "scam_analysis.label": "none_detected" }, view), 1);
show("N8", "Synthetic voice AND likely scam",
  vox.analyses.find({ "voice_analysis.label": "likely_synthetic", "scam_analysis.label": "likely_scam" }, view), 2);

// --------------------------------------------------------- risk_assessment ---
print("\n------ risk_assessment ------");

show("N9", "Score in range 40 <= score < 80",
  vox.analyses.find({ "risk_assessment.score": { $gte: 40, $lt: 80 } }, { "risk_assessment.level": 1, "risk_assessment.score": 1 })
    .sort({ "risk_assessment.score": 1 }), 3);
show("N10", "Recommendation text mentions the bank (case-insensitive regex)",
  vox.analyses.find({ "risk_assessment.recommendation": /bank/i }, { "risk_assessment.level": 1, "risk_assessment.recommendation": 1 }), 3);
show("N11", "Explanation says the check could not run (text search by regex)",
  vox.analyses.find({ "risk_assessment.explanation": /could not be produced/ }, { "risk_assessment.level": 1, "risk_assessment.explanation": 1 }), 1);

// --------------------------------------------------------------- transcript --
print("\n------ transcript ------");

show("N12", "Transcript text contains 'bank' (regex, case-insensitive)",
  vox.analyses.find({ "transcript.text": /bank/i }, { "transcript.text": 1, "risk_assessment.level": 1 }), 3);
show("N13", "First transcript word is 'Hello' (array index in a dotted path)",
  vox.analyses.find({ "transcript.words.0.word": "Hello" }, { "transcript.text": 1 }), 3);
show("N14", "Transcript contains the word PIN with confidence >= 0.9 ($elemMatch on transcript.words)",
  vox.analyses.find({ "transcript.words": { $elemMatch: { word: "PIN", confidence: { $gte: 0.9 } } } }, { audio_id: 1, "transcript.text": 1 }), 2);

// -------------------------------------------- missing fields and BSON types ---
print("\n------ missing fields and types ------");

show("N15", "Analyses with no transcript.confidence ($exists: false)",
  vox.analyses.find({ "transcript.confidence": { $exists: false } }, { "transcript.status": 1, "risk_assessment.level": 1 }), 1);
show("N16", "voice_analysis.confidence stored as double ($type)",
  vox.analyses.find({ "voice_analysis.confidence": { $type: "double" } }, { _id: 1 }), 10);

// --------------------------------------------------- audio_submissions.metadata
print("\n------ audio_submissions.metadata (embedded object) ------");

show("N17", "Submissions stored as mp3 (metadata.original_format)",
  vox.audio_submissions.find({ "metadata.original_format": "mp3" }, { file_name: 1, "metadata.codec": 1 }).sort({ file_name: 1 }), 3);
show("N18", "Submissions flagged as demo data (metadata.is_demo_data)",
  vox.audio_submissions.find({ "metadata.is_demo_data": true }, { file_name: 1 }), 10);
show("N19", "Submissions longer than 12 s and sampled at 16 kHz",
  vox.audio_submissions.find({ duration: { $gt: 12 }, sample_rate: 16000 }, { file_name: 1, duration: 1, sample_rate: 1 }).sort({ duration: -1 }), 2);
