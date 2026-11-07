// Vox Sentinel - Phase 5: explain("executionStats") comparison (read-only)
//
// Compares how MongoDB executes representative Phase 3 / Phase 4 queries:
//   1. COLLSCAN  : forced with hint({ $natural: 1 }). This is the "before index" plan,
//                  so no index has to be dropped from the real database.
//   2. PLANNER   : the query exactly as written, with no hint. This is what MongoDB
//                  actually chooses, and shows whether the index is used on its own.
//   3. INDEX     : forced with hint(<index name>). Shows the plan and the work the
//                  index would do, even where the planner prefers a scan.
// The logical query (filter, projection, sort, limit) is identical in all three runs,
// and the script checks that every run returns the same number of documents.
//
// Nothing is written: explain() only reads. On a database that has no indexes yet
// (for example a temporary copy) the INDEX run is reported as "index not present".
//
// Timing: executionTimeMillis is reported as the median of RUNS explains. On the tiny
// Phase 2 dataset it is usually 0-1 ms, so docs/keys examined and the plan stages are
// the meaningful evidence, not the time.
//
// Run:  mongosh "mongodb://localhost:27017" --file db/queries/07_explain_comparison.js

const DB_NAME = "VoxSentinel";
const RUNS = 5;
const vox = db.getSiblingDB(DB_NAME);

// ----------------------------------------------------------------- helpers ----
function planChain(plan) {
  if (!plan) return [];
  if (plan.queryPlan) return planChain(plan.queryPlan); // slot-based engine wraps the classic plan
  const names = [];
  let p = plan;
  while (p) {
    if (p.inputStages) { names.push(`${p.stage}[${p.inputStages.map((s) => planChain(s).join(">")).join(" | ")}]`); break; }
    names.push(p.indexName ? `${p.stage}(${p.indexName})` : p.stage);
    p = p.inputStage;
  }
  return names;
}
function indexesIn(plan) {
  const found = [];
  const walk = (p) => {
    if (!p) return;
    if (p.queryPlan) return walk(p.queryPlan);
    if (p.stage === "IXSCAN" && p.indexName) found.push(p.indexName);
    if (p.inputStage) walk(p.inputStage);
    if (p.inputStages) p.inputStages.forEach(walk);
  };
  walk(plan);
  return found;
}
const median = (a) => { const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; };

function summarise(explainOut, times) {
  const es = explainOut.executionStats;
  const win = explainOut.queryPlanner.winningPlan;
  return {
    plan: planChain(win).join(" > "),
    indexes: indexesIn(win),
    docsExamined: es.totalDocsExamined,
    keysExamined: es.totalKeysExamined,
    returned: es.nReturned,
    ms: median(times),
  };
}

// Runs a find-style query three ways. `build(hint)` returns a cursor for the same logical query.
function compareFind(spec) {
  const coll = vox.getCollection(spec.collection);
  const indexExists = coll.getIndexes().some((i) => i.name === spec.index);
  const variants = [
    ["COLLSCAN ($natural hint)", { $natural: 1 }],
    ["PLANNER (no hint)", undefined],
    [`INDEX (hint ${spec.index})`, indexExists ? spec.index : null],
  ];
  const rows = [];
  for (const [label, hint] of variants) {
    if (hint === null) { rows.push({ label, missing: true }); continue; }
    const times = [];
    let last;
    for (let i = 0; i < RUNS; i++) {
      last = spec.build(coll, hint).explain("executionStats");
      times.push(last.executionStats.executionTimeMillis);
    }
    rows.push(Object.assign({ label }, summarise(last, times)));
  }
  return { spec, rows };
}

