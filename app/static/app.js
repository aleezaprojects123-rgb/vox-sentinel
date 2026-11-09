/* Vox Sentinel - the three screens (Upload, Result, History). Plain JavaScript, no libraries, no network
   access except the API on this same server, so it works offline at the demo.

   Safety rule for this whole file: anything that comes from the server (file names, transcripts, labels,
   messages) is user-controlled, so it is only ever put on the page as text (textContent / text nodes).
   Links are built only from ids that pass the 24-hex check below. */
"use strict";

(function () {
  const ID_PATTERN = /^[0-9a-f]{24}$/;
  const app = document.getElementById("app");
  let navigationToken = 0; // a screen that finished loading late must not overwrite a newer one

  // ------------------------------------------------------------ DOM helpers ----
  // el("p", { class: "x", text: "hello" }, child, child): builds elements; strings become text nodes.
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) {
        if (typeof value === "function") node.addEventListener(key.slice(2), value); // never an attribute string
      } else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of children.flat(Infinity)) {
      if (child === undefined || child === null || child === false) continue;
      node.append(child); // append() turns a plain string into a text node
    }
    return node;
  }

  let idCounter = 0;
  const nextId = (prefix) => `${prefix}-${++idCounter}`;

  function validId(value) {
    return typeof value === "string" && ID_PATTERN.test(value) ? value : null;
  }

  // ------------------------------------------------------------- formatting ----
  function formatDate(iso) {
    if (typeof iso !== "string" || iso.length < 16) return "unknown date";
    return `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`;
  }

  function formatDuration(seconds) {
    if (typeof seconds !== "number" || !isFinite(seconds)) return "unknown";
    if (seconds < 60) return `${seconds.toFixed(1)} s`;
    const minutes = Math.floor(seconds / 60);
    return `${minutes} min ${Math.round(seconds - minutes * 60)} s`;
  }

  function formatSize(bytes) {
    if (typeof bytes !== "number") return "unknown";
    if (bytes < 1024) return `${bytes} bytes`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  const words = (text) => String(text).replace(/_/g, " ");

  function riskClass(level) {
    if (level === "Safe") return "risk-safe";
    if (level === "Suspicious") return "risk-suspicious";
    if (level === "High Risk") return "risk-high";
    return "risk-unknown";
  }

  function riskBadge(level, small) {
    // The level is always written out as text; colour is only a second cue.
    return el("span", { class: `badge ${riskClass(level)}${small ? " small-badge" : ""}`, text: String(level) });
  }

  const isSimulated = (analysis) =>
    !!analysis && !!analysis.risk_assessment &&
    typeof analysis.risk_assessment.explanation === "string" &&
    analysis.risk_assessment.explanation.startsWith("[SIMULATED]");

  // -------------------------------------------------------------- API calls ----
  async function api(path, options) {
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      return { networkError: true, ok: false, status: 0, body: null };
    }
    let body = null;
    try { body = await response.json(); } catch (error) { body = null; }
    return { networkError: false, ok: response.ok, status: response.status, body };
  }

  // The server answers errors as { detail: { error, message, ... } }, { detail: "text" }, or { detail: [ ... ] }.
  function errorInfo(result) {
    const detail = result.body && result.body.detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      return { code: String(detail.error || ""), message: String(detail.message || ""), detail };
    }
    if (typeof detail === "string") return { code: "", message: detail, detail: {} };
    return { code: "", message: "", detail: {} };
  }

  // ---------------------------------------------------------- message boxes ----
  function messageBox(kind, title, text, extra) {
    const box = el("div", { class: `message ${kind}`, role: kind === "error" ? "alert" : "status" },
      el("p", { class: "title", text: title }));
    if (text) box.append(el("p", { text }));
    if (extra) box.append(extra);
    return box;
  }

  function networkMessage() {
    return messageBox("error", "The server could not be reached.",
      "Check that the Vox Sentinel server is running, then try again. Nothing was changed.");
  }

  // Plain-language text for each way the upload can be refused.
  function uploadError(result) {
    if (result.networkError) return networkMessage();
    const info = errorInfo(result);
    const serverText = info.message ? el("p", { class: "small muted", text: `Server message: ${info.message}` }) : null;

    switch (result.status) {
      case 404:
        return messageBox("error", "That user was not found.",
          "The user you chose does not exist (any more). Reload the page and choose a user again. Nothing was uploaded.");
      case 409: {
        const existing = validId(info.detail.existing_submission_id);
        const link = existing
          ? el("p", {}, el("a", { href: `#/result/${existing}`, text: "View the existing submission" }))
          : null;
        return messageBox("warning", "This exact file has already been uploaded.",
          "Nothing new was stored, because an identical recording is already in the system.", link);
      }
      case 413:
        return messageBox("error", "The file is too large.",
          "Please choose a smaller recording (or trim this one). Nothing was uploaded.", serverText);
      case 415:
        return messageBox("error", "That file type is not supported.",
          "Only WAV, MP3, M4A, OGG, OPUS and FLAC recordings can be uploaded. Please choose one of those.");
      case 400:
        return messageBox("error", "The file is empty.", "The file you chose has no content. Please choose a different recording.");
      case 422:
        if (info.code === "unreadable_audio") {
          return messageBox("error", "The file could not be read as audio.",
            "It may be damaged, cut short, or have the wrong file extension (for example an MP3 saved with a .wav name). Please try another file.",
            serverText);
        }
        if (info.code === "audio_metadata_unavailable") {
          return messageBox("error", "The recording's technical details could not be read.",
            "The file looks like audio, but its length, channels or sample rate could not be determined, so it was not stored.", serverText);
        }
        if (info.code === "invalid_file_name") {
          return messageBox("error", "The file has no usable name.", "Please rename the file and try again.");
        }
        return messageBox("error", "Something is missing or not valid in the form.", "Please choose a user and an audio file, then try again.");
      default:
        return messageBox("error", "The upload failed.",
          "The server could not save the recording. Nothing was stored. Please try again.", serverText);
    }
  }

  function analysisError(result) {
    if (result.networkError) {
      return messageBox("error", "Lost the connection to the server.",
        "The analysis may still be running. Wait a minute, then open History to see whether the result was saved. If it was not, try again.");
    }
    const info = errorInfo(result);
    if (result.status === 404) {
      return messageBox("error", "That submission was not found.", "It may have been removed. Go to History and pick another recording.");
    }
    if (result.status === 400) {
      return messageBox("error", "That demo option is not available.",
        "The server is running real analyses, which have no demo scenarios. Reload the page and run the analysis again.");
    }
    if (result.status === 422) {
      return messageBox("error", "The analysis request was not valid.", "Please reload the page and try again.");
    }
    return messageBox("error", "The analysis could not be completed.",
      "Nothing was saved. You can try again. If it keeps failing, tell the person running the demo.",
      info.message ? el("p", { class: "small muted", text: `Details: ${info.message}` }) : null);
  }

  // What the server says about itself (GET /health): "simulated" or "real", and whether the models are loaded already.
  // The answer is read again at every click, so the waiting message matches the moment. A failed request counts as "unknown".
  async function readServerInfo() {
    const result = await api("/health");
    const body = result.body || {};
    const mode = body.analysis_mode === "real" || body.analysis_mode === "simulated" ? body.analysis_mode : "unknown";
    return { mode, modelsReady: body.models_ready === true };
  }

  // ------------------------------------------- "Run analysis" with Demo-only box ----
  const SCENARIO_CHOICES = [
    ["", "Automatic (chosen from the file, the normal behaviour)"],
    ["genuine_harmless", "Genuine voice, harmless content"],
    ["genuine_scam", "Genuine voice, scam content"],
    ["synthetic_harmless", "Synthetic voice, harmless content"],
    ["synthetic_scam", "Synthetic voice, scam content"],
    ["uncertain", "Uncertain voice result"],
  ];

  function analysisRunner(submissionId, buttonText) {
    const selectId = nextId("scenario");
    const select = el("select", { id: selectId, name: "scenario" },
      SCENARIO_CHOICES.map(([value, label]) => el("option", { value, text: label })));
    const demoBox = el("fieldset", { class: "demo-box" },
      el("legend", { text: "Demo only" }),
      el("p", { class: "small", text: "This box exists only for demos and tests. It forces a particular simulated outcome. The real AI will not have it." }),
      el("label", { for: selectId, text: "Simulated outcome" }),
      select);
    const feedback = el("div", { "aria-live": "polite" });
    const button = el("button", { type: "button", class: "primary", text: buttonText });

    // The Demo-only box belongs to the simulation: it is hidden until the server says it is NOT running real analyses.
    demoBox.hidden = true;
    readServerInfo().then((info) => { demoBox.hidden = info.mode === "real"; });

    button.addEventListener("click", async () => {
      button.disabled = true; // one analysis at a time: the button stays off until the answer comes back
      select.disabled = true;
      const info = await readServerInfo();
      const real = info.mode === "real";
      let timer = null;
      if (real) {
        // A real analysis is slow (about 20 s, about a minute the first time while the models load), so say so, and show the time passing.
        const clock = el("p", { class: "small muted", text: "Working for 0 s…" });
        feedback.replaceChildren(messageBox("info", "Analyzing…",
          "This can take about 20 seconds (about a minute the first time). Please keep this page open.", clock));
        const started = Date.now();
        timer = setInterval(() => { clock.textContent = `Working for ${Math.round((Date.now() - started) / 1000)} s…`; }, 1000);
      } else {
        feedback.replaceChildren(messageBox("info", "Running the analysis…", ""));
      }
      const query = !real && select.value ? `?scenario=${encodeURIComponent(select.value)}` : "";
      let result;
      try {
        // No timeout and no abort signal on purpose: a slow analysis must never be cut off by the page.
        result = await api(`/submissions/${submissionId}/analyses${query}`, { method: "POST" });
      } finally {
        if (timer !== null) clearInterval(timer);
      }
      if (result.status === 201 && result.body && validId(result.body._id)) {
        location.hash = `#/result/${submissionId}/${result.body._id}`;
        return;
      }
      button.disabled = false;
      select.disabled = false;
      feedback.replaceChildren(analysisError(result));
    });

    return el("div", {}, demoBox, el("div", { class: "button-row" }, button), feedback);
  }

  // ===================================================================== UPLOAD ====
  async function showUpload(token) {
    app.replaceChildren(
      el("h1", { text: "Upload a recording" }),
      el("p", { class: "lead", text: "Choose who is submitting the recording and pick an audio file (WAV, MP3, M4A, OGG, OPUS or FLAC)." }),
      el("p", { text: "Loading users…" }));

    const users = await api("/users");
    if (token !== navigationToken) return;
    if (!users.ok) {
      const retry = el("button", { type: "button", text: "Try again", onclick: () => showUpload(++navigationToken) });
      app.replaceChildren(el("h1", { text: "Upload a recording" }),
        users.networkError ? networkMessage() : messageBox("error", "The list of users could not be loaded.", "Please try again."), retry);
      return;
    }

    const userSelect = el("select", { id: "upload-user", name: "user_id" },
      el("option", { value: "", text: "Choose a user…" }),
      users.body.items.map((user) => el("option", { value: user._id, text: `${user.name} (${user.email})` })));
    const fileInput = el("input", { type: "file", id: "upload-file", name: "file", accept: ".wav,.mp3,.m4a,.ogg,.opus,.flac,audio/*" });
    const submit = el("button", { type: "submit", class: "primary", text: "Upload" });
    const feedback = el("div", { id: "upload-feedback", "aria-live": "polite" });

    const form = el("form", { novalidate: true, class: "card" },
      el("div", { class: "field" }, el("label", { for: "upload-user", text: "User" }), userSelect),
      el("div", { class: "field" },
        el("label", { for: "upload-file", text: "Audio file" }), fileInput,
        el("p", { class: "hint", text: "The file is checked when you upload it. Very large files are refused." })),
      submit);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!userSelect.value) { feedback.replaceChildren(messageBox("error", "Please choose a user.", "")); return; }
      if (!fileInput.files || fileInput.files.length === 0) { feedback.replaceChildren(messageBox("error", "Please choose an audio file.", "")); return; }

      submit.disabled = true;
      feedback.replaceChildren(messageBox("info", "Uploading…", "Please wait. Large files can take a moment."));
      const data = new FormData();
      data.append("user_id", userSelect.value);
      data.append("file", fileInput.files[0]);
      const result = await api("/submissions", { method: "POST", body: data });
      if (token !== navigationToken) return;
      submit.disabled = false;

      if (result.status === 201 && result.body && validId(result.body._id)) {
        feedback.replaceChildren(uploadSuccess(result.body));
        form.reset();
      } else {
        feedback.replaceChildren(uploadError(result));
      }
    });

    app.replaceChildren(
      el("h1", { text: "Upload a recording" }),
      el("p", { class: "lead", text: "Choose who is submitting the recording and pick an audio file (WAV, MP3, M4A, OGG, OPUS or FLAC)." }),
      form, feedback);
  }

  function uploadSuccess(submission) {
    const facts = el("dl", { class: "facts" },
      el("dt", { text: "File name" }), el("dd", { text: String(submission.file_name) }),
      el("dt", { text: "Length" }), el("dd", { text: formatDuration(submission.duration) }),
      el("dt", { text: "Size" }), el("dd", { text: formatSize(submission.file_size) }),
      el("dt", { text: "Channels" }), el("dd", { text: String(submission.channels) }),
      el("dt", { text: "Sample rate" }), el("dd", { text: `${submission.sample_rate} Hz` }));

    const notes = [];
    if (submission.metadata && submission.metadata.sample_rate_source === "opus_decoder_default") {
      notes.push(el("p", { class: "small muted", text: "Note: for Opus files the sample rate (48000 Hz) is the decoder default, not a value read from the file." }));
    }

    return el("div", { class: "card" },
      el("div", { class: "message success", role: "status" },
        el("p", { class: "title", text: "The recording was uploaded and stored." }),
        el("p", { text: "The next step is to run the analysis." })),
      facts, notes,
      analysisRunner(submission._id, "Run analysis"),
      el("p", { class: "small" }, el("a", { href: `#/result/${submission._id}`, text: "View this recording without analysing it" })));
  }

  // ===================================================================== RESULT ====
  const VOICE_TEXT = {
    likely_genuine: "Likely genuine: the voice sounds like a real person.",
    likely_synthetic: "Likely synthetic: the voice may be AI-generated or manipulated.",
    uncertain: "Uncertain: the system could not decide whether the voice is real or AI-generated.",
  };
  const SCAM_TEXT = {
    none_detected: "No scam language was detected.",
    possible_scam: "Possible scam: some scam language was found.",
    likely_scam: "Likely scam: several scam patterns were found.",
  };

  function section(title, ...content) {
    const headingId = nextId("section");
    return el("section", { class: "card", "aria-labelledby": headingId }, el("h2", { id: headingId, text: title }), content);
  }

  function statusLine(status) {
    return el("p", { class: "muted small", text: `Status: ${status === undefined ? "unknown" : status}` });
  }

  // Says plainly which parts were NOT checked, instead of hiding it in the small print of each section.
  function incompleteNotice(analysis) {
    const missing = [];
    if (!analysis.voice_analysis || analysis.voice_analysis.status !== "completed") missing.push("the voice check");
    if (!analysis.transcript || analysis.transcript.status !== "completed") missing.push("the transcript");
    if (!analysis.scam_analysis || analysis.scam_analysis.status !== "completed") missing.push("the scam check");
    if (missing.length === 0) return null;
    return el("div", { class: "message warning", role: "status" },
      el("p", { class: "title", text: "Not everything was checked." }),
      el("p", { text: `These parts were NOT completed: ${missing.join(", ")}. They are shown below as not checked, and the risk level only uses the parts that did finish.` }));
  }

  function voiceSection(analysis) {
    const voice = analysis.voice_analysis || {};
    const body = [];
    if (voice.status === "completed") {
      body.push(el("p", { class: "big", text: VOICE_TEXT[voice.label] || `Result: ${voice.label}` }));
      body.push(el("p", { class: "estimate", text: "This is an estimate, not proof." }));
      if (typeof voice.confidence === "number") {
        body.push(el("p", { text: `Model score: ${voice.confidence.toFixed(2)} (a likelihood, not a certainty).` }));
      }
      if (voice.model_name) body.push(el("p", { class: "muted", text: `Model: ${voice.model_name}` }));
    } else if (voice.status === "pending") {
      body.push(el("p", { class: "notice", text: "The voice check has not finished yet, so there is no voice result to show." }));
    } else if (voice.status === "failed") {
      body.push(el("p", { class: "message error", text: "The voice check failed. There is no voice result for this recording." }));
    } else {
      body.push(el("p", { class: "notice", text: "The voice check has an unknown status." }));
    }
    return section("Voice analysis", body, statusLine(voice.status));
  }

  function transcriptSection(analysis) {
    const transcript = analysis.transcript || {};
    const body = [];
    if (transcript.status === "completed") {
      if (transcript.text) {
        body.push(el("blockquote", { class: "transcript", text: transcript.text }));
      } else {
        body.push(el("p", { class: "notice", text: "No speech was found in this recording." }));
      }
      const details = [];
      if (transcript.language) details.push(`Language: ${transcript.language}`);
      if (typeof transcript.confidence === "number") details.push(`Transcription confidence: ${transcript.confidence.toFixed(2)}`);
      if (details.length) body.push(el("p", { class: "muted", text: details.join(" · ") }));
    } else if (transcript.status === "pending") {
      body.push(el("p", { class: "notice", text: "The transcript has not been produced yet." }));
    } else if (transcript.status === "failed") {
      body.push(el("p", { class: "message error", text: "The transcript could not be produced for this recording." }));
    } else {
      body.push(el("p", { class: "notice", text: "The transcript has an unknown status." }));
    }
    return section("Transcript", body, statusLine(transcript.status));
  }

  function scamSection(analysis) {
    const scam = analysis.scam_analysis || {};
    const body = [];
    if (scam.status === "completed") {
      body.push(el("p", { class: "big", text: SCAM_TEXT[scam.label] || `Result: ${scam.label}` }));
      const matches = Array.isArray(scam.matched_patterns) ? scam.matched_patterns : [];
      if (matches.length === 0) {
        body.push(el("p", { class: "muted", text: "No scam patterns matched." }));
      } else {
        const rows = matches.map((match) => el("tr", {},
          el("td", { text: words(match.category) }),
          el("td", {}, el("span", { class: `sev sev-${match.severity === "high" || match.severity === "medium" || match.severity === "low" ? match.severity : "low"}`, text: String(match.severity) })),
          el("td", { text: String(match.matched_text) }),
          el("td", { text: typeof match.start_sec === "number" ? `${match.start_sec.toFixed(1)} s` : "not available" })));
        body.push(el("div", { class: "table-wrap" },
          el("table", {},
            el("caption", { class: "muted small", text: "Matched patterns" }),
            el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Category" }), el("th", { scope: "col", text: "Severity" }),
              el("th", { scope: "col", text: "Matched text" }), el("th", { scope: "col", text: "At" }))),
            el("tbody", {}, rows))));
      }
    } else if (scam.status === "pending") {
      body.push(el("p", { class: "notice", text: "The scam check has not finished yet." }));
    } else if (scam.status === "failed") {
      body.push(el("p", { class: "message error", text: "The scam check could not run, so this recording has NOT been checked for scam language. Do not treat it as clean." }));
    } else {
      body.push(el("p", { class: "notice", text: "The scam check has an unknown status." }));
    }
    return section("Scam analysis", body, statusLine(scam.status));
  }

  function riskSection(analysis) {
    const risk = analysis.risk_assessment || {};
    const score = typeof risk.score === "number" ? risk.score : null;
    const scoreRow = score === null ? null : el("div", { class: "score-row" },
      el("span", { text: `Score: ${score} out of 100` }),
      el("progress", { max: "100", value: String(Math.max(0, Math.min(100, score))), "aria-label": `Risk score ${score} out of 100` }));
    return section("Risk assessment",
      el("p", {}, riskBadge(risk.level)),
      scoreRow,
      el("h3", { text: "Why" }), el("p", { text: String(risk.explanation || "No explanation is available.") }),
      el("h3", { text: "What to do" }), el("p", { text: String(risk.recommendation || "No recommendation is available.") }),
      el("p", { class: "muted small", text: "Risk levels and scores are provisional: the final thresholds have not been decided yet." }));
  }

  async function showResult(token, submissionId, analysisId) {
    app.replaceChildren(el("h1", { text: "Result" }), el("p", { text: "Loading…" }));
    const [submission, analyses] = await Promise.all([
      api(`/submissions/${submissionId}`),
      api(`/submissions/${submissionId}/analyses`),
    ]);
    if (token !== navigationToken) return;

    if (submission.networkError || analyses.networkError) { app.replaceChildren(el("h1", { text: "Result" }), networkMessage()); return; }
    if (submission.status === 404) {
      app.replaceChildren(el("h1", { text: "Result" }),
        messageBox("error", "That recording was not found.", "It may have been removed."),
        el("p", {}, el("a", { href: "#/history", text: "Go to History" })));
      return;
    }
    if (!submission.ok || !analyses.ok) {
      app.replaceChildren(el("h1", { text: "Result" }), messageBox("error", "The result could not be loaded.", "Please try again."));
      return;
    }

    const file = submission.body;
    const list = analyses.body.items; // oldest first
    const fileCard = el("div", { class: "card" },
      el("h2", { text: "Recording" }),
      el("dl", { class: "facts" },
        el("dt", { text: "File name" }), el("dd", { text: String(file.file_name) }),
        el("dt", { text: "Uploaded" }), el("dd", { text: formatDate(file.created_at) }),
        el("dt", { text: "Length" }), el("dd", { text: formatDuration(file.duration) })));

    if (list.length === 0) {
      app.replaceChildren(el("h1", { text: "Result" }), fileCard,
        el("div", { class: "card" },
          el("h2", { text: "No analysis yet" }),
          el("p", { text: "This recording has been uploaded but has not been analysed." }),
          analysisRunner(submissionId, "Run analysis")));
      return;
    }

    const chosen = list.find((item) => item._id === analysisId) || list[list.length - 1];
    const parts = [el("h1", { text: "Result" }), fileCard];
    if (isSimulated(chosen)) {
      parts.push(el("div", { class: "sim-banner", role: "note", text: "SIMULATED RESULT - the AI is not connected yet" }));
    }
    const notice = incompleteNotice(chosen);
    if (notice) parts.push(notice); // never push null: replaceChildren would show it as the text "null"
    parts.push(
      el("p", { class: "muted", text: `Analysis made ${formatDate(chosen.created_at)}.` }),
      voiceSection(chosen), transcriptSection(chosen), scamSection(chosen), riskSection(chosen));

    if (list.length > 1) {
      const items = [...list].reverse().map((item) => {
        const id = validId(item._id);
        const level = item.risk_assessment ? item.risk_assessment.level : "unknown";
        const label = `${formatDate(item.created_at)} - ${level}${item._id === chosen._id ? " (shown above)" : ""}`;
        return el("li", {}, id && item._id !== chosen._id ? el("a", { href: `#/result/${submissionId}/${id}`, text: label }) : label);
      });
      parts.push(section("All analyses of this recording", el("ul", { class: "plain" }, items)));
    }

    parts.push(section("Run the analysis again",
      el("p", { class: "muted", text: "Running it again adds a new result. Earlier results are kept." }),
      analysisRunner(submissionId, "Run analysis again")));
    app.replaceChildren(...parts);
  }

  // ==================================================================== HISTORY ====
  async function showHistory(token, userId) {
    app.replaceChildren(el("h1", { text: "History" }), el("p", { text: "Loading users…" }));
    const users = await api("/users");
    if (token !== navigationToken) return;
    if (!users.ok) {
      app.replaceChildren(el("h1", { text: "History" }),
        users.networkError ? networkMessage() : messageBox("error", "The list of users could not be loaded.", "Please try again."));
      return;
    }

    const select = el("select", { id: "history-user", name: "user" },
      el("option", { value: "", text: "Choose a user…" }),
      users.body.items.map((user) => el("option", { value: user._id, text: `${user.name} (${user.email})`, selected: user._id === userId })));
    select.addEventListener("change", () => { location.hash = select.value ? `#/history/${select.value}` : "#/history"; });
    const results = el("div", { "aria-live": "polite" });

    app.replaceChildren(
      el("h1", { text: "History" }),
      el("p", { class: "lead", text: "Pick a user to see their submitted recordings and the risk level of each latest analysis." }),
      el("div", { class: "field" }, el("label", { for: "history-user", text: "User" }), select),
      results);

    if (!userId) return;
    results.replaceChildren(el("p", { text: "Loading recordings…" }));
    const submissions = await api(`/users/${userId}/submissions`);
    if (token !== navigationToken) return;
    if (submissions.status === 404) { results.replaceChildren(messageBox("error", "That user was not found.", "")); return; }
    if (!submissions.ok) { results.replaceChildren(submissions.networkError ? networkMessage() : messageBox("error", "The recordings could not be loaded.", "Please try again.")); return; }

    const items = [...submissions.body.items].reverse(); // newest first
    if (items.length === 0) {
      results.replaceChildren(el("p", { class: "notice", text: "This user has not uploaded any recordings yet." }), el("p", {}, el("a", { href: "#/upload", text: "Upload one" })));
      return;
    }

    // One small set of requests per recording (length and latest analysis), a few at a time.
    const details = [];
    for (let start = 0; start < items.length; start += 6) {
      const batch = items.slice(start, start + 6);
      const loaded = await Promise.all(batch.map(async (item) => {
        const [full, analyses] = await Promise.all([api(`/submissions/${item._id}`), api(`/submissions/${item._id}/analyses`)]);
        return { item, full, analyses };
      }));
      if (token !== navigationToken) return;
      details.push(...loaded);
    }

    const rows = details.map(({ item, full, analyses }) => {
      const id = validId(item._id);
      const list = analyses.ok ? analyses.body.items : null;
      const latest = list && list.length ? list[list.length - 1] : null;
      let riskCell;
      if (list === null) riskCell = el("span", { class: "muted", text: "could not load" });
      else if (!latest) riskCell = el("span", { class: "muted", text: "No analysis yet" });
      else riskCell = el("span", {},
        riskBadge(latest.risk_assessment ? latest.risk_assessment.level : "unknown", true),
        isSimulated(latest) ? el("span", { class: "muted small", text: " simulated" }) : null,
        list.length > 1 ? el("span", { class: "muted small", text: ` (${list.length} analyses)` }) : null);
      return el("tr", {},
        el("td", {}, id ? el("a", { href: `#/result/${id}`, text: String(item.file_name) }) : String(item.file_name)),
        el("td", { class: "nowrap", text: formatDate(item.created_at) }),
        el("td", { class: "nowrap", text: full.ok ? formatDuration(full.body.duration) : "unknown" }),
        el("td", {}, riskCell),
        el("td", { class: "nowrap" }, id ? el("a", { href: `#/result/${id}`, text: "Open result" }) : null));
    });

    results.replaceChildren(el("div", { class: "table-wrap" },
      el("table", {},
        el("caption", { class: "muted small", text: `${items.length} recording${items.length === 1 ? "" : "s"}, newest first` }),
        el("thead", {}, el("tr", {},
          el("th", { scope: "col", text: "File name" }), el("th", { scope: "col", class: "nowrap", text: "Uploaded" }), el("th", { scope: "col", class: "nowrap", text: "Length" }),
          el("th", { scope: "col", text: "Latest risk level" }), el("th", { scope: "col", class: "nowrap", text: "Result" }))),
        el("tbody", {}, rows))));
  }

  // ==================================================================== ROUTING ====
  function route() {
    const token = ++navigationToken;
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    const [screen, first, second] = parts;

    document.getElementById("nav-upload").toggleAttribute("aria-current", screen === undefined || screen === "upload");
    document.getElementById("nav-history").toggleAttribute("aria-current", screen === "history" || screen === "result");
    for (const link of document.querySelectorAll(".site-header nav a")) {
      if (link.hasAttribute("aria-current")) link.setAttribute("aria-current", "page");
    }

    window.scrollTo(0, 0);
    if (screen === "history") return showHistory(token, validId(first));
    if (screen === "result" && validId(first)) return showResult(token, first, validId(second));
    return showUpload(token);
  }

  window.addEventListener("hashchange", route);
  route();
})();
