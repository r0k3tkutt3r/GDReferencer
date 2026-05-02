// Single-file frontend logic. Modular via top-level helpers, no framework.

const els = {
  toggleBtn: document.getElementById("toggle-btn"),
  statusDot: document.getElementById("status-dot"),
  statusText: document.getElementById("status-text"),
  errorBox: document.getElementById("error"),
  mappingsList: document.getElementById("mappings-list"),
  addForm: document.getElementById("add-form"),
  keywordInput: document.getElementById("keyword-input"),
  soundInput: document.getElementById("sound-input"),
  log: document.getElementById("log"),
  transcriptCurrent: document.getElementById("transcript-current"),
  transcriptHistory: document.getElementById("transcript-history"),
};

let mappings = [];
let listening = false;
let audioCtx = null;
let micStream = null;
let workletNode = null;
let micSource = null;
let sinkGain = null;
let ws = null;
// Per-mapping playback state, keyed by id. We use Web Audio API (not
// HTMLAudioElement) because HTMLAudioElement has unreliable seeking on MP3s
// without a Xing/Info header — `audio.currentTime = X` fires the 'seeked'
// event but actually leaves the playhead at 0.
//
// Each entry: {
//   buffer: AudioBuffer | null,
//   source: AudioBufferSourceNode | null,   // current playing source, or null
//   startedAt: number,                       // ctx.currentTime - offset at play start
//   pausedAt: number | null,                 // position in buffer where we paused
//   decoded: boolean,
// }
const audioByMappingId = new Map();
let playbackCtx = null;

function getPlaybackContext() {
  if (!playbackCtx) {
    playbackCtx = new (window.AudioContext || window.webkitAudioContext)();
  }
  return playbackCtx;
}
const MAX_LOG = 100;
const MAX_TRANSCRIPT_HISTORY = 30;
let currentUtterance = null; // { li, textEl, longestText } while speaking, null when silent
let chunksSent = 0;
let messagesReceived = 0;

// ---- Status / error helpers ----
function setStatus(text, kind /* "idle" | "live" | "error" */) {
  els.statusText.textContent = text;
  els.statusDot.classList.remove("live", "error");
  if (kind === "live") els.statusDot.classList.add("live");
  if (kind === "error") els.statusDot.classList.add("error");
}

function refreshLiveStatus() {
  if (!listening) return;
  els.statusText.textContent =
    `Listening · ${chunksSent} chunks sent · ${messagesReceived} events received`;
}

function showError(msg) {
  if (!msg) {
    els.errorBox.hidden = true;
    els.errorBox.textContent = "";
    return;
  }
  els.errorBox.hidden = false;
  els.errorBox.textContent = msg;
}

// ---- Mappings UI ----
async function refreshMappings() {
  const res = await fetch("/api/mappings");
  if (!res.ok) {
    showError("Failed to load mappings");
    return;
  }
  mappings = await res.json();
  syncAudioElements();
  renderMappings();
}

function syncAudioElements() {
  const validIds = new Set(mappings.map((m) => m.id));

  // Stop + drop entries for deleted mappings
  for (const [id, entry] of audioByMappingId.entries()) {
    if (!validIds.has(id)) {
      stopMapping(id);
      audioByMappingId.delete(id);
    }
  }

  // Create + start fetching/decoding for new (and non-missing) mappings
  for (const m of mappings) {
    if (m.missing) {
      audioByMappingId.delete(m.id);
      continue;
    }
    if (audioByMappingId.has(m.id)) continue;
    const entry = {
      buffer: null,
      source: null,
      startedAt: 0,
      pausedAt: null,
      stopAtPosition: null,
      decoded: false,
    };
    audioByMappingId.set(m.id, entry);
    fetchAndDecode(m, entry);
  }
}

async function fetchAndDecode(m, entry) {
  try {
    const ctx = getPlaybackContext();
    const res = await fetch(`/api/sounds/${m.sound_file}`);
    if (!res.ok) throw new Error(`fetch ${res.status}`);
    const ab = await res.arrayBuffer();
    // decodeAudioData fully decodes the file into PCM in memory, so any offset
    // is instantly available — no seeking quirks.
    const buffer = await ctx.decodeAudioData(ab);
    entry.buffer = buffer;
    entry.decoded = true;
    console.log("[audio]", m.id, "decoded duration=", buffer.duration.toFixed(2));
    renderMappings();
  } catch (err) {
    console.warn("[audio]", m.id, "decode failed", err);
  }
}

