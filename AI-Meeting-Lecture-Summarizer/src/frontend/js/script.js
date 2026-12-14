"use strict";

/**
 * NotePulse AI — Frontend Application Logic (Vanilla ES6+)
 * Security rule: NEVER inject untrusted or AI-generated content via innerHTML.
 * Use createElement + textContent everywhere.
 */

const TOKEN_STORAGE_KEY = "notepulse_auth_token";
const THEME_STORAGE_KEY = "notepulse_theme";
const API_BASE = "/api";

const ALLOWED_DOCUMENT_AND_AUDIO_EXT = [
  ".pdf",
  ".docx",
  ".txt",
  ".mp3",
  ".wav",
  ".m4a",
  ".webm",
  ".ogg",
];
const ALLOWED_AUDIO_EXT = [".mp3", ".wav", ".m4a", ".webm", ".ogg"];
const SUPPORT_EMAIL = "support@notepulseai.com";

const state = {
  token: localStorage.getItem(TOKEN_STORAGE_KEY) || "",
  user: null,
  authMode: "login",
  files: [],
  summaries: [],
  meetings: [],
  activeSummary: null,
  activeAudioResult: null,
  health: null,

  // Live Meeting & Real-Time WebRTC Room state
  lobbyMode: "start",
  activeMeeting: null,
  meetingRole: "host", // "host" | "guest"
  meetingDisplayName: "Host",
  meetingTimerId: null,
  meetingElapsedSeconds: 0,
  meetingPaused: false,
  meetingAutoSaveId: null,

  // Host audio recording for AI transcription
  meetingRecorder: null,
  meetingAudioChunks: [],
  meetingAudioBlob: null,
  meetingRecStream: null,
  meetingSpeechRec: null,
  meetingCaptionsActive: false,

  // WebSocket + WebRTC real-time calling
  meetingWs: null,
  selfPeerId: "",
  localCallStream: null,
  micEnabled: false,
  camEnabled: false,
  peers: new Map(), // peerId -> { meta, pc, remoteStream, audioEl }
  chatMessages: [],

  // Audio-to-Summary state
  audioSelectedFile: null,
  audioRecorder: null,
  audioChunks: [],
  audioMicStream: null,
  audioRecTimerId: null,
  audioRecSeconds: 0,
  audioRecPaused: false,
  audioPreviewUrl: "",
};

// ---------------------------------------------------------------------------
// DOM Helper Utilities
// ---------------------------------------------------------------------------

function el(id) {
  return document.getElementById(id);
}

