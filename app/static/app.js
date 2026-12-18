/* ==========================================================================
   Vox Sentinel - the seven screens. All data comes from the server (MongoDB).
   ========================================================================== */

/* --------------------------------------------------------------------------
   1. SAMPLE DATA (Replace this single block with real API calls later)
      Mirrors normalized database tables: users, scamPatterns, analyses.
   -------------------------------------------------------------------------- */

/* --------------------------------------------------------------------------
   2. Application State & Constants
   -------------------------------------------------------------------------- */

const ALLOWED_EXTENSIONS = ["wav", "mp3", "m4a", "ogg", "opus", "flac"];
const MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024; // 25 MB
const SEARCH_PAGE_SIZE = 5;
const PATTERNS_PAGE_SIZE = 4;
const USERS_PAGE_SIZE = 5;

const LANGUAGE_NAMES = {
  en: "English",
  es: "Spanish",
  fr: "French",
  de: "German",
  ur: "Urdu",
  ar: "Arabic",
  hi: "Hindi",
  zh: "Chinese",
  pt: "Portuguese",
};

const state = {
  users: [],
  records: new Map(), // analysis id -> record, for the ones on screen
  seq: {},
  scamPatterns: [],
  patternOptions: { languages: [], categories: [] },
  selectedUploadFile: null, // { file, fileName, fileSizeBytes }
  audioObjectUrl: null,
  isAnalyzing: false,
  selectedHistoryUserId: "",
  historyRiskFilter: "",
  historySearchQuery: "",
  historySort: "newest",
  historyVisibleCount: 3,
  historyTotal: 0,
  currentResultId: "",
  searchFilters: {
    riskLevel: "",
    voiceLabel: "",
    category: "",
    dateFrom: "",
    dateTo: "",
  },
  searchSort: "newest",
  searchError: "",
  searchLoading: false,
  searchPage: 1,
  patternFilters: {
    language: "",
    category: "",
    severity: "",
    query: "",
  },
  patternsPage: 1,
  patternDraftKeywords: [],
  userSearchQuery: "",
  usersSort: "name_asc",
  usersPage: 1,
  usersLoading: false,
  usersError: "",
  pendingDeletePatternId: null,
};

/* --------------------------------------------------------------------------
   3. Utility & Formatting Helpers
   -------------------------------------------------------------------------- */

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function escapeRegex(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The server cannot be reached. Check that the app is still running.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && body.detail;
    const message = (detail && detail.message) || (typeof detail === "string" ? detail : "") || `Request failed (${response.status}).`;
    const error = new Error(message);
    error.status = response.status;
    error.detail = detail;
    throw error;
  }
  return body;
}

function sendJson(path, method, data) {
  return api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
}

/* Only the newest request of a screen may draw it: an older, slower answer is ignored. */
function nextSeq(name) {
  state.seq[name] = (state.seq[name] || 0) + 1;
  const mine = state.seq[name];
  return () => state.seq[name] === mine;
}

function remember(records) {
  records.forEach((r) => state.records.set(r.id, r));
  return records;
}

async function loadUsers() {
  state.users = (await api("/ui/users")).items;
}

/* Bar sizes are set from script, because the page's security policy blocks style="" attributes. */
function applySizes(root) {
  root.querySelectorAll("[data-h]").forEach((el) => { el.style.height = `${el.dataset.h}%`; });
  root.querySelectorAll("[data-w]").forEach((el) => { el.style.width = `${el.dataset.w}%`; });
}

function getUserById(userId) {
  return state.users.find((u) => u.id === userId) || null;
}

function getAnalysisById(analysisId) {
  return state.records.get(analysisId) || null;
}