function formatTime(seconds) {
  if (!isFinite(seconds) || seconds < 0) return "—";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function renderMappings() {
  els.mappingsList.innerHTML = "";
  if (mappings.length === 0) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No mappings yet. Add one below.";
    els.mappingsList.appendChild(li);
    return;
  }
  for (const m of mappings) {
    els.mappingsList.appendChild(renderMappingRow(m));
  }
}

function renderMappingRow(m) {
  const li = document.createElement("li");
  li.className = "mapping";

  // ---- Header row: keyword + filename + delete ----
  const header = document.createElement("div");
  header.className = "mapping-header";

  const kw = document.createElement("span");
  kw.className = "keyword";
  kw.textContent = m.keyword;
  header.appendChild(kw);

  if (m.missing) {
    const tag = document.createElement("span");
    tag.className = "missing";
    tag.textContent = "(file missing)";
    header.appendChild(tag);
  }

  const fn = document.createElement("span");
  fn.className = "filename";
  fn.textContent = m.original_filename;
  header.appendChild(fn);

  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "danger";
  delBtn.textContent = "Delete";
  delBtn.addEventListener("click", () => deleteMapping(m.id));
  header.appendChild(delBtn);

  li.appendChild(header);

  // ---- Controls row: Play / Pause / Stop + slider + time ----
  if (!m.missing) {
    li.appendChild(renderMappingControls(m));
  }
  return li;
}

function renderMappingControls(m) {
  const entry = audioByMappingId.get(m.id);
  const ready = !!(entry && entry.decoded);
  const duration = ready ? entry.buffer.duration : 0;
  const offset = clamp(Number(m.start_offset_seconds) || 0, 0, duration || Infinity);
  const playDur = clamp(Number(m.play_duration_seconds) || 0, 0, duration || Infinity);

  const row = document.createElement("div");
  row.className = "mapping-controls";

  const playBtn = document.createElement("button");
  playBtn.type = "button";
  playBtn.textContent = "Play";
  playBtn.disabled = !ready;
  playBtn.addEventListener("click", () => playMapping(m.id));

  const pauseBtn = document.createElement("button");
  pauseBtn.type = "button";
  pauseBtn.textContent = "Pause/Resume";
  pauseBtn.disabled = !ready;
  pauseBtn.addEventListener("click", () => togglePauseMapping(m.id));

  const stopBtn = document.createElement("button");
  stopBtn.type = "button";
  stopBtn.textContent = "Stop";
  stopBtn.disabled = !ready;
  stopBtn.addEventListener("click", () => stopMapping(m.id));

  // ---- Start-at slider ----
  const sliderWrap = document.createElement("label");
  sliderWrap.className = "slider-wrap";
  sliderWrap.title = "Start position when this sound is triggered";

  const sliderLabel = document.createElement("span");
  sliderLabel.className = "slider-label";
  sliderLabel.textContent = "Start at";
  sliderWrap.appendChild(sliderLabel);

  const slider = document.createElement("input");
  slider.type = "range";
  slider.min = "0";
  slider.max = String(ready ? duration.toFixed(2) : 0);
  slider.step = "0.1";
  slider.value = String(offset);
  slider.disabled = !ready;
  sliderWrap.appendChild(slider);

  const timeLabel = document.createElement("span");
  timeLabel.className = "time";
  timeLabel.textContent = ready
    ? `${formatTime(offset)} / ${formatTime(duration)}`
    : "loading…";
  sliderWrap.appendChild(timeLabel);

  slider.addEventListener("input", () => {
    const v = parseFloat(slider.value);
    timeLabel.textContent = `${formatTime(v)} / ${formatTime(duration)}`;
  });
  slider.addEventListener("change", () => {
    const v = parseFloat(slider.value);
    console.log("[slider]", m.id, "start offset change to", v);
    saveOffset(m.id, v);
  });

  // ---- Play-for (duration) slider ----
  const durWrap = document.createElement("label");
  durWrap.className = "slider-wrap";
  durWrap.title = "How long to play before auto-stopping (0 = play to end)";

  const durLabel = document.createElement("span");
  durLabel.className = "slider-label";
  durLabel.textContent = "Play for";
  durWrap.appendChild(durLabel);

  const durSlider = document.createElement("input");
  durSlider.type = "range";
  durSlider.min = "0";
  durSlider.max = String(ready ? duration.toFixed(2) : 0);
  durSlider.step = "0.1";
  durSlider.value = String(playDur);
  durSlider.disabled = !ready;
  durWrap.appendChild(durSlider);

  const durTimeLabel = document.createElement("span");
  durTimeLabel.className = "time";
  durTimeLabel.textContent = ready
    ? (playDur === 0 ? "Full" : formatTime(playDur))
    : "loading…";
  durWrap.appendChild(durTimeLabel);

  durSlider.addEventListener("input", () => {
    const v = parseFloat(durSlider.value);
    durTimeLabel.textContent = v === 0 ? "Full" : formatTime(v);
  });
  durSlider.addEventListener("change", () => {
    const v = parseFloat(durSlider.value);
    console.log("[slider]", m.id, "play duration change to", v);
    saveDuration(m.id, v);
  });

  row.appendChild(playBtn);
  row.appendChild(pauseBtn);
  row.appendChild(stopBtn);
  row.appendChild(sliderWrap);
  row.appendChild(durWrap);

  return row;
}