function makeNode(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function clearNode(node) {
  while (node && node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function showToast(message, type = "info") {
  const container = el("toast-container");
  const toast = makeNode("div", `toast ${type}`, message);
  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 3800);
}

function showGlobalAlert(message, isError = false) {
  const banner = el("global-alert");
  el("global-alert-text").textContent = message;
  banner.classList.toggle("error", isError);
  banner.classList.remove("hidden");
}

function hideGlobalAlert() {
  el("global-alert").classList.add("hidden");
}

function setInlineError(id, message) {
  const node = el(id);
  if (!node) return;
  if (!message) {
    node.textContent = "";
    node.classList.add("hidden");
    return;
  }
  node.textContent = message;
  node.classList.remove("hidden");
}

function formatBytes(bytes) {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatTimeShort(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

function formatDurationHMS(totalSeconds) {
  const sec = Math.max(0, Math.floor(totalSeconds || 0));
  const hrs = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  const rem = sec % 60;
  return [hrs, mins, rem].map((v) => String(v).padStart(2, "0")).join(":");
}

function formatDurationReadable(totalSeconds) {
  const sec = Math.max(0, Math.floor(totalSeconds || 0));
  if (sec < 60) return `${sec}s`;
  const hrs = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  const rem = sec % 60;
  if (hrs > 0) return `${hrs}h ${mins}m ${rem}s`;
  return `${mins}m ${rem}s`;
}

function formatShortFilename(filename, maxChars = 16) {
  const raw = String(filename || "").trim();
  if (!raw) return "Untitled";
  if (raw.length <= maxChars) return raw;

  const lastDot = raw.lastIndexOf(".");
  const hasExt = lastDot > 0 && raw.length - lastDot <= 7;
  const ext = hasExt ? raw.slice(lastDot) : "";
  const stem = hasExt ? raw.slice(0, lastDot) : raw;

  const keepLen = Math.max(10, Math.min(14, maxChars - ext.length - 1));
  if (stem.length <= keepLen) return raw;
  return `${stem.slice(0, keepLen).trimEnd()}…${ext}`;
}

function parseParticipantsInput(raw) {
  return (raw || "")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
}

function extractRoomCodeFromInput(raw) {
  const val = (raw || "").trim();
  if (!val) return "";
  try {
    if (val.includes("://") || val.includes("join=")) {
      const parsed = new URL(val, window.location.origin);
      const param = parsed.searchParams.get("join");
      if (param) return param.trim().toLowerCase();
    }
  } catch (_e) {
    // fallback to bare code parsing
  }
  return val.replace(/^#/, "").trim().toLowerCase();
}

function buildMeetingInviteUrl(roomCode) {
  if (!roomCode) return "";
  return `${window.location.origin}/?join=${encodeURIComponent(roomCode)}`;
}

function getInitials(name) {
  const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function pickRecorderMimeType() {
  if (typeof MediaRecorder === "undefined") {
    return { mimeType: "", extension: ".webm" };
  }
  const candidates = [
    { mimeType: "audio/webm;codecs=opus", extension: ".webm" },
    { mimeType: "audio/webm", extension: ".webm" },
    { mimeType: "audio/ogg;codecs=opus", extension: ".ogg" },
    { mimeType: "audio/ogg", extension: ".ogg" },
    { mimeType: "audio/mp4", extension: ".m4a" },
  ];
  for (const item of candidates) {
    if (MediaRecorder.isTypeSupported(item.mimeType)) {
      return item;
    }
  }
  return { mimeType: "", extension: ".webm" };
}

function buildActionItemsTable(actionItems) {
  const tableWrap = makeNode("div", "table-wrap");
  const table = makeNode("table", "data-table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["Task", "Owner", "Due Date", "Priority"].forEach((h) => headRow.appendChild(makeNode("th", "", h)));
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  actionItems.forEach((item) => {
    const tr = document.createElement("tr");
    tr.appendChild(makeNode("td", "", item.task));
    tr.appendChild(makeNode("td", "", item.owner || "Unassigned"));
    tr.appendChild(makeNode("td", "", item.due_date || "Not specified"));
    const prTd = document.createElement("td");
    const prClass = `pill-${(item.priority || "medium").toLowerCase()}`;
    prTd.appendChild(makeNode("span", `pill ${prClass}`, item.priority || "Medium"));
    tr.appendChild(prTd);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  return tableWrap;
}

// ---------------------------------------------------------------------------
// API Request & XHR Upload Helpers
// ---------------------------------------------------------------------------

async function apiFetch(path, options = {}) {
  const headers = Object.assign({}, options.headers || {});
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers,
    body: options.json !== undefined ? JSON.stringify(options.json) : options.body,
  });

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  } else {
    data = await response.text();
  }

  if (!response.ok) {
    const detail =
      data && typeof data === "object" && data.detail
        ? data.detail
        : `Request failed (HTTP ${response.status})`;
    if (response.status === 401 && state.token && !path.startsWith("/auth/login")) {
      signOut(false);
    }
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }

  return data;
}

function uploadFileXhr(file, onProgress) {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    formData.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/files/upload`, true);
    if (state.token) {
      xhr.setRequestHeader("Authorization", `Bearer ${state.token}`);
    }

    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && typeof onProgress === "function") {
        const percent = Math.round((event.loaded / event.total) * 100);
        onProgress(percent);
      }
    });

    xhr.addEventListener("load", () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch (_e) {
        data = null;
      }

      if (xhr.status >= 200 && xhr.status < 300 && data) {
        resolve(data);
      } else {
        if (xhr.status === 401 && state.token) {
          signOut(false);
        }
        const msg = data && data.detail ? data.detail : `Upload failed (HTTP ${xhr.status}).`;
        reject(new Error(msg));
      }
    });

    xhr.addEventListener("error", () => {
      reject(new Error("Network error while uploading file."));
    });

    xhr.send(formData);
  });
}

// ---------------------------------------------------------------------------
// Theme, Navigation & Header -> Footer Smooth Scroll
// ---------------------------------------------------------------------------

function initTheme() {
  const saved = localStorage.getItem(THEME_STORAGE_KEY) || "light";
  document.documentElement.setAttribute("data-theme", saved);
  el("theme-toggle-btn").textContent = saved === "dark" ? "☀️" : "🌙";
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "light";
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem(THEME_STORAGE_KEY, next);
  el("theme-toggle-btn").textContent = next === "dark" ? "☀️" : "🌙";
}

function switchView(viewName) {
  const titles = {
    studio: "Studio",
    meetings: "Live Meeting",
    audio: "Audio to Summary",
    files: "My Files",
    history: "History",
  };
  el("page-title").textContent = titles[viewName] || "Studio";

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("active", section.id === `view-${viewName}`);
  });

  el("sidebar").classList.remove("open");
  el("sidebar-backdrop").classList.remove("open");

  if (viewName === "files" && state.user) {
    loadFiles();
  } else if (viewName === "history" && state.user) {
    loadSummaries();
  } else if (viewName === "meetings" && state.user) {
    loadMeetings();
  }
}

function closeFooterPopovers() {
  document.querySelectorAll(".footer-hover-item").forEach((item) => {
    item.classList.remove("is-open");
    const btn = item.querySelector(".footer-option-btn");
    if (btn) btn.setAttribute("aria-expanded", "false");
  });
}

function openFooterPopover(wrapId, scrollIntoView = false) {
  const wrap = el(wrapId);
  if (!wrap) return;
  const wasOpen = wrap.classList.contains("is-open");
  closeFooterPopovers();
  if (!wasOpen || scrollIntoView) {
    wrap.classList.add("is-open");
    const btn = wrap.querySelector(".footer-option-btn");
    if (btn) btn.setAttribute("aria-expanded", "true");
  }
  const card = wrap.querySelector(".footer-popover-card");
  if (scrollIntoView && card) {
    el("site-footer")?.scrollIntoView({ behavior: "smooth", block: "end" });
    card.classList.add("footer-highlight");
    setTimeout(() => {
      card.classList.remove("footer-highlight");
    }, 2200);
  }
}

// ---------------------------------------------------------------------------
// System Health Status
// ---------------------------------------------------------------------------

async function loadHealth() {
  try {
    const health = await apiFetch("/health");
    state.health = health;

    const dbOk = health.database === "connected";
    const aiOk = Boolean(health.ai_configured);

    const dropzoneLimit = el("dropzone-limit");
    if (dropzoneLimit) {
      dropzoneLimit.textContent = `Maximum file size: ${health.max_file_size_mb} MB`;
    }

    if (!dbOk) {
      showGlobalAlert(
        "MongoDB is not reachable right now. Start your MongoDB service to save meetings, files, and summaries.",
        true
      );
    } else if (!aiOk) {
      showGlobalAlert(
        `AI provider "${health.ai_provider}" is not configured yet. Add GEMINI_API_KEY or OPENAI_API_KEY to .env to enable real AI summarization and audio transcription.`,
        false
      );
    } else {
      hideGlobalAlert();
    }
  } catch (err) {
    showGlobalAlert(`Cannot reach backend API: ${err.message}`, true);
  }
}

// ---------------------------------------------------------------------------
// Authentication
// ---------------------------------------------------------------------------

function openAuthModal(mode = "login") {
  setAuthMode(mode);
  setInlineError("auth-error", "");
  el("auth-modal").classList.remove("hidden");
  el("auth-email").focus();
}

function closeAuthModal() {
  el("auth-modal").classList.add("hidden");
}

function setAuthMode(mode) {
  state.authMode = mode;
  document.querySelectorAll(".auth-tab[data-auth-mode]").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.authMode === mode);
  });
  const isRegister = mode === "register";
  el("auth-modal-title").textContent = isRegister
    ? "Create your NotePulse AI account"
    : "Sign in to NotePulse AI";
  el("auth-name-field").classList.toggle("hidden", !isRegister);
  el("auth-name").required = isRegister;
  el("auth-submit-btn").textContent = isRegister ? "Create Account" : "Sign In";
  el("auth-password").setAttribute("autocomplete", isRegister ? "new-password" : "current-password");
}

function renderAuthArea() {
  const area = el("auth-area");
  clearNode(area);

  if (!state.user) {
    const signInBtn = makeNode("button", "btn btn-primary btn-sm", "Sign In");
    signInBtn.type = "button";
    signInBtn.addEventListener("click", () => openAuthModal("login"));
    area.appendChild(signInBtn);
    return;
  }

  const chip = makeNode("div", "user-chip");
  chip.appendChild(makeNode("span", "user-name", state.user.name));
  const secBtn = makeNode("button", "btn btn-secondary btn-sm", "Security");
  secBtn.type = "button";
  secBtn.addEventListener("click", openSecurityModal);
  const logoutBtn = makeNode("button", "btn btn-secondary btn-sm", "Sign Out");
  logoutBtn.type = "button";
  logoutBtn.addEventListener("click", () => signOut(true));
  chip.append(secBtn, logoutBtn);
  area.appendChild(chip);
}

async function handleAuthSubmit(event) {
  event.preventDefault();
  setInlineError("auth-error", "");

  const submitBtn = el("auth-submit-btn");
  submitBtn.disabled = true;

  const email = el("auth-email").value.trim();
  const password = el("auth-password").value;
  const name = el("auth-name").value.trim();

  try {
    const endpoint = state.authMode === "register" ? "/auth/register" : "/auth/login";
    const payload =
      state.authMode === "register" ? { name, email, password } : { email, password };
    const result = await apiFetch(endpoint, { method: "POST", json: payload });

    state.token = result.access_token;
    state.user = result.user;
    localStorage.setItem(TOKEN_STORAGE_KEY, state.token);

    closeAuthModal();
    el("auth-form").reset();
    renderAuthArea();
    setInlineError("meeting-error", "");
    showToast(`Welcome, ${state.user.name}!`, "success");
    await Promise.all([loadFiles(), loadSummaries(), loadMeetings(), restoreActiveMeeting()]);
  } catch (err) {
    setInlineError("auth-error", err.message);
  } finally {
    submitBtn.disabled = false;
  }
}

function signOut(notify = true) {
  if (notify && state.token) {
    fetch(`${API_BASE}/auth/logout`, {
      method: "POST",
      headers: { Authorization: `Bearer ${state.token}` },
    }).catch(() => {});
  }
  cleanupLiveMeetingSession();
  state.token = "";
  state.user = null;
  state.files = [];
  state.summaries = [];
  state.meetings = [];
  state.activeMeeting = null;
  state.activeSummary = null;
  state.activeAudioResult = null;
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  renderAuthArea();
  renderFileSelect();
  renderFilesTable();
  renderHistoryGrid();
  renderMeetingsHistory();
  renderMeetingConsole();
  renderSummaryViewer(null);
  renderAudioResult(null);
  updateKpis();
  if (notify) showToast("Signed out.");
}

async function restoreSession() {
  if (!state.token) {
    renderAuthArea();
    return;
  }
  try {
    state.user = await apiFetch("/auth/me");
    renderAuthArea();
    await Promise.all([loadFiles(), loadSummaries(), loadMeetings()]);
    const joinCodeParam = new URLSearchParams(window.location.search).get("join");
    if (!joinCodeParam) {
      await restoreActiveMeeting();
    }
  } catch (_err) {
    signOut(false);
  }
}

// ---------------------------------------------------------------------------
// KPI Counters
// ---------------------------------------------------------------------------

function updateKpis() {
  el("kpi-files").textContent = String(state.files.length);
  el("nav-files-count").textContent = String(state.files.length);

  el("kpi-summaries").textContent = String(state.summaries.length);
  el("nav-history-count").textContent = String(state.summaries.length);

  el("kpi-meetings").textContent = String(state.meetings.length);
  el("nav-meetings-count").textContent = String(state.meetings.length);

  const totalActions = state.summaries.reduce(
    (sum, item) => sum + (item.action_item_count || 0),
    0
  );
  el("kpi-actions").textContent = String(totalActions);
}

// ---------------------------------------------------------------------------
// Files Management & Drag-and-Drop Upload (with XHR progress)
// ---------------------------------------------------------------------------

async function loadFiles() {
  if (!state.user) return;
  try {
    state.files = await apiFetch("/files");
    renderFileSelect();
    renderFilesTable();
    updateKpis();
  } catch (err) {
    showToast(`Failed to load files: ${err.message}`, "error");
  }
}

function renderFileSelect() {
  const select = el("select-file");
  const currentValue = select.value;
  clearNode(select);

  if (!state.files.length) {
    const opt = makeNode("option", "", state.user ? "Upload a file first…" : "Sign in to upload files…");
    opt.value = "";
    select.appendChild(opt);
    return;
  }

  state.files.forEach((file) => {
    const opt = makeNode(
      "option",
      "",
      `${file.original_filename} (${file.file_type} · ${file.word_count.toLocaleString()} words)`
    );
    opt.value = file.id;
    select.appendChild(opt);
  });

  if (state.files.some((f) => f.id === currentValue)) {
    select.value = currentValue;
  }
}

function renderFilesTable() {
  const tbody = el("files-tbody");
  clearNode(tbody);

  const hasFiles = state.files.length > 0;
  el("files-empty-state").classList.toggle("hidden", hasFiles);
  el("files-table-wrap").classList.toggle("hidden", !hasFiles);

  state.files.forEach((file) => {
    const tr = document.createElement("tr");
    const nameTd = makeNode("td", "file-name-cell", formatShortFilename(file.original_filename, 26));
    nameTd.title = file.original_filename;
    tr.appendChild(nameTd);
    tr.appendChild(makeNode("td", "", file.file_type));
    tr.appendChild(makeNode("td", "", formatBytes(file.file_size)));
    tr.appendChild(makeNode("td", "", file.word_count.toLocaleString()));

    const statusTd = document.createElement("td");
    statusTd.appendChild(makeNode("span", "pill pill-subtle", file.status));
    tr.appendChild(statusTd);

    tr.appendChild(makeNode("td", "", formatDate(file.created_at)));

    const actionTd = document.createElement("td");
    actionTd.className = "col-actions";
    const group = makeNode("div", "row-actions");

    const previewBtn = makeNode("button", "btn btn-secondary btn-sm", "Preview");
    previewBtn.type = "button";
    previewBtn.addEventListener("click", () => openFilePreview(file.id));

    const summarizeBtn = makeNode("button", "btn btn-primary btn-sm", "Summarize");
    summarizeBtn.type = "button";
    summarizeBtn.addEventListener("click", () => {
      el("select-file").value = file.id;
      switchView("studio");
      el("select-file").focus();
    });

    const deleteBtn = makeNode("button", "btn btn-danger btn-sm", "Delete");
    deleteBtn.type = "button";
    deleteBtn.addEventListener("click", () => handleDeleteFile(file.id, file.original_filename));

    group.append(previewBtn, summarizeBtn, deleteBtn);
    actionTd.appendChild(group);
    tr.appendChild(actionTd);
    tbody.appendChild(tr);
  });
}

async function openFilePreview(fileId) {
  try {
    const detail = await apiFetch(`/files/${fileId}`);
    el("preview-modal-title").textContent = detail.original_filename;
    el("preview-text-content").textContent = detail.extracted_text;
    el("preview-modal").classList.remove("hidden");
  } catch (err) {
    showToast(`Could not load file preview: ${err.message}`, "error");
  }
}

async function handleDeleteFile(fileId, filename) {
  const confirmed = window.confirm(`Delete "${filename}" and its uploaded file from the server?`);
  if (!confirmed) return;
  try {
    await apiFetch(`/files/${fileId}?delete_summaries=false`, { method: "DELETE" });
    showToast(`Deleted "${filename}".`, "success");
    await loadFiles();
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, "error");
  }
}

async function uploadFileWithProgress(file) {
  setInlineError("upload-error", "");
  if (!state.user) {
    openAuthModal("login");
    showToast("Please sign in before uploading files.");
    return;
  }

  const dotIdx = file.name.lastIndexOf(".");
  const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";
  if (!ALLOWED_DOCUMENT_AND_AUDIO_EXT.includes(ext)) {
    setInlineError(
      "upload-error",
      `Unsupported format "${ext || "unknown"}". Allowed: ${ALLOWED_DOCUMENT_AND_AUDIO_EXT.join(", ")}`
    );
    return;
  }

  const progressBox = el("upload-progress");
  const fill = el("upload-progress-fill");
  const pct = el("upload-percent");
  const stage = el("upload-stage");

  el("upload-filename").textContent = file.name;
  pct.textContent = "0%";
  fill.style.width = "0%";
  stage.textContent = "Uploading file…";
  progressBox.classList.remove("hidden");

  try {
    const data = await uploadFileXhr(file, (percent) => {
      pct.textContent = `${percent}%`;
      fill.style.width = `${percent}%`;
      if (percent === 100) {
        const isAudio = ALLOWED_AUDIO_EXT.includes(ext);
        stage.textContent = isAudio
          ? "Transcribing audio with AI service…"
          : "Extracting document text…";
      }
    });
    showToast(`Processed "${data.original_filename}" (${data.word_count.toLocaleString()} words).`, "success");
    await loadFiles();
    el("select-file").value = data.id;
  } catch (err) {
    setInlineError("upload-error", err.message);
    showToast(err.message, "error");
  } finally {
    progressBox.classList.add("hidden");
  }
}

// ---------------------------------------------------------------------------
// Summary Generation & Viewer
// ---------------------------------------------------------------------------

async function handleGenerateSubmit(event) {
  event.preventDefault();
  setInlineError("generate-error", "");

  if (!state.user) {
    openAuthModal("login");
    return;
  }

  const fileId = el("select-file").value;
  if (!fileId) {
    setInlineError("generate-error", "Please upload and select a file first.");
    return;
  }

  const contentType = el("select-content-type").value;
  const summaryLength = el("select-summary-length").value;
  const customFocus = el("input-custom-focus").value.trim() || null;

  const btn = el("generate-btn");
  const spinner = el("generate-spinner");
  const label = el("generate-btn-label");

  btn.disabled = true;
  spinner.classList.remove("hidden");
  label.textContent = "Generating with AI…";

  try {
    const summary = await apiFetch("/summaries/generate", {
      method: "POST",
      json: {
        file_id: fileId,
        content_type: contentType,
        summary_length: summaryLength,
        custom_focus: customFocus,
      },
    });

    state.activeSummary = summary;
    renderSummaryViewer(summary);
    showToast("AI summary generated and saved!", "success");
    await loadSummaries();
  } catch (err) {
    setInlineError("generate-error", err.message);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
    label.textContent = "Generate AI Summary";
  }
}

function renderSummaryViewer(summary) {
  const empty = el("summary-empty-state");
  const content = el("summary-content");

  if (!summary) {
    empty.classList.remove("hidden");
    content.classList.add("hidden");
    return;
  }

  empty.classList.add("hidden");
  content.classList.remove("hidden");

  el("sv-type-pill").textContent = summary.content_type;
  el("sv-length-pill").textContent = summary.summary_length;
  el("sv-model-pill").textContent = `${summary.ai_provider} · ${summary.ai_model}`;
  el("sv-title").textContent = summary.title;
  el("sv-source").textContent = `Source: ${summary.source_filename} (${summary.source_file_type}) · Created ${formatDate(summary.created_at)}`;
  el("sv-truncated-banner").classList.toggle("hidden", !summary.source_truncated);

  el("sv-executive-summary").textContent = summary.executive_summary;
  const keywordsNode = el("sv-keywords");
  clearNode(keywordsNode);
  if (summary.keywords && summary.keywords.length) {
    summary.keywords.forEach((kw) => keywordsNode.appendChild(makeNode("span", "keyword-chip", kw)));
  } else {
    keywordsNode.appendChild(makeNode("span", "muted", "No keywords extracted."));
  }

  const kpList = el("sv-key-points");
  clearNode(kpList);
  if (summary.key_points && summary.key_points.length) {
    summary.key_points.forEach((pt) => kpList.appendChild(makeNode("li", "", pt)));
  } else {
    kpList.appendChild(makeNode("li", "muted", "No key points extracted."));
  }

  const actionsWrap = el("sv-action-items");
  clearNode(actionsWrap);
  if (summary.action_items && summary.action_items.length) {
    actionsWrap.appendChild(buildActionItemsTable(summary.action_items));
  } else {
    actionsWrap.appendChild(makeNode("p", "muted", "No explicit action items were identified in this material."));
  }

  const notesNode = el("sv-lecture-notes");
  notesNode.textContent = summary.lecture_notes || "No structured lecture notes generated for this item.";

  const minutesWrap = el("sv-meeting-minutes");
  clearNode(minutesWrap);
  const minutes = summary.meeting_minutes || {};
  const sections = [
    ["Agenda", minutes.agenda || []],
    ["Decisions", minutes.decisions || []],
    ["Discussion Highlights", minutes.discussion_highlights || []],
  ];
  let hasAnyMinutes = false;
  sections.forEach(([title, items]) => {
    if (!items.length) return;
    hasAnyMinutes = true;
    const sec = makeNode("div", "minutes-section");
    sec.appendChild(makeNode("h4", "", title));
    const ul = makeNode("ul", "bullet-list");
    items.forEach((text) => ul.appendChild(makeNode("li", "", text)));
    sec.appendChild(ul);
    minutesWrap.appendChild(sec);
  });
  if (!hasAnyMinutes) {
    minutesWrap.appendChild(makeNode("p", "muted", "No meeting minutes were identified in this material."));
  }

  const qList = el("sv-questions");
  clearNode(qList);
  if (summary.important_questions && summary.important_questions.length) {
    summary.important_questions.forEach((q) => qList.appendChild(makeNode("li", "", q)));
  } else {
    qList.appendChild(makeNode("li", "muted", "No review questions generated."));
  }

  el("sv-transcript").textContent =
    summary.source_transcript || "Source transcript/text is not available for this summary.";
}

function buildCopyText(summary) {
  const parts = [
    `${summary.title}`,
    `Source: ${summary.source_filename} | Type: ${summary.content_type} | Length: ${summary.summary_length}`,
    "",
    "EXECUTIVE SUMMARY",
    summary.executive_summary,
  ];
  if (summary.key_points?.length) {
    parts.push("", "KEY POINTS", ...summary.key_points.map((p) => `- ${p}`));
  }
  if (summary.action_items?.length) {
    parts.push(
      "",
      "ACTION ITEMS",
      ...summary.action_items.map(
        (i) => `- [${i.priority}] ${i.task} (Owner: ${i.owner}, Due: ${i.due_date})`
      )
    );
  }
  if (summary.important_questions?.length) {
    parts.push("", "IMPORTANT QUESTIONS", ...summary.important_questions.map((q, idx) => `${idx + 1}. ${q}`));
  }
  if (summary.keywords?.length) {
    parts.push("", `KEYWORDS: ${summary.keywords.join(", ")}`);
  }
  return parts.join("\n");
}

async function copySummaryObject(summary) {
  if (!summary) return;
  try {
    await navigator.clipboard.writeText(buildCopyText(summary));
    showToast("Summary copied to clipboard!", "success");
  } catch (_err) {
    showToast("Clipboard permission denied. Use Download instead.", "error");
  }
}

async function downloadSummaryById(summaryId, format) {
  try {
    const response = await fetch(`${API_BASE}/summaries/${summaryId}/download?format=${encodeURIComponent(format)}`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!response.ok) {
      throw new Error(`Download failed (HTTP ${response.status})`);
    }
    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    const filename = match ? match[1] : `summary.${format}`;

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(`Downloaded ${filename}`, "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleDeleteSummary(summaryId, title) {
  const confirmed = window.confirm(`Delete summary "${title}" permanently?`);
  if (!confirmed) return;
  try {
    await apiFetch(`/summaries/${summaryId}`, { method: "DELETE" });
    if (state.activeSummary && state.activeSummary.id === summaryId) {
      state.activeSummary = null;
      renderSummaryViewer(null);
    }
    showToast("Summary deleted.", "success");
    await loadSummaries();
  } catch (err) {
    showToast(`Failed to delete summary: ${err.message}`, "error");
  }
}

// ---------------------------------------------------------------------------
// History Search & Filter
// ---------------------------------------------------------------------------

async function loadSummaries() {
  if (!state.user) return;
  const params = new URLSearchParams();
  const q = el("history-search").value.trim();
  const type = el("history-filter-type").value;
  const length = el("history-filter-length").value;

  if (q) params.set("q", q);
  if (type) params.set("content_type", type);
  if (length) params.set("summary_length", length);

  const queryString = params.toString() ? `?${params.toString()}` : "";
  try {
    state.summaries = await apiFetch(`/summaries${queryString}`);
    renderHistoryGrid();
    updateKpis();
  } catch (err) {
    showToast(`Failed to load summaries: ${err.message}`, "error");
  }
}

function renderHistoryGrid() {
  const grid = el("history-grid");
  clearNode(grid);

  const hasItems = state.summaries.length > 0;
  el("history-empty-state").classList.toggle("hidden", hasItems);

  state.summaries.forEach((item) => {
    const card = makeNode("article", "history-card");

    const pills = makeNode("div", "pill-row");
    pills.appendChild(makeNode("span", "pill", item.content_type));
    pills.appendChild(makeNode("span", "pill pill-subtle", item.summary_length));
    card.appendChild(pills);

    card.appendChild(makeNode("h3", "history-card-title", item.title));
    card.appendChild(makeNode("p", "history-card-preview", item.executive_summary_preview));

    const meta = makeNode("div", "history-card-footer");
    const shortName = formatShortFilename(item.source_filename, 18);
    const metaSpan = makeNode("span", "history-card-meta", `${shortName} · ${formatDate(item.created_at)}`);
    metaSpan.title = `${item.source_filename} · ${formatDate(item.created_at)}`;
    meta.appendChild(metaSpan);

    const actions = makeNode("div", "row-actions");
    const openBtn = makeNode("button", "btn btn-primary btn-sm", "Open");
    openBtn.type = "button";
    openBtn.addEventListener("click", () => openSummaryDetail(item.id));

    const delBtn = makeNode("button", "btn btn-danger btn-sm", "Delete");
    delBtn.type = "button";
    delBtn.addEventListener("click", () => handleDeleteSummary(item.id, item.title));

    actions.append(openBtn, delBtn);
    meta.appendChild(actions);
    card.appendChild(meta);
    grid.appendChild(card);
  });
}

async function openSummaryDetail(summaryId) {
  try {
    const full = await apiFetch(`/summaries/${summaryId}`);
    state.activeSummary = full;
    renderSummaryViewer(full);
    switchView("studio");
  } catch (err) {
    showToast(`Could not load summary: ${err.message}`, "error");
  }
}

// ---------------------------------------------------------------------------
// Live Meeting Room: WebRTC Audio/Video, WebSocket Signaling, Chat & History
// ---------------------------------------------------------------------------

function setLobbyMode(mode) {
  state.lobbyMode = mode;
  el("meeting-lobby-tabs").querySelectorAll(".auth-tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.lobbyMode === mode);
  });
  el("meeting-start-form").classList.toggle("hidden", mode !== "start");
  el("meeting-join-form").classList.toggle("hidden", mode !== "join");
}

function updateMeetingTimersUI() {
  const formatted = formatDurationHMS(state.meetingElapsedSeconds);
  el("meeting-timer-display").textContent = formatted;
  el("topbar-live-timer").textContent = formatted;
}

function startMeetingIntervals() {
  clearInterval(state.meetingTimerId);
  clearInterval(state.meetingAutoSaveId);

  state.meetingTimerId = setInterval(() => {
    if (!state.meetingPaused && state.activeMeeting) {
      state.meetingElapsedSeconds += 1;
      updateMeetingTimersUI();
    }
  }, 1000);

  state.meetingAutoSaveId = setInterval(() => {
    if (state.activeMeeting && state.meetingRole === "host" && state.user) {
      saveMeetingProgress(true);
    }
  }, 20000);
}

function closeAllWebRtcPeers() {
  state.peers.forEach((entry) => {
    try {
      entry.pc?.close();
    } catch (_e) {
      // ignore
    }
    if (entry.audioEl) {
      entry.audioEl.srcObject = null;
      entry.audioEl.remove();
    }
  });
  state.peers.clear();
}

function cleanupLiveMeetingSession() {
  clearInterval(state.meetingTimerId);
  clearInterval(state.meetingAutoSaveId);
  state.meetingTimerId = null;
  state.meetingAutoSaveId = null;
  state.meetingPaused = false;
  state.meetingElapsedSeconds = 0;

  if (state.meetingSpeechRec) {
    try {
      state.meetingSpeechRec.stop();
    } catch (_e) {
      // ignore
    }
    state.meetingSpeechRec = null;
  }
  state.meetingCaptionsActive = false;

  if (state.meetingRecorder && state.meetingRecorder.state !== "inactive") {
    try {
      state.meetingRecorder.stop();
    } catch (_e) {
      // ignore
    }
  }
  if (state.meetingRecStream) {
    state.meetingRecStream.getTracks().forEach((t) => t.stop());
    state.meetingRecStream = null;
  }
  state.meetingRecorder = null;
  state.meetingAudioChunks = [];
  state.meetingAudioBlob = null;

  if (state.meetingWs) {
    try {
      state.meetingWs.onclose = null;
      state.meetingWs.close();
    } catch (_e) {
      // ignore
    }
    state.meetingWs = null;
  }

  closeAllWebRtcPeers();

  if (state.localCallStream) {
    state.localCallStream.getTracks().forEach((t) => t.stop());
    state.localCallStream = null;
  }
  state.micEnabled = false;
  state.camEnabled = false;
  state.chatMessages = [];
}

function stopMeetingRecOnly() {
  return new Promise((resolve) => {
    if (!state.meetingRecorder || state.meetingRecorder.state === "inactive") {
      if (state.meetingRecStream) {
        state.meetingRecStream.getTracks().forEach((t) => t.stop());
        state.meetingRecStream = null;
      }
      resolve(state.meetingAudioBlob);
      return;
    }

    const recorder = state.meetingRecorder;
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      const mimeType = recorder.mimeType || "audio/webm";
      if (state.meetingAudioChunks.length > 0) {
        state.meetingAudioBlob = new Blob(state.meetingAudioChunks, { type: mimeType });
      }
      if (state.meetingRecStream) {
        state.meetingRecStream.getTracks().forEach((t) => t.stop());
        state.meetingRecStream = null;
      }
      state.meetingRecorder = null;
      renderMeetingMicIndicator();
      resolve(state.meetingAudioBlob);
    };

    const fallbackTimer = setTimeout(finish, 350);
    recorder.onstop = () => {
      clearTimeout(fallbackTimer);
      finish();
    };

    try {
      if (recorder.state === "recording" && typeof recorder.requestData === "function") {
        recorder.requestData();
      }
      recorder.stop();
    } catch (_e) {
      clearTimeout(fallbackTimer);
      finish();
    }
  });
}

function renderMeetingMicIndicator() {
  const isRecording = Boolean(state.meetingRecorder && state.meetingRecorder.state === "recording");
  const statusBox = el("meeting-audio-status");
  const recBtn = el("meeting-mic-btn");

  if (isRecording) {
    statusBox.classList.remove("hidden");
    el("meeting-audio-status-text").textContent = "Recording meeting audio — will transcribe on End Meeting.";
    recBtn.textContent = "⏹ Stop Rec";
  } else if (state.meetingAudioBlob) {
    statusBox.classList.remove("hidden");
    el("meeting-audio-status-text").textContent = `Audio captured (${formatBytes(state.meetingAudioBlob.size)}) — ready to transcribe.`;
    recBtn.textContent = "⏺ Re-record";
  } else {
    statusBox.classList.add("hidden");
    recBtn.textContent = "⏺ Record Audio";
  }

  el("meeting-captions-btn").textContent = state.meetingCaptionsActive ? "⏹ Stop Captions" : "💬 Captions";
  el("meeting-toggle-mic-btn").textContent = state.micEnabled ? "🎙 Mic On" : "🔇 Mic Muted";
  el("meeting-toggle-cam-btn").textContent = state.camEnabled ? "📹 Camera On" : "📹 Camera Off";
}

function renderPeersGrid() {
  const grid = el("meeting-peers-grid");
  clearNode(grid);

  const tiles = [
    {
      peerId: state.selfPeerId || "self",
      name: `${state.meetingDisplayName || "You"} (You)`,
      role: state.meetingRole,
      audio_enabled: state.micEnabled,
      video_enabled: state.camEnabled,
      stream: state.localCallStream,
      muted: true,
    },
  ];

  state.peers.forEach((entry, peerId) => {
    const meta = entry.meta || {};
    tiles.push({
      peerId,
      name: meta.name || "Participant",
      role: meta.role || "guest",
      audio_enabled: Boolean(meta.audio_enabled),
      video_enabled: Boolean(meta.video_enabled),
      stream: entry.remoteStream || null,
      muted: false,
    });
  });

  el("meeting-peer-count").textContent = String(tiles.length);

  tiles.forEach((tile) => {
    const card = makeNode("div", `peer-tile ${tile.audio_enabled ? "speaking" : ""}`);
    const hasVideo = tile.stream && tile.video_enabled && tile.stream.getVideoTracks().length > 0;
    if (hasVideo) {
      const video = document.createElement("video");
      video.className = "peer-video";
      video.autoplay = true;
      video.playsInline = true;
      video.muted = tile.muted;
      video.srcObject = tile.stream;
      card.appendChild(video);
    } else {
      card.appendChild(makeNode("div", "peer-avatar", getInitials(tile.name)));
    }

    card.appendChild(makeNode("div", "peer-name", tile.name));
    const statusRow = makeNode("div", "peer-status-row");
    statusRow.appendChild(makeNode("span", "", tile.audio_enabled ? "🎙 Live" : "🔇 Muted"));
    statusRow.appendChild(makeNode("span", "", tile.role === "host" ? "· Host" : "· Guest"));
    card.appendChild(statusRow);
    grid.appendChild(card);
  });
}

function renderChatMessages() {
  const box = el("meeting-chat-messages");
  clearNode(box);

  if (!state.chatMessages.length) {
    box.appendChild(makeNode("p", "muted", "No chat messages yet. Say hello to start the conversation!"));
    return;
  }

  state.chatMessages.forEach((msg) => {
    const row = makeNode("div", "chat-msg");
    row.appendChild(makeNode("span", "chat-msg-sender", `${msg.sender}:`));
    row.appendChild(document.createTextNode(msg.text));
    const timeStr = formatTimeShort(msg.sent_at);
    if (timeStr) row.appendChild(makeNode("span", "chat-msg-time", timeStr));
    box.appendChild(row);
  });
  box.scrollTop = box.scrollHeight;
}

function renderMeetingConsole() {
  const active = state.activeMeeting;
  const lobbyPanel = el("meeting-lobby-panel");
  const activePanel = el("meeting-active-panel");
  const pill = el("meeting-status-pill");
  const topbarPill = el("topbar-live-pill");

  if (!active) {
    lobbyPanel.classList.remove("hidden");
    activePanel.classList.add("hidden");
    pill.textContent = "Idle";
    pill.className = "pill pill-subtle";
    topbarPill.classList.add("hidden");
    el("meeting-timer-display").textContent = "00:00:00";
    renderMeetingMicIndicator();
    return;
  }

  const isHost = state.meetingRole === "host";
  lobbyPanel.classList.add("hidden");
  activePanel.classList.remove("hidden");
  pill.textContent = state.meetingPaused ? "Paused" : "Live";
  pill.className = `pill ${state.meetingPaused ? "pill-medium" : "pill-live"}`;
  topbarPill.classList.remove("hidden");

  el("meeting-active-title-display").textContent = active.title;
  el("meeting-started-at-text").textContent = `Started ${formatDate(active.started_at)} · Host: ${active.host_name || "Host"}`;
  el("meeting-role-badge").textContent = isHost ? "Host" : "Joined Guest";
  el("meeting-room-code-text").textContent = active.room_code || "—";
  el("meeting-invite-link-input").value = buildMeetingInviteUrl(active.room_code);

  // Toggle host vs guest controls cleanly
  el("meeting-host-fields").classList.toggle("hidden", !isHost);
  el("meeting-pause-btn").classList.toggle("hidden", !isHost);
  el("meeting-mic-btn").classList.toggle("hidden", !isHost);
  el("end-meeting-btn").classList.toggle("hidden", !isHost);
  el("leave-meeting-btn").classList.toggle("hidden", isHost);

  if (isHost) {
    el("meeting-live-title").value = active.title || "";
    el("meeting-live-participants").value = (active.participants || []).join(", ");
    el("meeting-live-agenda").value = active.agenda || "";
    el("meeting-live-notes").value = active.notes || "";
    el("meeting-live-transcript").value = active.transcript || "";
    el("meeting-pause-btn").textContent = state.meetingPaused ? "▶ Resume" : "⏸ Pause";
  }

  updateMeetingTimersUI();
  renderMeetingMicIndicator();
  renderPeersGrid();
  renderChatMessages();
}

async function initCallMedia(wantAudio, wantVideo = false) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    state.micEnabled = false;
    state.camEnabled = false;
    return false;
  }
  if (!wantAudio && !wantVideo) return false;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: wantAudio,
      video: wantVideo,
    });
    state.localCallStream = stream;
    state.micEnabled = stream.getAudioTracks().some((t) => t.enabled);
    state.camEnabled = stream.getVideoTracks().some((t) => t.enabled);
    return true;
  } catch (_err) {
    state.micEnabled = false;
    state.camEnabled = false;
    return false;
  }
}

function sendWsMessage(payload) {
  if (state.meetingWs && state.meetingWs.readyState === WebSocket.OPEN) {
    state.meetingWs.send(JSON.stringify(payload));
  }
}

async function createPeerConnection(remotePeerId, remoteMeta, shouldInitiateOffer) {
  let entry = state.peers.get(remotePeerId);
  if (entry && entry.pc) {
    return entry;
  }

  const pc = new RTCPeerConnection({
    iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
  });

  const remoteStream = new MediaStream();
  const audioEl = document.createElement("audio");
  audioEl.autoplay = true;
  audioEl.playsInline = true;
  audioEl.srcObject = remoteStream;
  audioEl.className = "sr-only";
  document.body.appendChild(audioEl);

  entry = { meta: remoteMeta || { name: "Participant" }, pc, remoteStream, audioEl };
  state.peers.set(remotePeerId, entry);

  if (state.localCallStream) {
    state.localCallStream.getTracks().forEach((track) => {
      pc.addTrack(track, state.localCallStream);
    });
  }

  pc.ontrack = (event) => {
    event.streams?.[0]?.getTracks().forEach((track) => {
      if (!remoteStream.getTracks().some((t) => t.id === track.id)) {
        remoteStream.addTrack(track);
      }
    });
    if (event.track && !remoteStream.getTracks().some((t) => t.id === event.track.id)) {
      remoteStream.addTrack(event.track);
    }
    audioEl.play().catch(() => {});
    renderPeersGrid();
  };

  pc.onicecandidate = (event) => {
    if (event.candidate) {
      sendWsMessage({
        type: "webrtc_ice",
        to: remotePeerId,
        payload: event.candidate,
      });
    }
  };

  pc.onconnectionstatechange = () => {
    if (pc.connectionState === "failed" || pc.connectionState === "closed") {
      renderPeersGrid();
    }
  };

  if (shouldInitiateOffer) {
    try {
      const offer = await pc.createOffer({
        offerToReceiveAudio: true,
        offerToReceiveVideo: true,
      });
      await pc.setLocalDescription(offer);
      sendWsMessage({
        type: "webrtc_offer",
        to: remotePeerId,
        payload: pc.localDescription,
      });
    } catch (_e) {
      // ignore offer errors if peer disconnects mid-setup
    }
  }

  renderPeersGrid();
  return entry;
}

function connectMeetingWebSocket(roomCode) {
  if (!roomCode) return;
  if (state.meetingWs) {
    try {
      state.meetingWs.onclose = null;
      state.meetingWs.close();
    } catch (_e) {
      // ignore
    }
  }

  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const peerId = `p-${Math.random().toString(36).slice(2, 10)}`;
  state.selfPeerId = peerId;

  const qs = new URLSearchParams({
    peer_id: peerId,
    name: state.meetingDisplayName || "Participant",
    role: state.meetingRole,
    audio: state.micEnabled ? "1" : "0",
    video: state.camEnabled ? "1" : "0",
  });

  const wsUrl = `${proto}//${window.location.host}/ws/meetings/${encodeURIComponent(roomCode)}?${qs.toString()}`;
  const ws = new WebSocket(wsUrl);
  state.meetingWs = ws;
  el("meeting-ws-status").textContent = "Connecting room…";

  ws.onopen = () => {
    el("meeting-ws-status").textContent = "Connected · Live Audio & Chat Ready";
  };

  ws.onmessage = async (event) => {
    let msg = null;
    try {
      msg = JSON.parse(event.data);
    } catch (_e) {
      return;
    }
    if (!msg || !msg.type) return;

    if (msg.type === "room_state") {
      const peers = Array.isArray(msg.peers) ? msg.peers : [];
      for (const peerMeta of peers) {
        await createPeerConnection(peerMeta.peer_id, peerMeta, true);
      }
      renderPeersGrid();
    } else if (msg.type === "peer_joined" && msg.peer) {
      const p = msg.peer;
      if (p.peer_id !== state.selfPeerId) {
        await createPeerConnection(p.peer_id, p, false);
        showToast(`${p.name} joined the meeting.`);
        if (state.meetingRole === "host" && state.user) {
          loadMeetings();
        }
      }
    } else if (msg.type === "peer_left") {
      const existing = state.peers.get(msg.peer_id);
      if (existing) {
        try {
          existing.pc?.close();
        } catch (_e) {
          // ignore
        }
        existing.audioEl?.remove();
        state.peers.delete(msg.peer_id);
        renderPeersGrid();
        showToast(`${msg.name || "A participant"} left the meeting.`);
      }
    } else if (msg.type === "peer_media" && msg.peer) {
      const existing = state.peers.get(msg.peer.peer_id);
      if (existing) {
        existing.meta = msg.peer;
        renderPeersGrid();
      }
    } else if (msg.type === "webrtc_offer" && msg.from) {
      const entry = await createPeerConnection(
        msg.from,
        { peer_id: msg.from, name: msg.from_name || "Participant", audio_enabled: true, video_enabled: false },
        false
      );
      try {
        await entry.pc.setRemoteDescription(new RTCSessionDescription(msg.payload));
        const answer = await entry.pc.createAnswer();
        await entry.pc.setLocalDescription(answer);
        sendWsMessage({
          type: "webrtc_answer",
          to: msg.from,
          payload: entry.pc.localDescription,
        });
      } catch (_e) {
        // ignore negotiation error
      }
    } else if (msg.type === "webrtc_answer" && msg.from) {
      const entry = state.peers.get(msg.from);
      if (entry && entry.pc) {
        try {
          await entry.pc.setRemoteDescription(new RTCSessionDescription(msg.payload));
        } catch (_e) {
          // ignore
        }
      }
    } else if (msg.type === "webrtc_ice" && msg.from && msg.payload) {
      const entry = state.peers.get(msg.from);
      if (entry && entry.pc) {
        try {
          await entry.pc.addIceCandidate(new RTCIceCandidate(msg.payload));
        } catch (_e) {
          // ignore
        }
      }
    } else if (msg.type === "chat_message") {
      state.chatMessages.push({
        sender: msg.sender || "Participant",
        text: msg.text || "",
        sent_at: msg.sent_at || new Date().toISOString(),
      });
      renderChatMessages();
    } else if (msg.type === "meeting_ended") {
      if (state.meetingRole === "guest") {
        showToast(`Host ended the meeting "${msg.title || ""}".`, "info");
        cleanupLiveMeetingSession();
        state.activeMeeting = null;
        renderMeetingConsole();
      }
    }
  };

  ws.onclose = () => {
    if (state.activeMeeting) {
      el("meeting-ws-status").textContent = "Room disconnected";
    }
  };
}

async function toggleLiveCallMic() {
  if (!state.activeMeeting) return;
  if (!state.localCallStream || state.localCallStream.getAudioTracks().length === 0) {
    const ok = await initCallMedia(true, state.camEnabled);
    if (!ok) {
      showToast("Could not access microphone. Check browser mic permissions.", "error");
      return;
    }
    const audioTrack = state.localCallStream.getAudioTracks()[0];
    if (audioTrack) {
      for (const [peerId, entry] of state.peers.entries()) {
        entry.pc.addTrack(audioTrack, state.localCallStream);
        try {
          const offer = await entry.pc.createOffer();
          await entry.pc.setLocalDescription(offer);
          sendWsMessage({ type: "webrtc_offer", to: peerId, payload: entry.pc.localDescription });
        } catch (_e) {
          // ignore
        }
      }
    }
  } else {
    const nextState = !state.micEnabled;
    state.localCallStream.getAudioTracks().forEach((t) => {
      t.enabled = nextState;
    });
    state.micEnabled = nextState;
  }

  sendWsMessage({
    type: "media_state",
    audio_enabled: state.micEnabled,
    video_enabled: state.camEnabled,
  });
  renderMeetingMicIndicator();
  renderPeersGrid();
}

async function toggleLiveCallCam() {
  if (!state.activeMeeting) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showToast("Camera is not supported in this browser.", "error");
    return;
  }

  if (!state.camEnabled) {
    try {
      const camStream = await navigator.mediaDevices.getUserMedia({ video: true });
      const videoTrack = camStream.getVideoTracks()[0];
      if (!videoTrack) return;

      if (!state.localCallStream) {
        state.localCallStream = new MediaStream();
      }
      state.localCallStream.addTrack(videoTrack);
      state.camEnabled = true;

      for (const [peerId, entry] of state.peers.entries()) {
        entry.pc.addTrack(videoTrack, state.localCallStream);
        try {
          const offer = await entry.pc.createOffer();
          await entry.pc.setLocalDescription(offer);
          sendWsMessage({ type: "webrtc_offer", to: peerId, payload: entry.pc.localDescription });
        } catch (_e) {
          // ignore
        }
      }
    } catch (err) {
      showToast(`Camera access denied or unavailable: ${err.message}`, "error");
      return;
    }
  } else {
    state.camEnabled = false;
    if (state.localCallStream) {
      state.localCallStream.getVideoTracks().forEach((track) => {
        track.stop();
        state.localCallStream.removeTrack(track);
      });
    }
  }

  sendWsMessage({
    type: "media_state",
    audio_enabled: state.micEnabled,
    video_enabled: state.camEnabled,
  });
  renderMeetingMicIndicator();
  renderPeersGrid();
}

async function startMeetingRecCapture(silentOnDenied = false) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    if (!silentOnDenied) showToast("Audio recording is not supported in this browser.", "error");
    return false;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const { mimeType } = pickRecorderMimeType();
    const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);

    state.meetingRecStream = stream;
    state.meetingRecorder = recorder;
    state.meetingAudioChunks = [];
    state.meetingAudioBlob = null;

    recorder.ondataavailable = (evt) => {
      if (evt.data && evt.data.size > 0) {
        state.meetingAudioChunks.push(evt.data);
      }
    };
    recorder.start(1000);
    renderMeetingMicIndicator();
    return true;
  } catch (err) {
    if (!silentOnDenied) {
      showToast(`Microphone recording unavailable: ${err.message}`, "error");
    }
    return false;
  }
}

async function toggleMeetingRec() {
  if (!state.activeMeeting || state.meetingRole !== "host") return;
  if (state.meetingRecorder && state.meetingRecorder.state === "recording") {
    await stopMeetingRecOnly();
    showToast("Meeting audio recording stopped and buffered.", "success");
  } else {
    const ok = await startMeetingRecCapture(false);
    if (ok) showToast("Meeting audio recording started.", "success");
  }
}

function toggleLiveCaptions() {
  if (!state.activeMeeting) return;
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    showToast("Live speech captions require Chrome/Edge SpeechRecognition.", "error");
    return;
  }

  if (state.meetingCaptionsActive && state.meetingSpeechRec) {
    state.meetingCaptionsActive = false;
    try {
      state.meetingSpeechRec.stop();
    } catch (_e) {
      // ignore
    }
    state.meetingSpeechRec = null;
    renderMeetingMicIndicator();
    return;
  }

  const rec = new SpeechRec();
  rec.continuous = true;
  rec.interimResults = false;
  rec.lang = navigator.language || "en-US";

  rec.onresult = (event) => {
    let added = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      if (event.results[i].isFinal) {
        added += event.results[i][0].transcript.trim() + "\n";
      }
    }
    if (added) {
      const box = el("meeting-live-transcript");
      box.value = (box.value ? box.value.trimEnd() + "\n" : "") + added;
    }
  };
  rec.onerror = () => {
    state.meetingCaptionsActive = false;
    renderMeetingMicIndicator();
  };
  rec.onend = () => {
    if (state.meetingCaptionsActive && state.activeMeeting) {
      try {
        rec.start();
      } catch (_e) {
        state.meetingCaptionsActive = false;
        renderMeetingMicIndicator();
      }
    }
  };

  try {
    rec.start();
    state.meetingSpeechRec = rec;
    state.meetingCaptionsActive = true;
    renderMeetingMicIndicator();
    showToast("Live speech captions started.", "success");
  } catch (err) {
    showToast(`Could not start live captions: ${err.message}`, "error");
  }
}