const results = [];
function report(r) {
  const { spec, rows } = r;
  print(`\n[${spec.id}] ${spec.title}`);
  print(`    collection: ${spec.collection}   expected index: ${spec.index}   (Phase 3/4 source: ${spec.source})`);
  for (const row of rows) {
    if (row.missing) { print(`    ${row.label.padEnd(44)} index not present in this database`); continue; }
    print(`    ${row.label.padEnd(44)} ${row.plan}`);
    print(`    ${"".padEnd(44)} time ${row.ms} ms | docs examined ${row.docsExamined} | keys examined ${row.keysExamined} | returned ${row.returned}`);
  }
  const planner = rows[1], forced = rows[2];
  const counts = rows.filter((x) => !x.missing).map((x) => x.returned);
  const sameResults = counts.every((c) => c === counts[0]);
  const usedByPlanner = planner.indexes.includes(spec.index);
  const usedByAny = planner.indexes.length > 0;
  print(`    same result count in every run: ${sameResults ? "YES" : "NO (" + counts.join(", ") + ")"}`);
  print(`    expected index used by the planner on its own: ${usedByPlanner ? "YES" : usedByAny ? "NO (planner used " + planner.indexes.join(", ") + ")" : "NO (collection scan)"}`);
  results.push({ id: spec.id, usedByPlanner, usedByAny, sameResults, rows });
}

print(`explain("executionStats") comparison on database: ${vox.getName()}   (median of ${RUNS} runs per variant)`);

// ----------------------------------------------------- look up real values ----
const daniel = vox.users.findOne({ email: "daniel.okafor@example.com" });
const bankCall = vox.audio_submissions.findOne({ file_name: "bank_call_recording.wav" });
const otp = vox.scam_patterns.findOne({ name: "OTP, PIN, or code request" });
if (!daniel || !bankCall || !otp) {
  print("ABORTED: the Phase 2 seed data is not present in this database (run db/seed/01_seed.js).");
  quit(1);
}

// ---------------------------------------------------------------- queries ----
const A_FILTER = { audio_id: bankCall._id };
report(compareFind({
  id: "EX-A", title: "Analyses of one submission, by audio_id", source: "F2, CRUD R2",
  collection: "analyses", index: "analyses_audio_id",
  build: (c, h) => { const q = c.find(A_FILTER); return h === undefined ? q : q.hint(h); },
}));

const B1_FILTER = { "risk_assessment.level": "High Risk" };
report(compareFind({
  id: "EX-B1", title: "3 most recent High Risk analyses (filter + sort + limit)", source: "L3",
  collection: "analyses", index: "analyses_risk_level_created_at",
  build: (c, h) => { const q = c.find(B1_FILTER).sort({ created_at: -1 }).limit(3); return h === undefined ? q : q.hint(h); },
}));

const B2_FILTER = { created_at: { $gte: ISODate("2026-10-01T00:00:00Z") }, "risk_assessment.level": "High Risk" };
report(compareFind({
  id: "EX-B2", title: "High Risk analyses since 2026-10-01 (level + date range, sorted)", source: "F8",
  collection: "analyses", index: "analyses_risk_level_created_at",
  build: (c, h) => { const q = c.find(B2_FILTER).sort({ created_at: 1 }); return h === undefined ? q : q.hint(h); },
}));

const C_FILTER = { user_id: daniel._id };
report(compareFind({
  id: "EX-C", title: "One user's submissions, oldest first (user_id + sort created_at)", source: "F1",
  collection: "audio_submissions", index: "audio_submissions_user_id_created_at",
  build: (c, h) => { const q = c.find(C_FILTER).sort({ created_at: 1 }); return h === undefined ? q : q.hint(h); },
}));

const D_FILTER = { "scam_analysis.matched_patterns.category": "credential_request" };
report(compareFind({
  id: "EX-D", title: "Analyses that matched a scam category (matched_patterns.category)", source: "A1",
  collection: "analyses", index: "analyses_matched_category",
  build: (c, h) => { const q = c.find(D_FILTER); return h === undefined ? q : q.hint(h); },
}));

const E_FILTER = { "scam_analysis.matched_patterns.pattern_id": otp._id };
report(compareFind({
  id: "EX-E", title: "Analyses that matched one master pattern (matched_patterns.pattern_id)", source: "A10",
  collection: "analyses", index: "analyses_matched_pattern_id",
  build: (c, h) => { const q = c.find(E_FILTER); return h === undefined ? q : q.hint(h); },
}));

const F1_FILTER = { "voice_analysis.label": "likely_genuine", "scam_analysis.label": { $in: ["possible_scam", "likely_scam"] } };
report(compareFind({
  id: "EX-F1", title: "Genuine voice with scam content (voice label + scam label)", source: "N6",
  collection: "analyses", index: "analyses_voice_label_scam_label",
  build: (c, h) => { const q = c.find(F1_FILTER); return h === undefined ? q : q.hint(h); },
}));