function clamp(v, lo, hi) {
  if (v < lo) return lo;
  if (v > hi) return hi;
  return v;
}

function _stopSource(entry) {
  if (entry.source) {
    try { entry.source.stop(); } catch {}
    try { entry.source.disconnect(); } catch {}
    entry.source = null;
  }
}

function _startSourceAt(entry, position, stopAtPosition) {
  const ctx = getPlaybackContext();
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  const source = ctx.createBufferSource();
  source.buffer = entry.buffer;
  source.connect(ctx.destination);
  source.start(0, position);
  entry.source = source;
  entry.startedAt = ctx.currentTime - position;
  entry.pausedAt = null;
  entry.stopAtPosition = stopAtPosition ?? null;
  if (stopAtPosition != null && stopAtPosition > position) {
    source.stop(ctx.currentTime + (stopAtPosition - position));
  }
  source.onended = () => {
    if (entry.source === source) {
      entry.source = null;
      entry.pausedAt = null;
    }
  };
}

function playMapping(id) {
  const entry = audioByMappingId.get(id);
  if (!entry || !entry.decoded) {
    console.log("[play]", id, "skipped — buffer not ready");
    return;
  }
  const m = mappings.find((x) => x.id === id);
  if (!m) return;
  const offset = clamp(Number(m.start_offset_seconds) || 0, 0, entry.buffer.duration);
  const dur = Number(m.play_duration_seconds) || 0;
  const stopAtPosition = dur > 0 ? Math.min(offset + dur, entry.buffer.duration) : null;
  console.log("[play]", id, "from offset", offset.toFixed(2), "stopAt", stopAtPosition);
  _stopSource(entry);
  _startSourceAt(entry, offset, stopAtPosition);
}

function togglePauseMapping(id) {
  const entry = audioByMappingId.get(id);
  if (!entry || !entry.decoded) return;
  const ctx = getPlaybackContext();

  if (entry.source) {
    // Currently playing → pause: capture position, stop the source.
    const pos = ctx.currentTime - entry.startedAt;
    entry.pausedAt = clamp(pos, 0, entry.buffer.duration);
    _stopSource(entry);
    console.log("[pause]", id, "at", entry.pausedAt.toFixed(2));
  } else if (entry.pausedAt != null) {
    // Resume from where we paused, preserving any scheduled stop position.
    console.log("[resume]", id, "from", entry.pausedAt.toFixed(2));
    _startSourceAt(entry, entry.pausedAt, entry.stopAtPosition);
  } else {
    // Not playing and not paused → start fresh from offset.
    playMapping(id);
  }
}

function stopMapping(id) {
  const entry = audioByMappingId.get(id);
  if (!entry) return;
  _stopSource(entry);
  entry.pausedAt = null;
  console.log("[stop]", id);
}