async function restoreActiveMeeting() {
  if (!state.user) return;
  try {
    const active = await apiFetch("/meetings/active");
    if (active) {
      state.activeMeeting = active;
      state.meetingRole = "host";
      state.meetingDisplayName = active.host_name || state.user.name;
      state.chatMessages = Array.isArray(active.chat_messages) ? active.chat_messages : [];
      const startedMs = new Date(active.started_at).getTime();
      const serverElapsed = Number(active.duration_seconds || 0);
      const wallElapsed = Number.isNaN(startedMs)
        ? serverElapsed
        : Math.max(serverElapsed, Math.floor((Date.now() - startedMs) / 1000));
      state.meetingElapsedSeconds = Math.max(0, wallElapsed);
      state.meetingPaused = false;
      renderMeetingConsole();
      startMeetingIntervals();
      connectMeetingWebSocket(active.room_code);
    } else if (state.meetingRole === "host") {
      state.activeMeeting = null;
      renderMeetingConsole();
    }
  } catch (_err) {
    // non-blocking
  }
}

async function handleStartMeetingSubmit(event) {
  event.preventDefault();
  setInlineError("meeting-error", "");

  if (!state.user) {
    setInlineError("meeting-error", "Please sign in first to start a meeting and save it to MongoDB.");
    openAuthModal("login");
    showToast("Please sign in first to start a meeting.");
    return;
  }

  const title = el("meeting-start-title").value.trim() || "Team Meeting";
  const participants = parseParticipantsInput(el("meeting-start-participants").value);
  const agenda = el("meeting-start-agenda").value.trim();
  const enableCallMic = el("meeting-start-mic-call").checked;
  const recordAudio = el("meeting-start-record-audio").checked;

  const btn = el("start-meeting-btn");
  btn.disabled = true;

  try {
    const meeting = await apiFetch("/meetings/start", {
      method: "POST",
      json: { title, participants, agenda, notes: "" },
    });

    cleanupLiveMeetingSession();
    state.activeMeeting = meeting;
    state.meetingRole = "host";
    state.meetingDisplayName = meeting.host_name || state.user.name;
    state.meetingElapsedSeconds = 0;
    state.meetingPaused = false;
    state.chatMessages = Array.isArray(meeting.chat_messages) ? meeting.chat_messages : [];

    if (enableCallMic) {
      await initCallMedia(true, false);
    }

    el("meeting-start-form").reset();
    el("meeting-start-mic-call").checked = enableCallMic;
    el("meeting-start-record-audio").checked = recordAudio;

    renderMeetingConsole();
    startMeetingIntervals();
    connectMeetingWebSocket(meeting.room_code);

    if (recordAudio) {
      await startMeetingRecCapture(true);
    }

    showToast(`Meeting "${meeting.title}" started! Share the invite link to collaborate.`, "success");
    await loadMeetings();
  } catch (err) {
    setInlineError("meeting-error", err.message);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

async function handleJoinMeetingSubmit(event) {
  event.preventDefault();
  setInlineError("meeting-join-error", "");

  const rawInput = el("meeting-join-code").value;
  const roomCode = extractRoomCodeFromInput(rawInput);
  const displayName = el("meeting-join-name").value.trim();
  const wantMic = el("meeting-join-mic").checked;

  if (!roomCode) {
    setInlineError("meeting-join-error", "Please paste a valid meeting link or room code.");
    return;
  }
  if (!displayName) {
    setInlineError("meeting-join-error", "Please enter your display name.");
    return;
  }

  const btn = el("join-meeting-btn");
  btn.disabled = true;

  try {
    const room = await apiFetch(`/meetings/room/${encodeURIComponent(roomCode)}/join`, {
      method: "POST",
      json: { display_name: displayName },
    });

    cleanupLiveMeetingSession();
    state.activeMeeting = room;
    state.meetingRole = "guest";
    state.meetingDisplayName = displayName;
    state.chatMessages = Array.isArray(room.chat_messages) ? room.chat_messages : [];
    const startedMs = new Date(room.started_at).getTime();
    state.meetingElapsedSeconds = Number.isNaN(startedMs)
      ? 0
      : Math.max(0, Math.floor((Date.now() - startedMs) / 1000));

    if (wantMic) {
      await initCallMedia(true, false);
    }

    renderMeetingConsole();
    startMeetingIntervals();
    connectMeetingWebSocket(room.room_code);
    showToast(`Joined "${room.title}" as ${displayName}!`, "success");
  } catch (err) {
    setInlineError("meeting-join-error", err.message);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

function handleLeaveMeeting() {
  if (!state.activeMeeting) return;
  cleanupLiveMeetingSession();
  state.activeMeeting = null;
  state.meetingRole = "host";
  renderMeetingConsole();
  showToast("You left the meeting.");
}

function handleSendChatSubmit(event) {
  event.preventDefault();
  if (!state.activeMeeting) return;
  const input = el("meeting-chat-input");
  const text = input.value.trim();
  if (!text) return;
  if (!state.meetingWs || state.meetingWs.readyState !== WebSocket.OPEN) {
    showToast("Room chat is still connecting or disconnected.", "error");
    return;
  }
  sendWsMessage({ type: "chat", text });
  input.value = "";
}

function toggleMeetingPause() {
  if (!state.activeMeeting || state.meetingRole !== "host") return;
  state.meetingPaused = !state.meetingPaused;
  if (state.meetingRecorder) {
    if (state.meetingPaused && state.meetingRecorder.state === "recording") {
      state.meetingRecorder.pause();
    } else if (!state.meetingPaused && state.meetingRecorder.state === "paused") {
      state.meetingRecorder.resume();
    }
  }
  renderMeetingConsole();
}

async function saveMeetingProgress(silent = false) {
  if (!state.activeMeeting || state.meetingRole !== "host" || !state.user) return;
  const payload = {
    title: el("meeting-live-title").value.trim() || state.activeMeeting.title,
    participants: parseParticipantsInput(el("meeting-live-participants").value),
    agenda: el("meeting-live-agenda").value,
    notes: el("meeting-live-notes").value,
    transcript: el("meeting-live-transcript").value,
    duration_seconds: state.meetingElapsedSeconds,
  };

  try {
    const updated = await apiFetch(`/meetings/${state.activeMeeting.id}`, {
      method: "PUT",
      json: payload,
    });
    state.activeMeeting = updated;
    el("meeting-active-title-display").textContent = updated.title;
    if (!silent) {
      showToast("Meeting progress saved to MongoDB.", "success");
      await loadMeetings();
    }
  } catch (err) {
    if (!silent) showToast(`Save failed: ${err.message}`, "error");
  }
}

async function finalizeEndedMeetingInBackground({
  meetingId,
  title,
  participants,
  agenda,
  notes,
  transcript,
  durationSeconds,
  capturedAudioBlob,
  autoSummarize,
  hasTextContent,
}) {
  let audioFileId = null;

  if (capturedAudioBlob && capturedAudioBlob.size >= 1024) {
    const { extension } = pickRecorderMimeType();
    const safeStem = (title || "meeting").replace(/[^\w\- ]/g, "").trim() || "meeting";
    const audioFile = new File([capturedAudioBlob], `${safeStem}-recording${extension}`, {
      type: capturedAudioBlob.type || "audio/webm",
    });
    try {
      const uploaded = await uploadFileXhr(audioFile);
      audioFileId = uploaded.id;
    } catch (audioErr) {
      showToast(`Audio transcription skipped (${audioErr.message}).`, "error");
    }
  }

  if (autoSummarize && (hasTextContent || audioFileId)) {
    try {
      const summary = await apiFetch(`/meetings/${meetingId}/summarize`, {
        method: "POST",
        json: { summary_length: "detailed", audio_file_id: audioFileId },
      });
      state.activeSummary = summary;
      renderSummaryViewer(summary);
      showToast("Meeting AI summary is ready!", "success");
    } catch (sumErr) {
      showToast(`Meeting saved, but summary failed: ${sumErr.message}`, "error");
    }
  } else if (audioFileId) {
    try {
      await apiFetch(`/meetings/${meetingId}/end`, {
        method: "POST",
        json: {
          title,
          participants,
          agenda,
          notes,
          transcript,
          duration_seconds: durationSeconds,
          audio_file_id: audioFileId,
        },
      });
    } catch (_e) {
      // ignore non-critical background attachment error
    }
  }

  await Promise.all([loadMeetings(), loadFiles(), loadSummaries()]);
}

async function handleEndMeeting() {
  if (!state.activeMeeting || state.meetingRole !== "host" || !state.user) return;
  setInlineError("meeting-active-error", "");

  const endBtn = el("end-meeting-btn");
  endBtn.disabled = true;

  const meetingId = state.activeMeeting.id;
  const durationSeconds = state.meetingElapsedSeconds;
  const title = el("meeting-live-title").value.trim() || state.activeMeeting.title;
  const participants = parseParticipantsInput(el("meeting-live-participants").value);
  const agenda = el("meeting-live-agenda").value;
  const notes = el("meeting-live-notes").value;
  const transcript = el("meeting-live-transcript").value;
  const autoSummarize = el("meeting-auto-summarize").checked;
  const hasChat = Boolean(state.chatMessages && state.chatMessages.length);

  try {
    // Stop timers, captions, WebRTC, and WebSocket immediately for instant response
    clearInterval(state.meetingTimerId);
    clearInterval(state.meetingAutoSaveId);
    state.meetingTimerId = null;
    state.meetingAutoSaveId = null;

    if (state.meetingSpeechRec) {
      state.meetingCaptionsActive = false;
      try {
        state.meetingSpeechRec.stop();
      } catch (_e) {
        // ignore
      }
      state.meetingSpeechRec = null;
    }

    if (state.meetingWs) {
      try {
        state.meetingWs.onclose = null;
        state.meetingWs.close();
      } catch (_e) {
        // ignore
      }
      state.meetingWs = null;
    }
    closeAllWebRtcPeers();
    if (state.localCallStream) {
      state.localCallStream.getTracks().forEach((t) => t.stop());
      state.localCallStream = null;
    }

    const audioBlob = await stopMeetingRecOnly();
    const capturedAudioBlob = audioBlob && audioBlob.size >= 1024 ? audioBlob : null;

    const endedMeeting = await apiFetch(`/meetings/${meetingId}/end`, {
      method: "POST",
      json: {
        title,
        participants,
        agenda,
        notes,
        transcript,
        duration_seconds: durationSeconds,
        audio_file_id: null,
      },
    });

    const hasTextContent = Boolean(
      (endedMeeting.agenda || "").trim() ||
        (endedMeeting.notes || "").trim() ||
        (endedMeeting.transcript || "").trim() ||
        (endedMeeting.chat_messages && endedMeeting.chat_messages.length) ||
        hasChat
    );

    cleanupLiveMeetingSession();
    state.activeMeeting = null;
    renderMeetingConsole();

    const needsBackgroundWork = Boolean(capturedAudioBlob || (autoSummarize && hasTextContent));
    if (needsBackgroundWork) {
      showToast(`Meeting "${endedMeeting.title}" ended! Preparing summary in background…`, "success");
      loadMeetings();
      finalizeEndedMeetingInBackground({
        meetingId,
        title,
        participants,
        agenda,
        notes,
        transcript,
        durationSeconds,
        capturedAudioBlob,
        autoSummarize,
        hasTextContent,
      });
    } else {
      showToast(`Meeting "${endedMeeting.title}" ended and stored!`, "success");
      await loadMeetings();
    }
  } catch (err) {
    setInlineError("meeting-active-error", err.message);
    showToast(err.message, "error");
  } finally {
    endBtn.disabled = false;
    el("meeting-end-progress")?.classList.add("hidden");
  }
}

async function loadMeetings() {
  if (!state.user) return;
  const params = new URLSearchParams();
  const q = el("meetings-search").value.trim();
  const statusVal = el("meetings-filter-status").value;
  if (q) params.set("q", q);
  if (statusVal) params.set("status", statusVal);

  const queryString = params.toString() ? `?${params.toString()}` : "";
  try {
    state.meetings = await apiFetch(`/meetings${queryString}`);
    renderMeetingsHistory();
    updateKpis();
  } catch (err) {
    showToast(`Failed to load meetings: ${err.message}`, "error");
  }
}

function renderMeetingsHistory() {
  const list = el("meetings-history-list");
  clearNode(list);

  const hasMeetings = state.meetings.length > 0;
  el("meetings-empty-state").classList.toggle("hidden", hasMeetings);

  state.meetings.forEach((m) => {
    const card = makeNode("article", "meeting-card");

    const top = makeNode("div", "meeting-card-top");
    const infoWrap = document.createElement("div");

    const pills = makeNode("div", "pill-row");
    const isLive = m.status === "active";
    pills.appendChild(makeNode("span", `pill ${isLive ? "pill-live" : "pill-ended"}`, isLive ? "Active" : "Ended"));
    pills.appendChild(makeNode("span", "pill pill-subtle", formatDurationReadable(m.duration_seconds)));
    if (m.room_code) {
      pills.appendChild(makeNode("span", "pill pill-subtle", m.room_code));
    }
    if (m.has_transcript) {
      pills.appendChild(makeNode("span", "pill pill-subtle", "Transcript"));
    }
    if (m.summary_id) {
      pills.appendChild(makeNode("span", "pill", "Summarized"));
    }
    infoWrap.appendChild(pills);

    infoWrap.appendChild(makeNode("h3", "meeting-card-title", m.title));
    const endLabel = m.ended_at ? ` · Ended ${formatDate(m.ended_at)}` : " · In progress";
    infoWrap.appendChild(makeNode("p", "meeting-card-meta", `Started ${formatDate(m.started_at)}${endLabel}`));
    top.appendChild(infoWrap);
    card.appendChild(top);

    if (m.participants && m.participants.length) {
      const pRow = makeNode("div", "meeting-participants-row");
      m.participants.forEach((name) => pRow.appendChild(makeNode("span", "keyword-chip", name)));
      card.appendChild(pRow);
    }

    if (m.agenda_preview || m.notes_preview) {
      card.appendChild(makeNode("p", "meeting-card-preview", m.notes_preview || m.agenda_preview));
    }

    const actions = makeNode("div", "meeting-card-actions");

    if (isLive) {
      const resumeBtn = makeNode("button", "btn btn-primary btn-sm", "Resume Room");
      resumeBtn.type = "button";
      resumeBtn.addEventListener("click", () => restoreActiveMeeting());
      actions.appendChild(resumeBtn);

      if (m.room_code) {
        const copyLinkBtn = makeNode("button", "btn btn-secondary btn-sm", "Copy Invite Link");
        copyLinkBtn.type = "button";
        copyLinkBtn.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(buildMeetingInviteUrl(m.room_code));
            showToast("Meeting invite link copied!", "success");
          } catch (_e) {
            showToast("Clipboard permission denied.", "error");
          }
        });
        actions.appendChild(copyLinkBtn);
      }
    }

    const detailsBtn = makeNode("button", "btn btn-secondary btn-sm", "View Details");
    detailsBtn.type = "button";
    detailsBtn.addEventListener("click", () => openMeetingDetailModal(m.id));
    actions.appendChild(detailsBtn);

    if (m.summary_id) {
      const viewSumBtn = makeNode("button", "btn btn-primary btn-sm", "View Summary");
      viewSumBtn.type = "button";
      viewSumBtn.addEventListener("click", () => openSummaryDetail(m.summary_id));
      actions.appendChild(viewSumBtn);
    } else {
      const genSumBtn = makeNode("button", "btn btn-secondary btn-sm", "Generate Summary");
      genSumBtn.type = "button";
      genSumBtn.addEventListener("click", () => summarizeMeetingById(m.id, genSumBtn));
      actions.appendChild(genSumBtn);
    }

    const delBtn = makeNode("button", "btn btn-danger btn-sm", "Delete");
    delBtn.type = "button";
    delBtn.addEventListener("click", () => deleteMeetingById(m.id, m.title));
    actions.appendChild(delBtn);

    card.appendChild(actions);
    list.appendChild(card);
  });
}

async function openMeetingDetailModal(meetingId) {
  try {
    const m = await apiFetch(`/meetings/${meetingId}`);
    el("preview-modal-title").textContent = `Meeting: ${m.title}`;
    const chatLines = (m.chat_messages || []).map(
      (c) => `[${formatTimeShort(c.sent_at)}] ${c.sender}: ${c.text}`
    );
    const lines = [
      `Room Code: ${m.room_code || "—"}`,
      `Host: ${m.host_name || "—"}`,
      `Status: ${m.status.toUpperCase()}`,
      `Started: ${formatDate(m.started_at)}`,
      `Ended: ${m.ended_at ? formatDate(m.ended_at) : "Still active"}`,
      `Duration: ${formatDurationReadable(m.duration_seconds)} (${formatDurationHMS(m.duration_seconds)})`,
      `Participants: ${m.participants.length ? m.participants.join(", ") : "None listed"}`,
      "",
      "--- AGENDA ---",
      m.agenda || "(No agenda recorded)",
      "",
      "--- NOTES ---",
      m.notes || "(No notes recorded)",
      "",
      "--- TRANSCRIPT ---",
      m.transcript || "(No transcript recorded)",
      "",
      "--- CHAT MESSAGES ---",
      chatLines.length ? chatLines.join("\n") : "(No chat messages)",
    ];
    el("preview-text-content").textContent = lines.join("\n");
    el("preview-modal").classList.remove("hidden");
  } catch (err) {
    showToast(`Could not load meeting details: ${err.message}`, "error");
  }
}

async function summarizeMeetingById(meetingId, btn) {
  if (btn) btn.disabled = true;
  try {
    const summary = await apiFetch(`/meetings/${meetingId}/summarize`, {
      method: "POST",
      json: { summary_length: "detailed" },
    });
    state.activeSummary = summary;
    renderSummaryViewer(summary);
    showToast("Meeting summary generated!", "success");
    await Promise.all([loadMeetings(), loadSummaries()]);
    switchView("studio");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function deleteMeetingById(meetingId, title) {
  const confirmed = window.confirm(`Delete meeting "${title}" from history?`);
  if (!confirmed) return;
  try {
    await apiFetch(`/meetings/${meetingId}`, { method: "DELETE" });
    if (state.activeMeeting && state.activeMeeting.id === meetingId) {
      cleanupLiveMeetingSession();
      state.activeMeeting = null;
      renderMeetingConsole();
    }
    showToast("Meeting removed from history.", "success");
    await loadMeetings();
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, "error");
  }
}

// ---------------------------------------------------------------------------
// Audio to Summary Recorder & Pipeline
// ---------------------------------------------------------------------------

function setSelectedAudioFile(file, sourceLabel) {
  state.audioSelectedFile = file;
  el("audio-selected-name").textContent = file
    ? `${sourceLabel || file.name} (${formatBytes(file.size)})`
    : "No audio file selected";
}

function updateAudioRecTimer() {
  const mins = Math.floor(state.audioRecSeconds / 60);
  const secs = state.audioRecSeconds % 60;
  el("audio-rec-timer").textContent = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

async function startAudioRecording() {
  setInlineError("audio-error", "");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    setInlineError("audio-error", "Audio recording is not supported in this browser. Upload an audio file below.");
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const { mimeType, extension } = pickRecorderMimeType();
    const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);

    state.audioMicStream = stream;
    state.audioRecorder = recorder;
    state.audioChunks = [];
    state.audioRecSeconds = 0;
    state.audioRecPaused = false;
    updateAudioRecTimer();

    if (state.audioPreviewUrl) {
      URL.revokeObjectURL(state.audioPreviewUrl);
      state.audioPreviewUrl = "";
    }
    el("audio-rec-preview").classList.add("hidden");
    el("audio-rec-preview").removeAttribute("src");

    recorder.ondataavailable = (evt) => {
      if (evt.data && evt.data.size > 0) {
        state.audioChunks.push(evt.data);
      }
    };

    recorder.onstop = () => {
      clearInterval(state.audioRecTimerId);
      const finalMime = recorder.mimeType || "audio/webm";
      const blob = new Blob(state.audioChunks, { type: finalMime });
      if (state.audioMicStream) {
        state.audioMicStream.getTracks().forEach((t) => t.stop());
        state.audioMicStream = null;
      }

      if (blob.size > 0) {
        state.audioPreviewUrl = URL.createObjectURL(blob);
        const previewEl = el("audio-rec-preview");
        previewEl.src = state.audioPreviewUrl;
        previewEl.classList.remove("hidden");

        const file = new File([blob], `voice-recording-${Date.now()}${extension}`, {
          type: finalMime.split(";")[0],
        });
        setSelectedAudioFile(file, "Recorded Audio");
        el("audio-rec-status").textContent = "Recording ready to summarize";
      } else {
        el("audio-rec-status").textContent = "Ready to record";
      }
      el("audio-rec-status").classList.remove("recording");
      el("audio-rec-start-btn").classList.remove("hidden");
      el("audio-rec-pause-btn").classList.add("hidden");
      el("audio-rec-stop-btn").classList.add("hidden");
      el("audio-rec-clear-btn").classList.toggle("hidden", !state.audioSelectedFile);
    };

    recorder.start(500);
    state.audioRecTimerId = setInterval(() => {
      if (!state.audioRecPaused) {
        state.audioRecSeconds += 1;
        updateAudioRecTimer();
      }
    }, 1000);

    el("audio-rec-status").textContent = "Recording…";
    el("audio-rec-status").classList.add("recording");
    el("audio-rec-start-btn").classList.add("hidden");
    el("audio-rec-pause-btn").classList.remove("hidden");
    el("audio-rec-pause-btn").textContent = "⏸ Pause";
    el("audio-rec-stop-btn").classList.remove("hidden");
    el("audio-rec-clear-btn").classList.add("hidden");
  } catch (err) {
    setInlineError("audio-error", `Microphone access failed: ${err.message}`);
  }
}

function toggleAudioPause() {
  if (!state.audioRecorder) return;
  if (state.audioRecorder.state === "recording") {
    state.audioRecorder.pause();
    state.audioRecPaused = true;
    el("audio-rec-pause-btn").textContent = "▶ Resume";
    el("audio-rec-status").textContent = "Paused";
  } else if (state.audioRecorder.state === "paused") {
    state.audioRecorder.resume();
    state.audioRecPaused = false;
    el("audio-rec-pause-btn").textContent = "⏸ Pause";
    el("audio-rec-status").textContent = "Recording…";
  }
}

function stopAudioRecording() {
  if (state.audioRecorder && state.audioRecorder.state !== "inactive") {
    state.audioRecorder.stop();
  }
}

function clearAudioSelection() {
  if (state.audioPreviewUrl) {
    URL.revokeObjectURL(state.audioPreviewUrl);
    state.audioPreviewUrl = "";
  }
  el("audio-rec-preview").classList.add("hidden");
  el("audio-rec-preview").removeAttribute("src");
  el("audio-rec-timer").textContent = "00:00";
  el("audio-rec-status").textContent = "Ready to record";
  el("audio-rec-clear-btn").classList.add("hidden");
  setSelectedAudioFile(null);
}

async function handleAudioConvertSubmit(event) {
  event.preventDefault();
  setInlineError("audio-error", "");

  if (!state.user) {
    openAuthModal("login");
    showToast("Please sign in to convert audio to summary.");
    return;
  }

  const file = state.audioSelectedFile;
  if (!file) {
    setInlineError("audio-error", "Please record audio or select an audio file first.");
    return;
  }

  const dotIdx = file.name.lastIndexOf(".");
  const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";
  if (!ALLOWED_AUDIO_EXT.includes(ext)) {
    setInlineError("audio-error", `Unsupported audio format "${ext || "unknown"}". Allowed: ${ALLOWED_AUDIO_EXT.join(", ")}`);
    return;
  }

  const contentType = el("audio-content-type").value;
  const summaryLength = el("audio-summary-length").value;
  const customFocus = el("audio-custom-focus").value.trim() || null;

  const btn = el("audio-convert-btn");
  const spinner = el("audio-convert-spinner");
  const label = el("audio-convert-label");
  const progressBox = el("audio-progress");
  const progressLabel = el("audio-progress-label");
  const progressPct = el("audio-progress-pct");
  const progressFill = el("audio-progress-fill");
  const progressStage = el("audio-progress-stage");

  btn.disabled = true;
  spinner.classList.remove("hidden");
  label.textContent = "Converting Audio…";
  progressBox.classList.remove("hidden");
  progressLabel.textContent = `Uploading ${file.name}…`;
  progressPct.textContent = "0%";
  progressFill.style.width = "0%";
  progressStage.textContent = "Step 1 of 2: Uploading & transcribing audio…";

  try {
    const uploaded = await uploadFileXhr(file, (pct) => {
      const scaled = Math.round(pct * 0.55);
      progressPct.textContent = `${scaled}%`;
      progressFill.style.width = `${scaled}%`;
      if (pct === 100) {
        progressLabel.textContent = "Transcribing audio with AI…";
      }
    });

    progressLabel.textContent = "Generating structured summary…";
    progressPct.textContent = "75%";
    progressFill.style.width = "75%";
    progressStage.textContent = "Step 2 of 2: Converting transcript into summary, key points & action items…";

    const summary = await apiFetch("/summaries/generate", {
      method: "POST",
      json: {
        file_id: uploaded.id,
        content_type: contentType,
        summary_length: summaryLength,
        custom_focus: customFocus,
      },
    });

    progressPct.textContent = "100%";
    progressFill.style.width = "100%";

    state.activeAudioResult = summary;
    state.activeSummary = summary;
    renderAudioResult(summary);
    renderSummaryViewer(summary);
    showToast("Audio transcribed and converted to summary!", "success");
    await Promise.all([loadFiles(), loadSummaries()]);
  } catch (err) {
    setInlineError("audio-error", err.message);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
    label.textContent = "Convert Audio to Summary";
    progressBox.classList.add("hidden");
  }
}

function renderAudioResult(summary) {
  const empty = el("audio-empty-state");
  const content = el("audio-result-content");

  if (!summary) {
    empty.classList.remove("hidden");
    content.classList.add("hidden");
    return;
  }

  empty.classList.add("hidden");
  content.classList.remove("hidden");

  const transcript = summary.source_transcript || "";
  const wordCount = transcript ? transcript.trim().split(/\s+/).length : 0;

  el("ar-type-pill").textContent = summary.content_type;
  el("ar-length-pill").textContent = summary.summary_length;
  el("ar-words-pill").textContent = `${wordCount.toLocaleString()} transcript words`;
  el("ar-title").textContent = summary.title;
  el("ar-source").textContent = `Audio: ${summary.source_filename} · ${summary.ai_provider} · ${formatDate(summary.created_at)}`;

  el("ar-executive-summary").textContent = summary.executive_summary;

  const kpList = el("ar-key-points");
  clearNode(kpList);
  if (summary.key_points?.length) {
    summary.key_points.forEach((pt) => kpList.appendChild(makeNode("li", "", pt)));
  } else {
    kpList.appendChild(makeNode("li", "muted", "No key points extracted."));
  }

  const actionsWrap = el("ar-action-items");
  clearNode(actionsWrap);
  if (summary.action_items?.length) {
    actionsWrap.appendChild(buildActionItemsTable(summary.action_items));
  } else {
    actionsWrap.appendChild(makeNode("p", "muted", "No explicit action items found."));
  }

  el("ar-transcript").textContent = transcript || "Transcript unavailable.";
}

// ---------------------------------------------------------------------------
// Footer Help Microphone Check & Account Security Modal
// ---------------------------------------------------------------------------

async function testMicrophoneAccess() {
  const statusEl = el("footer-mic-status");
  statusEl.classList.remove("hidden", "ok", "err");
  statusEl.textContent = "Checking microphone permission…";

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    statusEl.classList.add("err");
    statusEl.textContent = "Microphone API unavailable in this browser.";
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const trackLabel = stream.getAudioTracks()[0]?.label || "Default Microphone";
    stream.getTracks().forEach((t) => t.stop());
    statusEl.classList.add("ok");
    statusEl.textContent = `Microphone ready: ${trackLabel}`;
  } catch (err) {
    statusEl.classList.add("err");
    statusEl.textContent = `Microphone blocked: ${err.message}`;
  }
}