function formatDuration(totalSeconds) {
  const secs = Math.max(0, Math.round(totalSeconds || 0));
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(isoDate) {
  if (!isoDate) return "—";
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  const dateObj = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  if (Number.isNaN(dateObj.getTime())) return isoDate;
  return dateObj.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function formatMonthLabel(ym) {
  const [year, month] = ym.split("-");
  const dateObj = new Date(Number(year), Number(month) - 1, 1);
  return dateObj.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}

function getLanguageDisplay(code) {
  const clean = (code || "en").toLowerCase();
  const label = LANGUAGE_NAMES[clean];
  return label ? `${label} (${clean})` : clean.toUpperCase();
}

function getTodayIso() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function getRiskClass(riskLevel) {
  if (riskLevel === "Safe") return "safe";
  if (riskLevel === "Suspicious") return "suspicious";
  return "high";
}

function getRiskIconSvg(riskLevel) {
  if (riskLevel === "Safe") {
    return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6L9 17l-5-5"/></svg>`;
  }
  if (riskLevel === "Suspicious") {
    return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/></svg>`;
  }
  return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M15 9l-6 6M9 9l6 6"/></svg>`;
}

function renderRiskBadge(riskLevel) {
  const cls = getRiskClass(riskLevel);
  return `<span class="risk-label risk-${cls}">${getRiskIconSvg(riskLevel)}<span>${escapeHtml(riskLevel)}</span></span>`;
}

function renderSeverityLabel(severity) {
  const norm = (severity || "low").toLowerCase();
  const label = norm.charAt(0).toUpperCase() + norm.slice(1);
  return `<span class="severity-label severity-${escapeHtml(norm)}">${escapeHtml(label)}</span>`;
}

function getAvatarIndex(name) {
  let sum = 0;
  const s = String(name || "U");
  for (let i = 0; i < s.length; i += 1) {
    sum += s.charCodeAt(i);
  }
  return sum % 6;
}

function getInitials(name) {
  const parts = String(name || "U").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function renderUserCell(name) {
  const label = name || "Unknown";
  return `<span class="user-cell"><span class="avatar avatar-${getAvatarIndex(label)}" aria-hidden="true">${escapeHtml(getInitials(label))}</span><span class="cell-primary">${escapeHtml(label)}</span></span>`;
}

function showToast(message, type = "info") {
  const region = document.getElementById("toast-region");
  const el = document.createElement("div");
  el.className = `toast ${type === "success" ? "toast-success" : type === "error" ? "toast-error" : ""}`;
  el.textContent = message;
  region.appendChild(el);
  window.setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    window.setTimeout(() => el.remove(), 220);
  }, 3000);
}

/* --------------------------------------------------------------------------
   4. Navigation & Responsive Sidebar
   -------------------------------------------------------------------------- */

const ROUTE_META = {
  upload: { section: "User", title: "Upload", viewId: "view-upload" },
  result: { section: "User", title: "Result", viewId: "view-result" },
  history: { section: "User", title: "My History", viewId: "view-history" },
  dashboard: { section: "Admin", title: "Dashboard", viewId: "view-dashboard" },
  search: { section: "Admin", title: "Search", viewId: "view-search" },
  patterns: { section: "Admin", title: "Scam Patterns", viewId: "view-patterns" },
  users: { section: "Admin", title: "Users", viewId: "view-users" },
};

function parseHashRoute() {
  const raw = window.location.hash.replace(/^#\/?/, "").trim();
  if (!raw) return { route: "upload", param: null };
  const parts = raw.split("/");
  const route = parts[0] || "upload";
  const param = parts[1] ? decodeURIComponent(parts.slice(1).join("/")) : null;
  if (!ROUTE_META[route]) return { route: "upload", param: null };
  return { route, param };
}

function closeMobileSidebar() {
  document.getElementById("sidebar").classList.remove("is-open");
  document.getElementById("sidebar-backdrop").hidden = true;
  document.getElementById("menu-toggle-btn").setAttribute("aria-expanded", "false");
}

function openMobileSidebar() {
  document.getElementById("sidebar").classList.add("is-open");
  document.getElementById("sidebar-backdrop").hidden = false;
  document.getElementById("menu-toggle-btn").setAttribute("aria-expanded", "true");
}

async function handleRouteChange() {
  const { route, param } = parseHashRoute();
  const meta = ROUTE_META[route];

  // Toggle visible view section
  document.querySelectorAll(".view-section").forEach((section) => {
    section.hidden = section.id !== meta.viewId;
  });

  // Update active nav item
  document.querySelectorAll(".nav-link").forEach((link) => {
    const isActive = link.dataset.route === route;
    link.classList.toggle("is-active", isActive);
    if (isActive) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });

  // Update breadcrumb
  document.getElementById("crumb-section").textContent = meta.section;
  document.getElementById("crumb-page").textContent = meta.title;
  document.title = `${meta.title} — Vox Sentinel`;

  closeMobileSidebar();

  // Route-specific render
  window.scrollTo({ top: 0, behavior: "instant" });
  if (route === "upload" || route === "history") {
    try {
      await loadUsers();
    } catch (error) {
      showToast(error.message, "error");
      return;
    }
  }

  if (route === "upload") {
    populateUserDropdowns();
    if (param && getUserById(param)) {
      document.getElementById("upload-user-select").value = param;
    }
  } else if (route === "result") {
    const targetId = param || state.currentResultId || "";
    renderResultView(targetId);
  } else if (route === "history") {
    populateUserDropdowns();
    if (param && getUserById(param)) {
      state.selectedHistoryUserId = param;
    }
    const sel = document.getElementById("history-user-select");
    if (!getUserById(state.selectedHistoryUserId) && state.users.length > 0) {
      state.selectedHistoryUserId = state.users[0].id;
    }
    sel.value = state.selectedHistoryUserId;
    renderHistoryView(state.selectedHistoryUserId, false);
  } else if (route === "dashboard") {
    renderDashboardView();
  } else if (route === "search") {
    await populateSearchCategories();
    renderSearchView();
  } else if (route === "patterns") {
    renderPatternsView();
  } else if (route === "users") {
    renderUsersView();
  }
}

function populateUserDropdowns() {
  const uploadSel = document.getElementById("upload-user-select");
  const historySel = document.getElementById("history-user-select");
  const prevUpload = uploadSel.value;
  const prevHistory = historySel.value || state.selectedHistoryUserId;

  const optionsHtml = state.users
    .map((u) => `<option value="${escapeHtml(u.id)}">${escapeHtml(u.name)} (${escapeHtml(u.email)})</option>`)
    .join("");

  uploadSel.innerHTML = optionsHtml;
  historySel.innerHTML = optionsHtml;

  if (prevUpload && getUserById(prevUpload)) {
    uploadSel.value = prevUpload;
  } else if (state.users.length > 0) {
    uploadSel.value = state.users[0].id;
  }

  if (prevHistory && getUserById(prevHistory)) {
    historySel.value = prevHistory;
  } else if (state.users.length > 0) {
    historySel.value = state.users[0].id;
  }
}

/* --------------------------------------------------------------------------
   6. Screen 1: Upload View Logic
   -------------------------------------------------------------------------- */

function updateUploadStatusStrip(mode, detailText = "", progressPct = 48) {
  const uploadingCard = document.getElementById("status-card-uploading");
  const analyzingCard = document.getElementById("status-card-analyzing");
  const completeCard = document.getElementById("status-card-complete");
  const errorCard = document.getElementById("status-card-error");

  if (!uploadingCard) return;

  [uploadingCard, analyzingCard, completeCard, errorCard].forEach((c) => c.classList.remove("is-highlighted"));
  uploadingCard.classList.remove("is-spinning");

  if (mode === "uploading") {
    uploadingCard.classList.add("is-highlighted", "is-spinning");
    document.getElementById("status-uploading-text").textContent = detailText || "Please wait…";
  } else if (mode === "analyzing") {
    analyzingCard.classList.add("is-highlighted");
    document.getElementById("status-analyzing-bar").style.width = `${progressPct}%`;
    document.getElementById("status-analyzing-text").textContent = detailText || "This may take a moment.";
  } else if (mode === "complete") {
    completeCard.classList.add("is-highlighted");
    document.getElementById("status-analyzing-bar").style.width = "100%";
  } else if (mode === "error") {
    errorCard.classList.add("is-highlighted");
    document.getElementById("status-error-text").textContent =
      detailText || "Please choose a user and select a valid audio file.";
  } else {
    document.getElementById("status-uploading-text").textContent = "Please wait…";
    document.getElementById("status-analyzing-bar").style.width = "48%";
    document.getElementById("status-analyzing-text").textContent = "This may take a moment.";
    document.getElementById("status-error-text").textContent =
      "Please choose a user and select a valid audio file.";
  }
}

function clearUploadError() {
  document.getElementById("upload-error-box").hidden = true;
  updateUploadStatusStrip("idle");
}

function showUploadError(title, message) {
  document.getElementById("upload-error-title").textContent = title;
  document.getElementById("upload-error-message").textContent = message;
  document.getElementById("upload-error-box").hidden = false;
  updateUploadStatusStrip("error", message);
}

function releaseAudioObjectUrl() {
  if (state.audioObjectUrl) {
    URL.revokeObjectURL(state.audioObjectUrl);
    state.audioObjectUrl = null;
  }
}

function resetUploadSelection() {
  releaseAudioObjectUrl();
  state.selectedUploadFile = null;
  document.getElementById("upload-file-input").value = "";
  document.getElementById("selected-file-card").hidden = true;
  document.getElementById("selected-audio-preview").hidden = true;
  document.getElementById("selected-audio-preview").removeAttribute("src");
  document.getElementById("dropzone-title").textContent = "Drag and drop your audio file here";
  clearUploadError();
}

function validateAndSelectFile(file) {
  clearUploadError();
  if (!file) return;

  const parts = file.name.split(".");
  const ext = parts.length > 1 ? parts.pop().toLowerCase() : "";
  if (!ALLOWED_EXTENSIONS.includes(ext)) {
    showUploadError(
      "Unsupported file format",
      `".${ext || "unknown"}" is not supported. Please choose a WAV, MP3, M4A, OGG, OPUS, or FLAC audio file.`
    );
    return;
  }

  if (file.size > MAX_FILE_SIZE_BYTES) {
    showUploadError(
      "File is too large",
      `This file is ${formatBytes(file.size)}. Please upload a recording smaller than 25 MB.`
    );
    return;
  }

  releaseAudioObjectUrl();
  state.audioObjectUrl = URL.createObjectURL(file);

  const audioEl = document.getElementById("selected-audio-preview");
  audioEl.src = state.audioObjectUrl;
  audioEl.hidden = false;

  state.selectedUploadFile = { file, fileName: file.name, fileSizeBytes: file.size };

  audioEl.onloadedmetadata = () => {
    if (Number.isFinite(audioEl.duration) && audioEl.duration > 0) {
      if (state.selectedUploadFile) {
        document.getElementById("selected-file-details").textContent =
          `${ext.toUpperCase()} · ${formatBytes(file.size)} · ${formatDuration(audioEl.duration)}`;
      }
    }
  };

  document.getElementById("selected-file-name").textContent = file.name;
  document.getElementById("selected-file-details").textContent = `${ext.toUpperCase()} · ${formatBytes(file.size)}`;
  document.getElementById("selected-file-card").hidden = false;
  document.getElementById("dropzone-title").textContent = "Click or drop another audio file to replace";
}


function setUploadBusy(busy) {
  state.isAnalyzing = busy;
  document.getElementById("upload-analyze-btn").disabled = busy;
  document.getElementById("upload-reset-btn").disabled = busy;
  document.getElementById("remove-file-btn").disabled = busy;
  }

async function runUploadAnalysis(event) {
  event.preventDefault();
  if (state.isAnalyzing) return;

  clearUploadError();
  const userId = document.getElementById("upload-user-select").value;
  const sourceApp = document.getElementById("upload-source-select").value;

  if (!userId || !getUserById(userId)) {
    showUploadError("Select a user account", "Please choose which user this voice recording belongs to.");
    return;
  }
  if (!state.selectedUploadFile) {
    showUploadError("No audio file selected", "Choose a WAV, MP3, M4A, OGG, OPUS, or FLAC file.");
    return;
  }

  const chosen = state.selectedUploadFile;
  setUploadBusy(true);

  const progressPanel = document.getElementById("upload-progress-panel");
  const progressFill = document.getElementById("upload-progress-fill");
  const progressTrack = document.getElementById("upload-progress-track");
  const progressPct = document.getElementById("upload-progress-pct");
  const progressStage = document.getElementById("upload-progress-stage");
  const stepEls = Array.from(document.querySelectorAll("#upload-progress-steps li"));
  const started = Date.now();
  let pct = 0;
  let analyzing = false;

  function show(percent, step, label) {
    pct = percent;
    progressFill.style.width = `${percent}%`;
    progressTrack.setAttribute("aria-valuenow", String(percent));
    progressPct.textContent = `${percent}%`;
    progressStage.textContent = label;
    stepEls.forEach((li, idx) => {
      li.classList.toggle("is-done", idx < step);
      li.classList.toggle("is-current", idx === step);
    });
  }

  progressPanel.hidden = false;
  show(10, 0, "Uploading audio recording…");
  updateUploadStatusStrip("uploading", `Sending ${chosen.fileName}…`, 10);

  // The server does not report its progress, so the bar only shows that work is still going on.
  const timer = window.setInterval(() => {
    if (!analyzing) return;
    const seconds = Math.round((Date.now() - started) / 1000);
    const label = `Analyzing for ${seconds} s. The first analysis can take a few minutes.`;
    show(Math.min(92, pct + (pct < 70 ? 3 : 1)), 1, label);
    updateUploadStatusStrip("analyzing", label, pct);
  }, 1000);

  try {
    const form = new FormData();
    form.append("user_id", userId);
    form.append("source_app", { "Phone Call": "phone_call", WhatsApp: "whatsapp", Voicemail: "voicemail",
      Telegram: "telegram", "Email Attachment": "email", Other: "other" }[sourceApp] || "web_app");
    form.append("file", chosen.file, chosen.fileName);

    let submissionId;
    try {
      submissionId = (await api("/submissions", { method: "POST", body: form }))._id;
    } catch (error) {
      // The same file again: if it was saved but never analyzed, analyze it now.
      const existing = error.detail && error.detail.existing_submission_id;
      if (error.status !== 409 || !existing) throw error;
      if ((await api(`/submissions/${existing}/analyses`)).count > 0) throw error;
      submissionId = existing;
    }

    analyzing = true;
    const analysis = await api(`/submissions/${submissionId}/analyses`, { method: "POST" });
    state.currentResultId = analysis._id;
    updateUploadStatusStrip("complete", "Ready to view", 100);
    resetUploadSelection();
    showToast(`Analysis complete: ${analysis.risk_assessment.level}`, "success");
    window.location.hash = `#/result/${encodeURIComponent(analysis._id)}`;
  } catch (error) {
    showUploadError(error.status === 409 ? "Already uploaded" : "Could not analyze this recording", error.message);
  } finally {
    window.clearInterval(timer);
    progressPanel.hidden = true;
    setUploadBusy(false);
  }
}

/* --------------------------------------------------------------------------
   7. Screen 2: Result View
   -------------------------------------------------------------------------- */

function buildHighlightedTranscriptHtml(transcript, matchedPatterns) {
  const source = String(transcript || "");
  if (!matchedPatterns || matchedPatterns.length === 0) return escapeHtml(source);

  const severityMap = new Map();
  matchedPatterns.forEach((m) => {
    const key = (m.matchedText || "").trim().toLowerCase();
    if (!key) return;
    const prev = severityMap.get(key);
    const rank = { low: 1, medium: 2, high: 3 };
    if (!prev || (rank[m.severity] || 0) > (rank[prev] || 0)) {
      severityMap.set(key, m.severity || "high");
    }
  });

  if (severityMap.size === 0) return escapeHtml(source);

  const phrases = Array.from(severityMap.keys()).sort((a, b) => b.length - a.length);
  const combinedRegex = new RegExp(`(${phrases.map(escapeRegex).join("|")})`, "gi");

  let result = "";
  let lastIndex = 0;
  let match;
  while ((match = combinedRegex.exec(source)) !== null) {
    result += escapeHtml(source.slice(lastIndex, match.index));
    const sev = severityMap.get(match[0].toLowerCase()) || "high";
    const cls = sev === "medium" ? "sev-medium" : sev === "low" ? "sev-low" : "sev-high";
    result += `<mark class="${cls}">${escapeHtml(match[0])}</mark>`;
    lastIndex = combinedRegex.lastIndex;
  }
  result += escapeHtml(source.slice(lastIndex));
  return result;
}

function getVerdictShieldSvg(riskCls, size) {
  const px = size || 58;
  if (riskCls === "high") {
    return `<svg width="${px}" height="${px}" viewBox="0 0 64 64" fill="none">
      <defs>
        <linearGradient id="vs-hi-${px}" x1="12" y1="6" x2="52" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#ef4444" />
          <stop offset="100%" stop-color="#b91c1c" />
        </linearGradient>
      </defs>
      <path d="M32 6L11 14.5V31.5C11 45.5 20.1 56.8 32 60C43.9 56.8 53 45.5 53 31.5V14.5L32 6Z" fill="url(#vs-hi-${px})" />
      <path d="M24 24L40 40M40 24L24 40" stroke="#ffffff" stroke-width="5.2" stroke-linecap="round" />
    </svg>`;
  }
  if (riskCls === "suspicious") {
    return `<svg width="${px}" height="${px}" viewBox="0 0 64 64" fill="none">
      <defs>
        <linearGradient id="vs-su-${px}" x1="12" y1="6" x2="52" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#f59e0b" />
          <stop offset="100%" stop-color="#b45309" />
        </linearGradient>
      </defs>
      <path d="M32 6L11 14.5V31.5C11 45.5 20.1 56.8 32 60C43.9 56.8 53 45.5 53 31.5V14.5L32 6Z" fill="url(#vs-su-${px})" />
      <path d="M32 20V35" stroke="#ffffff" stroke-width="5.4" stroke-linecap="round" />
      <circle cx="32" cy="44" r="3.2" fill="#ffffff" />
    </svg>`;
  }
  return `<svg width="${px}" height="${px}" viewBox="0 0 64 64" fill="none">
    <defs>
      <linearGradient id="vs-sa-${px}" x1="12" y1="6" x2="52" y2="58" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#22c55e" />
        <stop offset="100%" stop-color="#15803d" />
      </linearGradient>
    </defs>
    <path d="M32 6L11 14.5V31.5C11 45.5 20.1 56.8 32 60C43.9 56.8 53 45.5 53 31.5V14.5L32 6Z" fill="url(#vs-sa-${px})" />
    <path d="M22.5 32.5L29 39L42 25" stroke="#ffffff" stroke-width="5.2" stroke-linecap="round" stroke-linejoin="round" />
  </svg>`;
}

function getSummaryCircleIconSvg(riskCls) {
  if (riskCls === "high") {
    return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M7 7l10 10M17 7L7 17" /></svg>`;
  }
  if (riskCls === "suspicious") {
    return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M12 6v7" /><circle cx="12" cy="17.5" r="1.2" fill="currentColor" stroke="none" /></svg>`;
  }
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>`;
}

function formatTitleCase(text) {
  return String(text || "")
    .split(" ")
    .map((word) => (word ? word.charAt(0).toUpperCase() + word.slice(1) : ""))
    .join(" ");
}

async function renderResultView(analysisId) {
  const isCurrent = nextSeq("result");
  let recent = [];
  let problem = "";
  try {
    recent = remember((await api("/ui/records?limit=100")).items);
    const wanted = analysisId || recent[0]?.id || "";
    if (wanted && !getAnalysisById(wanted)) remember([await api(`/ui/records/${encodeURIComponent(wanted)}`)]);
    analysisId = wanted;
  } catch (error) {
    problem = error.status === 404 || error.status === 422 ? "" : error.message;
  }
  if (!isCurrent()) return;
  const switchSel = document.getElementById("result-switch-select");
  switchSel.innerHTML = recent
    .map((a) => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.fileName)} · ${escapeHtml(a.riskLevel)}</option>`)
    .join("");

  const loadingEl = document.getElementById("result-loading-state");
  const errorEl = document.getElementById("result-error-state");
  const contentEl = document.getElementById("result-content");

  const record = getAnalysisById(analysisId);
  if (!record) {
    loadingEl.hidden = true;
    contentEl.hidden = true;
    errorEl.hidden = false;
    document.getElementById("result-error-message").textContent = problem ? problem : analysisId
      ? "This recording was not found. Pick another one above or upload a new file."
      : "There are no analyzed recordings yet. Upload an audio clip to view its report here.";
    return;
  }

  state.currentResultId = record.id;
  switchSel.value = record.id;

  loadingEl.hidden = true;
  errorEl.hidden = true;
  contentEl.hidden = false;

  const riskCls = getRiskClass(record.riskLevel);

  // Metadata bar
  document.getElementById("result-file-name").textContent = record.fileName;
  document.getElementById("result-duration").textContent = formatDuration(record.durationSec);
  document.getElementById("result-date").textContent = formatDate(record.uploadedAt);
  document.getElementById("result-user-name").textContent = record.userName;
  document.getElementById("result-source-app").textContent = record.sourceApp;

  // Hero verdict banner
  const verdictPanel = document.getElementById("result-verdict-panel");
  verdictPanel.className = `result-verdict-banner is-${riskCls}`;
  document.getElementById("result-verdict-shield").innerHTML = getVerdictShieldSvg(riskCls, 60);
  document.getElementById("result-risk-badge").textContent = record.riskLevel;
  document.getElementById("result-risk-score").textContent = String(record.riskScore);
  document.getElementById("result-summary-icon").innerHTML = getSummaryCircleIconSvg(riskCls);
  document.getElementById("result-explanation").textContent = record.explanation;

  // Recommendation bar
  const recBox = document.getElementById("result-recommendation-box");
  recBox.className = `result-action-bar is-${riskCls}`;
  document.getElementById("result-recommendation").textContent = record.recommendation;

  // Voice check card
  const voicePct = Math.round(record.voiceScore * 100);
  const voiceState =
    record.voiceLabel === "Likely synthetic"
      ? "synthetic"
      : record.voiceLabel === "Uncertain" || record.voiceLabel === "Not available"
        ? "uncertain"
        : "genuine";
  document.getElementById("result-voice-icon").className = `rcc-icon rcc-icon-voice is-${voiceState}`;
  const voiceVerdictEl = document.getElementById("result-voice-label");
  voiceVerdictEl.className = `rcc-verdict is-${voiceState}`;
  voiceVerdictEl.textContent = formatTitleCase(record.voiceLabel);
  document.getElementById("result-voice-score").textContent = record.voiceScore === null
    ? "The voice check could not be completed."
    : `Confidence: ${voicePct} / 100 · A likelihood, not proof`;

  // Scam check card
  const scamRiskCls =
    record.scamLabel === "Likely scam"
      ? "high"
      : record.scamLabel === "Possible scam" || record.scamLabel === "Not available"
        ? "suspicious"
        : "safe";
  const scamCard = document.getElementById("result-scam-card");
  scamCard.className = `result-check-card is-${scamRiskCls}`;
  document.getElementById("result-scam-icon").innerHTML = getVerdictShieldSvg(scamRiskCls, 56);
  const scamVerdictEl = document.getElementById("result-scam-label");
  scamVerdictEl.className = `rcc-verdict is-${scamRiskCls}`;
  scamVerdictEl.textContent = formatTitleCase(record.scamLabel);
  document.getElementById("result-scam-note").textContent =
    record.scamLabel === "Likely scam"
      ? `${record.matchedPatterns.length} scam phrase${record.matchedPatterns.length === 1 ? "" : "s"} found in this recording.`
      : record.scamLabel === "Possible scam"
        ? "Suspicious phrasing found. Confirm the caller before acting."
        : record.scamLabel === "Not available"
          ? "The scam check could not be completed."
          : "No scam signs found in this recording.";

  // Matched scam patterns (3 columns: Category, Severity, Matched Text)
  const tbody = document.getElementById("result-patterns-tbody");
  const tableWrap = document.getElementById("result-patterns-table-wrap");
  const emptyEl = document.getElementById("result-patterns-empty");
  tableWrap.hidden = false;

  if (record.matchedPatterns.length === 0) {
    tbody.innerHTML = "";
    emptyEl.hidden = false;
  } else {
    emptyEl.hidden = true;
    tbody.innerHTML = record.matchedPatterns
      .map(
        (m) => `
        <tr>
          <td>
            <div class="rp-cat-cell">
              <strong>${escapeHtml(m.category)}</strong>
              <span>${escapeHtml(m.name)}</span>
            </div>
          </td>
          <td>${renderSeverityLabel(m.severity)}</td>
          <td><span class="mono">“${escapeHtml(m.matchedText)}”</span></td>
        </tr>`
      )
      .join("");
  }

  // Transcript
  document.getElementById("result-language").textContent = getLanguageDisplay(record.language);
  document.getElementById("result-transcript-text").innerHTML =
    `“${buildHighlightedTranscriptHtml(record.transcript, record.matchedPatterns)}”`;

  // Bottom navigation link
  document
    .getElementById("result-back-history-btn")
    .setAttribute("href", `#/history/${encodeURIComponent(record.userId)}`);
}

/* --------------------------------------------------------------------------
   8. Screen 3: My History View
   -------------------------------------------------------------------------- */

function buildHistoryWaveHtml(riskCls, seedStr) {
  const barCount = 19;
  let hash = 0;
  for (let i = 0; i < seedStr.length; i += 1) {
    hash = (hash * 31 + seedStr.charCodeAt(i)) % 100000;
  }
  let html = "";
  for (let i = 0; i < barCount; i += 1) {
    const centerDist = Math.abs(i - (barCount - 1) / 2) / ((barCount - 1) / 2);
    const envelope = 0.25 + 0.75 * (1 - centerDist * 0.68);
    const wave = 0.3 + 0.7 * Math.abs(Math.sin((i + hash) * 0.65) * Math.cos(i * 0.38));
    const heightPct = Math.max(18, Math.min(96, Math.round(envelope * wave * 115)));
    html += `<span data-h="${heightPct}"></span>`;
  }
  return `<div class="ht-mini-wave is-${riskCls}" aria-hidden="true">${html}</div>`;
}

function getHistoryMonthLabel(isoDate) {
  const parts = String(isoDate || "").split("-");
  if (parts.length < 2) return "Earlier Recordings";
  const dt = new Date(Number(parts[0]), Number(parts[1]) - 1, 1);
  if (Number.isNaN(dt.getTime())) return "Earlier Recordings";
  return dt.toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

function getHistoryRiskIconSvg(riskCls) {
  if (riskCls === "high") {
    return `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M10.3 3.86a2 2 0 0 1 3.4 0l8.2 14.2A2 2 0 0 1 20.2 21H3.8a2 2 0 0 1-1.7-2.94l8.2-14.2zM11 9v5h2V9h-2zm0 7v2h2v-2h-2z"/></svg>`;
  }
  if (riskCls === "suspicious") {
    return `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M10.3 3.86a2 2 0 0 1 3.4 0l8.2 14.2A2 2 0 0 1 20.2 21H3.8a2 2 0 0 1-1.7-2.94l8.2-14.2zM11 9v5h2V9h-2zm0 7v2h2v-2h-2z"/></svg>`;
  }
  return `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2L4 5v6.1C4 16.5 7.4 21.4 12 22.8c4.6-1.4 8-6.3 8-11.7V5l-8-3zm-1.1 13.7L7.4 12.2l1.4-1.4 2.1 2.1 4.6-4.6 1.4 1.4-6 6z"/></svg>`;
}

async function renderHistoryView(userId, withBriefLoading) {
  const loadingEl = document.getElementById("history-loading");
  const timelineWrap = document.getElementById("history-timeline-wrap");
  const timelineEl = document.getElementById("history-timeline");
  const emptyEl = document.getElementById("history-empty-state");
  const emptyTitle = document.getElementById("history-empty-title");
  const emptyText = document.getElementById("history-empty-text");
  const resetBtn = document.getElementById("history-reset-filters-btn");
  const loadMoreWrap = document.getElementById("history-load-more-wrap");
  const loadMoreLabel = document.getElementById("history-load-more-label");

  // Sync active filter pills & inputs
  document.querySelectorAll("#history-filter-pills .hfilter-pill").forEach((pill) => {
    const isActive = (pill.getAttribute("data-risk-filter") || "") === state.historyRiskFilter;
    pill.classList.toggle("is-active", isActive);
    pill.setAttribute("aria-pressed", isActive ? "true" : "false");
  });
  const searchInput = document.getElementById("history-search-input");
  if (searchInput && searchInput.value !== state.historySearchQuery) {
    searchInput.value = state.historySearchQuery;
  }
  const sortSelect = document.getElementById("history-sort-select");
  if (sortSelect) {
    sortSelect.value = state.historySort;
  }

  const isCurrent = nextSeq("history");
  if (withBriefLoading) {
    timelineWrap.hidden = true;
    emptyEl.hidden = true;
    loadingEl.hidden = false;
  }
  const query = state.historySearchQuery.trim();
  let data = { counts: {}, total: 0, items: [] };
  if (userId) {
    try {
      const params = new URLSearchParams({ risk: state.historyRiskFilter, q: query, sort: state.historySort,
        limit: String(Math.min(500, state.historyVisibleCount)) });
      data = await api(`/ui/history/${encodeURIComponent(userId)}?${params}`);
    } catch (error) {
      showToast(error.message, "error");
    }
  }
  if (!isCurrent()) return;
  remember(data.items);
  state.historyTotal = data.total;
    loadingEl.hidden = true;
    const safeCount = data.counts.Safe || 0;
    const suspCount = data.counts.Suspicious || 0;
    const highCount = data.counts["High Risk"] || 0;
    const total = safeCount + suspCount + highCount;

    // KPI counts & proportional segmented risk bar
    document.getElementById("history-kpi-total").textContent = String(total);
    document.getElementById("history-kpi-safe").textContent = String(safeCount);
    document.getElementById("history-kpi-suspicious").textContent = String(suspCount);
    document.getElementById("history-kpi-high").textContent = String(highCount);

    const safePct = total > 0 ? (safeCount / total) * 100 : 0;
    const suspPct = total > 0 ? (suspCount / total) * 100 : 0;
    const highPct = total > 0 ? (highCount / total) * 100 : 0;
    document.getElementById("history-bar-safe").style.width = `${safePct}%`;
    document.getElementById("history-bar-suspicious").style.width = `${suspPct}%`;
    document.getElementById("history-bar-high").style.width = `${highPct}%`;
    document.getElementById("history-risk-bar").setAttribute(
      "aria-label",
      `${safeCount} Safe, ${suspCount} Suspicious, ${highCount} High Risk out of ${total} recordings`
    );

    const filtered = data.items;

    if (filtered.length === 0) {
      timelineWrap.hidden = true;
      emptyEl.hidden = false;
      timelineEl.innerHTML = "";
      loadMoreWrap.hidden = true;
      const user = getUserById(userId);
      const hasFilters = Boolean(state.historyRiskFilter || query);
      if (hasFilters && total > 0) {
        emptyTitle.textContent = "No matching recordings";
        emptyText.textContent = "Try clearing the search text or choosing a different risk level filter.";
        resetBtn.hidden = false;
      } else {
        emptyTitle.textContent = "No recordings yet";
        emptyText.textContent = user
          ? `${user.name} has not uploaded any voice recordings yet.`
          : "No recordings found for this user.";
        resetBtn.hidden = true;
      }
      return;
    }

    timelineWrap.hidden = false;
    emptyEl.hidden = true;
    resetBtn.hidden = true;

    const visibleRecords = filtered;
    const hasMore = data.total > visibleRecords.length;
    const canCollapse = data.total > 3 && !hasMore;

    if (hasMore) {
      loadMoreWrap.hidden = false;
      loadMoreLabel.textContent = `Load More (${data.total - visibleRecords.length} more)`;
    } else if (canCollapse) {
      loadMoreWrap.hidden = false;
      loadMoreLabel.textContent = "Show Less";
    } else {
      loadMoreWrap.hidden = true;
    }

    const groupByMonth = state.historySort === "newest" || state.historySort === "oldest";
    let lastMonth = "";
    const parts = [];

    visibleRecords.forEach((r) => {
      if (groupByMonth) {
        const monthLabel = getHistoryMonthLabel(r.uploadedAt);
        if (monthLabel !== lastMonth) {
          lastMonth = monthLabel;
          parts.push(`
            <div class="ht-month-header">
              <span class="ht-month-icon" aria-hidden="true">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round">
                  <rect x="3" y="5" width="18" height="16" rx="2" />
                  <path d="M16 3v4M8 3v4M3 10h18" />
                </svg>
              </span>
              <span class="ht-month-pill">${escapeHtml(monthLabel)}</span>
            </div>`);
        }
      }

      const riskCls = getRiskClass(r.riskLevel);
      const voiceCls =
        r.voiceLabel === "Likely synthetic"
          ? "synthetic"
          : r.voiceLabel === "Uncertain"
            ? "uncertain"
            : "genuine";
      const scamCls =
        r.scamLabel === "Likely scam"
          ? "high"
          : r.scamLabel === "Possible scam"
            ? "suspicious"
            : "safe";

      parts.push(`
        <article class="ht-entry">
          <span class="ht-dot is-${riskCls}" aria-hidden="true"></span>
          <div class="ht-card">
            <div class="ht-audio-preview">
              <span class="ht-music-badge" aria-hidden="true">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
                  <path d="M12 3v10.55A4 4 0 1 0 14 17V7h4V3h-6z" />
                </svg>
              </span>
              ${buildHistoryWaveHtml(riskCls, r.fileName)}
            </div>

            <div class="ht-file-col">
              <div class="ht-filename">${escapeHtml(r.fileName)}</div>
              <div class="ht-meta-row">
                <span class="ht-meta-item">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" aria-hidden="true">
                    <rect x="3" y="5" width="18" height="16" rx="2" />
                    <path d="M16 3v4M8 3v4M3 10h18" />
                  </svg>
                  <span>${escapeHtml(formatDate(r.uploadedAt))}</span>
                </span>
                <span class="ht-meta-item">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" aria-hidden="true">
                    <circle cx="12" cy="12" r="9" />
                    <path d="M12 7v5l3 2" />
                  </svg>
                  <span>${escapeHtml(formatDuration(r.durationSec))}</span>
                </span>
                <span class="ht-meta-item">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" aria-hidden="true">
                    <rect x="3" y="4" width="18" height="12" rx="2" />
                    <path d="M8 20h8M12 16v4" />
                  </svg>
                  <span>${escapeHtml(r.sourceApp)}</span>
                </span>
              </div>
            </div>

            <span class="ht-divider" aria-hidden="true"></span>

            <div class="ht-risk-col">
              <div class="ht-risk-badge-row is-${riskCls}">
                ${getHistoryRiskIconSvg(riskCls)}
                <span>${escapeHtml(r.riskLevel)}</span>
              </div>
              <div class="ht-risk-score-line tabular">
                Risk Score: <strong class="text-${riskCls}">${escapeHtml(String(r.riskScore))}</strong> / 100
              </div>
            </div>

            <span class="ht-divider" aria-hidden="true"></span>

            <div class="ht-checks-col">
              <div class="ht-check-line">
                <span>Voice:</span>
                <strong class="is-${voiceCls}">${escapeHtml(formatTitleCase(r.voiceLabel))}</strong>
              </div>
              <div class="ht-check-line">
                <span>Scam:</span>
                <strong class="is-${scamCls}">${escapeHtml(formatTitleCase(r.scamLabel))}</strong>
              </div>
            </div>

            <span class="ht-divider" aria-hidden="true"></span>

            <a href="#/result/${encodeURIComponent(r.id)}" class="btn-view-result-pill">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" />
                <circle cx="12" cy="12" r="3" />
              </svg>
              <span>View Result</span>
            </a>
          </div>
        </article>`);
    });

    timelineEl.innerHTML = parts.join("");
    applySizes(timelineEl);
}

/* --------------------------------------------------------------------------
   9. Screen 4: Admin Dashboard (Pure HTML & CSS Charts)
   -------------------------------------------------------------------------- */

function buildCrispDonutGradient(segments, total) {
  if (total <= 0) return "#e8edff";
  const nonZero = segments.filter((s) => s.count > 0);
  if (nonZero.length === 1) {
    return nonZero[0].color;
  }
  const gapDeg = 2.2;
  let cursor = 0;
  const stops = [];
  nonZero.forEach((seg) => {
    const sliceDeg = (seg.count / total) * 360;
    const end = cursor + sliceDeg;
    stops.push(`${seg.color} ${cursor.toFixed(2)}deg ${Math.max(cursor, end - gapDeg).toFixed(2)}deg`);
    stops.push(`#ffffff ${Math.max(cursor, end - gapDeg).toFixed(2)}deg ${end.toFixed(2)}deg`);
    cursor = end;
  });
  return `conic-gradient(${stops.join(", ")})`;
}

function formatLastUpdatedNow() {
  const now = new Date();
  const datePart = now.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  const timePart = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  return `Last Updated: ${datePart} · ${timePart}`;
}

async function renderDashboardView() {
  const isCurrent = nextSeq("dashboard");
  let data;
  try {
    data = await api("/ui/dashboard");
  } catch (error) {
    showToast(error.message, "error");
    return false;
  }
  if (!isCurrent()) return false;
  remember(data.recentHigh);
  const total = data.total;
  const highRiskCount = data.risk["High Risk"] || 0;
  const suspiciousCount = data.risk.Suspicious || 0;
  const safeCount = data.risk.Safe || 0;

  const genuineVoiceCount = data.voice["Likely genuine"] || 0;
  const uncertainVoiceCount = data.voice.Uncertain || 0;
  const syntheticCount = data.voice["Likely synthetic"] || 0;
  const likelyScamCount = data.likelyScams;

  const pct1 = (n) => (total > 0 ? ((n / total) * 100).toFixed(1) : "0.0");

  // Last updated timestamp
  const updatedEl = document.getElementById("dashboard-last-updated");
  if (updatedEl) updatedEl.textContent = formatLastUpdatedNow();

  const months = data.months;

  // Row 1: 4 KPI Cards
  document.getElementById("kpi-total-value").textContent = String(total);
  document.getElementById("kpi-total-note").textContent = `Across ${data.userCount} users · 100%`;

  const trendEl = document.getElementById("kpi-total-trend");
  if (trendEl) {
    if (months.length >= 2) {
      const latest = months[months.length - 1].total;
      const prev = months[months.length - 2].total;
      const diffPct = prev > 0 ? Math.round(((latest - prev) / prev) * 100) : 0;
      trendEl.textContent = diffPct >= 0 ? `↑ ${diffPct}%` : `↓ ${Math.abs(diffPct)}%`;
      trendEl.style.color = diffPct >= 0 ? "#15803d" : "#b91c1c";
    } else {
      trendEl.textContent = "";
    }
  }

  document.getElementById("kpi-high-risk-value").textContent = String(highRiskCount);
  document.getElementById("kpi-high-risk-note").textContent = `${pct1(highRiskCount)}% of total`;
  document.getElementById("kpi-synthetic-value").textContent = String(syntheticCount);
  document.getElementById("kpi-synthetic-note").textContent = `${pct1(syntheticCount)}% of total`;
  document.getElementById("kpi-scams-value").textContent = String(likelyScamCount);
  document.getElementById("kpi-scams-note").textContent = `${pct1(likelyScamCount)}% of total`;

  // Row 2A: Risk Levels Donut Chart (Pure CSS conic-gradient)
  const riskDonutRing = document.getElementById("risk-donut-ring");
  document.getElementById("risk-donut-total").textContent = String(total);
  riskDonutRing.style.background = buildCrispDonutGradient(
    [
      { color: "#16a34a", count: safeCount },
      { color: "#facc15", count: suspiciousCount },
      { color: "#e11d48", count: highRiskCount },
    ],
    total
  );
  document.getElementById("risk-donut-legend").innerHTML = [
    { label: "Safe", count: safeCount, dot: "dot-safe" },
    { label: "Suspicious", count: suspiciousCount, dot: "dot-suspicious" },
    { label: "High Risk", count: highRiskCount, dot: "dot-high" },
  ]
    .map(
      (item) => `
      <li class="dash-legend-item">
        <span class="dash-legend-dot ${item.dot}" aria-hidden="true"></span>
        <div class="dash-legend-copy">
          <span class="dash-legend-name">${escapeHtml(item.label)}</span>
          <span class="dash-legend-vals tabular"><strong>${item.count}</strong><span>${pct1(item.count)}%</span></span>
        </div>
      </li>`
    )
    .join("");

  // Row 2B: Voice Results Donut Chart (Pure CSS conic-gradient)
  const voiceDonutRing = document.getElementById("voice-donut-ring");
  document.getElementById("voice-donut-total").textContent = String(total);
  voiceDonutRing.style.background = buildCrispDonutGradient(
    [
      { color: "#2563eb", count: genuineVoiceCount },
      { color: "#9333ea", count: uncertainVoiceCount },
      { color: "#f43f5e", count: syntheticCount },
    ],
    total
  );
  document.getElementById("voice-donut-legend").innerHTML = [
    { label: "Likely Genuine", count: genuineVoiceCount, dot: "dot-genuine" },
    { label: "Uncertain", count: uncertainVoiceCount, dot: "dot-uncertain" },
    { label: "Likely Synthetic", count: syntheticCount, dot: "dot-synthetic" },
  ]
    .map(
      (item) => `
      <li class="dash-legend-item">
        <span class="dash-legend-dot ${item.dot}" aria-hidden="true"></span>
        <div class="dash-legend-copy">
          <span class="dash-legend-name">${escapeHtml(item.label)}</span>
          <span class="dash-legend-vals tabular"><strong>${item.count}</strong><span>${pct1(item.count)}%</span></span>
        </div>
      </li>`
    )
    .join("");

  // Row 3: Monthly Activity Bar Chart
  const colWrap = document.getElementById("chart-monthly-activity");
  if (months.length === 0) {
    colWrap.innerHTML = `<div class="inline-empty">No monthly activity data available yet.</div>`;
  } else {
    const maxMonth = Math.max(4, ...months.map((m) => m.total));
    const yMax = Math.ceil(maxMonth / 2) * 2;
    const yMid = Math.round(yMax / 2);

    const barsHtml = months
      .map((m) => {
        const heightPct = Math.max(8, Math.round((m.total / yMax) * 100));
        const highPct = m.total > 0 ? (m.high / m.total) * 100 : 0; // the red part of the bar
        const label = formatMonthLabel(m.ym);
        return `
          <div class="dash-col-group" tabindex="0" aria-label="${escapeHtml(label)}: ${m.total} total (${m.safe} Safe, ${m.suspicious} Suspicious, ${m.high} High Risk)">
            <div class="col-tooltip tabular">
              ${escapeHtml(label)} · Safe ${m.safe} · Susp. ${m.suspicious} · High ${m.high}
            </div>
            <span class="dash-col-val tabular">${m.total}</span>
            <div class="dash-col-bar" data-h="${heightPct}"><span class="dash-col-high" data-h="${highPct}"></span></div>
            <span class="dash-col-month">${escapeHtml(label)}</span>
          </div>`;
      })
      .join("");

    colWrap.innerHTML = `
      <div class="dash-col-chart">
        <div class="dash-col-yaxis tabular" aria-hidden="true">
          <span>${yMax}</span>
          <span>${yMid}</span>
          <span>0</span>
        </div>
        <div class="dash-col-plot">${barsHtml}</div>
      </div>`;
  }

  // Row 4A: Top Scam Categories Horizontal Bars
  const sortedCats = data.categories;
  const scamBarsEl = document.getElementById("chart-scam-categories");
  if (sortedCats.length === 0) {
    scamBarsEl.innerHTML = `<div class="inline-empty">No scam categories detected yet.</div>`;
  } else {
    const maxCat = sortedCats[0][1];
    scamBarsEl.innerHTML = sortedCats
      .map(([cat, count]) => {
        const w = Math.max(12, Math.round((count / maxCat) * 100));
        return `
          <div class="dash-hbar-row" role="listitem">
            <span class="dash-hbar-label" title="${escapeHtml(cat)}">${escapeHtml(cat)}</span>
            <div class="dash-hbar-track">
              <div class="dash-hbar-fill is-scam" data-w="${w}"></div>
            </div>
            <span class="dash-hbar-count tabular">${count}</span>
          </div>`;
      })
      .join("");
  }

  // Row 4B: Uploads by Source App Horizontal Bars
  const sortedSources = data.sources;
  const sourceBarsEl = document.getElementById("chart-source-apps");
  if (sortedSources.length === 0) {
    sourceBarsEl.innerHTML = `<div class="inline-empty">No source app data available yet.</div>`;
  } else {
    const maxSrc = sortedSources[0][1];
    sourceBarsEl.innerHTML = sortedSources
      .map(([src, count]) => {
        const w = Math.max(12, Math.round((count / maxSrc) * 100));
        return `
          <div class="dash-hbar-row" role="listitem">
            <span class="dash-hbar-label" title="${escapeHtml(src)}">${escapeHtml(src)}</span>
            <div class="dash-hbar-track">
              <div class="dash-hbar-fill is-source" data-w="${w}"></div>
            </div>
            <span class="dash-hbar-count tabular">${count}</span>
          </div>`;
      })
      .join("");
  }

  // Row 5A: Users with the Most High Risk Results
  const userRiskStats = data.topUsers.map((u) => ({ user: u, totalUploads: u.total, highCount: u.high }));

  const usersTbody = document.getElementById("dashboard-top-risk-users-tbody");
  const emptyRiskUsers = document.getElementById("dashboard-top-risk-empty");
  if (userRiskStats.length === 0) {
    usersTbody.innerHTML = "";
    emptyRiskUsers.hidden = false;
  } else {
    emptyRiskUsers.hidden = true;
    usersTbody.innerHTML = userRiskStats
      .map(
        (row) => `
        <tr>
          <td><strong>${escapeHtml(row.user.name)}</strong></td>
          <td class="text-center tabular">${row.totalUploads}</td>
          <td class="text-center tabular text-high"><strong>${row.highCount}</strong></td>
          <td class="text-center">
            <a href="#/history/${encodeURIComponent(row.user.id)}" class="btn-table-pill">View History</a>
          </td>
        </tr>`
      )
      .join("");
  }

  // Row 5B: Recent High Risk Recordings
  const recentHigh = data.recentHigh;

  const recentTbody = document.getElementById("dashboard-recent-high-tbody");
  const recentEmpty = document.getElementById("dashboard-recent-high-empty");
  if (recentHigh.length === 0) {
    recentTbody.innerHTML = "";
    recentEmpty.hidden = false;
  } else {
    recentEmpty.hidden = true;
    recentTbody.innerHTML = recentHigh
      .map((rec) => {
        const firstName = rec.userName.split(" ")[0];
        return `
        <tr>
          <td><div class="dash-mini-file" title="${escapeHtml(rec.fileName)}">${escapeHtml(rec.fileName)}</div></td>
          <td>${escapeHtml(firstName)}</td>
          <td class="tabular">${escapeHtml(formatDate(rec.uploadedAt))}</td>
          <td class="text-center tabular text-high"><strong>${rec.riskScore} / 100</strong></td>
          <td class="text-center">
            <a href="#/result/${encodeURIComponent(rec.id)}" class="btn-table-pill">View Result</a>
          </td>
        </tr>`;
      })
      .join("");
  }
  applySizes(document.getElementById("view-dashboard"));
  return true;
}

/* --------------------------------------------------------------------------
   10. Screen 5: Search View with Filters & Pagination
   -------------------------------------------------------------------------- */

function formatVoiceDisplay(label) {
  if (label === "Likely genuine") return "Likely Genuine";
  if (label === "Likely synthetic") return "Likely Synthetic";
  return label || "Uncertain";
}

function getVoiceLabelClass(label) {
  if (label === "Likely genuine") return "is-genuine";
  if (label === "Likely synthetic") return "is-synthetic";
  return "is-uncertain";
}

function getRiskPillIconSvg(riskLevel) {
  if (riskLevel === "Safe") {
    return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2L4 5.4v5.8c0 5.1 3.4 9.7 8 11.3 4.6-1.6 8-6.2 8-11.3V5.4L12 2zm-1 14.2L7.2 12.4l1.4-1.4 2.4 2.4 4.8-4.8 1.4 1.4L11 16.2z"/></svg>`;
  }
  if (riskLevel === "Suspicious") {
    return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5L2.2 19.6a1.3 1.3 0 0 0 1.1 2h17.4a1.3 1.3 0 0 0 1.1-2L12 2.5zm1 15h-2v-2h2v2zm0-4h-2V9h2v4.5z"/></svg>`;
  }
  return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2c2.5 3.2 5.8 5.9 5.8 10.3a5.8 5.8 0 0 1-11.6 0c0-2.6 1.5-4.7 3.1-6.5.2 1.5 1 2.5 2 3.1C11 6.7 11.3 4.3 12 2z"/></svg>`;
}

function syncSearchRiskPills(riskValue) {
  const hiddenInput = document.getElementById("search-risk-filter");
  if (hiddenInput) hiddenInput.value = riskValue || "";
  document.querySelectorAll("#search-risk-pills .sf-pill").forEach((btn) => {
    const active = (btn.dataset.risk || "") === (riskValue || "");
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

async function populateSearchCategories() {
  const sel = document.getElementById("search-category-filter");
  const prev = state.searchFilters.category;
  let sorted = [];
  try {
    sorted = (await api("/ui/categories")).items;
  } catch (error) {
    showToast(error.message, "error");
  }
  sel.innerHTML =
    `<option value="">All Categories</option>` +
    sorted.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  sel.value = sorted.includes(prev) ? prev : "";
  state.searchFilters.category = sel.value;
}


function renderSearchActiveChips() {
  const container = document.getElementById("search-active-chips");
  if (!container) return;
  const f = state.searchFilters;
  const chips = [];

  if (f.riskLevel) {
    chips.push({ key: "riskLevel", label: `Risk: ${f.riskLevel}` });
  }
  if (f.voiceLabel) {
    chips.push({ key: "voiceLabel", label: `Voice: ${formatVoiceDisplay(f.voiceLabel)}` });
  }
  if (f.category) {
    chips.push({ key: "category", label: `Scam: ${f.category}` });
  }
  if (f.dateFrom) {
    chips.push({ key: "dateFrom", label: `From: ${formatDate(f.dateFrom)}` });
  }
  if (f.dateTo) {
    chips.push({ key: "dateTo", label: `To: ${formatDate(f.dateTo)}` });
  }

  if (chips.length === 0) {
    container.innerHTML = `<span class="sab-none">None — showing all analyses</span>`;
    return;
  }

  container.innerHTML = chips
    .map(
      (chip) => `
      <span class="sab-chip">
        <span>${escapeHtml(chip.label)}</span>
        <button type="button" class="sab-chip-remove" data-remove-filter="${escapeHtml(chip.key)}" aria-label="Remove ${escapeHtml(chip.label)} filter">&times;</button>
      </span>`
    )
    .join("");
}

function updateSearchStatusCards(activeMode, errorMessage) {
  const loadingCard = document.getElementById("search-card-loading");
  const emptyCard = document.getElementById("search-card-empty");
  const errorCard = document.getElementById("search-card-error");
  const errorText = document.getElementById("search-card-error-text");

  if (loadingCard) loadingCard.classList.toggle("is-highlighted", activeMode === "loading");
  if (emptyCard) emptyCard.classList.toggle("is-highlighted", activeMode === "empty");
  if (errorCard) errorCard.classList.toggle("is-highlighted", activeMode === "error");
  if (errorText) {
    errorText.textContent = errorMessage || "Something went wrong. Please try again.";
  }
}

async function renderSearchView() {
  const updatedEl = document.getElementById("search-last-updated");
  if (updatedEl) updatedEl.textContent = formatLastUpdatedNow();

  syncSearchRiskPills(state.searchFilters.riskLevel);
  const voiceSel = document.getElementById("search-voice-filter");
  if (voiceSel) voiceSel.value = state.searchFilters.voiceLabel;
  const catSel = document.getElementById("search-category-filter");
  if (catSel) catSel.value = state.searchFilters.category;
  const fromInput = document.getElementById("search-date-from");
  if (fromInput) fromInput.value = state.searchFilters.dateFrom;
  const toInput = document.getElementById("search-date-to");
  if (toInput) toInput.value = state.searchFilters.dateTo;
  const sortSel = document.getElementById("search-sort-select");
  if (sortSel) sortSel.value = state.searchSort;

  renderSearchActiveChips();

  const errBox = document.getElementById("search-error-box");
  const errMsg = document.getElementById("search-error-message");
  const tableWrap = document.getElementById("search-table-wrap");
  const loadingEl = document.getElementById("search-loading-state");
  const emptyEl = document.getElementById("search-empty-state");
  const tbody = document.getElementById("search-results-tbody");
  const pagEl = document.getElementById("search-pagination");
  const countEl = document.getElementById("search-count-label");

  if (state.searchError) {
    if (errMsg) errMsg.textContent = state.searchError;
    if (errBox) errBox.hidden = false;
    updateSearchStatusCards("error", state.searchError);
  } else {
    if (errBox) errBox.hidden = true;
  }

  if (state.searchLoading) {
    tableWrap.hidden = true;
    emptyEl.hidden = true;
    loadingEl.hidden = false;
    pagEl.innerHTML = "";
    updateSearchStatusCards("loading", "");
    return;
  }

  const isCurrent = nextSeq("search");
  const f = state.searchFilters;
  let data = { total: 0, items: [] };
  if (f.dateFrom && f.dateTo && f.dateFrom > f.dateTo) {
    state.searchError = "Date From must be on or before Date To.";
    if (errMsg) errMsg.textContent = state.searchError;
    if (errBox) errBox.hidden = false;
  } else {
    const params = new URLSearchParams({ risk: f.riskLevel, voice: f.voiceLabel, category: f.category,
      sort: state.searchSort, page: String(state.searchPage), page_size: String(SEARCH_PAGE_SIZE) });
    if (f.dateFrom) params.set("date_from", f.dateFrom);
    if (f.dateTo) params.set("date_to", f.dateTo);
    try {
      data = await api(`/ui/search?${params}`);
    } catch (error) {
      state.searchError = error.message;
      if (errMsg) errMsg.textContent = error.message;
      if (errBox) errBox.hidden = false;
      updateSearchStatusCards("error", error.message);
    }
  }
  if (!isCurrent()) return;

  loadingEl.hidden = true;
  const total = data.total;
  const totalPages = Math.max(1, Math.ceil(total / SEARCH_PAGE_SIZE));
  if (total > 0 && state.searchPage > totalPages) {
    state.searchPage = totalPages;
    renderSearchView();
    return;
  }
  const pageItems = remember(data.items);

  if (countEl) {
    countEl.textContent = `${total} ${total === 1 ? "Result" : "Results"}`;
  }

  if (total === 0) {
    tableWrap.hidden = true;
    emptyEl.hidden = false;
    pagEl.innerHTML = "";
    tbody.innerHTML = "";
    if (!state.searchError) {
      updateSearchStatusCards("empty", "");
    }
    return;
  }

  tableWrap.hidden = false;
  emptyEl.hidden = true;
  if (!state.searchError) {
    updateSearchStatusCards("", "");
  }

  tbody.innerHTML = pageItems
    .map((a) => {
      const userNameFull = a.userName;
      const userFirst = userNameFull.split(" ")[0];
      const riskCls = getRiskClass(a.riskLevel);
      const voiceLabelDisplay = formatVoiceDisplay(a.voiceLabel);
      const voiceCls = getVoiceLabelClass(a.voiceLabel);
      const cats = Array.from(new Set(a.matchedPatterns.map((m) => m.category)));
      const catText = cats.length > 0 ? cats[0] : "N/A";
      const catClass = cats.length > 0 ? "" : "is-na";
      return `
        <tr>
          <td><span class="sr-file-name" title="${escapeHtml(a.fileName)}">${escapeHtml(a.fileName)}</span></td>
          <td title="${escapeHtml(userNameFull)}">${escapeHtml(userFirst)}</td>
          <td class="tabular">${escapeHtml(formatDate(a.uploadedAt))}</td>
          <td class="text-center">
            <span class="sr-risk-pill is-${riskCls}">
              ${getRiskPillIconSvg(a.riskLevel)}
              <span>${escapeHtml(a.riskLevel)}</span>
            </span>
          </td>
          <td class="text-center tabular sr-score">${a.riskScore} / 100</td>
          <td><span class="sr-voice-label ${voiceCls}">${escapeHtml(voiceLabelDisplay)}</span></td>
          <td><span class="sr-category ${catClass}" title="${escapeHtml(cats.join(", ") || "No scam patterns")}">${escapeHtml(catText)}</span></td>
          <td class="text-center">
            <a href="#/result/${encodeURIComponent(a.id)}" class="btn-table-pill">View Result</a>
          </td>
        </tr>`;
    })
    .join("");

  // Compact pagination matching mockup (1, 2, 3, >)
  let pageButtons = "";
  if (state.searchPage > 1) {
    pageButtons += `<button type="button" class="sp-page-btn" data-page="${state.searchPage - 1}" aria-label="Previous page">&lsaquo;</button>`;
  }
  for (let p = 1; p <= totalPages; p += 1) {
    pageButtons += `<button type="button" class="sp-page-btn ${p === state.searchPage ? "is-current" : ""}" data-page="${p}" ${p === state.searchPage ? 'aria-current="page"' : ""}>${p}</button>`;
  }
  pageButtons += `<button type="button" class="sp-page-btn" data-page="${state.searchPage + 1}" aria-label="Next page" ${state.searchPage >= totalPages ? "disabled" : ""}>&rsaquo;</button>`;

  pagEl.innerHTML = pageButtons;
}

async function triggerSearchWithBriefLoad(showToastMessage) {
  state.searchError = "";
  state.searchFilters = {
    riskLevel: document.getElementById("search-risk-filter").value,
    voiceLabel: document.getElementById("search-voice-filter").value,
    category: document.getElementById("search-category-filter").value,
    dateFrom: document.getElementById("search-date-from").value,
    dateTo: document.getElementById("search-date-to").value,
  };
  state.searchPage = 1;
  await renderSearchView();
  if (showToastMessage && !state.searchError) showToast(showToastMessage, "success");
}

/* --------------------------------------------------------------------------
   11. Screen 6: Scam Patterns CRUD + Confirm Dialog
   -------------------------------------------------------------------------- */

function getPatternSeverityBadgeSvg(sev) {
  if (sev === "low") {
    return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2L4 5.4v5.8c0 5.1 3.4 9.7 8 11.3 4.6-1.6 8-6.2 8-11.3V5.4L12 2zm-1 14.2L7.2 12.4l1.4-1.4 2.4 2.4 4.8-4.8 1.4 1.4L11 16.2z"/></svg>`;
  }
  if (sev === "medium") {
    return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5L2.2 19.6a1.3 1.3 0 0 0 1.1 2h17.4a1.3 1.3 0 0 0 1.1-2L12 2.5zm1 15h-2v-2h2v2zm0-4h-2V9h2v4.5z"/></svg>`;
  }
  return `<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5L2.2 19.6a1.3 1.3 0 0 0 1.1 2h17.4a1.3 1.3 0 0 0 1.1-2L12 2.5zm1 15h-2v-2h2v2zm0-4h-2V9h2v4.5z"/></svg>`;
}

function populatePatternLanguageFilter() {
  const sel = document.getElementById("patterns-language-filter");
  const prev = state.patternFilters.language;
  const langs = state.patternOptions.languages;
  sel.innerHTML =
    `<option value="">All Languages</option>` +
    langs.map((code) => `<option value="${escapeHtml(code)}">${escapeHtml(getLanguageDisplay(code))}</option>`).join("");
  sel.value = langs.includes(prev) ? prev : "";
  state.patternFilters.language = sel.value;
}

function populatePatternCategoryFilter() {
  const sel = document.getElementById("patterns-category-filter");
  if (!sel) return;
  const prev = state.patternFilters.category;
  const cats = state.patternOptions.categories;
  sel.innerHTML =
    `<option value="">All Categories</option>` +
    cats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  sel.value = cats.includes(prev) ? prev : "";
  state.patternFilters.category = sel.value;
}

function syncPatternSeverityFilterPills(sev) {
  document.querySelectorAll("#patterns-severity-pills .pat-sev-btn").forEach((btn) => {
    const active = (btn.dataset.severity || "") === (sev || "");
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

function syncDrawerSeverityPills(sev) {
  const hiddenInput = document.getElementById("pattern-severity-select");
  if (hiddenInput) hiddenInput.value = sev || "medium";
  document.querySelectorAll("#pattern-severity-pills .pat-pick-btn").forEach((btn) => {
    const active = (btn.dataset.pickSev || "") === (sev || "medium");
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

function renderPatternDraftKeywords() {
  const container = document.getElementById("pattern-keywords-chips");
  const hiddenInput = document.getElementById("pattern-keywords-input");
  if (hiddenInput) hiddenInput.value = state.patternDraftKeywords.join(", ");
  if (!container) return;

  if (state.patternDraftKeywords.length === 0) {
    container.innerHTML = "";
    return;
  }

  container.innerHTML = state.patternDraftKeywords
    .map(
      (kw, idx) => `
      <span class="pat-kw-chip">
        <span>${escapeHtml(kw)}</span>
        <button type="button" data-remove-kw="${idx}" aria-label="Remove keyword ${escapeHtml(kw)}">&times;</button>
      </span>`
    )
    .join("");
}

function addDraftKeywordsFromRaw(rawText) {
  const parts = String(rawText || "")
    .split(",")
    .map((k) => k.trim())
    .filter(Boolean);
  let changed = false;
  parts.forEach((kw) => {
    const exists = state.patternDraftKeywords.some((k) => k.toLowerCase() === kw.toLowerCase());
    if (!exists) {
      state.patternDraftKeywords.push(kw);
      changed = true;
    }
  });
  if (changed) renderPatternDraftKeywords();
}

async function renderPatternsView() {
  const updatedEl = document.getElementById("patterns-last-updated");
  if (updatedEl) updatedEl.textContent = formatLastUpdatedNow();

  const isCurrent = nextSeq("patterns");
  const f = state.patternFilters;
  let data;
  try {
    const params = new URLSearchParams({ language: f.language, category: f.category, severity: f.severity, q: f.query.trim() });
    data = await api(`/ui/patterns?${params}`);
  } catch (error) {
    showToast(error.message, "error");
    return false;
  }
  if (!isCurrent()) return false;
  state.scamPatterns = data.items;
  state.patternOptions = { languages: data.languages, categories: data.categories };

  const kpiTotal = document.getElementById("patterns-kpi-total");
  const kpiMed = document.getElementById("patterns-kpi-medium");
  const kpiHigh = document.getElementById("patterns-kpi-high");
  if (kpiTotal) kpiTotal.textContent = String(data.total);
  if (kpiMed) kpiMed.textContent = String(data.bySeverity.medium || 0);
  if (kpiHigh) kpiHigh.textContent = String(data.bySeverity.high || 0);

  populatePatternLanguageFilter();
  populatePatternCategoryFilter();
  syncPatternSeverityFilterPills(state.patternFilters.severity);
  const filtered = data.items;

  const countEl = document.getElementById("patterns-count-label");
  if (countEl) {
    countEl.textContent = `${filtered.length} of ${data.total} patterns`;
  }

  const gridEl = document.getElementById("patterns-grid");
  const emptyEl = document.getElementById("patterns-empty-state");
  const pagEl = document.getElementById("patterns-pagination");

  if (filtered.length === 0) {
    gridEl.hidden = true;
    gridEl.innerHTML = "";
    emptyEl.hidden = false;
    pagEl.innerHTML = "";
    return;
  }

  const totalPages = Math.max(1, Math.ceil(filtered.length / PATTERNS_PAGE_SIZE));
  if (state.patternsPage > totalPages) state.patternsPage = totalPages;
  const startIdx = (state.patternsPage - 1) * PATTERNS_PAGE_SIZE;
  const pageItems = filtered.slice(startIdx, startIdx + PATTERNS_PAGE_SIZE);

  gridEl.hidden = false;
  emptyEl.hidden = true;

  gridEl.innerHTML = pageItems
    .map((p) => {
      const sevLabel = p.severity.charAt(0).toUpperCase() + p.severity.slice(1);
      const kwHtml = p.keywords
        .map((kw) => `<span class="pat-kw-pill">${escapeHtml(kw)}</span>`)
        .join("");
      return `
      <article class="pat-card" id="pattern-card-${escapeHtml(p.id)}">
        <div class="pat-card-left">
          <h2 class="pat-card-title">${escapeHtml(p.name)}</h2>
          <p class="pat-card-category">${escapeHtml(p.category)}</p>
          <div class="pat-card-keywords">${kwHtml}</div>
        </div>
        <div class="pat-card-right">
          <span class="pat-sev-badge is-${escapeHtml(p.severity)}">
            ${getPatternSeverityBadgeSvg(p.severity)}
            <span>${escapeHtml(sevLabel)}</span>
          </span>
          <span class="pat-lang-pill" title="${escapeHtml(getLanguageDisplay(p.language))}">${escapeHtml(p.language)}</span>
          <div class="pat-card-actions">
            <button type="button" class="pat-action-btn" data-edit-pattern="${escapeHtml(p.id)}">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M12 20h9" />
                <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
              </svg>
              <span>Edit</span>
            </button>
            <button type="button" class="pat-action-btn is-danger" data-delete-pattern="${escapeHtml(p.id)}">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" />
              </svg>
              <span>Delete</span>
            </button>
          </div>
        </div>
      </article>`;
    })
    .join("");

  // Pagination (matching mockup: 1, 2, 3, >)
  let pageButtons = "";
  if (state.patternsPage > 1) {
    pageButtons += `<button type="button" class="sp-page-btn" data-pat-page="${state.patternsPage - 1}" aria-label="Previous page">&lsaquo;</button>`;
  }
  for (let p = 1; p <= totalPages; p += 1) {
    pageButtons += `<button type="button" class="sp-page-btn ${p === state.patternsPage ? "is-current" : ""}" data-pat-page="${p}" ${p === state.patternsPage ? 'aria-current="page"' : ""}>${p}</button>`;
  }
  pageButtons += `<button type="button" class="sp-page-btn" data-pat-page="${state.patternsPage + 1}" aria-label="Next page" ${state.patternsPage >= totalPages ? "disabled" : ""}>&rsaquo;</button>`;
  pagEl.innerHTML = pageButtons;
}

function openPatternModal(patternId = null) {
  const modal = document.getElementById("pattern-modal");
  const errBox = document.getElementById("pattern-form-error");
  const nameInput = document.getElementById("pattern-name-input");
  const nameErr = document.getElementById("pattern-name-error");
  const kwEntry = document.getElementById("pattern-keyword-entry");

  errBox.hidden = true;
  if (nameErr) nameErr.hidden = true;
  nameInput.classList.remove("is-invalid");
  if (kwEntry) kwEntry.value = "";

  if (patternId) {
    const p = state.scamPatterns.find((item) => item.id === patternId);
    if (!p) return;
    document.getElementById("pattern-modal-title").textContent = "Edit Pattern";
    document.getElementById("pattern-save-btn").textContent = "Save";
    document.getElementById("pattern-id-input").value = p.id;
    nameInput.value = p.name;
    document.getElementById("pattern-category-input").value = p.category;
    document.getElementById("pattern-language-input").value = p.language.toLowerCase();
    syncDrawerSeverityPills(p.severity);
    state.patternDraftKeywords = [...p.keywords];
  } else {
    document.getElementById("pattern-modal-title").textContent = "Add Pattern";
    document.getElementById("pattern-save-btn").textContent = "Save";
    document.getElementById("pattern-id-input").value = "";
    document.getElementById("pattern-form").reset();
    document.getElementById("pattern-language-input").value = "en";
    syncDrawerSeverityPills("medium");
    state.patternDraftKeywords = [];
  }

  renderPatternDraftKeywords();
  modal.hidden = false;
  nameInput.focus();
}

function closePatternModal() {
  document.getElementById("pattern-modal").hidden = true;
}

async function handleSavePattern(event) {
  event.preventDefault();
  const id = document.getElementById("pattern-id-input").value.trim();
  const nameInput = document.getElementById("pattern-name-input");
  const nameErr = document.getElementById("pattern-name-error");
  const name = nameInput.value.trim();
  const category = document.getElementById("pattern-category-input").value.trim();
  const severity = document.getElementById("pattern-severity-select").value || "medium";
  const language = document.getElementById("pattern-language-input").value.trim().toLowerCase();
  const kwEntry = document.getElementById("pattern-keyword-entry");

  // Commit any keyword still typed in the entry input
  if (kwEntry && kwEntry.value.trim()) {
    addDraftKeywordsFromRaw(kwEntry.value);
    kwEntry.value = "";
  }

  const keywords = [...state.patternDraftKeywords];
  const errBox = document.getElementById("pattern-form-error");
  const errMsg = document.getElementById("pattern-form-error-message");

  errBox.hidden = true;
  if (!name) {
    if (nameErr) nameErr.hidden = false;
    nameInput.classList.add("is-invalid");
    nameInput.focus();
    return;
  }
  if (nameErr) nameErr.hidden = true;
  nameInput.classList.remove("is-invalid");

  if (!category) {
    errMsg.textContent = "Please choose or enter a scam category.";
    errBox.hidden = false;
    return;
  }
  if (!/^[a-z]{2}$/.test(language)) {
    errMsg.textContent = "Language must be a two-letter code such as en, es, fr, de, or ur.";
    errBox.hidden = false;
    return;
  }
  if (keywords.length === 0) {
    errMsg.textContent = "Please add at least one keyword or phrase.";
    errBox.hidden = false;
    return;
  }

  try {
    const body = { name, category, keywords, severity, language };
    await sendJson(id ? `/ui/patterns/${encodeURIComponent(id)}` : "/ui/patterns", id ? "PUT" : "POST", body);
  } catch (error) {
    errMsg.textContent = error.message;
    errBox.hidden = false;
    return;
  }
  if (!id) state.patternsPage = 1;
  showToast(`${id ? "Updated" : "Added"} pattern “${name}”`, "success");
  closePatternModal();
  renderPatternsView();
}

function openDeleteConfirm(patternId) {
  const p = state.scamPatterns.find((item) => item.id === patternId);
  if (!p) return;
  state.pendingDeletePatternId = patternId;
  document.getElementById("confirm-modal-message").textContent =
    `Are you sure you want to delete “${p.name}” (${p.category}, ${p.language})?`;
  document.getElementById("confirm-modal").hidden = false;
  document.getElementById("confirm-ok-btn").focus();
}

function closeDeleteConfirm() {
  state.pendingDeletePatternId = null;
  document.getElementById("confirm-modal").hidden = true;
}

async function confirmDeletePattern() {
  if (!state.pendingDeletePatternId) return;
  const target = state.scamPatterns.find((p) => p.id === state.pendingDeletePatternId);
  const id = state.pendingDeletePatternId;
  closeDeleteConfirm();
  try {
    await api(`/ui/patterns/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (target) showToast(`Deleted pattern “${target.name}”`, "success");
  } catch (error) {
    showToast(error.message, "error");
  }
  renderPatternsView();
}

/* --------------------------------------------------------------------------
   12. Screen 7: Users Management View
   -------------------------------------------------------------------------- */

function getUserInitials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "??";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function updateUsersStatusCards(mode, errorText) {
  const loadingCard = document.getElementById("users-card-loading");
  const emptyCard = document.getElementById("users-card-empty");
  const errorCard = document.getElementById("users-card-error");
  const errTextEl = document.getElementById("users-card-error-text");

  if (loadingCard) loadingCard.classList.toggle("is-highlighted", mode === "loading");
  if (emptyCard) emptyCard.classList.toggle("is-highlighted", mode === "empty");
  if (errorCard) errorCard.classList.toggle("is-highlighted", mode === "error");
  if (errTextEl) {
    errTextEl.textContent = errorText || "Something went wrong. Please try again.";
  }
}

function clearAddUserFieldErrors() {
  const nameInput = document.getElementById("new-user-name");
  const emailInput = document.getElementById("new-user-email");
  const nameErr = document.getElementById("new-user-name-error");
  const emailErr = document.getElementById("new-user-email-error");
  const errBox = document.getElementById("add-user-error");
  if (nameInput) nameInput.classList.remove("is-invalid");
  if (emailInput) emailInput.classList.remove("is-invalid");
  if (nameErr) nameErr.hidden = true;
  if (emailErr) emailErr.hidden = true;
  if (errBox) errBox.hidden = true;
}

function openAddUserModal() {
  clearAddUserFieldErrors();
  document.getElementById("add-user-form").reset();
  document.getElementById("add-user-modal").hidden = false;
  document.getElementById("new-user-name").focus();
}

function closeAddUserModal() {
  document.getElementById("add-user-modal").hidden = true;
}

async function renderUsersView() {
  const updatedEl = document.getElementById("users-last-updated");
  if (updatedEl) updatedEl.textContent = formatLastUpdatedNow();

  const sortSel = document.getElementById("users-sort-select");
  if (sortSel) sortSel.value = state.usersSort;

  const tableWrap = document.getElementById("users-table-wrap");
  const loadingEl = document.getElementById("users-loading-state");
  const emptyEl = document.getElementById("users-empty-state");
  const tbody = document.getElementById("users-tbody");
  const pagEl = document.getElementById("users-pagination");
  const countEl = document.getElementById("users-count-label");

  if (state.usersLoading) {
    tableWrap.hidden = true;
    emptyEl.hidden = true;
    loadingEl.hidden = false;
    pagEl.innerHTML = "";
    updateUsersStatusCards("loading", "");
    return;
  }

  const isCurrent = nextSeq("users");
  let data = { items: [], total: 0, newThisMonth: 0, withHighRisk: 0 };
  state.usersError = "";
  try {
    const params = new URLSearchParams({ q: state.userSearchQuery.trim(), sort: state.usersSort });
    data = await api(`/ui/users?${params}`);
  } catch (error) {
    state.usersError = error.message;
  }
  if (!isCurrent()) return;
  loadingEl.hidden = true;

  document.getElementById("users-kpi-total").textContent = String(data.total);
  document.getElementById("users-kpi-new-month").textContent = String(data.newThisMonth);
  document.getElementById("users-kpi-high-risk").textContent = String(data.withHighRisk);
  const enriched = data.items.map((u) => ({ ...u, avIdx: getAvatarIndex(u.name) % 5 + 1 }));

  if (countEl) {
    countEl.textContent = `${enriched.length} of ${data.total} users`;
  }

  if (enriched.length === 0) {
    tableWrap.hidden = true;
    emptyEl.hidden = false;
    tbody.innerHTML = "";
    pagEl.innerHTML = "";
    updateUsersStatusCards(state.usersError ? "error" : "empty", state.usersError);
    return;
  }

  const totalPages = Math.max(1, Math.ceil(enriched.length / USERS_PAGE_SIZE));
  if (state.usersRevealEmail) {
    const found = enriched.findIndex((u) => u.email === state.usersRevealEmail);
    if (found >= 0) state.usersPage = Math.floor(found / USERS_PAGE_SIZE) + 1;
    state.usersRevealEmail = "";
  }
  if (state.usersPage > totalPages) state.usersPage = totalPages;
  const startIdx = (state.usersPage - 1) * USERS_PAGE_SIZE;
  const pageItems = enriched.slice(startIdx, startIdx + USERS_PAGE_SIZE);

  tableWrap.hidden = false;
  emptyEl.hidden = true;
  updateUsersStatusCards(state.usersError ? "error" : "", state.usersError);

  tbody.innerHTML = pageItems
    .map((u) => {
      const initials = getUserInitials(u.name);
      const highClass = u.highCount > 0 ? "users-high-nonzero" : "users-high-zero";
      return `
        <tr>
          <td class="text-center">
            <span class="user-avatar-circle av-${u.avIdx}" aria-hidden="true">${escapeHtml(initials)}</span>
          </td>
          <td class="users-name-cell">${escapeHtml(u.name)}</td>
          <td>${escapeHtml(u.email)}</td>
          <td class="tabular">${escapeHtml(formatDate(u.registeredAt))}</td>
          <td class="text-center tabular">${u.uploadCount}</td>
          <td class="text-center tabular ${highClass}">${u.highCount}</td>
          <td class="text-center">
            <a href="#/history/${encodeURIComponent(u.id)}" class="btn-table-pill">View History</a>
          </td>
        </tr>`;
    })
    .join("");

  let pageButtons = "";
  if (state.usersPage > 1) {
    pageButtons += `<button type="button" class="sp-page-btn" data-user-page="${state.usersPage - 1}" aria-label="Previous page">&lsaquo;</button>`;
  }
  for (let p = 1; p <= totalPages; p += 1) {
    pageButtons += `<button type="button" class="sp-page-btn ${p === state.usersPage ? "is-current" : ""}" data-user-page="${p}" ${p === state.usersPage ? 'aria-current="page"' : ""}>${p}</button>`;
  }
  pageButtons += `<button type="button" class="sp-page-btn" data-user-page="${state.usersPage + 1}" aria-label="Next page" ${state.usersPage >= totalPages ? "disabled" : ""}>&rsaquo;</button>`;
  pagEl.innerHTML = pageButtons;
}

async function handleAddUser(event) {
  event.preventDefault();
  const nameInput = document.getElementById("new-user-name");
  const emailInput = document.getElementById("new-user-email");
  const nameErr = document.getElementById("new-user-name-error");
  const nameErrText = document.getElementById("new-user-name-error-text");
  const emailErr = document.getElementById("new-user-email-error");
  const emailErrText = document.getElementById("new-user-email-error-text");

  clearAddUserFieldErrors();

  const name = nameInput.value.trim();
  const email = emailInput.value.trim().toLowerCase();
  let hasError = false;

  if (name.length < 2) {
    if (nameErrText) nameErrText.textContent = "Name is required";
    if (nameErr) nameErr.hidden = false;
    nameInput.classList.add("is-invalid");
    hasError = true;
  }

  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    if (emailErrText) emailErrText.textContent = "Enter a valid email";
    if (emailErr) emailErr.hidden = false;
    emailInput.classList.add("is-invalid");
    hasError = true;
  }

  if (hasError) {
    if (nameInput.classList.contains("is-invalid")) nameInput.focus();
    else emailInput.focus();
    return;
  }

  try {
    await sendJson("/ui/users", "POST", { name, email });
  } catch (error) {
    if (error.status === 409) {
      if (emailErrText) emailErrText.textContent = "This email already exists";
      if (emailErr) emailErr.hidden = false;
      emailInput.classList.add("is-invalid");
    } else {
      showToast(error.message, "error");
    }
    return;
  }
  // Show the person just added: drop any search that could hide them; the list then opens on their page.
  state.userSearchQuery = "";
  document.getElementById("users-search-input").value = "";
  state.usersRevealEmail = email;
  closeAddUserModal();
  renderUsersView();
  showToast(`Added user “${name}”`, "success");
}

/* --------------------------------------------------------------------------
   13. Event Wiring & Initialization
   -------------------------------------------------------------------------- */

function bindEvents() {
  // Hash navigation
  window.addEventListener("hashchange", handleRouteChange);

  // Mobile sidebar controls
  // Narrow screens slide the sidebar over the page; wide screens collapse it and give the page the room.
  const wide = window.matchMedia("(min-width: 981px)");
  const shell = document.getElementById("app-shell");
  const toggle = document.getElementById("menu-toggle-btn");
  toggle.addEventListener("click", () => {
    if (!wide.matches) return openMobileSidebar();
    shell.classList.remove("sidebar-collapsed");
    toggle.setAttribute("aria-expanded", "true");
  });
  document.getElementById("sidebar-close-btn").addEventListener("click", () => {
    if (!wide.matches) return closeMobileSidebar();
    shell.classList.add("sidebar-collapsed");
    toggle.setAttribute("aria-expanded", "false");
    toggle.focus();
  });
  document.getElementById("sidebar-backdrop").addEventListener("click", closeMobileSidebar);

  // Escape closes modals or mobile menu
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!document.getElementById("pattern-modal").hidden) closePatternModal();
      else if (!document.getElementById("confirm-modal").hidden) closeDeleteConfirm();
      else if (!document.getElementById("add-user-modal").hidden) closeAddUserModal();
      else closeMobileSidebar();
    }
  });

  // Upload screen
  const dropzone = document.getElementById("upload-dropzone");
  const fileInput = document.getElementById("upload-file-input");

  dropzone.addEventListener("click", () => {
    if (!state.isAnalyzing) fileInput.click();
  });
  dropzone.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && !state.isAnalyzing) {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files[0]) validateAndSelectFile(fileInput.files[0]);
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      if (!state.isAnalyzing) dropzone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzone.classList.remove("is-dragover");
    });
  });
  dropzone.addEventListener("drop", (e) => {
    if (state.isAnalyzing) return;
    const dropped = e.dataTransfer?.files?.[0];
    if (dropped) validateAndSelectFile(dropped);
  });

  document.getElementById("remove-file-btn").addEventListener("click", resetUploadSelection);
  document.getElementById("upload-reset-btn").addEventListener("click", () => {
    document.getElementById("upload-source-select").value = "Phone Call";
    resetUploadSelection();
  });
  document.getElementById("upload-form").addEventListener("submit", runUploadAnalysis);

  const statusViewResultBtn = document.getElementById("status-view-result-btn");
  if (statusViewResultBtn) {
    statusViewResultBtn.addEventListener("click", () => {
      window.location.hash = `#/result/${encodeURIComponent(state.currentResultId || "")}`;
    });
  }

  // Result screen
  document.getElementById("result-switch-select").addEventListener("change", (e) => {
    if (e.target.value) {
      window.location.hash = `#/result/${encodeURIComponent(e.target.value)}`;
    }
  });
  document.getElementById("result-print-btn").addEventListener("click", () => window.print());
  document.getElementById("copy-transcript-btn").addEventListener("click", () => {
    const record = getAnalysisById(state.currentResultId);
    if (!record) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(record.transcript).then(
        () => showToast("Transcript copied to clipboard", "success"),
        () => showToast("Could not copy transcript", "error")
      );
    } else {
      showToast("Clipboard access is unavailable in this browser", "error");
    }
  });

  // History screen
  document.getElementById("history-user-select").addEventListener("change", (e) => {
    state.selectedHistoryUserId = e.target.value;
    state.historyVisibleCount = 3;
    renderHistoryView(state.selectedHistoryUserId, true);
  });
  document.getElementById("history-search-input").addEventListener("input", (e) => {
    state.historySearchQuery = e.target.value;
    state.historyVisibleCount = 3;
    renderHistoryView(state.selectedHistoryUserId, false);
  });
  document.getElementById("history-filter-pills").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-risk-filter]");
    if (!btn) return;
    state.historyRiskFilter = btn.getAttribute("data-risk-filter") || "";
    state.historyVisibleCount = 3;
    renderHistoryView(state.selectedHistoryUserId, false);
  });
  document.getElementById("history-sort-select").addEventListener("change", (e) => {
    state.historySort = e.target.value;
    state.historyVisibleCount = 3;
    renderHistoryView(state.selectedHistoryUserId, false);
  });
  document.getElementById("history-load-more-btn").addEventListener("click", () => {
    state.historyVisibleCount = state.historyVisibleCount < state.historyTotal ? state.historyTotal : 3;
    renderHistoryView(state.selectedHistoryUserId, false);
  });
  document.getElementById("history-reset-filters-btn").addEventListener("click", () => {
    state.historyRiskFilter = "";
    state.historySearchQuery = "";
    state.historyVisibleCount = 3;
    renderHistoryView(state.selectedHistoryUserId, false);
  });
  document.getElementById("history-empty-upload-btn").addEventListener("click", () => {
    window.location.hash = `#/upload/${encodeURIComponent(state.selectedHistoryUserId)}`;
  });

  // Dashboard refresh button
  const dashRefreshBtn = document.getElementById("dashboard-refresh-btn");
  if (dashRefreshBtn) {
    dashRefreshBtn.addEventListener("click", () => {
      dashRefreshBtn.classList.add("is-spinning");
      dashRefreshBtn.disabled = true;
      renderDashboardView().then((ok) => {
        dashRefreshBtn.classList.remove("is-spinning");
        dashRefreshBtn.disabled = false;
        if (ok) showToast("Dashboard refreshed", "success");
      });
    });
  }

  // Search screen
  document.getElementById("search-risk-pills").addEventListener("click", (e) => {
    const pill = e.target.closest("[data-risk]");
    if (!pill) return;
    const risk = pill.dataset.risk || "";
    syncSearchRiskPills(risk);
    state.searchFilters.riskLevel = risk;
    state.searchError = "";
    state.searchPage = 1;
    renderSearchView();
  });

  document.getElementById("search-voice-filter").addEventListener("change", (e) => {
    state.searchFilters.voiceLabel = e.target.value;
    state.searchError = "";
    state.searchPage = 1;
    renderSearchView();
  });

  document.getElementById("search-category-filter").addEventListener("change", (e) => {
    state.searchFilters.category = e.target.value;
    state.searchError = "";
    state.searchPage = 1;
    renderSearchView();
  });

  document.getElementById("search-sort-select").addEventListener("change", (e) => {
    state.searchSort = e.target.value || "newest";
    state.searchPage = 1;
    renderSearchView();
  });

  document.getElementById("search-active-chips").addEventListener("click", (e) => {
    const removeBtn = e.target.closest("[data-remove-filter]");
    if (!removeBtn) return;
    const key = removeBtn.dataset.removeFilter;
    if (key in state.searchFilters) {
      state.searchFilters[key] = "";
      state.searchError = "";
      state.searchPage = 1;
      renderSearchView();
    }
  });

  document.getElementById("search-filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    triggerSearchWithBriefLoad("");
  });

  function resetSearchFilters() {
    document.getElementById("search-filter-form").reset();
    state.searchFilters = { riskLevel: "", voiceLabel: "", category: "", dateFrom: "", dateTo: "" };
    state.searchError = "";
    state.searchLoading = false;
    state.searchPage = 1;
    syncSearchRiskPills("");
    renderSearchView();
  }

  document.getElementById("search-reset-btn").addEventListener("click", resetSearchFilters);
  document.getElementById("search-empty-reset-btn").addEventListener("click", resetSearchFilters);

  const searchRefreshBtn = document.getElementById("search-refresh-btn");
  if (searchRefreshBtn) {
    searchRefreshBtn.addEventListener("click", () => {
      searchRefreshBtn.classList.add("is-spinning");
      triggerSearchWithBriefLoad("Search results refreshed");
      window.setTimeout(() => {
        searchRefreshBtn.classList.remove("is-spinning");
      }, 420);
    });
  }

  const searchRetryBtn = document.getElementById("search-retry-btn");
  if (searchRetryBtn) {
    searchRetryBtn.addEventListener("click", () => {
      const from = document.getElementById("search-date-from").value;
      const to = document.getElementById("search-date-to").value;
      if (from && to && from > to) {
        document.getElementById("search-date-from").value = "";
        document.getElementById("search-date-to").value = "";
        state.searchFilters.dateFrom = "";
        state.searchFilters.dateTo = "";
      }
      state.searchError = "";
      triggerSearchWithBriefLoad("Search refreshed");
    });
  }

  document.getElementById("search-pagination").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-page]");
    if (!btn || btn.disabled) return;
    const page = Number(btn.dataset.page);
    if (!Number.isNaN(page) && page >= 1) {
      state.searchPage = page;
      renderSearchView();
    }
  });

  // Scam Patterns screen
  document.getElementById("patterns-language-filter").addEventListener("change", (e) => {
    state.patternFilters.language = e.target.value;
    state.patternsPage = 1;
    renderPatternsView();
  });
  document.getElementById("patterns-category-filter").addEventListener("change", (e) => {
    state.patternFilters.category = e.target.value;
    state.patternsPage = 1;
    renderPatternsView();
  });
  document.getElementById("patterns-severity-pills").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-severity]");
    if (!btn) return;
    state.patternFilters.severity = btn.dataset.severity || "";
    state.patternsPage = 1;
    renderPatternsView();
  });
  document.getElementById("patterns-search-input").addEventListener("input", (e) => {
    state.patternFilters.query = e.target.value;
    state.patternsPage = 1;
    renderPatternsView();
  });

  const patternsRefreshBtn = document.getElementById("patterns-refresh-btn");
  if (patternsRefreshBtn) {
    patternsRefreshBtn.addEventListener("click", () => {
      patternsRefreshBtn.classList.add("is-spinning");
      renderPatternsView().then((ok) => {
        patternsRefreshBtn.classList.remove("is-spinning");
        if (ok !== false) showToast("Scam patterns refreshed", "success");
      });
    });
  }

  document.getElementById("pattern-add-btn").addEventListener("click", () => openPatternModal(null));
  document.getElementById("patterns-empty-add-btn").addEventListener("click", () => openPatternModal(null));
  document.getElementById("patterns-empty-reset-btn").addEventListener("click", () => {
    state.patternFilters = { language: "", category: "", severity: "", query: "" };
    state.patternsPage = 1;
    document.getElementById("patterns-search-input").value = "";
    renderPatternsView();
  });

  document.getElementById("patterns-grid").addEventListener("click", (e) => {
    const editBtn = e.target.closest("[data-edit-pattern]");
    if (editBtn) {
      openPatternModal(editBtn.dataset.editPattern);
      return;
    }
    const delBtn = e.target.closest("[data-delete-pattern]");
    if (delBtn) {
      openDeleteConfirm(delBtn.dataset.deletePattern);
    }
  });

  document.getElementById("patterns-pagination").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-pat-page]");
    if (!btn || btn.disabled) return;
    const page = Number(btn.dataset.patPage);
    if (!Number.isNaN(page) && page >= 1) {
      state.patternsPage = page;
      renderPatternsView();
    }
  });

  // Pattern drawer & confirm modal
  document.getElementById("pattern-modal-close-btn").addEventListener("click", closePatternModal);
  document.getElementById("pattern-cancel-btn").addEventListener("click", closePatternModal);
  document.getElementById("pattern-form").addEventListener("submit", handleSavePattern);
  document.getElementById("pattern-modal").addEventListener("click", (e) => {
    if (e.target.id === "pattern-modal") closePatternModal();
  });

  document.getElementById("pattern-name-input").addEventListener("input", (e) => {
    if (e.target.value.trim()) {
      e.target.classList.remove("is-invalid");
      document.getElementById("pattern-name-error").hidden = true;
    }
  });

  document.getElementById("pattern-keyword-entry").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      const val = e.target.value;
      if (val.trim()) {
        addDraftKeywordsFromRaw(val);
        e.target.value = "";
      }
    }
  });

  document.getElementById("pattern-keywords-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-remove-kw]");
    if (!btn) return;
    const idx = Number(btn.dataset.removeKw);
    if (!Number.isNaN(idx) && idx >= 0 && idx < state.patternDraftKeywords.length) {
      state.patternDraftKeywords.splice(idx, 1);
      renderPatternDraftKeywords();
    }
  });

  document.getElementById("pattern-severity-pills").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-pick-sev]");
    if (!btn) return;
    syncDrawerSeverityPills(btn.dataset.pickSev);
  });

  document.getElementById("confirm-close-btn").addEventListener("click", closeDeleteConfirm);
  document.getElementById("confirm-cancel-btn").addEventListener("click", closeDeleteConfirm);
  document.getElementById("confirm-ok-btn").addEventListener("click", confirmDeletePattern);
  document.getElementById("confirm-modal").addEventListener("click", (e) => {
    if (e.target.id === "confirm-modal") closeDeleteConfirm();
  });

  // Users screen
  document.getElementById("users-open-add-btn").addEventListener("click", openAddUserModal);
  document.getElementById("add-user-close-btn").addEventListener("click", closeAddUserModal);
  document.getElementById("add-user-cancel-btn").addEventListener("click", closeAddUserModal);
  document.getElementById("add-user-modal").addEventListener("click", (e) => {
    if (e.target.id === "add-user-modal") closeAddUserModal();
  });
  document.getElementById("add-user-form").addEventListener("submit", handleAddUser);

  document.getElementById("new-user-name").addEventListener("input", (e) => {
    e.target.classList.remove("is-invalid");
    document.getElementById("new-user-name-error").hidden = true;
  });
  document.getElementById("new-user-email").addEventListener("input", (e) => {
    e.target.classList.remove("is-invalid");
    document.getElementById("new-user-email-error").hidden = true;
  });

  document.getElementById("users-search-input").addEventListener("input", (e) => {
    state.userSearchQuery = e.target.value;
    state.usersPage = 1;
    renderUsersView();
  });
  document.getElementById("users-sort-select").addEventListener("change", (e) => {
    state.usersSort = e.target.value || "name_asc";
    state.usersPage = 1;
    renderUsersView();
  });
  document.getElementById("users-empty-reset-btn").addEventListener("click", () => {
    state.userSearchQuery = "";
    state.usersPage = 1;
    document.getElementById("users-search-input").value = "";
    renderUsersView();
  });
  document.getElementById("users-pagination").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-user-page]");
    if (!btn || btn.disabled) return;
    const page = Number(btn.dataset.userPage);
    if (!Number.isNaN(page) && page >= 1) {
      state.usersPage = page;
      renderUsersView();
    }
  });

  const usersRefreshBtn = document.getElementById("users-refresh-btn");
  if (usersRefreshBtn) {
    usersRefreshBtn.addEventListener("click", () => {
      usersRefreshBtn.classList.add("is-spinning");
      renderUsersView().then(() => {
        usersRefreshBtn.classList.remove("is-spinning");
        if (!state.usersError) showToast("Users refreshed", "success");
      });
    });
  }

  const usersRetryBtn = document.getElementById("users-retry-btn");
  if (usersRetryBtn) {
    usersRetryBtn.addEventListener("click", () => {
      renderUsersView();
    });
  }
}

function initApp() {
  bindEvents();

  if (!window.location.hash) {
    window.location.hash = "#/upload";
  } else {
    handleRouteChange();
  }
}

document.addEventListener("DOMContentLoaded", initApp);