async function saveOffset(id, value) {
  const m = mappings.find((x) => x.id === id);
  if (m) m.start_offset_seconds = value;
  const res = await fetch(`/api/mappings/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ start_offset_seconds: value }),
  });
  if (!res.ok) {
    showError("Failed to save start offset");
    console.warn("[save]", id, "failed", res.status);
    return;
  }
  const updated = await res.json().catch(() => null);
  console.log("[save]", id, "ok, server returned", updated && updated.start_offset_seconds);
}

async function saveDuration(id, value) {
  const m = mappings.find((x) => x.id === id);
  if (m) m.play_duration_seconds = value;
  const res = await fetch(`/api/mappings/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ play_duration_seconds: value }),
  });
  if (!res.ok) {
    showError("Failed to save play duration");
    console.warn("[save-dur]", id, "failed", res.status);
    return;
  }
  const updated = await res.json().catch(() => null);
  console.log("[save-dur]", id, "ok, server returned", updated && updated.play_duration_seconds);
}

async function deleteMapping(id) {
  const res = await fetch(`/api/mappings/${id}`, { method: "DELETE" });
  if (!res.ok) {
    showError("Failed to delete mapping");
    return;
  }
  await refreshMappings();
}

els.addForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  showError("");
  const fd = new FormData();
  fd.append("keyword", els.keywordInput.value.trim());
  if (els.soundInput.files.length === 0) {
    showError("Pick a sound file");
    return;
  }
  fd.append("sound", els.soundInput.files[0]);

  const res = await fetch("/api/mappings", { method: "POST", body: fd });
  if (!res.ok) {
    let msg = `Add failed (${res.status})`;
    try {
      const data = await res.json();
      if (data.detail) msg = data.detail;
    } catch {}
    showError(msg);
    return;
  }
  els.addForm.reset();
  await refreshMappings();
});

// ---- Detection log ----
function appendLog(keyword, mappingId, ts) {
  const empty = els.log.querySelector(".empty");
  if (empty) empty.remove();

  const li = document.createElement("li");
  const tsEl = document.createElement("span");
  tsEl.className = "ts";
  const d = new Date(ts * 1000);
  tsEl.textContent = d.toLocaleTimeString();
  const kw = document.createElement("span");
  kw.className = "kw";
  kw.textContent = `"${keyword}"`;
  const m = mappings.find((x) => x.id === mappingId);
  const filename = m ? ` → ${m.original_filename}` : "";
  li.appendChild(tsEl);
  li.appendChild(kw);
  li.appendChild(document.createTextNode(filename));
  els.log.insertBefore(li, els.log.firstChild);

  while (els.log.children.length > MAX_LOG) {
    els.log.removeChild(els.log.lastChild);
  }
}

// ---- Live transcript ----
function updateTranscript(text, ts) {
  els.transcriptCurrent.classList.add("live");
  els.transcriptCurrent.innerHTML = "";

  const trimmed = (text || "").trim();

  if (trimmed === "") {
    // Silence: show placeholder in live panel and end the current utterance.
    // The next non-empty transcript will start a fresh history entry.
    const span = document.createElement("span");
    span.className = "silence";
    span.textContent = "(silence)";
    els.transcriptCurrent.appendChild(span);
    currentUtterance = null;
    return;
  }

  els.transcriptCurrent.textContent = trimmed;

  if (currentUtterance === null) {
    // Start a new history entry for this utterance
    const li = document.createElement("li");

    const tsEl = document.createElement("span");
    tsEl.className = "ts";
    tsEl.textContent = new Date(ts * 1000).toLocaleTimeString();

    const textEl = document.createElement("span");
    textEl.className = "text";
    textEl.textContent = trimmed;

    li.appendChild(tsEl);
    li.appendChild(textEl);
    els.transcriptHistory.insertBefore(li, els.transcriptHistory.firstChild);

    while (els.transcriptHistory.children.length > MAX_TRANSCRIPT_HISTORY) {
      els.transcriptHistory.removeChild(els.transcriptHistory.lastChild);
    }

    currentUtterance = { li: li, textEl: textEl, longestText: trimmed };
  } else if (trimmed.length > currentUtterance.longestText.length) {
    // Refinement: window slid forward and Whisper now has more context.
    // Only update when the new text is longer to avoid window-slide truncation
    // overwriting the best transcript with a partial one.
    currentUtterance.longestText = trimmed;
    currentUtterance.textEl.textContent = trimmed;
  }
}

function resetTranscript() {
  els.transcriptCurrent.classList.remove("live");
  els.transcriptCurrent.innerHTML =
    '<span class="placeholder">Waiting for audio…</span>';
  currentUtterance = null;
}