function openSecurityModal() {
  setInlineError("security-error", "");
  el("change-password-form").reset();
  el("security-modal").classList.remove("hidden");
  el("sec-current-password").focus();
}

function closeSecurityModal() {
  el("security-modal").classList.add("hidden");
}

async function handleChangePasswordSubmit(event) {
  event.preventDefault();
  setInlineError("security-error", "");
  const btn = el("change-password-btn");
  btn.disabled = true;

  try {
    const result = await apiFetch("/auth/change-password", {
      method: "POST",
      json: {
        current_password: el("sec-current-password").value,
        new_password: el("sec-new-password").value,
      },
    });
    state.token = result.access_token;
    localStorage.setItem(TOKEN_STORAGE_KEY, state.token);
    closeSecurityModal();
    el("change-password-form").reset();
    showToast("Password updated and older sessions revoked.", "success");
  } catch (err) {
    setInlineError("security-error", err.message);
  } finally {
    btn.disabled = false;
  }
}

async function handleLogoutAllSessions() {
  try {
    await apiFetch("/auth/logout-all", { method: "POST" });
    closeSecurityModal();
    signOut(false);
    showToast("All active sessions have been signed out.", "success");
  } catch (err) {
    setInlineError("security-error", err.message);
  }
}

// ---------------------------------------------------------------------------
// Wire Event Listeners
// ---------------------------------------------------------------------------

