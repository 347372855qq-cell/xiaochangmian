"""Task-owned UI test: microphone capture + local ASR client (T06).

Runs the real `web/` page in headless Edge through CDP with a fully faked
browser audio stack:

  * fake `navigator.mediaDevices.getUserMedia` + microphone tracks
  * fake `AudioContext` (16 kHz) with analyser + ScriptProcessor PCM tap
  * fake `MediaRecorder` (webm/opus chunks)
  * fake `WebSocket` for `/ws/interview` and `/ws/asr`, scripted per scenario
  * fake `fetch` for `/api/*` including `/api/asr/health` and
    `/api/asr/transcribe` (raw body only)
  * fake `Audio` / `speechSynthesis` so R01 can be asserted
  * `requestAnimationFrame` driven by `setTimeout` so the VAD loop is
    deterministic and `setInterval` delays are recorded

No real microphone, no local Whisper model, no network, no API key.

Run from the project root:

    python tests/test_ui_asr.py

Exit code 0 = every check passed. When Edge is unavailable the suite prints
`[SKIP]` and exits 0, matching tests/regression.py's convention.
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import json
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from cdp import Browser  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def ok(name: str, detail: str = "") -> None:
    RESULTS.append((name, True, detail))
    print(f"[PASS] {name}" + (f" -- {detail}" if detail else ""))


def fail(name: str, detail: str) -> None:
    RESULTS.append((name, False, detail))
    print(f"[FAIL] {name} -- {detail}")


def check(name: str, condition: bool, detail: str = "") -> bool:
    if condition:
        ok(name, str(detail))
        return True
    fail(name, str(detail))
    return False


# ---------------------------------------------------------------------------
# Static server for web/ (the app's API and WS calls are all faked)
# ---------------------------------------------------------------------------
class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - stdlib signature
        pass

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class StaticServer:
    def __init__(self) -> None:
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        handler = functools.partial(_QuietHandler, directory=str(ROOT / "web"))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------------------------------------------------------------------
# Injected fakes (runs before app.js on every navigation)
# ---------------------------------------------------------------------------
FAKE_JS = r"""
(() => {
  "use strict";
  try {
  // Read-only window attributes (speechSynthesis, Audio, ...) must be replaced
  // through defineProperty: a plain assignment throws in strict mode and would
  // abort this whole init script.
  const def = (name, value) => {
    try { Object.defineProperty(window, name, { value, configurable: true, writable: true }); }
    catch (e) { try { window[name] = value; } catch (err) { window.__fakeDefError = name; } }
  };
  const F = {
    health: {
      ok: true, status: "ready", available: true, warming: false,
      model: { name: "small", engine: "faster-whisper", present: true, device: "cpu", compute_type: "int8" },
      language: "zh",
      capabilities: {
        batch_http: true, streaming_ws: true, partials: true, word_timestamps: false,
        corrections: true, max_audio_ms: 300000, partial_interval_ms: 1200,
      },
      hint: "local asr ready",
    },
    settings: {
      llm: { provider: "deepseek", base_url: "https://api.deepseek.com", model: "deepseek-flash", has_key: true, key_hint: "sk-test" },
      providers: { deepseek: { label: "DeepSeek", base_url: "https://api.deepseek.com", model: "deepseek-flash" } },
      tts: { voice: "yunyang" },
      voices: { yunyang: "yunyang-male", xiaoxiao: "xiaoxiao-female" },
      model_suggestions: ["deepseek-flash"],
    },
    profile: {
      role: "产品经理",
      background: "三年 SaaS 产品经验，负责会员增长，做过 0-1 项目。",
      jd: "负责商业化产品规划与落地，主导定价与打包策略。",
      params: { harshness: 3 },
      end_silence_ms: 3500,
    },
    scenario: { interview: {}, asr: {}, transcribe: null },
    amp: 0,
    micDenied: false,
    gumCalls: 0,
    tracks: [],
    streams: [],
    contexts: [],
    processors: [],
    recorders: [],
    audios: [],
    playingAudio: null,
    synth: [],
    intervals: [],
    interviews: [],
    asrSockets: [],
    healthCalls: 0,
    transcribeCalls: [],
    deepseekAsrCalls: [],
    rootHealthCalls: 0,
    clientLogs: [],
    profilePosts: [],
    asrFinals: 0,
    asrPartials: 0,
    frames: [],
    tracksStopped: 0,
    ctxClosed: 0,
    recordersStopped: 0,
    partialsStarted: false,
    finishCount: 0,
    cancelCount: 0,
  };
  window.__fake = F;

  F.applyConfig = (cfg) => {
    if (!cfg) return true;
    if (cfg.health) F.health = cfg.health;
    if (cfg.settings) F.settings = cfg.settings;
    if (cfg.profile) F.profile = cfg.profile;
    if (cfg.micDenied != null) F.micDenied = !!cfg.micDenied;
    if (cfg.scenario) {
      F.scenario = {
        interview: (cfg.scenario.interview || {}),
        asr: (cfg.scenario.asr || {}),
        transcribe: cfg.scenario.transcribe || null,
        deepseekAsr: cfg.scenario.deepseekAsr || null,
        deepseekAsrQueue: Array.isArray(cfg.scenario.deepseekAsrQueue) ? cfg.scenario.deepseekAsrQueue.slice() : null,
      };
    }
    if (cfg.amp != null) F.amp = cfg.amp;
    return true;
  };

  const jsonResponse = (data, status, headers) => {
    const st = status || 200;
    const hs = {};
    Object.keys(headers || {}).forEach((k) => { hs[k.toLowerCase()] = headers[k]; });
    return Promise.resolve({
      ok: st >= 200 && st < 300,
      status: st,
      headers: { get: (k) => (hs[String(k).toLowerCase()] != null ? hs[String(k).toLowerCase()] : null) },
      json: async () => data,
      text: async () => JSON.stringify(data),
    });
  };

  const headerValue = (opts, key) => {
    const h = (opts && opts.headers) || {};
    const lower = key.toLowerCase();
    for (const k of Object.keys(h)) if (k.toLowerCase() === lower) return h[k];
    return null;
  };

  const FINAL_TEXT = "我做过三年SaaS产品，主要负责会员增长。";
  const DEFAULT_FINAL = () => ({
    ok: true, code: "ok", request_id: "asr_uitest01",
    transcript_raw: FINAL_TEXT,
    transcript_normalized: FINAL_TEXT,
    corrections: [{ kind: "term", from: "car is", to: "Cursor", start: 0, end: 6, source: "lexicon", rule_id: "lex-cursor" }],
    filler_spans: [{ term: "然后", start: 0, end: 2 }, { term: "那个", start: 2, end: 4 }],
    segments: [{ index: 0, start_ms: 0, end_ms: 3200, text: FINAL_TEXT, dropped: false }],
    stats: { chars_raw: 20, chars_normalized: 20, segment_count: 1, speech_ms: 3200, filler_count: 2, filler_ratio: 0.1, corrections_applied: 1 },
    model: { engine: "faster-whisper", name: "small", version: "1.2.1", device: "cpu", compute_type: "int8", language: "zh" },
    audio: { duration_ms: 3200, sample_rate: 16000, channels: 1, format: "pcm_s16le", bytes: 102400 },
    audio_ms: 3200, empty: false, queue_ms: 0, latency_ms: 180,
  });
  F.DEFAULT_FINAL = DEFAULT_FINAL;
  F.FINAL_TEXT = FINAL_TEXT;

  // ------------------------------------------------------------------ fetch
  window.fetch = (url, opts) => {
    const u = String(url);
    const method = ((opts && opts.method) || "GET").toUpperCase();
    if (u.indexOf("/api/asr/health") === 0) {
      F.healthCalls += 1;
      return jsonResponse(F.health);
    }
    if (u.indexOf("/api/health") === 0) {
      F.rootHealthCalls += 1;
      return jsonResponse({ ok: true, status: "ok", version: "0.1.2" });
    }
    if (u.indexOf("/api/asr/transcribe") === 0) {
      const body = opts && opts.body;
      F.transcribeCalls.push({
        url: u,
        method,
        contentType: headerValue(opts, "Content-Type"),
        requestId: headerValue(opts, "X-Request-Id"),
        isBlob: typeof Blob !== "undefined" && body instanceof Blob,
        size: body && typeof body.size === "number" ? body.size : (typeof body === "string" ? body.length : 0),
        bodyCtor: body && body.constructor ? body.constructor.name : typeof body,
      });
      const t = F.scenario.transcribe;
      if (t) return jsonResponse(t, t.status || 200);
      return jsonResponse(Object.assign({ type: "final" }, DEFAULT_FINAL()));
    }
    if (u.indexOf("/api/asr/deepseek") === 0) {
      const body = opts && opts.body;
      F.deepseekAsrCalls.push({
        method,
        size: body && typeof body.size === "number" ? body.size : (typeof body === "string" ? body.length : 0),
      });
      if (F.scenario.deepseekAsrQueue && F.scenario.deepseekAsrQueue.length) {
        const next = F.scenario.deepseekAsrQueue.shift();
        return jsonResponse(next, next.status || 200);
      }
      const d = F.scenario.deepseekAsr;
      if (d) return jsonResponse(d, d.status || 200);
      return jsonResponse({ ok: true, text: FINAL_TEXT, duration_ms: 1200, est_cost_cny: 0.0001 });
    }
    if (u.indexOf("/api/bootstrap") === 0) {
      return jsonResponse({ settings: F.settings, profile: F.profile, bank_size: 0 });
    }
    if (u.indexOf("/api/profile") === 0) {
      if (method === "POST") {
        try { F.profilePosts.push(JSON.parse((opts && opts.body) || "{}")); } catch (e) { /* ignore */ }
        return jsonResponse({ ok: true, profile: F.profile });
      }
      return jsonResponse({ profile: F.profile });
    }
    if (u.indexOf("/api/settings") === 0) return jsonResponse(F.settings);
    if (u.indexOf("/api/bank") === 0) return jsonResponse({ total: 0, items: [] });
    if (u.indexOf("/api/prewarm") === 0) return jsonResponse({ ok: true });
    if (u.indexOf("/api/client-log") === 0) {
      try { F.clientLogs.push(JSON.parse((opts && opts.body) || "{}")); } catch (e) { F.clientLogs.push({ message: String(opts && opts.body) }); }
      return jsonResponse({ ok: true });
    }
    if (u.indexOf("/api/sessions") === 0) return jsonResponse({ report: null, items: [] });
    if (u.indexOf("/api/tts/preview") === 0) return jsonResponse({ ok: true, audio_url: "/audio/preview.mp3" });
    return jsonResponse({ ok: true });
  };

  // ------------------------------------------------------- microphone stack
  class FakeTrack {
    constructor() { this.kind = "audio"; this.readyState = "live"; this.stopped = false; }
    stop() { if (!this.stopped) { this.stopped = true; F.tracksStopped += 1; } this.readyState = "ended"; }
  }
  const makeStream = () => {
    const track = new FakeTrack();
    F.tracks.push(track);
    const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
    F.streams.push(stream);
    return stream;
  };
  if (!navigator.mediaDevices) {
    Object.defineProperty(navigator, "mediaDevices", { value: {}, configurable: true });
  }
  const fakeGetUserMedia = async () => {
    F.gumCalls += 1;
    if (F.micDenied) {
      const err = new Error("Permission denied");
      err.name = "NotAllowedError";
      throw err;
    }
    return makeStream();
  };
  try { navigator.mediaDevices.getUserMedia = fakeGetUserMedia; } catch (e) { /* fall through */ }
  if (navigator.mediaDevices.getUserMedia !== fakeGetUserMedia) {
    try {
      Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
        value: fakeGetUserMedia, configurable: true, writable: true,
      });
    } catch (e) { window.__fakeDefError = "getUserMedia"; }
  }

  class FakeAnalyser {
    constructor() { this.fftSize = 1024; }
    getFloatTimeDomainData(buf) {
      for (let i = 0; i < buf.length; i += 1) buf[i] = F.amp;
    }
    connect() {}
    disconnect() {}
  }

  class FakeScriptProcessor {
    constructor() { this.onaudioprocess = null; this.connected = false; this.sourceConnected = false; F.processors.push(this); }
    connect() { this.connected = true; }
    disconnect() { this.connected = false; }
  }

  class FakeGain {
    constructor() { this.gain = { value: 1 }; }
    connect() {}
    disconnect() {}
  }

  class FakeAudioContext {
    constructor(opts) {
      this.sampleRate = (opts && opts.sampleRate) || 16000;
      this.state = "running";
      this.destination = { connect() {}, disconnect() {} };
      F.contexts.push(this);
    }
    createMediaStreamSource() {
      return {
        connect(node) {
          // Track source->tap separately; tap->sink alone must not produce PCM.
          if (node && node.sourceConnected !== undefined) node.sourceConnected = true;
        },
        disconnect(node) {
          if (node && node.sourceConnected !== undefined) node.sourceConnected = false;
        },
      };
    }
    createAnalyser() { return new FakeAnalyser(); }
    createScriptProcessor() { return new FakeScriptProcessor(); }
    createGain() { return new FakeGain(); }
    resume() { this.state = "running"; return Promise.resolve(); }
    close() {
      if (this.state !== "closed") { this.state = "closed"; F.ctxClosed += 1; }
      return Promise.resolve();
    }
  }
  window.AudioContext = FakeAudioContext;
  window.webkitAudioContext = FakeAudioContext;
  def("AudioContext", FakeAudioContext);
  def("webkitAudioContext", FakeAudioContext);
  // Deliberately no AudioWorklet: the suite pins the ScriptProcessor fallback.

  class FakeMediaRecorder {
    static isTypeSupported(mime) {
      return String(mime).indexOf("audio/webm") === 0 || String(mime).indexOf("audio/ogg") === 0;
    }
    constructor(stream, opts) {
      this.stream = stream;
      this.mimeType = (opts && opts.mimeType) || "audio/webm";
      this.state = "inactive";
      this.ondataavailable = null;
      this.onstop = null;
      this.chunkTimer = null;
      F.recorders.push(this);
    }
    pushChunk() {
      if (!this.ondataavailable) return;
      const bytes = new Uint8Array(64);
      this.ondataavailable({ data: new Blob([bytes], { type: this.mimeType }) });
    }
    start(timeslice) {
      this.state = "recording";
      this.timeslice = timeslice;
      this.startedAt = Date.now();
      this.chunkTimer = setInterval(() => { if (this.state === "recording") this.pushChunk(); }, 40);
    }
    stop() {
      if (this.state === "inactive") return;
      this.state = "inactive";
      if (this.chunkTimer) { clearInterval(this.chunkTimer); this.chunkTimer = null; }
      this.pushChunk();
      F.recordersStopped += 1;
      if (this.onstop) this.onstop();
    }
  }
  window.MediaRecorder = FakeMediaRecorder;
  def("MediaRecorder", FakeMediaRecorder);

  // --------------------------------------------------------------- audio out
  class FakeAudio {
    constructor(url) {
      this.src = url;
      this.paused = true;
      this.onended = null;
      this.onerror = null;
      F.audios.push(this);
    }
    play() { this.paused = false; F.playingAudio = this; return Promise.resolve(); }
    pause() { this.paused = true; if (F.playingAudio === this) F.playingAudio = null; }
  }
  window.Audio = FakeAudio;
  def("Audio", FakeAudio);
  F.endAudio = () => {
    const a = F.playingAudio;
    F.playingAudio = null;
    if (a) { a.paused = true; if (a.onended) a.onended(); }
    return true;
  };
  F.failAudio = () => {
    const a = F.playingAudio;
    F.playingAudio = null;
    if (a) { a.paused = true; if (a.onerror) a.onerror(); }
    return true;
  };

  F.synth = [];
  const fakeSynth = {
    speak(u) { F.synth.push({ text: u && u.text ? String(u.text) : "" }); setTimeout(() => { if (u && u.onend) u.onend(); }, 80); },
    cancel() {},
    getVoices() { return [{ lang: "zh-CN", name: "Microsoft Xiaoxiao" }]; },
  };
  def("speechSynthesis", fakeSynth);
  window.SpeechSynthesisUtterance = function (text) { this.text = text; };
  def("SpeechSynthesisUtterance", window.SpeechSynthesisUtterance);
  try { delete window.SpeechRecognition; delete window.webkitSpeechRecognition; } catch (e) {}

  // -------------------------------------------------------------- websockets
  class FakeWS {
    constructor(url) {
      this.url = String(url);
      this.readyState = 0;
      this.closed = false;
      this.sent = [];
      this.binary = [];
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      const asr = this.url.indexOf("/ws/asr") >= 0;
      this.kind = asr ? "asr" : "interview";
      (asr ? F.asrSockets : F.interviews).push(this);
      setTimeout(() => {
        if (this.closed) return;
        this.readyState = 1;
        if (this.onopen) this.onopen();
        if (this.kind === "interview") F.onInterviewOpen(this);
      }, 0);
    }
    send(data) {
      if (this.closed) return;
      if (typeof data === "string") {
        let msg = null;
        try { msg = JSON.parse(data); } catch (e) { msg = null; }
        this.sent.push(msg || { raw: String(data) });
        const handler = this.kind === "asr" ? F.onAsrSend : F.onInterviewSend;
        if (msg && typeof handler === "function") handler(this, msg);
      } else {
        const len = data && (data.byteLength != null ? data.byteLength : (data.length || 0));
        this.binary.push(len);
        F.frames.push(len);
        if (this.kind === "asr" && !F.partialsStarted) F.runPartials(this);
      }
    }
    close() {
      if (this.closed) return;
      this.closed = true;
      this.readyState = 3;
      const handler = this.onclose;
      setTimeout(() => { if (handler) handler({}); }, 0);
    }
    emit(obj) {
      if (this.closed || !this.onmessage) return;
      this.onmessage({ data: JSON.stringify(obj) });
    }
  }
  window.WebSocket = FakeWS;

  F.onInterviewOpen = (ws) => {
    const sc = F.scenario.interview || {};
    if (sc.silent) return;
    setTimeout(() => {
      if (ws.closed) return;
      ws.emit({ type: "session_started", session_id: "ui-test-session", mode: "llm", bank_size: 0, harshness: 3 });
      setTimeout(() => {
        if (ws.closed) return;
        if (sc.line) ws.emit(sc.line);
        if (sc.listen) ws.emit({ type: "listen", on: true, awaiting: sc.listen.awaiting || "answer" });
        (sc.extra || []).forEach((m) => ws.emit(m));
      }, sc.gapMs == null ? 60 : sc.gapMs);
    }, sc.startDelayMs == null ? 10 : sc.startDelayMs);
  };
  F.reportRequests = 0;
  F.onInterviewSend = (ws, msg) => {
    if (msg && msg.type === "hangup") {
      setTimeout(() => { if (!ws.closed) ws.emit({ type: "ended", reason: "hangup" }); }, 20);
      return;
    }
    if (!msg || msg.type !== "request_report") return;
    F.reportRequests += 1;
    const sc = F.scenario.interview || {};
    if (!sc.report) return;
    setTimeout(() => {
      if (ws.closed) return;
      ws.emit({ type: "report_progress", stage: "start", message: "正在整理这场面试…" });
      if (sc.reportData) ws.emit({ type: "report", report: sc.reportData });
    }, 20);
  };
  F.emitOnInterview = (obj) => {
    const ws = F.interviews[F.interviews.length - 1];
    if (ws) ws.emit(obj);
    return !!ws;
  };
  F.closeInterview = () => {
    const ws = F.interviews[F.interviews.length - 1];
    if (!ws) return false;
    ws.closed = true;
    ws.readyState = 3;
    if (ws.onclose) ws.onclose({});
    return true;
  };

  F.runPartials = (ws) => {
    const sc = F.scenario.asr || {};
    if (!sc.partials || !sc.partials.length) return;
    F.partialsStarted = true;
    sc.partials.forEach((p, i) => {
      setTimeout(() => {
        if (ws.closed) return;
        ws.emit({ type: "partial", seq: 0, text: p[0], stable_chars: p[1], audio_ms: 300 * (i + 1), final: false });
        F.asrPartials += 1;
      }, 30 * (i + 1));
    });
  };

  F.onAsrSend = (ws, msg) => {
    const sc = F.scenario.asr || {};
    if (msg.type === "start") {
      if (sc.startError) {
        setTimeout(() => {
          ws.emit({ type: "error", code: sc.startError.code || "model_missing", message: sc.startError.message || "model missing", hint: sc.startError.hint || "", fatal: true });
          ws.close();
        }, 10);
        return;
      }
      setTimeout(() => {
        if (ws.closed) return;
        ws.emit({
          type: "ready", protocol: 1, request_id: "asr_uitest01", seq: 0,
          audio: { format: "pcm_s16le", sample_rate: 16000, channels: 1, max_frame_bytes: 32000, max_audio_ms: 300000 },
          capabilities: { partials: true, partial_interval_ms: 1200, word_timestamps: false, corrections: true },
          model: { name: "small", engine: "faster-whisper", device: "cpu", compute_type: "int8" },
        });
      }, sc.readyDelay == null ? 5 : sc.readyDelay);
      return;
    }
    if (msg.type === "finish") {
      F.finishCount += 1;
      if (sc.finishError) {
        setTimeout(() => {
          if (ws.closed) return;
          ws.emit({ type: "error", code: sc.finishError.code || "internal_error", message: sc.finishError.message || "asr failed", hint: sc.finishError.hint || "", fatal: !!sc.finishError.fatal, seq: 0 });
        }, 10);
        return;
      }
      const final = sc.final === undefined ? DEFAULT_FINAL() : sc.final;
      const delay = sc.finalDelay == null ? 60 : sc.finalDelay;
      setTimeout(() => {
        if (ws.closed) return;
        if (!final) return;
        F.asrFinals += 1;
        const payload = Object.assign({ type: "final", seq: 0, utterance_end: true }, final);
        ws.emit(payload);
      }, delay);
      return;
    }
    if (msg.type === "cancel") {
      F.cancelCount += 1;
      setTimeout(() => { if (!ws.closed) ws.emit({ type: "cancelled", seq: 0, audio_ms: 0 }); }, 5);
      return;
    }
    if (msg.type === "ping") {
      setTimeout(() => { if (!ws.closed) ws.emit({ type: "pong" }); }, 5);
    }
  };

  // ------------------------------------------------------- pcm injection
  F.setAmp = (value) => { F.amp = Number(value) || 0; return F.amp; };
  // Real-time pump: the VAD and answer timer run on performance.now(), so the
  // audio has to advance at wall-clock speed. 1 024 samples = 64 ms per slice.
  F.pump = async (seconds, amp) => {
    const rate = (F.contexts[0] && F.contexts[0].sampleRate) || 16000;
    const amplitude = amp == null ? F.amp : Number(amp) || 0;
    const total = Math.max(0, Math.round(seconds * rate));
    const chunk = 1024;
    let produced = 0;
    let calls = 0;
    while (produced < total && calls < 600) {
      const n = Math.min(chunk, total - produced);
      const buf = new Float32Array(n);
      for (let i = 0; i < n; i += 1) {
        buf[i] = amplitude * Math.sin((2 * Math.PI * 180 * (produced + i)) / rate);
      }
      F.processors.forEach((p) => {
        if (p.onaudioprocess && p.sourceConnected) {
          p.onaudioprocess({ inputBuffer: { getChannelData: () => buf } });
        }
      });
      produced += n;
      calls += 1;
      await new Promise((r) => setTimeout(r, Math.round((n / rate) * 1000)));
    }
    return { calls, nodes: F.processors.length };
  };

  // Deterministic VAD clock: rAF -> setTimeout(16ms).
  window.requestAnimationFrame = (cb) => window.setTimeout(() => cb(performance.now()), 16);
  window.cancelAnimationFrame = (id) => window.clearTimeout(id);
  const realSetInterval = window.setInterval.bind(window);
  window.setInterval = (fn, ms) => { F.intervals.push(ms); return realSetInterval(fn, ms); };

  window.__errs = [];
  window.addEventListener("error", (e) => window.__errs.push(String(e.message || e.error)));
  window.addEventListener("unhandledrejection", (e) => {
    const r = e && e.reason;
    window.__errs.push("promise:" + String((r && (r.message || r.code)) || r));
  });

  F.snapshot = () => ({
    mic: F.gumCalls,
    frames: F.frames.length,
    frameBytes: F.frames.slice(),
    interviews: F.interviews.length,
    asrSockets: F.asrSockets.length,
    asrSent: F.asrSockets.length ? F.asrSockets[F.asrSockets.length - 1].sent.slice() : [],
    asrBinary: F.asrSockets.length ? F.asrSockets[F.asrSockets.length - 1].binary.slice() : [],
    asrClosed: F.asrSockets.length ? F.asrSockets[F.asrSockets.length - 1].closed : null,
    interviewSent: F.interviews.length ? F.interviews[F.interviews.length - 1].sent.slice() : [],
    interviewClosed: F.interviews.length ? F.interviews[F.interviews.length - 1].closed : null,
    transcribe: F.transcribeCalls.slice(),
    deepseekAsr: F.deepseekAsrCalls.slice(),
    healthCalls: F.healthCalls,
    rootHealthCalls: F.rootHealthCalls,
    synth: F.synth.slice(),
    audios: F.audios.length,
    intervals: F.intervals.slice(),
    clientLogs: F.clientLogs.slice(),
    recorders: F.recorders.length,
    recordersStopped: F.recordersStopped,
    recorderState: F.recorders.length ? F.recorders[F.recorders.length - 1].state : "",
    tracksStopped: F.tracksStopped,
    ctxClosed: F.ctxClosed,
    errs: window.__errs.slice(),
    finishCount: F.finishCount,
    cancelCount: F.cancelCount,
    asrFinals: F.asrFinals,
    asrPartials: F.asrPartials,
    reportRequests: F.reportRequests,
  });
  } catch (e) {
    window.__fakeInitError = String((e && e.stack) || e);
  }
})();
"""


# ---------------------------------------------------------------------------
# Scenario helpers
# ---------------------------------------------------------------------------
LISTENING = "!!(window.__miAsrState && __miAsrState().listening)"
STATE = "window.__miAsrState ? window.__miAsrState() : null"


async def wait_js(browser: Browser, expr: str, timeout: float = 4.0, interval: float = 0.05):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = await browser.evaluate(expr)
        if last:
            return last
        await asyncio.sleep(interval)
    return last


async def state(browser: Browser) -> dict:
    return (await browser.evaluate(STATE)) or {}


async def snapshot(browser: Browser) -> dict:
    return (await browser.evaluate("window.__fake.snapshot()")) or {}


async def open_page(
    browser: Browser,
    scenario: dict | None = None,
    health: dict | None = None,
    mic_denied: bool = False,
    end_silence: int | None = None,
    record_mode: bool = False,
) -> None:
    url = STATIC.base + ("/?ui-test=1" if record_mode else "/?ui-test=1&asr-test=1")
    await browser.navigate(url, wait=1.2)
    init_error = await browser.evaluate("window.__fakeInitError || window.__fakeDefError || null")
    if init_error:
        raise AssertionError("fake init script failed: " + str(init_error)[:400])
    cfg: dict = {"micDenied": mic_denied}
    if health is not None:
        cfg["health"] = health
    if scenario is not None:
        cfg["scenario"] = scenario
    await browser.evaluate("window.__fake.applyConfig(%s)" % json.dumps(cfg))
    if end_silence is not None:
        await browser.evaluate(
            "(() => { const el = document.getElementById('f-endsilence');"
            " el.value = '%d'; el.dispatchEvent(new Event('input', { bubbles: true })); return true; })()" % end_silence
        )


async def click_start(browser: Browser) -> None:
    await browser.evaluate("document.getElementById('btn-start').click()")


async def start_and_wait(browser: Browser, timeout: float = 5.0) -> bool:
    await click_start(browser)
    return bool(await wait_js(browser, LISTENING, timeout=timeout))


def ready_health(**overrides) -> dict:
    health = {
        "ok": True,
        "status": "ready",
        "available": True,
        "warming": False,
        "model": {"name": "small", "engine": "faster-whisper", "present": True},
        "language": "zh",
        "capabilities": {
            "batch_http": True,
            "streaming_ws": True,
            "partials": True,
            "word_timestamps": False,
            "corrections": True,
            "max_audio_ms": 300000,
            "partial_interval_ms": 1200,
        },
        "hint": "local asr ready",
    }
    health.update(overrides)
    return health


def final_payload(**overrides) -> dict:
    text = "我做过三年SaaS产品，主要负责会员增长。"
    payload = {
        "ok": True,
        "code": "ok",
        "request_id": "asr_uitest01",
        "transcript_raw": text,
        "transcript_normalized": text,
        "corrections": [{"kind": "term", "from": "car is", "to": "Cursor", "start": 0, "end": 6, "source": "lexicon", "rule_id": "lex-cursor"}],
        "filler_spans": [{"term": "然后", "start": 0, "end": 2}, {"term": "那个", "start": 2, "end": 4}],
        "segments": [{"index": 0, "start_ms": 0, "end_ms": 3200, "text": text, "dropped": False}],
        "stats": {
            "chars_raw": 20,
            "chars_normalized": 20,
            "segment_count": 1,
            "speech_ms": 3200,
            "filler_count": 2,
            "filler_ratio": 0.1,
            "corrections_applied": 1,
        },
        "model": {
            "engine": "faster-whisper",
            "name": "small",
            "version": "1.2.1",
            "device": "cpu",
            "compute_type": "int8",
            "language": "zh",
        },
        "audio": {"duration_ms": 3200, "sample_rate": 16000, "channels": 1, "format": "pcm_s16le", "bytes": 102400},
        "audio_ms": 3200,
        "empty": False,
        "queue_ms": 0,
        "latency_ms": 180,
    }
    payload.update(overrides)
    return payload


async def speak_then_silence(browser: Browser, speak_s: float = 0.6, silence_s: float = 1.5) -> None:
    """Voiced audio, then enough silence for the 1 s auto-submit."""
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(%f, 0.2)" % speak_s)
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(%f, 0)" % silence_s)


def user_utterances(snap: dict) -> list:
    return [m for m in snap.get("interviewSent", []) if m.get("type") == "user_utterance"]


def asr_messages(snap: dict, kind: str) -> list:
    return [m for m in snap.get("asrSent", []) if m.get("type") == kind]


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
async def test_static_no_web_speech(browser: Browser) -> None:
    source = (ROOT / "web" / "app.js").read_text("utf-8")
    check(
        "ui/asr-static-online-switch",
        "onlineSpeechCtor" in source
        and "startOnlineRecognition" in source
        and "stopOnlineRecognition" in source,
        "SpeechRecognition is behind the online ASR switch, with a single start/stop owner",
    )
    html = (ROOT / "web" / "index.html").read_text("utf-8")
    check(
        "ui/asr-status-element",
        html.count('id="asr-status"') == 1 and 'role="status"' in html and 'aria-live="polite"' in html,
        "one #asr-status with role=status / aria-live=polite",
    )


async def test_health_ready_uses_ws(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}})
    started = await start_and_wait(browser)
    await asyncio.sleep(0.35)
    snap = await snapshot(browser)
    st = await state(browser)
    starts = asr_messages(snap, "start")
    check(
        "ui/asr-health-ready",
        started and st.get("transport") == "ws" and snap["asrSockets"] == 1,
        f'listening={started} transport={st.get("transport")} sockets={snap["asrSockets"]}',
    )
    cfg = (starts[0].get("config") if starts else {}) or {}
    check(
        "ui/ws-start-config",
        bool(starts)
        and starts[0].get("protocol") == 1
        and cfg.get("format") == "pcm_s16le"
        and cfg.get("sample_rate") == 16000
        and cfg.get("channels") == 1
        and cfg.get("language") == "zh"
        and cfg.get("partials") is True,
        json.dumps(starts[0] if starts else {}, ensure_ascii=False)[:160],
    )
    check(
        "ui/pcm-tap-source-connected",
        st.get("sourceTapConnected") is True and st.get("tapKind") in ("script", "worklet"),
        json.dumps({k: st.get(k) for k in ("sourceTapConnected", "tapKind")}, ensure_ascii=False),
    )
    check(
        "ui/asr-health-ready-no-http",
        snap["transcribe"] == [] and st.get("ready") is True,
        f'ready={st.get("ready")} http={len(snap["transcribe"])}',
    )


async def test_health_unavailable(browser: Browser) -> None:
    health = ready_health(
        status="model_missing",
        available=False,
        warming=False,
        hint="python -m app.asr --install",
    )
    await open_page(browser, health=health, scenario={"interview": {"listen": True}})
    await click_start(browser)
    await asyncio.sleep(0.9)
    st = await state(browser)
    snap = await snapshot(browser)
    readiness = await browser.evaluate(
        "(() => ({ disabled: document.getElementById('btn-start').disabled,"
        " text: document.getElementById('asr-ready-text').textContent,"
        " state: document.getElementById('asr-ready').className,"
        " call: document.getElementById('screen-call').classList.contains('active'),"
        " fallback: !!document.getElementById('text-fallback') }))()"
    )
    check(
        "ui/asr-health-unavailable-gates-start",
        readiness["disabled"] is True and readiness["call"] is False and "模型" in readiness["text"],
        json.dumps(readiness, ensure_ascii=False),
    )
    check(
        "ui/asr-health-unavailable-no-voice",
        snap["asrSockets"] == 0 and snap["mic"] == 0 and snap["frames"] == 0 and snap["transcribe"] == [],
        f'mic={snap["mic"]} asr={snap["asrSockets"]} frames={snap["frames"]}',
    )
    check("ui/asr-health-unavailable-no-text-fallback", readiness["fallback"] is False, json.dumps(readiness, ensure_ascii=False))
    check("ui/asr-health-unavailable-no-mock-text", user_utterances(snap) == [], "no fabricated answer was sent")


async def test_mic_permission_denied(browser: Browser) -> None:
    await open_page(browser, mic_denied=True, scenario={"interview": {"listen": True}})
    await click_start(browser)
    await asyncio.sleep(0.9)
    snap = await snapshot(browser)
    banner = await browser.evaluate(
        "(() => ({ on: document.getElementById('error-banner').classList.contains('on'),"
        " text: document.getElementById('error-msg').textContent }))()"
    )
    ui = await browser.evaluate(
        "(() => ({ startDisabled: document.getElementById('btn-start').disabled,"
        " setupActive: document.getElementById('screen-setup').classList.contains('active'),"
        " callActive: document.getElementById('screen-call').classList.contains('active') }))()"
    )
    check(
        "ui/mic-permission-denied",
        banner["on"] and "麦克风" in banner["text"] and snap["interviews"] == 0,
        f'banner={banner["text"][:60]} interviews={snap["interviews"]}',
    )
    check(
        "ui/mic-permission-denied-recovers",
        ui["startDisabled"] is False and ui["setupActive"] and not ui["callActive"],
        json.dumps(ui),
    )


async def test_capture_only_when_listening(browser: Browser) -> None:
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "先简单介绍一下你自己。",
                "audio_url": "/audio/fake-line.mp3",
                "speech": {"state": "ready", "audio_url": "/audio/fake-line.mp3", "provider": "edge", "voice": "yunyang"},
                "kind": "question",
            },
            "listen": True,
            "gapMs": 80,
        },
        "asr": {"final": final_payload(), "finalDelay": 60},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await click_start(browser)
    played = await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    # Low-level room noise while the interviewer speaks: below the VAD threshold,
    # so this must not open a capture segment (sustained voice would barge in).
    await browser.evaluate("__fake.setAmp(0.005)")
    await browser.evaluate("__fake.pump(0.5, 0.005)")
    while_playing = await snapshot(browser)
    check(
        "ui/capture-only-when-listening",
        bool(played) and while_playing["frames"] == 0 and while_playing["recorders"] == 0,
        f'played={bool(played)} frames={while_playing["frames"]} recorders={while_playing["recorders"]}',
    )

    await browser.evaluate("__fake.endAudio()")
    listening = await wait_js(browser, LISTENING, timeout=4)
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(0.4, 0)")
    silent = await snapshot(browser)
    check(
        "ui/capture-silent-window",
        bool(listening) and silent["frames"] == 0,
        f'listening={bool(listening)} frames={silent["frames"]}',
    )

    await browser.evaluate("__fake.setAmp(0.22)")
    await browser.evaluate("__fake.pump(0.6, 0.22)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.4, 0)")
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=4)
    voiced = await snapshot(browser)
    check(
        "ui/capture-starts-on-voice",
        voiced["frames"] > 0 and voiced["recorders"] >= 1,
        f'frames={voiced["frames"]} recorders={voiced["recorders"]}',
    )
    before_extra = voiced["frames"]
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.4, 0.25)")
    await asyncio.sleep(0.15)
    stopped = await snapshot(browser)
    check(
        "ui/capture-stops-after-answer",
        stopped["frames"] == before_extra,
        f'frames before={before_extra} after={stopped["frames"]}',
    )


async def test_noise_floor_does_not_start_capture(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    # Quiet room noise calibrates the floor; a later slightly louder fan/noise
    # must not open an answer or upload anything.
    await browser.evaluate("__fake.setAmp(0.015)")
    await browser.evaluate("__fake.pump(1.5, 0.015)")
    await browser.evaluate("__fake.setAmp(0.03)")
    await browser.evaluate("__fake.pump(1.0, 0.03)")
    snap = await snapshot(browser)
    st = await state(browser)
    check(
        "ui/noise-floor-no-capture",
        snap["frames"] == 0 and snap["finishCount"] == 0 and st.get("listening") is True,
        f'frames={snap["frames"]} finish={snap["finishCount"]} listening={st.get("listening")}',
    )


async def test_ws_frames(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": final_payload()}}, end_silence=1000)
    started = await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.7, 0.2)")
    snap = await snapshot(browser)
    frames = snap["asrBinary"]
    sizes = sorted(set(frames))
    check(
        "ui/ws-handshake-and-frames",
        started and len(frames) >= 2 and sizes == [3200],
        f'frames={len(frames)} sizes={sizes}',
    )
    st = await state(browser)
    check(
        "ui/ws-ready-state",
        st.get("ready") is True and st.get("requestId") == "asr_uitest01" and st.get("seq") == 0,
        f'ready={st.get("ready")} request_id={st.get("requestId")}',
    )


async def test_vad_auto_submit_without_transcript(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "asr": {"final": final_payload(), "finalDelay": 500}},
        end_silence=1000,
    )
    started = await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.5, 0.2)")
    before = await snapshot(browser)
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.4, 0)")
    await wait_js(browser, "window.__fake.snapshot().finishCount > 0", timeout=4)
    at_finish = await snapshot(browser)
    check(
        "ui/vad-auto-submit-without-transcript",
        started and before["finishCount"] == 0 and at_finish["finishCount"] == 1,
        f'finish={at_finish["finishCount"]} partials={at_finish["asrPartials"]}',
    )
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=4)
    after = await snapshot(browser)
    check(
        "ui/vad-auto-submit-final",
        after["asrFinals"] >= 1 and len(user_utterances(after)) == 1,
        f'finals={after["asrFinals"]} utterances={len(user_utterances(after))}',
    )


async def test_partial_replace(browser: Browser) -> None:
    scenario = {
        "interview": {"listen": True},
        "asr": {
            "partials": [["我做过三", 2], ["我做过三年", 3], ["我做过三年SaaS产品", 5]],
            "final": final_payload(transcript_normalized="我做过三年SaaS产品", transcript_raw="我做过三年SaaS产品"),
            "finalDelay": 200,
        },
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.35, 0.2)")
    await wait_js(browser, "window.__fake.snapshot().asrPartials >= 3", timeout=4)
    bubbles = await browser.evaluate(
        "(() => { const caps = document.querySelectorAll('#captions .cap.me');"
        " const el = document.getElementById('asr-partial');"
        " return { count: caps.length, id: !!el,"
        " stable: el ? (el.querySelector('.cap-stable') || {}).textContent : '',"
        " tentative: el ? (el.querySelector('.cap-tentative') || {}).textContent : '' }; })()"
    )
    check(
        "ui/partial-replace-not-append",
        bubbles["count"] == 1 and bubbles["id"],
        f'bubbles={bubbles["count"]} stable={bubbles["stable"]!r} tentative={bubbles["tentative"]!r}',
    )
    check(
        "ui/partial-stable-prefix",
        bool(bubbles["stable"]) and bool(bubbles["tentative"]) and bubbles["stable"] == "我做过三年",
        f'stable={bubbles["stable"]!r} tentative={bubbles["tentative"]!r}',
    )
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.5, 0)")
    await wait_js(
        browser,
        "document.querySelectorAll('#captions .cap.me').length === 1 && !document.getElementById('asr-partial')",
        timeout=5,
    )
    final = await browser.evaluate(
        "(() => ({ count: document.querySelectorAll('#captions .cap.me').length,"
        " text: (document.querySelector('#captions .cap.me') || {}).textContent || '',"
        " partial: !!document.getElementById('asr-partial') }))()"
    )
    check(
        "ui/partial-final-replaces",
        final["count"] == 1 and final["partial"] is False and "我做过三年SaaS产品" in final["text"],
        json.dumps(final, ensure_ascii=False)[:140],
    )


async def test_transcribing_status(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "asr": {"final": final_payload(), "finalDelay": 900}},
        end_silence=1000,
    )
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "window.__fake.snapshot().finishCount > 0", timeout=4)
    await asyncio.sleep(0.2)
    during = await browser.evaluate(
        "(() => ({ hidden: document.getElementById('asr-status').hidden,"
        " text: document.getElementById('asr-status-text').textContent,"
        " finishDisabled: document.getElementById('btn-finish').disabled }))()"
    )
    check(
        "ui/transcribing-status",
        during["hidden"] is False and "本地转写中" in during["text"] and during["finishDisabled"],
        f'text={during["text"]!r} disabled={during["finishDisabled"]}',
    )
    await wait_js(browser, "window.__fake.snapshot().asrFinals > 0", timeout=4)
    await asyncio.sleep(0.15)
    after = await browser.evaluate("document.getElementById('asr-status').hidden")
    check("ui/transcribing-status-hidden", after is True, f"hidden={after}")


async def test_success_sends_once(browser: Browser) -> None:
    payload = final_payload()
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": payload}}, end_silence=1000)
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=4)
    await asyncio.sleep(0.1)
    snap = await snapshot(browser)
    utts = user_utterances(snap)
    utt = utts[0] if utts else {}
    asr = utt.get("asr") or {}
    metrics = utt.get("metrics") or {}
    check("ui/asr-success-sends-once", len(utts) == 1, f"utterances={len(utts)}")
    check(
        "ui/asr-text-equals-normalized",
        utt.get("text") == payload["transcript_normalized"],
        f'text={utt.get("text")!r}',
    )
    check(
        "ui/asr-object-forwarded",
        asr.get("request_id") == "asr_uitest01"
        and asr.get("transcript_normalized") == payload["transcript_normalized"]
        and asr.get("transcript_raw") == payload["transcript_raw"]
        and isinstance(asr.get("corrections"), list)
        and len(asr.get("filler_spans") or []) == 2
        and (asr.get("stats") or {}).get("filler_count") == 2
        and (asr.get("model") or {}).get("name") == "small"
        and asr.get("audio_ms") == 3200
        and asr.get("latency_ms") == 180,
        json.dumps({k: asr.get(k) for k in ("request_id", "audio_ms", "latency_ms")}, ensure_ascii=False),
    )
    check(
        "ui/asr-metrics-provenance",
        metrics.get("pause_source") == "vad"
        and isinstance(metrics.get("answer_duration_ms"), int)
        and metrics.get("asr_latency_ms") == 180,
        json.dumps({k: metrics.get(k) for k in ("pause_source", "answer_duration_ms", "asr_latency_ms")}, ensure_ascii=False),
    )
    leaked = [c for c in snap["clientLogs"] if payload["transcript_normalized"] in json.dumps(c, ensure_ascii=False)]
    check("ui/asr-no-transcript-logging", not leaked, f"client-log entries with transcript: {len(leaked)}")


async def test_fillers_do_not_create_pauses(browser: Browser) -> None:
    filler_text = "然后那个就是嗯我做过三年SaaS产品，那个主要负责会员增长。"
    payload = final_payload(
        transcript_raw=filler_text,
        transcript_normalized=filler_text,
        filler_spans=[
            {"term": "然后", "start": 0, "end": 2},
            {"term": "那个", "start": 2, "end": 4},
            {"term": "就是", "start": 4, "end": 6},
            {"term": "嗯", "start": 6, "end": 7},
        ],
        stats={"chars_raw": 26, "chars_normalized": 26, "segment_count": 1, "speech_ms": 3200, "filler_count": 4, "filler_ratio": 0.15, "corrections_applied": 0},
    )
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": payload}}, end_silence=1000)
    await start_and_wait(browser)
    # Continuous speech, no acoustic gap at all, then the end-silence gap only.
    await browser.evaluate("__fake.setAmp(0.22)")
    await browser.evaluate("__fake.pump(1.0, 0.22)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.5, 0)")
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=4)
    await asyncio.sleep(0.1)
    snap = await snapshot(browser)
    utt = (user_utterances(snap) or [{}])[0]
    metrics = utt.get("metrics") or {}
    asr = utt.get("asr") or {}
    check(
        "ui/fillers-do-not-create-pauses",
        metrics.get("pause_count") == 0 and metrics.get("long_pause_count") == 0 and metrics.get("pause_source") == "vad",
        json.dumps({k: metrics.get(k) for k in ("pause_count", "long_pause_count", "pause_source")}, ensure_ascii=False),
    )
    check(
        "ui/fillers-still-forwarded",
        len(asr.get("filler_spans") or []) == 4,
        f'filler_spans={len(asr.get("filler_spans") or [])}',
    )


async def test_real_pause_still_counted(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": final_payload()}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.22)")
    await browser.evaluate("__fake.pump(0.7, 0.22)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(0.8, 0)")
    await browser.evaluate("__fake.setAmp(0.22)")
    await browser.evaluate("__fake.pump(0.6, 0.22)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.5, 0)")
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    await asyncio.sleep(0.1)
    snap = await snapshot(browser)
    utt = (user_utterances(snap) or [{}])[0]
    metrics = utt.get("metrics") or {}
    check(
        "ui/real-pause-still-counted",
        (metrics.get("pause_count") or 0) >= 1 and (metrics.get("longest_pause_ms") or 0) >= 500,
        json.dumps({k: metrics.get(k) for k in ("pause_count", "longest_pause_ms")}, ensure_ascii=False),
    )


async def test_empty_final_no_send(browser: Browser) -> None:
    empty = final_payload(
        transcript_raw="",
        transcript_normalized="",
        corrections=[],
        filler_spans=[],
        stats={"chars_raw": 0, "chars_normalized": 0, "segment_count": 0, "speech_ms": 0, "filler_count": 0, "filler_ratio": 0.0, "corrections_applied": 0},
        empty=True,
    )
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": empty}}, end_silence=1000)
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "window.__fake.snapshot().asrFinals > 0", timeout=5)
    await asyncio.sleep(0.3)
    snap = await snapshot(browser)
    st = await state(browser)
    status = await browser.evaluate("document.getElementById('asr-status-text').textContent")
    me = await browser.evaluate("document.querySelectorAll('#captions .cap.me').length")
    check("ui/empty-final-no-send", user_utterances(snap) == [], f'utterances={len(user_utterances(snap))}')
    check(
        "ui/empty-final-hint-and-listen",
        ("没听清" in status or "没有识别到内容" in status) and st.get("listening") is False and me == 0,
        f'status={status!r} listening={st.get("listening")} captions={me}',
    )


async def test_transient_asr_error_rearms(browser: Browser) -> None:
    scenario = {
        "interview": {"listen": True},
        "asr": {
            "finishError": {"code": "audio_undecodable", "message": "这段音频无法解码", "fatal": False},
            "final": final_payload(),
        },
        "transcribe": {"ok": False, "code": "audio_undecodable", "message": "这段音频无法解码"},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "window.__fake.snapshot().finishCount > 0", timeout=5)
    await asyncio.sleep(0.4)
    banner = await browser.evaluate("document.getElementById('error-banner').classList.contains('on')")
    st = await state(browser)
    snap = await snapshot(browser)
    status = await browser.evaluate("document.getElementById('asr-status-text').textContent")
    check(
        "ui/asr-transient-no-fatal",
        banner is False and user_utterances(snap) == [] and st.get("listening") is True,
        f'banner={banner} listening={st.get("listening")} status={status!r}',
    )
    check("ui/asr-transient-no-mock-text", snap["transcribe"] and snap["finishCount"] >= 1, f'transcribe={len(snap["transcribe"])}')


async def test_model_error_no_mock(browser: Browser) -> None:
    err = {
        "code": "model_missing",
        "message": "本地语音识别不可用：尚未安装语音模型。",
        "hint": "python -m app.asr --install",
        "fatal": True,
        "status": 503,
    }
    scenario = {"interview": {"listen": True}, "asr": {"finishError": err}, "transcribe": err}
    await open_page(browser, scenario=scenario, end_silence=1000)
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "document.getElementById('error-banner').classList.contains('on')", timeout=6)
    await asyncio.sleep(0.3)
    snap = await snapshot(browser)
    banner = await browser.evaluate("document.getElementById('error-msg').textContent")
    status = await browser.evaluate(
        "(() => ({ hidden: document.getElementById('asr-status').hidden, text: document.getElementById('asr-status-text').textContent }))()"
    )
    me = await browser.evaluate("document.querySelectorAll('#captions .cap.me').length")
    check(
        "ui/model-error-no-mock",
        user_utterances(snap) == [] and me == 0 and "app.asr --install" in banner,
        f'utterances={len(user_utterances(snap))} captions={me} banner={banner[:70]}',
    )
    check(
        "ui/model-error-status",
        status["hidden"] is False and ("失败" in status["text"] or "不可用" in status["text"] or "中断" in status["text"]),
        json.dumps(status, ensure_ascii=False),
    )
    check("ui/model-error-http-attempted", len(snap["transcribe"]) == 1, f'http attempts={len(snap["transcribe"])}')


async def test_http_fallback(browser: Browser) -> None:
    health = ready_health(
        capabilities={
            "batch_http": True,
            "streaming_ws": False,
            "partials": False,
            "word_timestamps": False,
            "corrections": True,
            "max_audio_ms": 300000,
            "partial_interval_ms": 0,
        }
    )
    await open_page(browser, health=health, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "window.__fake.snapshot().transcribe.length > 0", timeout=6)
    await asyncio.sleep(0.3)
    snap = await snapshot(browser)
    st = await state(browser)
    call = (snap["transcribe"] or [{}])[0]
    check(
        "ui/http-fallback",
        st.get("transport") == "http" and snap["asrSockets"] == 0 and len(snap["transcribe"]) == 1,
        f'transport={st.get("transport")} asrSockets={snap["asrSockets"]} posts={len(snap["transcribe"])}',
    )
    check(
        "ui/http-fallback-raw-body",
        call.get("method") == "POST"
        and "multipart" not in str(call.get("contentType")).lower()
        and str(call.get("contentType", "")).startswith("audio/")
        and call.get("isBlob") is True
        and (call.get("size") or 0) > 0
        and "language=zh" in str(call.get("url")),
        json.dumps({k: call.get(k) for k in ("method", "contentType", "isBlob", "size", "url")}, ensure_ascii=False),
    )
    check("ui/http-fallback-sends-once", len(user_utterances(snap)) == 1, f'utterances={len(user_utterances(snap))}')


async def test_no_speech_no_upload(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    started = await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0)")
    for _ in range(3):
        await browser.evaluate("__fake.pump(0.6, 0)")
    await asyncio.sleep(0.3)
    snap = await snapshot(browser)
    st = await state(browser)
    check(
        "ui/no-speech-no-upload",
        started and snap["frames"] == 0 and snap["finishCount"] == 0 and snap["transcribe"] == [] and user_utterances(snap) == [],
        f'frames={snap["frames"]} finish={snap["finishCount"]} http={len(snap["transcribe"])}',
    )
    check(
        "ui/no-speech-still-listening",
        st.get("listening") is True and snap["recorders"] == 0,
        f'listening={st.get("listening")} recorders={snap["recorders"]}',
    )


async def test_retry_after_silence_clears_skip(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "asr": {"final": final_payload()}},
        end_silence=1000,
    )
    started = await start_and_wait(browser)
    # Preload the state armRecordSkip() creates after silence/ASR failure.
    await browser.evaluate("window.__miTestArmSkip()")
    armed = await state(browser)
    check(
        "ui/asr-failure-arms-skip",
        started and armed.get("skipAnswerOnNextFinish") is True and armed.get("finishLabel") == "跳过本题",
        f'skip={armed.get("skipAnswerOnNextFinish")} label={armed.get("finishLabel")!r}',
    )
    # Real VAD sees speech: markVoiced must clear pending skip and restore finish.
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(1.0, 0.25)")
    await asyncio.sleep(0.4)
    speaking = await state(browser)
    check(
        "ui/retry-speech-clears-skip",
        speaking.get("skipAnswerOnNextFinish") is False and speaking.get("finishLabel") == "说完了",
        f'skip={speaking.get("skipAnswerOnNextFinish")} label={speaking.get("finishLabel")!r}',
    )
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().asrFinals > 0", timeout=6)
    snap = await snapshot(browser)
    check(
        "ui/retry-speech-submits",
        len(user_utterances(snap)) >= 1 and snap["asrFinals"] >= 1,
        f'finals={snap["asrFinals"]} utt={len(user_utterances(snap))}',
    )

async def test_record_state_machine(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=3000, record_mode=True)
    started = await start_and_wait(browser)
    waiting = await state(browser)
    check(
        "record/state-waiting",
        started and waiting.get("answerPhase") == "waiting" and waiting.get("listening") is True,
        f'phase={waiting.get("answerPhase")} listening={waiting.get("listening")}',
    )
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await asyncio.sleep(0.3)
    recording = await state(browser)
    check(
        "record/state-recording-on-speech",
        recording.get("answerPhase") == "recording" and recording.get("hadSpeech") is True,
        f'phase={recording.get("answerPhase")} hadSpeech={recording.get("hadSpeech")}',
    )
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("window.__miTestPauseNow()")
    await asyncio.sleep(0.2)
    paused = await state(browser)
    check(
        "record/state-paused",
        paused.get("answerPhase") == "paused" and paused.get("finishLabel") == "开始答题" and paused.get("listening") is False,
        f'phase={paused.get("answerPhase")} label={paused.get("finishLabel")!r} listening={paused.get("listening")}',
    )
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, LISTENING, timeout=4)
    resumed = await state(browser)
    check(
        "record/state-resumed",
        resumed.get("answerPhase") == "waiting" and resumed.get("listening") is True and resumed.get("finishLabel") == "说完了",
        f'phase={resumed.get("answerPhase")} label={resumed.get("finishLabel")!r}',
    )


async def test_manual_finish_single_flight(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "asr": {"final": final_payload(), "finalDelay": 400}},
        end_silence=1000,
    )
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.6, 0.2)")
    clicked = await browser.evaluate(
        "(() => { const b = document.getElementById('btn-finish'); b.click(); b.click();"
        " return { disabled: b.disabled }; })()"
    )
    await asyncio.sleep(0.2)
    pending = await snapshot(browser)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    await asyncio.sleep(0.1)
    final = await snapshot(browser)
    check(
        "ui/manual-finish-single-flight",
        clicked["disabled"] is True and pending["finishCount"] == 1 and len(user_utterances(final)) == 1,
        f'disabled={clicked["disabled"]} finish={pending["finishCount"]} utterances={len(user_utterances(final))}',
    )


async def test_mute_no_upload(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    exists = await browser.evaluate("!!document.getElementById('btn-mute')")
    check("ui/mute-removed", exists is False, f"btn-mute exists={exists}")


async def test_barge_in_cancel_restart(browser: Browser) -> None:
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "那你觉得这个项目最大的风险是什么？",
                "audio_url": "/audio/fake-line.mp3",
                "speech": {"state": "ready", "audio_url": "/audio/fake-line.mp3"},
                "kind": "probe",
            },
            "listen": True,
            "gapMs": 120,
        },
        "asr": {"final": final_payload()},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await click_start(browser)
    played = await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    before = await state(browser)
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.some(m => m.type === 'barge_in')", timeout=4)
    await asyncio.sleep(0.2)
    snap = await snapshot(browser)
    st = await state(browser)
    barge = [m for m in snap["interviewSent"] if m.get("type") == "barge_in"]
    cancels = [m for m in snap["asrSent"] if m.get("type") == "cancel"]
    check(
        "ui/barge-in-cancel-restart",
        bool(played) and len(barge) == 1 and len(cancels) == 1,
        f'barge_in={len(barge)} cancel={len(cancels)}',
    )
    check(
        "ui/barge-in-new-token",
        (st.get("captureToken") or 0) > (before.get("captureToken") or 0) and st.get("captureActive") is True,
        f'token {before.get("captureToken")} -> {st.get("captureToken")} active={st.get("captureActive")}',
    )


async def test_barge_in_then_next_answer(browser: Browser) -> None:
    """Regression: after interrupting the interviewer, the next answer must
    still be transcribed and the ASR socket must remain the same one."""
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "先简单介绍一下你自己。",
                "audio_url": "/audio/fake-line.mp3",
                "speech": {"state": "ready", "audio_url": "/audio/fake-line.mp3"},
                "kind": "question",
            },
            "listen": True,
            "gapMs": 80,
        },
        "asr": {"final": final_payload()},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await click_start(browser)
    played = await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    feedback_visible = await wait_js(
        browser,
        "!!document.querySelector('#answer-feedback') && !document.getElementById('answer-feedback').hidden",
        timeout=4,
    )
    tags = await browser.evaluate("document.querySelectorAll('#answer-feedback .fb-tag').length")
    # Interrupt while the interviewer is still speaking.
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.some(m => m.type === 'barge_in')", timeout=4)
    await wait_js(browser, LISTENING, timeout=4)
    # First answer after the interruption.
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.6, 0.2)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.5, 0)")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.filter(m => m.type === 'user_utterance').length === 1", timeout=5)
    after_first = await snapshot(browser)
    # Next question + listen + answer.
    await browser.evaluate(
        """__fake.emitOnInterview({
          type: "line", text: "那你觉得这个项目最大的风险是什么？",
          audio_url: "/audio/fake-line.mp3",
          speech: {state: "ready", audio_url: "/audio/fake-line.mp3"},
          kind: "probe", question_index: 1
        })"""
    )
    await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    await browser.evaluate("__fake.emitOnInterview({type:'listen', on:true, awaiting:'answer'})")
    await browser.evaluate("__fake.endAudio()")
    await wait_js(browser, LISTENING, timeout=4)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.6, 0.2)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(1.5, 0)")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.filter(m => m.type === 'user_utterance').length === 2", timeout=5)
    await asyncio.sleep(0.15)
    snap = await snapshot(browser)
    st = await state(browser)
    utts = user_utterances(snap)
    check(
        "ui/barge-in-answer-tags",
        bool(played) and bool(feedback_visible) and tags == 5,
        f'played={bool(played)} visible={bool(feedback_visible)} tags={tags}',
    )
    check(
        "ui/barge-in-then-two-answers",
        len(utts) == 2 and snap["asrSockets"] == 1 and not snap["errs"],
        f'utterances={len(utts)} asrSockets={snap["asrSockets"]} errs={snap["errs"]}',
    )
    check(
        "ui/barge-in-listening-restored",
        st.get("listening") is True or snap["finishCount"] >= 2,
        f'listening={st.get("listening")} finish={snap["finishCount"]}',
    )


async def test_barge_while_finalizing(browser: Browser) -> None:
    """A finish already in flight must not leave capture stopped after barge-in."""
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "先简单介绍一下你自己。",
                "audio_url": "/audio/fake-line.mp3",
                "speech": {"state": "ready", "audio_url": "/audio/fake-line.mp3"},
                "kind": "question",
            },
            "listen": True,
            "gapMs": 80,
        },
        "asr": {"final": final_payload(), "finalDelay": 1200},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.5, 0.2)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("__fake.pump(0.2, 0)")
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().finishCount === 1", timeout=4)
    # Interviewer starts the next line while the previous final is still pending.
    await browser.evaluate(
        """__fake.emitOnInterview({
          type: "line", text: "那你觉得这个项目最大的风险是什么？",
          audio_url: "/audio/fake-line.mp3",
          speech: {state: "ready", audio_url: "/audio/fake-line.mp3"},
          kind: "probe", question_index: 1
        })"""
    )
    await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.some(m => m.type === 'barge_in')", timeout=4)
    await asyncio.sleep(0.2)
    st = await state(browser)
    snap = await snapshot(browser)
    check(
        "ui/barge-during-finalizing-restarts",
        st.get("listening") is True and st.get("captureActive") is True and st.get("finalizing") is False,
        json.dumps({k: st.get(k) for k in ("listening", "captureActive", "finalizing")}),
    )
    check("ui/barge-during-finalizing-no-errors", not snap["errs"], repr(snap["errs"]))


async def test_tick_and_heartbeat(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await asyncio.sleep(2.4)
    snap = await snapshot(browser)
    st = await state(browser)
    ticks = [m for m in snap["interviewSent"] if m.get("type") == "tick"]
    intervals = snap["intervals"]
    check(
        "ui/tick-heartbeat",
        2000 in intervals and 10000 in intervals and len(ticks) >= 1,
        f'intervals={sorted(set(intervals))} ticks={len(ticks)}',
    )
    check(
        "ui/heartbeats-live",
        st.get("heartbeat") is True and st.get("asrPing") is True and st.get("tickTimer") is True,
        json.dumps({k: st.get(k) for k in ("heartbeat", "asrPing", "tickTimer")}),
    )


async def test_restart_after_hangup(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.4)
    await browser.evaluate("document.getElementById('btn-again').click()")
    await asyncio.sleep(0.2)
    await start_and_wait(browser)
    await asyncio.sleep(0.5)
    view = await browser.evaluate(
        "(() => ({ call: document.getElementById('screen-call').classList.contains('active'),"
        " setup: document.getElementById('screen-setup').classList.contains('active'),"
        " error: document.getElementById('error-msg').textContent,"
        " errorOn: document.getElementById('error-banner').classList.contains('on'),"
        " fallback: !!document.getElementById('text-fallback') }))()"
    )
    snap = await snapshot(browser)
    check(
        "ui/restart-after-hangup-call",
        view["call"] is True and view["setup"] is False,
        json.dumps(view, ensure_ascii=False),
    )
    check(
        "ui/restart-after-hangup-no-false-disconnect",
        not view["errorOn"] or "连接断开" not in view["error"],
        json.dumps(view, ensure_ascii=False),
    )
    check("ui/restart-after-hangup-no-text-fallback", view["fallback"] is False, json.dumps(view, ensure_ascii=False))
    check("ui/restart-after-hangup-two-sockets", snap["interviews"] >= 2, f'interviews={snap["interviews"]}')


async def test_ended_auto_report(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True, "report": True}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.6)
    snap = await snapshot(browser)
    view = await browser.evaluate(
        "(() => ({ended:document.getElementById('screen-ended').classList.contains('active'),"
        " btn:!!document.getElementById('btn-report'),"
        " loading:!!document.querySelector('#ended-report-body .report-loading'),"
        " cols:getComputedStyle(document.querySelector('.ended-split')).gridTemplateColumns,"
        " status:(document.getElementById('ended-report-status')||{}).textContent}))()"
    )
    check(
        "ui/ended-auto-report",
        view.get("ended") is True
        and view.get("btn") is False
        and view.get("loading") is True
        and snap["reportRequests"] >= 1
        and len((view.get("cols") or "").split()) == 2,
        f'{view} requests={snap["reportRequests"]}',
    )


async def test_ended_report_renders_in_pane(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True, "report": True, "reportData": {}}},
        end_silence=1000,
    )
    await start_and_wait(browser)
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.7)
    view = await browser.evaluate(
        "(() => ({pane:!!document.querySelector('#ended-report-body .report-sheet'),"
        " drawer:!!document.querySelector('#report-body .report-sheet'),"
        " requests:window.__fake.snapshot().reportRequests}))()"
    )
    check(
        "ui/ended-report-in-pane",
        view.get("pane") is True and view.get("drawer") is False and view.get("requests") == 1,
        str(view),
    )


async def test_ended_feedback_back_target(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.5)
    link = await browser.evaluate("document.getElementById('ended-feedback-link').getAttribute('href')")
    check(
        "ui/ended-feedback-session",
        "from=ended" in (link or "") and "session=ui-test-session" in (link or ""),
        str(link),
    )
    await browser.navigate(STATIC.base + (link or "/feedback.html?from=ended"), wait=0.8)
    back = await browser.evaluate("document.getElementById('fb-back').getAttribute('href')")
    check(
        "ui/feedback-back-ended",
        "return=ended" in (back or "") and "session=ui-test-session" in (back or ""),
        str(back),
    )
    home = await browser.evaluate("document.getElementById('fb-home').getAttribute('href')")
    check("ui/feedback-home-separate", home == "/", str(home))


async def test_cleanup_on_hangup(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.4, 0.2)")
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.5)
    snap = await snapshot(browser)
    st = await state(browser)
    view = await browser.evaluate(
        "(() => ({ ended: document.getElementById('screen-ended').classList.contains('active'),"
        " call: document.getElementById('screen-call').classList.contains('active') }))()"
    )
    check(
        "ui/cleanup-on-hangup",
        st.get("mic") is False
        and st.get("captureActive") is False
        and snap["tracksStopped"] >= 1
        and snap["ctxClosed"] >= 1
        and snap["asrClosed"] is True
        and view["ended"]
        and not view["call"],
        f'mic={st.get("mic")} tracks={snap["tracksStopped"]} ctx={snap["ctxClosed"]} asrClosed={snap["asrClosed"]} ended={view["ended"]}',
    )
    check(
        "ui/cleanup-timers",
        st.get("tickTimer") is False and st.get("heartbeat") is False and st.get("asrPing") is False,
        json.dumps({k: st.get(k) for k in ("tickTimer", "heartbeat", "asrPing")}),
    )


async def test_reconnect_cleanup(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.closeInterview()")
    await asyncio.sleep(0.6)
    snap = await snapshot(browser)
    st = await state(browser)
    view = await browser.evaluate("document.getElementById('screen-ended').classList.contains('active')")
    check(
        "ui/reconnect-cleanup",
        view is True and st.get("mic") is False and snap["tracksStopped"] >= 1 and snap["asrClosed"] is True,
        f'ended={view} mic={st.get("mic")} tracks={snap["tracksStopped"]} asrClosed={snap["asrClosed"]}',
    )


async def test_line_unavailable_no_browser_voice(browser: Browser) -> None:
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "如果这次没过，你觉得原因是什么？",
                "audio_url": None,
                "speech": {
                    "provider": "edge",
                    "voice": "yunyang",
                    "voice_id": "zh-CN-YunyangNeural",
                    "state": "unavailable",
                    "audio_url": None,
                    "error": {"code": "tts_network", "message": "语音合成失败", "retryable": True},
                },
                "kind": "stress",
            },
            "listen": True,
            "gapMs": 80,
        },
        "asr": {"final": final_payload()},
    }
    await open_page(browser, scenario=scenario, end_silence=1000)
    await click_start(browser)
    await asyncio.sleep(1.0)
    snap = await snapshot(browser)
    st = await state(browser)
    caps = await browser.evaluate("(() => Array.from(document.querySelectorAll('#captions .cap')).map(e => e.textContent))()")
    toast = await browser.evaluate(
        "(() => ({ on: document.getElementById('toast').classList.contains('on'), text: document.getElementById('toast').textContent }))()"
    )
    check(
        "ui/line-unavailable-no-browser-voice",
        len(caps) >= 1 and any("如果这次没过" in c for c in caps) and len(snap["synth"]) == 0 and snap["audios"] == 0,
        f'captions={len(caps)} synth={len(snap["synth"])} audios={snap["audios"]}',
    )
    check(
        "ui/line-unavailable-notice-and-listen",
        bool(toast["on"]) and bool(toast["text"]) and st.get("listening") is False
        and st.get("finishLabel") == "开始回答",
        f'toast={toast["text"][:40]!r} listening={st.get("listening")} label={st.get("finishLabel")!r}',
    )
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, LISTENING, timeout=4)
    check("ui/line-unavailable-manual-start", (await state(browser)).get("listening") is True, "manual start")


async def test_time_budget_cutoff_flush(browser: Browser) -> None:
    await open_page(browser, scenario={"interview": {"listen": True}, "asr": {"final": final_payload()}}, end_silence=3000)
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.2)")
    await browser.evaluate("__fake.pump(0.6, 0.2)")
    await browser.evaluate(
        "__fake.emitOnInterview({type:'time_budget', stage:'warn', elapsed_ms:75000, limit_ms:75000, reminder_s:75, cutoff_s:90})"
    )
    await asyncio.sleep(0.25)
    reminder = await snapshot(browser)
    st_reminder = await state(browser)
    status = await browser.evaluate("document.getElementById('asr-status-text').textContent")
    check(
        "ui/time-budget-reminder-silent",
        reminder["finishCount"] == 0 and st_reminder.get("listening") is True and "收尾" in status,
        f'finish={reminder["finishCount"]} listening={st_reminder.get("listening")} status={status!r}',
    )
    await browser.evaluate(
        "__fake.emitOnInterview({type:'time_budget', stage:'cut_off', elapsed_ms:90000, limit_ms:90000, reminder_s:75, cutoff_s:90})"
    )
    await wait_js(browser, "window.__fake.snapshot().finishCount > 0", timeout=4)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    await asyncio.sleep(0.25)
    cut = await snapshot(browser)
    st_cut = await state(browser)
    check(
        "ui/time-budget-cutoff-flush",
        cut["finishCount"] == 1 and len(user_utterances(cut)) == 1 and st_cut.get("tickTimer") is False,
        f'finish={cut["finishCount"]} utterances={len(user_utterances(cut))} tick={st_cut.get("tickTimer")}',
    )
    check(
        "ui/time-budget-waits-for-next",
        st_cut.get("listening") is False and st_cut.get("finalizing") is False,
        json.dumps({k: st_cut.get(k) for k in ("listening", "finalizing")}),
    )


async def test_closing_awaiting_answer(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": {"awaiting": "closing"}}, "asr": {"final": final_payload()}},
        end_silence=1000,
    )
    started = await start_and_wait(browser)
    st = await state(browser)
    btn = await browser.evaluate("document.getElementById('btn-finish').disabled")
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    await asyncio.sleep(0.2)
    snap = await snapshot(browser)
    st2 = await state(browser)
    check(
        "ui/closing-awaiting-answer",
        started and st.get("awaiting") == "closing" and btn is False and len(user_utterances(snap)) == 1 and st2.get("awaiting") is None,
        f'awaiting={st.get("awaiting")} btnDisabled={btn} utterances={len(user_utterances(snap))}',
    )


async def test_record_manual_recovery_no_silent_capture(browser: Browser) -> None:
    """PRD-031 regression on the production record-mode path."""
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=1000, record_mode=True)
    await start_and_wait(browser)
    # Finish without speaking -> must enter manual start and stop capture completely.
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__miAsrState && __miAsrState().manualStartNeeded", timeout=4)
    st1 = await state(browser)
    check(
        "record/empty-stops-capture",
        st1.get("listening") is False and st1.get("captureActive") is False
        and st1.get("manualStartNeeded") is True and st1.get("finishLabel") == "开始回答",
        json.dumps({k: st1.get(k) for k in ("listening", "captureActive", "manualStartNeeded", "finishLabel")}, ensure_ascii=False),
    )
    # Speak while manualStartNeeded is true -> must NOT record or upload anything.
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await asyncio.sleep(0.2)
    st2 = await state(browser)
    snap2 = await snapshot(browser)
    check(
        "record/manual-blocks-silent-capture",
        st2.get("captureActive") is False and st2.get("hadSpeech") is False
        and len(snap2["deepseekAsr"]) == 0 and user_utterances(snap2) == [],
        f'active={st2.get("captureActive")} speech={st2.get("hadSpeech")} deepseek={len(snap2["deepseekAsr"])}',
    )
    # Click 开始回答 -> capture starts and answer transcribes + submits.
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, LISTENING, timeout=4)
    await speak_then_silence(browser, 0.6, 1.4)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    snap3 = await snapshot(browser)
    check(
        "record/manual-resumes-and-submits",
        len(snap3["deepseekAsr"]) == 1 and len(user_utterances(snap3)) == 1,
        f'deepseek={len(snap3["deepseekAsr"])} utt={len(user_utterances(snap3))}',
    )


async def test_record_playback_failure_manual_start(browser: Browser) -> None:
    """When interviewer audio fails playback after listen arrives, mic must stop."""
    scenario = {
        "interview": {
            "line": {
                "type": "line",
                "text": "请讲一个你主导落地最困难的项目。",
                "audio_url": "/audio/fake-line.mp3",
                "speech": {"state": "ready", "audio_url": "/audio/fake-line.mp3"},
                "kind": "question",
            },
            "listen": True,
            "gapMs": 80,
        }
    }
    await open_page(browser, scenario=scenario, end_silence=1000, record_mode=True)
    await click_start(browser)
    await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    await browser.evaluate("__fake.failAudio()")
    await asyncio.sleep(0.9)
    await wait_js(browser, "!!window.__fake.playingAudio", timeout=4)
    await browser.evaluate("__fake.failAudio()")
    await wait_js(browser, "window.__miAsrState && __miAsrState().manualStartNeeded", timeout=4)
    st = await state(browser)
    check(
        "record/playback-failure-manual-start",
        st.get("listening") is False and st.get("captureActive") is False
        and st.get("manualStartNeeded") is True and st.get("finishLabel") == "开始回答",
        json.dumps({k: st.get(k) for k in ("listening", "captureActive", "manualStartNeeded", "finishLabel")}, ensure_ascii=False),
    )


async def test_record_asr_failure_button_matches_skip(browser: Browser) -> None:
    """After DeepSeek ASR fails twice, button must show 跳过本题 until speech resumes."""
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "deepseekAsr": {"ok": False, "status": 502, "message": "upstream"}},
        end_silence=3000,
        record_mode=True,
    )
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.6, 0.25)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().deepseekAsr.length >= 2 && window.__miAsrState().skipAnswerOnNextFinish", timeout=5)
    st_fail = await state(browser)
    check(
        "record/asr-failure-label-matches-skip",
        st_fail.get("skipAnswerOnNextFinish") is True and st_fail.get("finishLabel") == "跳过本题",
        f'skip={st_fail.get("skipAnswerOnNextFinish")} label={st_fail.get("finishLabel")!r}',
    )
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.8, 0.25)")
    await asyncio.sleep(0.3)
    st_retry = await state(browser)
    check(
        "record/asr-failure-speech-clears-skip",
        st_retry.get("skipAnswerOnNextFinish") is False and st_retry.get("finishLabel") == "说完了",
        f'skip={st_retry.get("skipAnswerOnNextFinish")} label={st_retry.get("finishLabel")!r}',
    )


async def test_record_mode_second_session_worklet_fallback(browser: Browser) -> None:
    """Session 2 in same tab must not reuse a stale AudioWorklet cache or leave ScriptProcessor disconnected."""
    await open_page(browser, scenario={"interview": {"listen": True}}, end_silence=3000, record_mode=True)
    await browser.evaluate(
        """(() => {
          window.__addModuleCalls = 0;
          window.__workletNodes = [];
          const Ctx = window.AudioContext;
          Object.defineProperty(Ctx.prototype, 'audioWorklet', {
            configurable: true,
            get() {
              if (!this.__aw) {
                const idx = __fake.contexts.indexOf(this) + 1;
                this.__aw = {
                  addModule: async () => {
                    window.__addModuleCalls += 1;
                    if (idx >= 2) throw new Error('worklet unavailable on second context');
                  },
                };
              }
              return this.__aw;
            },
          });
          window.AudioWorkletNode = class FakeWorkletNode {
            constructor() {
              this.port = { onmessage: null };
              this.sourceConnected = false;
              window.__workletNodes.push(this);
            }
            connect() {}
            disconnect() {}
          };
        })()"""
    )
    await start_and_wait(browser)
    # Session 1 ends via hangup
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await wait_js(browser, "document.getElementById('screen-ended').classList.contains('active')", timeout=4)
    # Session 2 starts via 再练一场 on the same tab (new AudioContext, addModule rejects -> ScriptProcessor fallback)
    await browser.evaluate("document.getElementById('btn-again').click()")
    await wait_js(browser, LISTENING, timeout=5)
    await asyncio.sleep(0.15)
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.6, 0.25)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().deepseekAsr.length >= 1", timeout=5)
    info = await browser.evaluate(
        """(() => {
          const snap = __fake.snapshot();
          const st = window.__miAsrState();
          return {
            addModuleCalls: window.__addModuleCalls,
            contexts: __fake.contexts.length,
            deepseek: snap.deepseekAsr,
            utterances: snap.interviewSent.filter(m => m.type === 'user_utterance'),
            errs: snap.errs,
            sourceTapConnected: st.sourceTapConnected,
          };
        })()"""
    ) or {}
    check(
        "record/second-session-worklet-fallback",
        info.get("addModuleCalls", 0) >= 2
        and info.get("contexts", 0) >= 2
        and len(info.get("deepseek") or []) >= 1
        and (info.get("deepseek") or [{}])[0].get("size", 0) > 44
        and len(info.get("utterances") or []) == 1
        and not info.get("errs"),
        json.dumps(info, ensure_ascii=False),
    )


async def test_record_mode_403_refreshes_token_and_submits(browser: Browser) -> None:
    """When /api/asr/deepseek hits 403 local token missing, frontend refreshes /api/health and retries once."""
    await open_page(
        browser,
        scenario={
            "interview": {"listen": True},
            "deepseekAsrQueue": [
                {"ok": False, "status": 403, "message": "local token missing"},
                {"ok": True, "text": "刷新令牌后提交成功。", "duration_ms": 900},
            ],
        },
        end_silence=3000,
        record_mode=True,
    )
    await start_and_wait(browser)
    health_before = await browser.evaluate("window.__fake.snapshot().rootHealthCalls")
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.6, 0.25)")
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.some(m => m.type === 'user_utterance')", timeout=5)
    info = await browser.evaluate(
        """(() => {
          const snap = __fake.snapshot();
          return {
            healthAfter: snap.rootHealthCalls,
            deepseekCount: snap.deepseekAsr.length,
            utterances: snap.interviewSent.filter(m => m.type === 'user_utterance').map(m => m.text),
            errs: snap.errs,
          };
        })()"""
    ) or {}
    check(
        "record/403-refresh-and-retry",
        info.get("healthAfter", 0) > health_before
        and info.get("deepseekCount") == 2
        and info.get("utterances") == ["刷新令牌后提交成功。"]
        and not info.get("errs"),
        f"before={health_before} info={json.dumps(info, ensure_ascii=False)}",
    )


async def test_record_mode_asr_failure_preserves_preview(browser: Browser) -> None:
    """When record-mode DeepSeek ASR fails, live preview caption stays visible with unsubmitted tag and skip never leaks it."""
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "deepseekAsr": {"ok": False, "status": 500, "message": "upstream boom"}},
        end_silence=3000,
        record_mode=True,
    )
    await browser.evaluate(
        """(() => {
          class FakeSpeechRecognition {
            constructor() { this.lang = 'zh-CN'; this.continuous = true; this.interimResults = true; window.__fakeRec = this; }
            start() { this.__running = true; }
            stop() { this.__running = false; if (this.onend) this.onend(); }
            abort() { this.stop(); }
          }
          window.SpeechRecognition = FakeSpeechRecognition;
          window.webkitSpeechRecognition = FakeSpeechRecognition;
        })()"""
    )
    await start_and_wait(browser)
    await browser.evaluate("__fake.setAmp(0.25)")
    await browser.evaluate("__fake.pump(0.5, 0.25)")
    await browser.evaluate(
        """(() => {
          const rec = window.__fakeRec;
          if (!rec || !rec.onresult) return false;
          const res = Object.assign([{ transcript: '我做过三年产品增长。' }], { isFinal: true });
          rec.onresult({ results: [res] });
          return true;
        })()"""
    )
    await browser.evaluate("__fake.setAmp(0)")
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().deepseekAsr.length >= 2 && window.__miAsrState().skipAnswerOnNextFinish", timeout=5)
    after_fail = await browser.evaluate(
        """(() => {
          const partial = document.getElementById('asr-partial');
          const btn = document.getElementById('btn-finish');
          return {
            hasPartial: !!partial,
            partialText: partial ? partial.textContent : '',
            unsubmittedClass: !!(partial && partial.classList.contains('cap-unsubmitted')),
            btnLabel: btn ? btn.textContent : '',
            btnAction: btn ? btn.dataset.action : '',
            utterances: __fake.snapshot().interviewSent.filter(m => m.type === 'user_utterance').length,
          };
        })()"""
    ) or {}
    check(
        "record/asr-failure-preserves-preview",
        after_fail.get("hasPartial") is True
        and "我做过三年产品增长。" in (after_fail.get("partialText") or "")
        and after_fail.get("unsubmittedClass") is True
        and after_fail.get("btnLabel") == "跳过本题"
        and after_fail.get("btnAction") == "skip"
        and after_fail.get("utterances") == 0,
        json.dumps(after_fail, ensure_ascii=False),
    )
    await browser.evaluate("document.getElementById('btn-finish').click()")
    await wait_js(browser, "window.__fake.snapshot().interviewSent.some(m => m.type === 'skip_answer')", timeout=4)
    after_skip = await browser.evaluate(
        """(() => ({
          types: __fake.snapshot().interviewSent.map(m => m.type),
          utterances: __fake.snapshot().interviewSent.filter(m => m.type === 'user_utterance').length,
        }))()"""
    ) or {}
    check(
        "record/skip-after-failure-never-submits-preview",
        "skip_answer" in (after_skip.get("types") or []) and after_skip.get("utterances") == 0,
        json.dumps(after_skip, ensure_ascii=False),
    )


async def test_no_js_errors(browser: Browser) -> None:
    await open_page(
        browser,
        scenario={"interview": {"listen": True}, "asr": {"final": final_payload(), "finalDelay": 120}},
        end_silence=1000,
    )
    await start_and_wait(browser)
    await speak_then_silence(browser, 0.5, 1.5)
    await wait_js(browser, "document.querySelectorAll('#captions .cap.me').length > 0", timeout=5)
    await browser.evaluate("document.getElementById('btn-hangup').click()")
    await asyncio.sleep(0.5)
    snap = await snapshot(browser)
    check("ui/no-js-errors", snap["errs"] == [], repr(snap["errs"][:3]))


CHECKS = [
    ("static", test_static_no_web_speech),
    ("health-ready", test_health_ready_uses_ws),
    ("health-unavailable", test_health_unavailable),
    ("mic-denied", test_mic_permission_denied),
    ("capture-gating", test_capture_only_when_listening),
    ("noise-floor", test_noise_floor_does_not_start_capture),
    ("ws-frames", test_ws_frames),
    ("vad-autosubmit", test_vad_auto_submit_without_transcript),
    ("partials", test_partial_replace),
    ("transcribing", test_transcribing_status),
    ("success", test_success_sends_once),
    ("fillers", test_fillers_do_not_create_pauses),
    ("real-pause", test_real_pause_still_counted),
    ("empty-final", test_empty_final_no_send),
    ("transient-asr", test_transient_asr_error_rearms),
    ("model-error", test_model_error_no_mock),
    ("http-fallback", test_http_fallback),
    ("no-speech", test_no_speech_no_upload),
    ("retry-after-silence", test_retry_after_silence_clears_skip),
    ("record-state", test_record_state_machine),
    ("record-manual-recovery", test_record_manual_recovery_no_silent_capture),
    ("record-playback-failure", test_record_playback_failure_manual_start),
    ("record-asr-failure-skip", test_record_asr_failure_button_matches_skip),
    ("record-second-session-worklet", test_record_mode_second_session_worklet_fallback),
    ("record-403-refresh", test_record_mode_403_refreshes_token_and_submits),
    ("record-failure-preserves-preview", test_record_mode_asr_failure_preserves_preview),
    ("manual-finish", test_manual_finish_single_flight),
    ("mute", test_mute_no_upload),
    ("barge-in", test_barge_in_cancel_restart),
    ("barge-in-next-answer", test_barge_in_then_next_answer),
    ("barge-during-finalizing", test_barge_while_finalizing),
    ("tick-heartbeat", test_tick_and_heartbeat),
    ("restart-after-hangup", test_restart_after_hangup),
    ("ended-auto-report", test_ended_auto_report),
    ("ended-report-pane", test_ended_report_renders_in_pane),
    ("ended-feedback-back", test_ended_feedback_back_target),
    ("hangup-cleanup", test_cleanup_on_hangup),
    ("reconnect", test_reconnect_cleanup),
    ("line-unavailable", test_line_unavailable_no_browser_voice),
    ("time-budget", test_time_budget_cutoff_flush),
    ("closing", test_closing_awaiting_answer),
    ("no-js-errors", test_no_js_errors),
]


async def run_all(browser: Browser) -> None:
    for name, fn in CHECKS:
        try:
            await fn(browser)
        except Exception as exc:  # noqa: BLE001 - a broken check must not stop the suite
            fail(name, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}")
            await asyncio.sleep(0.1)


STATIC: StaticServer = None  # type: ignore[assignment]


async def amain(server: StaticServer) -> int:
    global STATIC
    STATIC = server
    browser = Browser(width=1440, height=960)
    try:
        await browser.start()
    except RuntimeError as exc:
        if "Edge not found" in str(exc):
            print("[SKIP] ui/asr -- headless Edge is not installed on this machine")
            return 0
        raise
    try:
        await browser.add_init_script(FAKE_JS)
        await run_all(browser)
    finally:
        await browser.close()
    failed = [r for r in RESULTS if not r[1]]
    total = len(RESULTS)
    print("\n" + "=" * 62)
    print(f"{total - len(failed)}/{total} checks passed, {len(failed)} failed")
    if failed:
        print("FAILED:")
        for name, _, detail in failed:
            print(f"  - {name}: {str(detail)[:300]}")
        return 1
    return 0


def main() -> int:
    server = StaticServer()
    server.start()
    try:
        return asyncio.run(amain(server))
    except Exception:  # noqa: BLE001 - report, never crash the harness silently
        print("FATAL:", traceback.format_exc())
        return 1
    finally:
        server.stop()


if __name__ == "__main__":
    sys.exit(main())