// ---- Listening lifecycle ----
async function startListening() {
  showError("");
  setStatus("Starting…", "idle");

  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
  } catch (err) {
    setStatus("Mic denied", "error");
    showError("Microphone access denied. Check browser settings and reload.");
    return;
  }

  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  console.log("[audio] context created, state:", audioCtx.state, "sampleRate:", audioCtx.sampleRate);
  if (audioCtx.state === "suspended") {
    try { await audioCtx.resume(); } catch (e) { console.warn("resume failed", e); }
    console.log("[audio] context state after resume:", audioCtx.state);
  }

  try {
    await audioCtx.audioWorklet.addModule("/worklet.js");
  } catch (err) {
    setStatus("Worklet failed", "error");
    showError("Failed to load audio worklet: " + err.message);
    await stopListening();
    return;
  }

  micSource = audioCtx.createMediaStreamSource(micStream);
  workletNode = new AudioWorkletNode(audioCtx, "downsampler");

  // Listen for worklet messages BEFORE connecting, so we don't miss the init message.
  workletNode.port.onmessage = (ev) => {
    const msg = ev.data;
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "init") {
      console.log("[worklet] init: inputRate =", msg.inputRate);
      return;
    }
    if (msg.type === "stats") {
      console.log("[worklet] stats:", msg);
      return;
    }
    if (msg.type === "warn") {
      console.warn("[worklet] warn:", msg.message);
      showError("Worklet: " + msg.message);
      return;
    }
    if (msg.type === "error") {
      console.error("[worklet] error:", msg.message);
      showError("Worklet error: " + msg.message);
      return;
    }
    if (msg.type === "audio") {
      const samples = msg.samples; // Float32Array
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(samples.buffer);
        chunksSent++;
        refreshLiveStatus();
      }
    }
  };

  // Chromium quirk: AudioWorkletNode.process() only runs reliably when the node
  // has a path to ctx.destination. Route through a muted gain so nothing is audible.
  sinkGain = audioCtx.createGain();
  sinkGain.gain.value = 0;
  micSource.connect(workletNode);
  workletNode.connect(sinkGain);
  sinkGain.connect(audioCtx.destination);
  console.log("[audio] graph connected: mic → worklet → gain(0) → destination");

  const wsUrl =
    (location.protocol === "https:" ? "wss://" : "ws://") +
    location.host +
    "/ws/listen";
  ws = new WebSocket(wsUrl);
  ws.binaryType = "arraybuffer";

  ws.addEventListener("open", () => {
    listening = true;
    els.toggleBtn.textContent = "Stop listening";
    setStatus("Listening", "live");
    refreshLiveStatus();
    console.log("[ws] open");
  });

  ws.addEventListener("message", (ev) => {
    messagesReceived++;
    refreshLiveStatus();
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (msg.type === "detection") {
      console.log("[ws] detection:", msg);
      appendLog(msg.keyword, msg.mapping_id, msg.timestamp);
      playMapping(msg.mapping_id);
    } else if (msg.type === "transcript") {
      console.log("[ws] transcript:", JSON.stringify(msg.text));
      updateTranscript(msg.text, msg.timestamp);
    }
  });

  ws.addEventListener("close", () => {
    if (listening) {
      stopListening();
      setStatus("Disconnected", "error");
    }
  });

  ws.addEventListener("error", () => {
    showError("WebSocket error");
  });
}

async function stopListening() {
  listening = false;
  els.toggleBtn.textContent = "Start listening";
  setStatus("Idle", "idle");
  resetTranscript();
  chunksSent = 0;
  messagesReceived = 0;

  if (workletNode) {
    workletNode.port.onmessage = null;
    try { workletNode.disconnect(); } catch {}
    workletNode = null;
  }
  if (sinkGain) {
    try { sinkGain.disconnect(); } catch {}
    sinkGain = null;
  }
  if (micSource) {
    try { micSource.disconnect(); } catch {}
    micSource = null;
  }
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop());
    micStream = null;
  }
  if (audioCtx) {
    try { await audioCtx.close(); } catch {}
    audioCtx = null;
  }
  if (ws) {
    try { ws.close(); } catch {}
    ws = null;
  }
}

els.toggleBtn.addEventListener("click", () => {
  if (listening) stopListening();
  else startListening();
});

// ---- Boot ----
function emptyLog() {
  const li = document.createElement("li");
  li.className = "empty";
  li.textContent = "Detections will appear here.";
  els.log.appendChild(li);
}

emptyLog();
refreshMappings();
setStatus("Idle", "idle");