function bindEvents() {
  // Navigation
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  el("topbar-live-pill").addEventListener("click", () => switchView("meetings"));

  el("mobile-menu-btn").addEventListener("click", () => {
    el("sidebar").classList.toggle("open");
    el("sidebar-backdrop").classList.toggle("open");
  });
  el("sidebar-backdrop").addEventListener("click", () => {
    el("sidebar").classList.remove("open");
    el("sidebar-backdrop").classList.remove("open");
  });

  // Theme & Alerts
  el("theme-toggle-btn").addEventListener("click", toggleTheme);
  el("global-alert-close").addEventListener("click", hideGlobalAlert);

  // Header & Footer About / Help hover & click popovers
  el("open-about-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    openFooterPopover("footer-about-wrap", true);
  });
  el("open-help-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    openFooterPopover("footer-help-wrap", true);
  });
  el("footer-about-trigger")?.addEventListener("click", (e) => {
    e.stopPropagation();
    openFooterPopover("footer-about-wrap", false);
  });
  el("footer-help-trigger")?.addEventListener("click", (e) => {
    e.stopPropagation();
    openFooterPopover("footer-help-wrap", false);
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".footer-hover-item")) {
      closeFooterPopovers();
    }
  });

  // Footer controls
  el("copy-support-email-btn").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(SUPPORT_EMAIL);
      showToast(`Copied ${SUPPORT_EMAIL} to clipboard!`, "success");
    } catch (_e) {
      showToast(`Contact email: ${SUPPORT_EMAIL}`, "info");
    }
  });
  el("footer-test-mic-btn").addEventListener("click", testMicrophoneAccess);
  el("footer-scroll-top-btn").addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  document.querySelectorAll("[data-footer-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchView(btn.dataset.footerView);
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });

  // Escape key closes open modals & popovers
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeAuthModal();
      closeSecurityModal();
      closeFooterPopovers();
      el("preview-modal").classList.add("hidden");
    }
  });

  // Security modal
  el("close-security-modal").addEventListener("click", closeSecurityModal);
  el("security-modal").addEventListener("click", (e) => {
    if (e.target === el("security-modal")) closeSecurityModal();
  });
  el("change-password-form").addEventListener("submit", handleChangePasswordSubmit);
  el("logout-all-btn").addEventListener("click", handleLogoutAllSessions);

  // Auth modal
  el("open-auth-btn")?.addEventListener("click", () => openAuthModal("login"));
  el("close-auth-modal").addEventListener("click", closeAuthModal);
  el("auth-modal").addEventListener("click", (e) => {
    if (e.target === el("auth-modal")) closeAuthModal();
  });
  document.querySelectorAll(".auth-tab[data-auth-mode]").forEach((tab) => {
    tab.addEventListener("click", () => setAuthMode(tab.dataset.authMode));
  });
  el("auth-form").addEventListener("submit", handleAuthSubmit);

  // Preview modal
  el("close-preview-modal").addEventListener("click", () => {
    el("preview-modal").classList.add("hidden");
  });
  el("preview-modal").addEventListener("click", (e) => {
    if (e.target === el("preview-modal")) el("preview-modal").classList.add("hidden");
  });

  // Studio Dropzone
  const dropzone = el("dropzone");
  const fileInput = el("file-input");

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    const file = e.dataTransfer?.files?.[0];
    if (file) uploadFileWithProgress(file);
  });
  fileInput.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) uploadFileWithProgress(file);
    fileInput.value = "";
  });

  // Studio Summary generation & viewer
  el("generate-form").addEventListener("submit", handleGenerateSubmit);
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.tab;
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `panel-${target}`);
      });
    });
  });

  el("copy-summary-btn").addEventListener("click", () => copySummaryObject(state.activeSummary));
  el("download-summary-btn").addEventListener("click", () => {
    if (!state.activeSummary) return;
    downloadSummaryById(state.activeSummary.id, el("download-format").value);
  });
  el("delete-summary-btn").addEventListener("click", () => {
    if (!state.activeSummary) return;
    handleDeleteSummary(state.activeSummary.id, state.activeSummary.title);
  });

  // Live Meeting events (Start, Join, Invite Link, Call Controls, Chat, End)
  el("meeting-lobby-tabs").querySelectorAll(".auth-tab").forEach((tab) => {
    tab.addEventListener("click", () => setLobbyMode(tab.dataset.lobbyMode));
  });
  el("meeting-start-form").addEventListener("submit", handleStartMeetingSubmit);
  el("meeting-join-form").addEventListener("submit", handleJoinMeetingSubmit);
  el("meeting-chat-form").addEventListener("submit", handleSendChatSubmit);

  el("copy-meeting-link-btn").addEventListener("click", async () => {
    const link = el("meeting-invite-link-input").value;
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link);
      showToast("Invite link copied! Share it so others can join & talk.", "success");
    } catch (_e) {
      el("meeting-invite-link-input").select();
      showToast("Copy the selected link from the box.", "info");
    }
  });
  el("open-meeting-link-btn").addEventListener("click", () => {
    const link = el("meeting-invite-link-input").value;
    if (link) window.open(link, "_blank", "noopener");
  });

  el("meeting-toggle-mic-btn").addEventListener("click", toggleLiveCallMic);
  el("meeting-toggle-cam-btn").addEventListener("click", toggleLiveCallCam);
  el("meeting-pause-btn").addEventListener("click", toggleMeetingPause);
  el("meeting-mic-btn").addEventListener("click", toggleMeetingRec);
  el("meeting-captions-btn").addEventListener("click", toggleLiveCaptions);
  el("save-meeting-notes-btn").addEventListener("click", () => saveMeetingProgress(false));
  el("end-meeting-btn").addEventListener("click", handleEndMeeting);
  el("leave-meeting-btn").addEventListener("click", handleLeaveMeeting);

  el("meetings-refresh-btn").addEventListener("click", loadMeetings);
  el("meetings-filter-status").addEventListener("change", loadMeetings);
  el("meetings-search").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      loadMeetings();
    }
  });

  // Audio-to-Summary events
  el("audio-rec-start-btn").addEventListener("click", startAudioRecording);
  el("audio-rec-pause-btn").addEventListener("click", toggleAudioPause);
  el("audio-rec-stop-btn").addEventListener("click", stopAudioRecording);
  el("audio-rec-clear-btn").addEventListener("click", clearAudioSelection);

  const audioDrop = el("audio-dropzone");
  const audioInput = el("audio-file-input");
  audioDrop.addEventListener("click", () => audioInput.click());
  audioDrop.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      audioInput.click();
    }
  });
  audioDrop.addEventListener("dragover", (e) => {
    e.preventDefault();
    audioDrop.classList.add("dragover");
  });
  audioDrop.addEventListener("dragleave", () => audioDrop.classList.remove("dragover"));
  audioDrop.addEventListener("drop", (e) => {
    e.preventDefault();
    audioDrop.classList.remove("dragover");
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      setSelectedAudioFile(file, file.name);
      el("audio-rec-clear-btn").classList.remove("hidden");
    }
  });
  audioInput.addEventListener("change", () => {
    const file = audioInput.files?.[0];
    if (file) {
      setSelectedAudioFile(file, file.name);
      el("audio-rec-clear-btn").classList.remove("hidden");
    }
    audioInput.value = "";
  });

  el("audio-convert-form").addEventListener("submit", handleAudioConvertSubmit);
  el("ar-copy-btn").addEventListener("click", () => copySummaryObject(state.activeAudioResult));
  el("ar-open-studio-btn").addEventListener("click", () => {
    if (!state.activeAudioResult) return;
    state.activeSummary = state.activeAudioResult;
    renderSummaryViewer(state.activeSummary);
    switchView("studio");
  });

  // Files & History filters
  el("refresh-files-btn").addEventListener("click", loadFiles);
  el("history-refresh-btn").addEventListener("click", loadSummaries);
  el("history-filter-type").addEventListener("change", loadSummaries);
  el("history-filter-length").addEventListener("change", loadSummaries);
  el("history-search").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      loadSummaries();
    }
  });
}

async function handleInitialInviteParam() {
  const joinCode = new URLSearchParams(window.location.search).get("join");
  if (!joinCode) return;

  switchView("meetings");
  setLobbyMode("join");
  el("meeting-join-code").value = joinCode;

  if (state.user && state.user.name) {
    el("meeting-join-name").value = state.user.name;
    el("meeting-join-form").dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
  } else {
    el("meeting-join-name").focus();
    showToast(`Enter your name to join meeting ${joinCode}.`, "info");
  }
}

// ---------------------------------------------------------------------------
// App Init
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", async () => {
  initTheme();
  bindEvents();
  await loadHealth();
  await restoreSession();
  await handleInitialInviteParam();
});