const F2_FILTER = { "scam_analysis.label": { $in: ["possible_scam", "likely_scam"] } };
report(compareFind({
  id: "EX-F2", title: "Scam label only, no voice label (limitation of the compound index)", source: "AG-V4 $match, F19",
  collection: "analyses", index: "analyses_voice_label_scam_label",
  build: (c, h) => { const q = c.find(F2_FILTER); return h === undefined ? q : q.hint(h); },
}));

const G_FILTER = { email: "daniel.okafor@example.com" };
report(compareFind({
  id: "EX-G", title: "User lookup by email", source: "F1, F18, W4, CRUD R1",
  collection: "users", index: "users_email_unique",
  build: (c, h) => { const q = c.find(G_FILTER); return h === undefined ? q : q.hint(h); },
}));

// ------------------------------------------------ $lookup (aggregation) -------
// A $lookup cannot be hinted per stage, so it is shown as the planner runs it. Its
// "before index" state is only visible on a database that has no analyses_audio_id index
// (for example a temporary copy); on the real database the planner uses the index.
const lookupResult = (() => {
  const pipeline = [
    { $lookup: { from: "analyses", localField: "_id", foreignField: "audio_id", as: "analyses" } },
    { $match: { analyses: { $size: 0 } } },
  ];
  const times = [];
  let out;
  for (let i = 0; i < RUNS; i++) {
    out = vox.audio_submissions.explain("executionStats").aggregate(pipeline);
    times.push(out.stages[0].$cursor.executionStats.executionTimeMillis);
  }
  const cursor = out.stages[0].$cursor;
  const win = cursor.queryPlanner.winningPlan.queryPlan || cursor.queryPlanner.winningPlan;
  const join = win.stage === "EQ_LOOKUP" ? win : null;
  const es = cursor.executionStats;
  print("\n[EX-A2] audio_submissions -> analyses $lookup, submissions with no analysis (aggregation)");
  print("    collection: audio_submissions   expected index: analyses_audio_id   (Phase 3/4 source: W5, AG-U5, AG-ST5)");
  print(`    plan: ${planChain(cursor.queryPlanner.winningPlan).join(" > ")}`);
  print(`    join strategy: ${join ? join.strategy : "n/a"}${join && join.indexName ? ` using ${join.indexName}` : ""}`);
  print(`    time ${median(times)} ms | docs examined ${es.totalDocsExamined} (both collections) | keys examined ${es.totalKeysExamined} | returned ${es.nReturned}`);
  const used = !!(join && join.indexName === "analyses_audio_id");
  print(`    expected index used by the $lookup: ${used ? "YES" : "NO"}`);
  return { strategy: join ? join.strategy : "n/a", index: join && join.indexName, docs: es.totalDocsExamined, keys: es.totalKeysExamined, returned: es.nReturned, ms: median(times), used };
})();

// ---------------------------------------------------------------- summary -----
print("\n================ SUMMARY (find queries) ================");
print("id     | COLLSCAN docs/keys | PLANNER plan                                    docs/keys | INDEX docs/keys | planner used expected index");
for (const r of results.filter((x) => x.rows)) {
  const [c, p, i] = r.rows;
  const dk = (x) => (x.missing ? "n/a" : `${x.docsExamined}/${x.keysExamined}`);
  print(`${r.id.padEnd(6)} | ${dk(c).padEnd(18)} | ${(p.plan || "").padEnd(46)} ${dk(p).padEnd(9)} | ${dk(i).padEnd(15)} | ${r.usedByPlanner ? "yes" : "NO"}`);
}
print(`EX-A2  $lookup: strategy ${lookupResult.strategy}${lookupResult.index ? " (" + lookupResult.index + ")" : ""}, docs examined ${lookupResult.docs}, keys examined ${lookupResult.keys}, expected index used: ${lookupResult.used ? "yes" : "NO"}`);
const bad = results.filter((x) => x.rows && !x.sameResults);
print(bad.length === 0 ? "\nAll variants of every query returned the same number of documents." : `\nRESULT MISMATCH in: ${bad.map((b) => b.id).join(", ")}`);
print("No documents were read for modification: explain() is read-only.");
quit(bad.length === 0 ? 0 : 1);
