/* 小场面 — front-end controller. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  // Update bridge: replace these two placeholders when the public GitHub
  // repository exists. Until then no network request is made.
  const APP_VERSION = "0.1.3";
  const FIRST_RUN_KEY = "youpu_first_run_pending";
  const UPDATE_MANIFEST_URL = "https://raw.githubusercontent.com/347372855qq-cell/xiaochangmian/main/docs/updates/latest.json";
  const UPDATE_CHECK_KEY = "youpu_update_check_day";
  const UPDATE_DISMISS_KEY = "youpu_update_dismissed";
  // Cloudflare Worker endpoint. Replace after deploying cloudflare/telemetry-worker.
  const TELEMETRY_ENDPOINT = "https://xiaochangmian-telemetry.347372855qq.workers.dev/v1/events";
  const INSTALL_ID_KEY = "youpu_install_id";
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ------------------------------------------------------------ UI sound
  // Optional, synthesized, low-volume cues. The interview audio path never
  // depends on this layer; a missing/failed Web Audio context is silent.
  function soundApi() { return window.MirrorSFX || null; }
  function soundOn() {
    const api = soundApi();
    return !!(api && api.enabled);
  }
  function syncSoundButtons() {
    const on = soundOn();
    ["btn-sound", "btn-call-sound"].forEach((id) => {
      const btn = $(id);
      if (!btn) return;
      btn.setAttribute("aria-pressed", String(on));
      btn.title = on ? "音效已开，点击关闭" : "音效已关，点击打开";
    });
  }
  function toggleSound() {
    const api = soundApi();
    if (!api) return;
    api.unlock();
    const next = !api.enabled;
    api.setEnabled(next);
    syncSoundButtons();
    if (next) api.play("toggle");
  }
  function playSfx(name) {
    const api = soundApi();
    if (!api || !api.enabled) return;
    try { api.play(name); } catch (e) { /* sound is best effort */ }
  }

  // ------------------------------------------------------------- ASR adapter
  // Local Whisper client (T02 contract). Every URL, audio format constant,
  // timeout and typed error code lives in this one section so a backend change
  // is a single-place reconciliation instead of a hunt through the call loop.
  const ASR_HEALTH_URL = "/api/asr/health";
// Recruitment interviews use reliable record-then-transcribe by default.
// ui-test keeps the live ASR fixture path for regression coverage.
const RECORD_TRANSCRIBE_ONLY = !new URLSearchParams(location.search).has("asr-test");
  const ASR_HTTP_URL = "/api/asr/transcribe?language=zh";
  const ASR_WS_PATH = "/ws/asr";
  const ASR_PROTOCOL = 1;
  const ASR_SAMPLE_RATE = 16000; // /ws/asr accepts 16 kHz mono s16le only
  const ASR_FRAME_SAMPLES = 1600; // 100 ms
  const ASR_FRAME_BYTES = ASR_FRAME_SAMPLES * 2; // 3 200 B; server cap is 32 000 B
  const ASR_PREROLL_FRAMES = 3; // ~300 ms so the first syllable is not clipped
  const ASR_MAX_AUDIO_MS = 180000; // client answer cap (T02 allows up to 300 s)
  const ASR_MAX_BLOB_BYTES = 10 * 1024 * 1024; // local guard; T02 caps at 25 MB
  const ASR_FINAL_TIMEOUT_MS = 30000;
  const ASR_READY_TIMEOUT_MS = 8000;
  const ASR_PING_MS = 10000;
  const ASR_HEALTH_POLL_MS = 2000;
  const ASR_WARM_WAIT_MS = 4000; // start waits this long for a loading model
  const ASR_SPEECH_MIN_MS = 250; // speech gate before anything is uploaded
  const ASR_IDLE_LIMIT_MS = 60000; // hard no-speech safety cap
  const ANSWER_WAIT_PAUSE_MS = 9000; // no speech => pause and show 开始答题
  const VAD_RMS_THRESHOLD = 0.018; // client energy VAD (T02's server VAD is separate)
  const MIC_STORAGE_KEY = "youpu_mic_device";
  const MIC_TEST_MS = 5000;
  const VAD_PAUSE_MIN_MS = 300; // shortest gap counted as a disfluency pause
  const ASR_MIME_CANDIDATES = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/ogg",
  ];
  // T02 typed error code -> short Chinese label. The full `message`/`hint` from
  // the server is preferred when present; this map is the fallback when the
  // failure is client-side (timeout/abort) or the body was unreadable.
  const ASR_ERROR_TEXT = {
    asr_disabled: "本地语音识别已关闭",
    runtime_missing: "尚未安装本地语音识别组件",
    model_missing: "尚未安装本地语音模型",
    loading: "本地语音模型加载中",
    busy: "语音识别正忙",
    audio_empty: "没有听到声音",
    payload_too_large: "这段回答太长，无法上传",
    audio_too_long: "这段回答超过单次时长上限",
    unsupported_media_type: "音频格式不被支持",
    audio_undecodable: "录音无法解码",
    timeout: "本地转写超时",
    internal_error: "本地转写失败",
    protocol_error: "语音识别协议错误",
    unsupported_sample_rate: "采样率不受支持",
  };

  const S = {
    settings: null,
    modelCatalog: {},
    guideDismissed: false,
    ws: null,
    queue: [],
    playing: false,
    currentAudio: null,
    awaiting: null,
    listening: false,
    muted: false,
    captions: true,
    startedAt: 0,
    timerId: null,
    speaking: false,
    ended: false,
    endReason: "",
    sessionId: null,
    currentQuestion: null,
    focus: null,
    questionTags: [],
    micStream: null,
    micDeviceId: "",
    micLabel: "",
    micDevices: [],
    micTest: { stream: null, ctx: null, timer: null, active: false },
    micTestPassed: false,
    historyCount: 0,
    micWarnTimer: null,
    recoveringMic: false,
    micIntentionalStop: false,
    serviceDown: false,
    feedbackPaused: false,
    feedbackQuestion: null,
    skipAnswerOnNextFinish: false,
    ignoreRecognizedResults: false,
    // Continuous energy VAD; runs from mic acquisition so barge-in still works
    // while the interviewer speaks.
    vad: { speaking: false, since: 0, buf: null, noiseFloor: 0.006, peak: 0 },
    // Microphone capture plane: one AudioContext, analyser, PCM tap (WS) and
    // MediaRecorder (HTTP fallback). `token` guards every async callback so
    // stale audio after barge-in/hangup can never reach the UI or the server.
    capture: {
      ctx: null,
      source: null,
      analyser: null,
      raf: null,
      tap: null,
      sink: null,
      tapKind: "",
      token: 0,
      active: false,
      hadSpeech: false,
      lastVoicedAt: 0,
      startedAt: 0,
      stoppedAt: 0,
      samples16k: 0,
      resample: { pos: 0 },
      carry: new Uint8Array(0),
      preroll: [],
      pendingFrames: [],
      pcmSent: 0,
      recorder: null,
      recorderActive: false,
      chunks: [],
      recMime: "",
      maxTimer: null,
      idleTimer: null,
  onlineSpeechWatch: null,
      tapWatch: null,
      tapSpeechWatch: null,
      tapRebuilt: false,
      tapConnected: false,
      sourceTapConnected: false,
      stopWaiters: [],
    },
    // ASR plane. Prefer the browser's online speech service (same class of
    // service as the original prototype); local Whisper remains a fallback
    // only when SpeechRecognition is unavailable.
    recordMode: RECORD_TRANSCRIBE_ONLY,
  previewOnly: RECORD_TRANSCRIBE_ONLY,
  pendingClarification: false,
  clarificationUsed: false,
  answerPhase: "idle", // idle | waiting | recording | paused
  asr: {
      transport: "none", // "online" | "ws" | "http" | "none"
      online: false,
      speech: {
        rec: null,
        active: false,
        finalText: "",
        interimText: "",
        stopResolve: null,
      },
      health: null,
      blocked: false, // ASR unavailable; the interview must not start
      warming: false,
      modelReady: false, // setup gate: local runtime + model ready
      readinessText: "",
      readinessState: "checking",
      ws: null,
      ready: false,
      connecting: false,
      seq: 0,
      requestId: "",
      model: null,
      capabilities: null,
      partialEl: null,
      partialText: "",
      stableChars: 0,
      pending: false,
      controller: null,
      pingTimer: null,
      readyTimer: null,
      finalTimer: null,
      finalResolve: null,
      lastError: "",
      status: "",
      statusKind: "",
      reconnectCount: 0,
    },
    lastFiller: null,
    mode: "llm",
    sessionStarted: false,
    suppressCloseError: false,
    disconnected: false,
    connecting: false,
    heartbeat: null,
    saveTimer: null,
    endSilenceMs: 3500,
    finalizing: false,
    forceInterrupting: false,
    // Barge-in stays off until the opening question has finished. Otherwise
    // speaker echo or a cough at second 1 can delete the queued self-intro
    // question and leave the call "listening" with no question asked.
    canBargeIn: false,
    agentEndedAt: 0,
    prosody: null,
    booted: false,
    bootError: false,
    profileLoaded: false,
    profile: null,
    onboardingStep: 1,
    calibration: { runId: 0, index: 0, question: "", tags: [], total: 10, busy: false, realQuestions: [] },
    previewAudio: null,
    previewSeq: 0,
    lastUserCaption: null,
    userDirty: false,
    retryTimer: null,
    tickTimer: null,
    answerStartedAt: 0,
    prewarmTimer: null,
    asrNoticeTimer: null,
    // History (T05) is loaded on first open, never at boot: it must not add an
    // unavoidable request to the 5 s startup path.
    history: {
      loaded: false,
      loading: false,
      failed: false,
      items: [],
      total: 0,
      limit: 20,
      hasMore: false,
      blockDefs: [],
      trend: null,
    },
    // The report currently in the drawer. `session` comes from the record, so a
    // history report shows its own date/role and its own share/copy target.
    report: { kind: "", session: null, summary: null, error: null },
  };

  function toast(msg, ms = 3000) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("on");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("on"), ms);
  }

  async function refreshLocalToken() {
    try {
      await fetch("/api/health", { cache: "no-store", credentials: "same-origin" });
    } catch (e) { /* noop */ }
  }

  async function clientLog(message, context = "") {
    const body = JSON.stringify({
      message: String(message).slice(0, 2000),
      context: String(context).slice(0, 2000),
    });
    const post = () => fetch("/api/client-log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    });
    try {
      let resp = await post();
      if (resp && resp.status === 403) {
        await refreshLocalToken();
        resp = await post();
      }
    } catch (e) { /* noop */ }
  }

  function showError(msg, context = "") {
    $("error-msg").textContent = msg;
    $("error-banner").classList.add("on");
    playSfx("error");
    clientLog(msg, context);
  }

  function hideError() {
    $("error-banner").classList.remove("on");
  }

  // --------------------------------------------------------- ASR status line
  // One small status element on the call screen. It carries the transcription
  // state and short non-blocking notices; it never carries transcript text.
  function setAsrStatus(text, kind = "neutral") {
    const box = $("asr-status");
    const label = $("asr-status-text");
    if (!box || !label) return;
    if (!text) {
      box.hidden = true;
      box.classList.remove("error", "warming");
      delete box.dataset.kind;
      S.asr.status = "";
      S.asr.statusKind = "";
      return;
    }
    label.textContent = text;
    box.hidden = false;
    box.classList.toggle("error", kind === "error");
    box.classList.toggle("warming", kind === "warming");
    box.dataset.kind = kind;
    S.asr.status = text;
    S.asr.statusKind = kind;
  }

  function clearAsrNotice() {
    if (S.asrNoticeTimer) {
      clearTimeout(S.asrNoticeTimer);
      S.asrNoticeTimer = null;
    }
  }

  // A short, silent, self-clearing cue (reminder / "没听清") that must never
  // interrupt capture or speak.
  function flashAsrNotice(text, ms = 5000) {
    clearAsrNotice();
    setAsrStatus(text, "notice");
    S.asrNoticeTimer = setTimeout(() => {
      S.asrNoticeTimer = null;
      if (S.asr.statusKind === "notice") setAsrStatus("");
    }, ms);
  }

  function asrErrorInfo(err) {
    const e = err || {};
    const code = e.code || "";
    const label = ASR_ERROR_TEXT[code] || "";
    const message = e.message || label || "本地转写失败";
    const hint = e.hint || "";
    return { code, label, message, hint, retryable: !!e.retryable };
  }

  // Surface a typed T02 failure: status line for "what happened", banner for
  // the actionable hint. The candidate can always continue with text input.
  function asrFail(err) {
    const info = asrErrorInfo(err);
    S.asr.lastError = info.code || info.message;
    setAsrStatus("本地转写失败", "error");
    const detail = [info.message, info.hint].filter(Boolean).join(" ");
    showError("本地语音识别出错：" + detail + (info.code ? `（${info.code}）` : "") + " 请重试，或回开始页换一个麦克风。");
    return info;
  }

  const ASR_HARD_FAILURES = new Set([
    "asr_disabled",
    "runtime_missing",
    "model_missing",
    "unsupported_sample_rate",
    "protocol_error",
  ]);

  // --------------------------------------------------- ASR health/transport
  function asrCapabilities() {
    return (S.asr.health && S.asr.health.capabilities) || {};
  }

  function onlineSpeechCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }

  function initOnlineRecognition() {
    const Ctor = onlineSpeechCtor();
    if (!Ctor) return null;
    if (S.asr.speech.rec) return S.asr.speech.rec;
    const rec = new Ctor();
    rec.lang = "zh-CN";
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onresult = (event) => {
      if (S.asr.speech.ignoreRecognizedResults) return;
      let finalText = "";
      let interim = "";
      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i];
        const text = result[0] ? String(result[0].transcript || "") : "";
        // SpeechRecognition often re-delivers the whole results array. Only
        // append a final result once; otherwise one sentence becomes 3-6 turns.
        if (result.isFinal) {
          if (i > S.asr.speech.finalResultIndex) {
            finalText += text;
            S.asr.speech.finalResultIndex = i;
          }
        } else {
          interim += text;
        }
      }
      if (finalText) {
        S.asr.speech.finalText += finalText;
        if (!S.previewOnly) restoreFinishButton();
      }
      S.asr.speech.interimText = interim;
      const shown = (S.asr.speech.finalText + S.asr.speech.interimText).trim();
      if (shown) renderPartial(shown, S.asr.speech.finalText.length);
    };
    rec.onerror = (event) => {
      if (S.previewOnly) return;
      const code = (event && event.error) || "unknown";
      S.asr.lastError = "online_" + code;
      if (!S.asr.onlineFailures) S.asr.onlineFailures = 0;
      if (code === "network" || code === "aborted") S.asr.onlineFailures += 1;
      clientLog("Online ASR error", `code=${code}; session=${S.sessionId || "-"}`);
      if (code !== "no-speech" && code !== "aborted") {
        setAsrStatus("在线字幕不可用；录音仍在继续，点「说完了」后自动转写", "warming");
      }
      if (S.asr.onlineFailures >= 2) {
        setAsrStatus("在线字幕不可用；录音已保留，正在持续重试", "notice");
        scheduleLiveRecovery();
      }
      if (S.listening && !S.ended && !S.playing && !S.finalizing) {
        const delay = Math.min(8000, 900 * Math.pow(2, Math.min(3, Math.max(0, S.asr.onlineFailures - 1))));
        setTimeout(() => {
          if (!S.listening || S.ended || S.playing || S.finalizing) return;
          S.asr.speech.onlineDead = false;
          startOnlineRecognition(false);
        }, delay);
      }
    };
    rec.onend = () => {
      S.asr.speech.active = false;
      const resolve = S.asr.speech.stopResolve;
      S.asr.speech.stopResolve = null;
      if (resolve) resolve(true);
      if (S.listening && !S.playing && !S.ended && !S.muted && !S.finalizing) {
        setTimeout(() => startOnlineRecognition(false), 150);
      }
    };
    S.asr.speech.rec = rec;
    return rec;
  }

  function startOnlineRecognition(reset = true) {
    if (S.asr.speech.onlineDead) return false;
    const rec = initOnlineRecognition();
    if (!rec) return false;
    if (reset) {
      S.asr.speech.finalText = "";
      S.asr.speech.interimText = "";
      S.asr.speech.finalResultIndex = -1;
      S.asr.onlineFailures = 0;
      S.asr.speech.ignoreRecognizedResults = false;
      S.asr.speech.onlineDead = false;
      S.asr.speech.recoveryScheduled = false;
      clearPartial();
    }
    if (S.asr.speech.active) return true;
    try {
      rec.start();
      S.asr.speech.active = true;
      S.asr.online = true;
      if (!S.recordMode) S.asr.transport = "online";
      S.asr.ready = true;
      return true;
    } catch (e) {
      // Browser may still be tearing down the previous session.
      if (S.listening && !S.ended) setTimeout(() => startOnlineRecognition(false), 250);
      return false;
    }
  }

  function stopOnlineRecognition(waitMs = 700) {
    const speech = S.asr.speech;
    const rec = speech.rec;
    if (!rec || !speech.active) return Promise.resolve();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        speech.stopResolve = null;
        resolve();
      };
      speech.stopResolve = finish;
      setTimeout(finish, waitMs);
      try { rec.stop(); } catch (e) { finish(); }
    });
  }

  function scheduleLiveRecovery() {
    if (S.asr.speech.recoveryScheduled) return;
    S.asr.speech.recoveryScheduled = true;
    setTimeout(() => {
      recoverOnlineFromPcm().catch(() => {}).finally(() => { S.asr.speech.recoveryScheduled = false; });
    }, 1200);
  }

  async function recoverOnlineFromPcm() {
    const c = S.capture;
    if (!c || !c.active || !c.hadSpeech || !S.listening || S.ended || S.playing || S.finalizing) return;
    if (onlineTranscript().trim()) return;
    if (!c.recoveryPcm || !c.recoveryPcm.length) return;
    const token = c.token;
    try {
      const wav = pcm16ToWavBlob(c.recoveryPcm);
      if (!wav || !wav.size) return;
      setAsrStatus("在线字幕不可用，正在用录音转写…", "warming");
      clientLog("Live ASR recovery payload", `wav=true; bytes=${wav.size}; session=${S.sessionId || "-"}`);
      const text = await deepseekTranscribe(wav);
      if (token !== S.capture.token || !S.listening || S.ended) return;
      if (text) {
        S.asr.speech.finalText = text;
        S.asr.speech.interimText = "";
        renderPartial(text, text.length);
        restoreFinishButton();
        setAsrStatus("已用录音转写；继续说完后，点「说完了」提交", "notice");
      }
    } catch (e) {
      setAsrStatus("在线字幕不可用；录音已保留，点「说完了」会自动转写", "notice");
    }
  }

  function onlineTranscript() {
    return (S.asr.speech.finalText + S.asr.speech.interimText).trim();
  }

  function chooseTransport(health) {
    if (!health) return "none";
    const caps = health.capabilities || {};
    // `warming` means the model is loading: keep voice armed and let the
    // socket handshake wait for `ready` instead of sending audio early.
    if (health.available || health.warming) {
      if (caps.streaming_ws !== false) return "ws";
      if (caps.batch_http !== false) return "http";
    }
    return "none";
  }

  async function fetchAsrHealth() {
    try {
      const resp = await fetch(ASR_HEALTH_URL, { cache: "no-store", headers: { Accept: "application/json" } });
      if (!resp || !resp.ok) return null;
      return await resp.json();
    } catch (e) {
      return null;
    }
  }

  // Bounded probe. `waitMs` only applies to a warming model so a start click
  // is never held for longer than ASR_WARM_WAIT_MS.
  async function probeAsrHealth(waitMs = 0) {
    const deadline = Date.now() + Math.max(0, waitMs);
    for (;;) {
      const health = await fetchAsrHealth();
      if (!health) {
        S.asr.health = null;
        S.asr.transport = "none";
        S.asr.warming = false;
        S.asr.blocked = true;
        return null;
      }
      S.asr.health = health;
      S.asr.warming = !!health.warming;
      S.asr.blocked = health.available === false && !health.warming;
      if (health.warming && waitMs && Date.now() < deadline) {
        setAsrStatus("本地语音模型加载中…", "warming");
        await sleep(ASR_HEALTH_POLL_MS);
        continue;
      }
      S.asr.transport = chooseTransport(health);
      if (!S.asr.warming && S.asr.statusKind === "warming") setAsrStatus("");
      return health;
    }
  }

  function onlineHealth() {
    return {
      ok: true,
      status: "ready",
      available: true,
      online: true,
      hint: "在线语音识别已就绪",
    };
  }

  function renderAsrReadiness(health) {
    const box = $("asr-ready");
    const label = $("asr-ready-text");
    if (!box || !label) return;
    let state = "error";
    let text = "本地语音识别未就绪";
    if (S.asr.online) {
      state = "ready";
      text = "语音识别已就绪 · 在线语音服务";
      S.asr.modelReady = true;
      S.asr.blocked = false;
    } else if (!health) {
      text = "连不上本地语音识别，请确认服务已启动";
    } else if (health.available === true) {
      state = "ready";
      text = "语音识别已就绪 · 本地 Whisper";
      S.asr.modelReady = true;
    } else if (health.warming || health.status === "loading") {
      state = "warming";
      text = "正在启动本地语音模型…";
      S.asr.modelReady = false;
    } else if (health.status === "runtime_missing") {
      text = "语音识别未安装：先运行 pip install -r requirements-asr.txt";
      S.asr.modelReady = false;
    } else if (health.status === "model_missing") {
      text = "语音模型未下载：运行 python -m app.asr --install";
      S.asr.modelReady = false;
    } else {
      text = "语音识别不可用：" + (health.hint || "请检查本地模型");
      S.asr.modelReady = false;
    }
    box.classList.remove("checking", "ready", "warming", "error");
    box.classList.add(state);
    label.textContent = text;
    S.asr.readinessText = text;
    S.asr.readinessState = state;
    updateReady();
    if (state === "warming") setTimeout(() => refreshAsrReadiness(0).catch(() => {}), 1500);
  }

  async function refreshAsrReadiness(waitMs = 0) {
    if (onlineSpeechCtor()) {
      initOnlineRecognition();
      S.asr.online = true;
      S.asr.transport = "online";
      S.asr.modelReady = true;
      S.asr.blocked = false;
      const health = onlineHealth();
      renderAsrReadiness(health);
      return health;
    }
    let health = null;
    try { health = await probeAsrHealth(waitMs); } catch (e) { health = null; }
    renderAsrReadiness(health);
    return health;
  }

  async function waitForAsrReady(maxMs = 25000) {
    if (onlineSpeechCtor()) {
      S.asr.online = true;
      S.asr.transport = "online";
      S.asr.modelReady = true;
      S.asr.blocked = false;
      const health = onlineHealth();
      renderAsrReadiness(health);
      return health;
    }
    const deadline = Date.now() + maxMs;
    let health = await refreshAsrReadiness(0);
    while (health && health.warming && Date.now() < deadline) {
      renderAsrReadiness(health);
      await sleep(1000);
      try { health = await probeAsrHealth(0); } catch (e) { health = null; }
      renderAsrReadiness(health);
    }
    return health && health.available === true ? health : null;
  }

  function asrHealthHint() {
    const h = S.asr.health;
    if (h && h.hint) return h.hint;
    if (h && h.status === "model_missing") return "运行 python -m app.asr --install 下载本地模型后重启服务。";
    if (h && h.status === "runtime_missing") return "运行 pip install -r requirements-asr.txt 后重启服务。";
    return "本地语音识别服务不可用，请确认本地服务与本地模型。";
  }

  // --------------------------------------------------------- ASR WS client
  let asrSockToken = 0;

  function asrSend(msg) {
    const ws = S.asr.ws;
    if (!ws || ws.readyState !== 1) return false;
    try {
      ws.send(JSON.stringify(msg));
      return true;
    } catch (e) {
      return false;
    }
  }

  function asrSendPcm(bytes) {
    const ws = S.asr.ws;
    if (!ws || ws.readyState !== 1 || !S.asr.ready) return false;
    try {
      ws.send(bytes);
      return true;
    } catch (e) {
      return false;
    }
  }

  function startAsrPing() {
    if (S.asr.pingTimer) clearInterval(S.asr.pingTimer);
    S.asr.pingTimer = setInterval(() => {
      if (S.asr.ws && S.asr.ws.readyState === 1) asrSend({ type: "ping" });
    }, ASR_PING_MS);
  }

  function stopAsrTimers() {
    if (S.asr.pingTimer) { clearInterval(S.asr.pingTimer); S.asr.pingTimer = null; }
    if (S.asr.readyTimer) { clearTimeout(S.asr.readyTimer); S.asr.readyTimer = null; }
    if (S.asr.finalTimer) { clearTimeout(S.asr.finalTimer); S.asr.finalTimer = null; }
  }

  function asrDisconnect() {
    asrSockToken += 1;
    stopAsrTimers();
    const ws = S.asr.ws;
    S.asr.ws = null;
    S.asr.ready = false;
    S.asr.connecting = false;
    if (ws) {
      try { ws.close(); } catch (e) { /* noop */ }
    }
  }

  function asrConnect() {
    const state = S.asr;
    if (state.transport !== "ws" || state.blocked) return;
    if (state.ws && (state.ws.readyState === 0 || state.ws.readyState === 1)) return;
    if (state.connecting) return;
    state.connecting = true;
    state.ready = false;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let ws;
    try {
      ws = new WebSocket(`${proto}://${location.host}${ASR_WS_PATH}`);
    } catch (e) {
      state.connecting = false;
      asrTransportFailed({ code: "ws_connect", message: "无法连接本地语音识别" }, "ws");
      return;
    }
    asrSockToken += 1;
    const token = asrSockToken;
    state.ws = ws;
    ws.onopen = () => {
      if (token !== asrSockToken) return;
      asrSend({
        type: "start",
        protocol: ASR_PROTOCOL,
        config: { format: "pcm_s16le", sample_rate: ASR_SAMPLE_RATE, channels: 1, language: "zh", partials: true },
      });
      state.readyTimer = setTimeout(() => {
        state.readyTimer = null;
        if (token === asrSockToken && !state.ready) {
          asrTransportFailed({ code: "ws_ready_timeout", message: "本地语音识别没有就绪" }, "ws");
        }
      }, ASR_READY_TIMEOUT_MS);
    };
    ws.onmessage = (ev) => {
      if (token !== asrSockToken) return;
      if (typeof ev.data !== "string") return;
      let msg = null;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg && msg.type) handleAsrMessage(msg);
    };
    ws.onerror = () => {
      if (token !== asrSockToken) return;
      if (S.ended || S.disconnected) return;
      asrTransportFailed({ code: "ws_error", message: "本地语音识别连接出错" }, "ws");
    };
    ws.onclose = (ev) => {
      if (token !== asrSockToken) return;
      clientLog("ASR ws closed", `code=${(ev && ev.code) || "?"}; reason=${(ev && ev.reason) || ""}; session=${S.sessionId || "-"}; ready=${state.ready}; reconnect=${state.reconnectCount}`);
      if (S.ended || S.disconnected) {
        state.connecting = false;
        state.ready = false;
        state.ws = null;
        return;
      }
      const wasReady = state.ready;
      clientLog("ASR ws closed", `ready=${wasReady}; reconnect=${state.reconnectCount}; session=${!!S.sessionStarted}; ended=${S.ended}`);
      state.connecting = false;
      state.ready = false;
      state.ws = null;
      if (state.readyTimer) { clearTimeout(state.readyTimer); state.readyTimer = null; }
      if (state.finalResolve) asrSettleFinal(null, { code: "ws_closed", message: "本地语音识别连接中断" });
      if (wasReady) {
        if (S.sessionStarted && !S.ended && state.reconnectCount < 3) {
          // Reconnect a few times with a short backoff; a long interview must
          // survive a transient local socket close.
          state.reconnectCount += 1;
          setTimeout(() => { if (!S.ended && S.sessionStarted) asrConnect(); }, 300 + state.reconnectCount * 300);
          return;
        }
        asrTransportFailed({ code: "ws_closed", message: "本地语音识别连接中断" }, "ws");
        return;
      }
      // Closed before `ready`: retry the handshake a couple of times (model
      // still loading / server restarting), then degrade to HTTP + text.
      if (S.sessionStarted && !S.ended && state.reconnectCount < 2) {
        state.reconnectCount += 1;
        setTimeout(() => { if (!S.ended && S.sessionStarted) asrConnect(); }, 800);
      }
    };
  }

  // A WS problem is not fatal: the recorded audio still goes out over the
  // raw-body HTTP route, and text input remains available if that fails too.
  function asrTransportFailed(err, from) {
    const state = S.asr;
    if (state.blocked || S.ended || S.disconnected) return;
    const caps = asrCapabilities();
    state.ready = false;
    state.connecting = false;
    if (from === "ws") {
      stopAsrTimers();
      const ws = state.ws;
      state.ws = null;
      if (ws) { try { ws.close(); } catch (e) { /* noop */ } }
      if (caps.batch_http !== false) {
        state.transport = "http";
        if (S.asr.statusKind === "warming") setAsrStatus("");
        return;
      }
      state.transport = "none";
    }
    enterTextMode("本地语音识别暂不可用：" + (err && err.message ? err.message : "连接失败"));
  }

  function handleAsrMessage(msg) {
    const state = S.asr;
    switch (msg.type) {
      case "ready":
        state.ready = true;
        state.connecting = false;
        if (state.readyTimer) { clearTimeout(state.readyTimer); state.readyTimer = null; }
        state.seq = typeof msg.seq === "number" ? msg.seq : state.seq;
        state.requestId = msg.request_id || state.requestId;
        state.model = msg.model || state.model;
        state.capabilities = msg.capabilities || state.capabilities;
        state.warming = false;
        startAsrPing();
        if (state.statusKind === "warming") setAsrStatus("");
        flushPendingFrames();
        break;
      case "partial":
        if (msg.final) break;
        renderPartial(String(msg.text || ""), Number(msg.stable_chars) || 0);
        break;
      case "final":
        handleAsrFinal(msg);
        break;
      case "cancelled":
        break;
      case "pong":
        break;
      case "error": {
        const err = {
          code: msg.code || "internal_error",
          message: msg.message || "",
          hint: msg.hint || "",
          retryable: !msg.fatal,
        };
        state.lastError = err.code;
        // A loading model is transient: retry the handshake instead of
        // dropping the candidate into text input.
        if (msg.code === "loading" && state.reconnectCount < 3 && !S.ended) {
          state.reconnectCount += 1;
          setAsrStatus("本地语音模型加载中…", "warming");
          break;
        }
        if (state.finalResolve) {
          // An answer is in flight: let its finish flow try the raw-body HTTP
          // route and surface exactly one error, instead of tearing down here.
          asrSettleFinal(null, err);
          if (msg.fatal) {
            state.transport = "none";
            asrDisconnect();
          } else if (asrCapabilities().batch_http !== false) {
            state.transport = "http";
          }
          break;
        }
        asrFail(err);
        if (msg.fatal) {
          state.transport = "none";
          enterTextMode("本地语音识别已停止：" + (err.message || err.code));
        }
        break;
      }
      default:
        break;
    }
  }

  function handleAsrFinal(msg) {
    // Only the answer currently awaiting a final can be resolved; a late final
    // after cancel/barge-in/hangup finds no resolver and is dropped.
    if (!S.asr.finalResolve) return;
    asrSettleFinal(msg, null);
  }

  function asrSettleFinal(payload, err) {
    const pending = S.asr.finalResolve;
    if (!pending) return;
    S.asr.finalResolve = null;
    S.asr.pending = false;
    if (S.asr.finalTimer) { clearTimeout(S.asr.finalTimer); S.asr.finalTimer = null; }
    if (err) pending.reject(err);
    else pending.resolve(payload);
  }

  function asrFinish() {
    const state = S.asr;
    return new Promise((resolve, reject) => {
      if (!state.ws || state.ws.readyState !== 1 || !state.ready) {
        reject({ code: "ws_not_ready", message: "本地语音识别未就绪" });
        return;
      }
      state.pending = true;
      state.finalResolve = { captureToken: S.capture.token, resolve, reject };
      if (!asrSend({ type: "finish" })) {
        asrSettleFinal(null, { code: "ws_not_ready", message: "本地语音识别未就绪" });
        return;
      }
      state.finalTimer = setTimeout(() => {
        state.finalTimer = null;
        if (state.finalResolve) {
          asrSettleFinal(null, { code: "timeout", message: "本地转写超时", hint: "可以重新回答一次。" });
        }
      }, ASR_FINAL_TIMEOUT_MS);
    });
  }

  // Drop the in-flight answer. Without `force`, nothing is sent when no audio
  // reached the socket, so a silent listening window produces no protocol
  // traffic at all.
  function asrCancel(force = false) {
    const state = S.asr;
    const hasAudio = S.capture.pcmSent > 0 || S.capture.pendingFrames.length > 0 || !!state.finalResolve;
    if (state.finalResolve) asrSettleFinal(null, { code: "cancelled" });
    state.pending = false;
    if ((force || hasAudio) && state.ws && state.ws.readyState === 1 && state.ready) {
      asrSend({ type: "cancel" });
    }
    if (state.controller) {
      try { state.controller.abort(); } catch (e) { /* noop */ }
      state.controller = null;
    }
    if (state.finalTimer) { clearTimeout(state.finalTimer); state.finalTimer = null; }
    clearPartial();
  }

  // ------------------------------------------------ ASR HTTP fallback client
  function baseMime(mime) {
    return String(mime || "audio/webm").split(";")[0].trim().toLowerCase() || "audio/webm";
  }

  function newAsrRequestId() {
    return "asr_" + Math.random().toString(16).slice(2, 10);
  }

  // Raw body, not multipart: app/asr.py reads request.body() and rejects
  // multipart bodies as unsupported_media_type.
  async function deepseekTranscribeOnce(blob, signal) {
    return fetch("/api/asr/deepseek", {
      method: "POST",
      headers: { "Content-Type": baseMime(blob.type || S.asr.recMime) },
      body: blob,
      signal,
    });
  }

  async function deepseekTranscribe(blob) {
    if (!blob || !blob.size) throw { code: "audio_empty", message: "没有听到声音" };
    const controller = new AbortController();
    const timer = setTimeout(() => { try { controller.abort(); } catch (e) { /* noop */ } }, 45000);
    try {
      let resp = await deepseekTranscribeOnce(blob, controller.signal);
      if (resp.status === 403) {
        await refreshLocalToken();
        resp = await deepseekTranscribeOnce(blob, controller.signal);
      }
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        const err = new Error((data && data.message) || "DeepSeek 转录失败");
        err.status = resp.status;
        err.code = (data && data.code) || (resp.status === 403 ? "local_token_missing" : "asr_http_error");
        throw err;
      }
      return String(data.text || "").trim();
    } finally {
      clearTimeout(timer);
    }
  }

  async function httpTranscribe(blob) {
    const state = S.asr;
    if (!blob || !blob.size) throw { code: "audio_empty", message: "没有听到声音" };
    if (blob.size > ASR_MAX_BLOB_BYTES) {
      throw { code: "payload_too_large", message: "这段回答的录音太大，无法上传", hint: "请把回答控制在一分钟内。" };
    }
    const controller = new AbortController();
    state.controller = controller;
    const timeout = setTimeout(() => {
      try { controller.abort(); } catch (e) { /* noop */ }
    }, ASR_FINAL_TIMEOUT_MS);
    try {
      const resp = await fetch(ASR_HTTP_URL, {
        method: "POST",
        headers: { "Content-Type": baseMime(blob.type || state.recMime), "X-Request-Id": newAsrRequestId() },
        body: blob,
        signal: controller.signal,
      });
      let data = null;
      try { data = await resp.json(); } catch (e) { data = null; }
      if (!resp.ok || !data || data.ok === false) {
        const err = {
          code: (data && data.code) || (resp.status === 413 ? "payload_too_large" : "internal_error"),
          message: (data && data.message) || "本地转写失败",
          hint: (data && data.hint) || "",
          retryable: !!(data && data.retryable),
          status: resp.status,
        };
        throw err;
      }
      return data;
    } catch (e) {
      if (e && e.name === "AbortError") {
        throw { code: "timeout", message: "本地转写超时", hint: "可以重新回答一次。" };
      }
      throw e;
    } finally {
      clearTimeout(timeout);
      if (state.controller === controller) state.controller = null;
    }
  }

  // ------------------------------------------------------- ASR payload shape
  // T02 consumer contract: `text === asr.transcript_normalized`, everything
  // else is forwarded untouched so T04/T05 can score and explain it.
  function asrObject(payload) {
    if (!payload) return null;
    const audio = payload.audio || {};
    return {
      request_id: payload.request_id || S.asr.requestId || "",
      transcript_raw: typeof payload.transcript_raw === "string" ? payload.transcript_raw : "",
      transcript_normalized: typeof payload.transcript_normalized === "string" ? payload.transcript_normalized : "",
      corrections: Array.isArray(payload.corrections) ? payload.corrections : [],
      filler_spans: Array.isArray(payload.filler_spans) ? payload.filler_spans : [],
      stats: payload.stats || null,
      model: payload.model || S.asr.model || null,
      audio_ms: payload.audio_ms != null ? payload.audio_ms : audio.duration_ms || 0,
      latency_ms: payload.latency_ms != null ? payload.latency_ms : null,
    };
  }

  // ------------------------------------------------------ partial captions
  function renderPartial(text, stableChars) {
    if (!text) return;
    S.asr.partialText = text;
    S.asr.stableChars = stableChars;
    let el = S.asr.partialEl;
    if (!el || !el.isConnected) {
      el = document.createElement("div");
      el.className = "cap me partial";
      el.id = "asr-partial";
      const who = document.createElement("span");
      who.className = "who";
      who.textContent = "我";
      el.appendChild(who);
      const stable = document.createElement("span");
      stable.className = "cap-stable";
      el.appendChild(stable);
      const tentative = document.createElement("span");
      tentative.className = "cap-tentative";
      el.appendChild(tentative);
      $("captions").appendChild(el);
      S.asr.partialEl = el;
    }
    el.classList.remove("cap-unsubmitted");
    delete el.dataset.unsubmitted;
    const oldTag = el.querySelector(".cap-unsubmitted-tag");
    if (oldTag) oldTag.remove();
    const stableEl = el.querySelector(".cap-stable");
    const tentativeEl = el.querySelector(".cap-tentative");
    const k = Math.max(0, Math.min(text.length, stableChars || 0));
    if (stableEl) stableEl.textContent = text.slice(0, k);
    if (tentativeEl) tentativeEl.textContent = text.slice(k);
  }

  function markPartialUnsubmitted(text, label = "预览 · 未提交") {
    const trimmed = String(text || S.asr.partialText || "").trim();
    if (!trimmed) return;
    let el = S.asr.partialEl;
    if (!el || !el.isConnected) {
      renderPartial(trimmed, trimmed.length);
      el = S.asr.partialEl;
    }
    if (!el) return;
    el.classList.add("cap-unsubmitted");
    el.dataset.unsubmitted = "1";
    let tag = el.querySelector(".cap-unsubmitted-tag");
    if (!tag) {
      tag = document.createElement("span");
      tag.className = "cap-unsubmitted-tag";
      el.appendChild(tag);
    }
    tag.textContent = label;
  }

  function clearPartial() {
    const el = S.asr.partialEl;
    if (el && el.parentNode) el.parentNode.removeChild(el);
    S.asr.partialEl = null;
    S.asr.partialText = "";
    S.asr.stableChars = 0;
  }

  function stopAllAudio() {
    S.queue.length = 0;
    if (S.currentAudio) {
      try { S.currentAudio.pause(); } catch (e) { /* noop */ }
      S.currentAudio = null;
    }
    S.playing = false;
    try { if (window.speechSynthesis) speechSynthesis.cancel(); } catch (e) { /* noop */ }
    $("wave").classList.remove("on");
  }

  function screen(name) {
    if (document.body.dataset.screen === "review" && name !== "review") teardownReviewCapture();
    if (name !== "call") {
      const fb = $("answer-feedback");
      if (fb) fb.hidden = true;
      stopAllAudio();
      // Leaving the call is the single teardown point: no hot mic, no open ASR
      // socket, no capture timers survive a screen change.
      releaseCaptureAndMic();
    }
    document.body.dataset.screen = name;
    document.querySelectorAll(".screen").forEach((s) => s.classList.remove("active"));
    const target = $("screen-" + name);
    if (target) target.classList.add("active");
  }

  function syncEndedFeedbackLink() {
    const link = $("ended-feedback-link");
    if (!link) return;
    link.href = S.sessionId
      ? `/feedback.html?from=ended&session=${encodeURIComponent(S.sessionId)}`
      : "/feedback.html?from=ended";
  }

  function endLocally(reason) {
    if (S.ended) return;
    S.ended = true;
    S.endReason = reason;
    S.disconnected = reason === "disconnected";
    S.connecting = false;
    S.prosody = null;
    S.finalizing = false;
    stopAllAudio();
    stopListening();
    releaseCaptureAndMic();
    if (S.timerId) { clearInterval(S.timerId); S.timerId = null; }
    if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
    screen("ended");
    const sec = S.startedAt ? Math.round((Date.now() - S.startedAt) / 1000) : 0;
    $("ended-meta").textContent = S.disconnected
      ? (S.sessionStarted ? "连接已断开；本场记录已保存，复盘未生成" : "连接已断开，本场未开始")
      : `通话时长 ${fmtClock(sec)}`;
    syncEndedFeedbackLink();
    if (!S.disconnected) ensureAutoReport();
  }

  function resetForNewSession() {
    // A late close from the previous interview must not surface as a false
    // "disconnected" error after the user starts another round.
    const oldWs = S.ws;
    S.ws = null;
    if (oldWs) { try { oldWs.close(); } catch (e) { /* noop */ } }
    stopAllAudio();
    releaseCaptureAndMic();
    S.ended = false;
    S.disconnected = false;
    S.connecting = false;
    S.sessionStarted = false;
    S.currentQuestion = null;
    S.questionTags = [];
    S.pendingClarification = false;
    S.clarificationUsed = false;
    if ($("btn-clarify")) { $("btn-clarify").disabled = false; $("btn-clarify").textContent = "先问一下"; $("btn-clarify").classList.remove("active"); }
      if ($("clarify-hint")) $("clarify-hint").hidden = false;
    const fb = $("answer-feedback");
    if (fb) fb.hidden = true;
    S.awaiting = null;
    S.listening = false;
    S.startedAt = 0;
    S.suppressCloseError = false;
    S.prosody = null;
    S.finalizing = false;
    S.forceInterrupting = false;
    S.canBargeIn = false;
    S.allowBargeIn = bargeInAllowed();
    S.reportAutoRequested = false;
    S.agentEndedAt = 0;
    S.endSilenceMs = +$("f-endsilence").value || S.endSilenceMs;
    S.asr.blocked = false;
    S.asr.lastError = "";
    S.asr.pending = false;
    S.asr.reconnectCount = 0;
    stopOnlineRecognition(200);
    S.asr.speech.finalText = "";
    S.asr.speech.interimText = "";
    if (S.timerId) { clearInterval(S.timerId); S.timerId = null; }
    if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
    clearPartial();
    clearAsrNotice();
    setAsrStatus("");
    showTextFallback(false);
    $("btn-finish").disabled = true;
    $("call-timer").textContent = "00:00";
    $("captions").innerHTML = "";
  }

  function pauseForFeedback() {
    if (S.feedbackPaused || !S.sessionStarted || S.ended) return;
    const q = S.currentQuestion;
    S.feedbackQuestion = q ? { index: q.index, text: q.text } : null;
    S.feedbackPaused = true;
    stopListening();
    resetCapture();
    try { stopOnlineRecognition(300); } catch (e) { /* noop */ }
    const paused = $("fb-paused");
    if (paused) paused.hidden = false;
    $("btn-finish").disabled = true;
    setAsrStatus("反馈输入中，面试已暂停", "notice");
  }

  function resumeAfterFeedback() {
    const paused = $("fb-paused");
    if (paused) paused.hidden = true;
    const panel = $("fb-other");
    if (panel) panel.hidden = true;
    S.feedbackPaused = false;
    setAsrStatus("");
    if (S.sessionStarted && !S.ended && !S.playing && !S.muted && S.awaiting) {
      startListening(true);
    }
  }

  function renderAnswerFeedback() {
    const box = $("answer-feedback");
    if (!box) return;
    if (S.recordMode) { box.hidden = true; return; }
    const q = S.currentQuestion;
    const active = !!(S.sessionStarted && !S.ended && q && q.text);
    box.hidden = !active;
    if (!active) return;
    box.querySelectorAll(".fb-tag").forEach((btn) => {
      btn.classList.toggle("on", S.questionTags.includes(btn.dataset.tag));
    });
    const other = $("fb-other");
    if (other) other.hidden = !S.questionTags.includes("other");
  }

  async function loadQuestionFeedback() {
    const q = S.currentQuestion;
    if (!S.sessionId || !q) return;
    try {
      const data = await (await fetch(
        `/api/feedback/question?session_id=${encodeURIComponent(S.sessionId)}&question_index=${encodeURIComponent(q.index)}`
      )).json();
      if (S.currentQuestion !== q) return;
      S.questionTags = Array.isArray(data.tags) ? data.tags : [];
      renderAnswerFeedback();
    } catch (e) { /* feedback is optional */ }
  }

  async function toggleQuestionFeedback(tag) {
    const q = S.currentQuestion;
    if (!S.sessionId || !q || !q.text) return;
    try {
      const data = await (await fetch("/api/feedback/question", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: S.sessionId,
          question_index: q.index,
          question_text: q.text,
          tag,
        }),
      })).json();
      if (!data.ok) {
        toast(data.message || "反馈保存失败");
        return;
      }
      S.questionTags = Array.isArray(data.tags) ? data.tags : [];
      renderAnswerFeedback();
    } catch (e) {
      toast("反馈保存失败");
    }
  }

  function addCaption(who, text) {
    if (!S.captions) return;
    const box = $("captions");
    const el = document.createElement("div");
    el.className = "cap yf-cap" + (who === "me" ? " me" : "");
    const label = document.createElement("span");
    label.className = "who yf-who";
    label.textContent = who === "me" ? "我" : "面试官";
    el.appendChild(label);
    el.appendChild(document.createTextNode(text));
    box.appendChild(el);
    while (box.children.length > 4) box.removeChild(box.firstChild);
  }

  // S2: the interruption is a first-class visual state, not an ASR status line.
  function setCutState(on, autoHideMs) {
    const box = $("call-cut");
    if (!box) return;
    box.hidden = !on;
    if (S.cutTimer) { clearTimeout(S.cutTimer); S.cutTimer = null; }
    if (on && autoHideMs) {
      S.cutTimer = setTimeout(() => { box.hidden = true; S.cutTimer = null; }, autoHideMs);
    }
  }

  function fmtClock(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  // ------------------------------------------------------- prosody (voice)
  function newProsody() {
    return {
      active: true,
      rms: [],
      f0: [],
      pauses: [],
      speechMs: 0,
      lastVoiceAt: 0,
      lastSampleAt: 0,
      silenceStart: 0,
      firstSpeechAt: 0,
      latencyMs: null,
    };
  }

  function estimateF0(buf, sampleRate) {
    const n = buf.length;
    let rms = 0;
    for (let i = 0; i < n; i++) rms += buf[i] * buf[i];
    rms = Math.sqrt(rms / n);
    if (rms < 0.012) return null;
    let mean = 0;
    for (let i = 0; i < n; i++) mean += buf[i];
    mean /= n;
    const minLag = Math.floor(sampleRate / 400);
    const maxLag = Math.floor(sampleRate / 60);
    let bestLag = -1;
    let best = 0;
    for (let lag = minLag; lag <= maxLag; lag++) {
      let corr = 0;
      let n1 = 0;
      let n2 = 0;
      for (let i = 0; i < n - lag; i += 2) {
        const a = buf[i] - mean;
        const b = buf[i + lag] - mean;
        corr += a * b;
        n1 += a * a;
        n2 += b * b;
      }
      const c = corr / Math.sqrt(n1 * n2 + 1e-9);
      if (c > best) { best = c; bestLag = lag; }
    }
    if (bestLag < 0 || best < 0.45) return null;
    return sampleRate / bestLag;
  }

  function mean(arr) {
    if (!arr.length) return 0;
    return arr.reduce((a, b) => a + b, 0) / arr.length;
  }

  function stdev(arr) {
    if (arr.length < 2) return 0;
    const m = mean(arr);
    return Math.sqrt(arr.reduce((a, b) => a + (b - m) * (b - m), 0) / arr.length);
  }

  function percentile(arr, p) {
    if (!arr.length) return 0;
    const sorted = [...arr].sort((a, b) => a - b);
    return sorted[Math.min(sorted.length - 1, Math.max(0, Math.floor(p * (sorted.length - 1))))];
  }

  function finalizeProsody() {
    const p = S.prosody;
    if (!p || !p.active) return null;
    p.active = false;
    // Pauses are acoustic only: a gap followed by resumed speech. Filler words,
    // punctuation and transcript length never reach this function.
    const pauses = p.pauses.filter((x) => x >= VAD_PAUSE_MIN_MS);
    const f0 = p.f0.filter((x) => x > 60 && x < 400);
    const st = f0.map((x) => 12 * Math.log2(x / 100));
    const rmsMean = mean(p.rms);
    const captureMs = S.capture.startedAt && S.capture.stoppedAt
      ? Math.max(0, Math.round(S.capture.stoppedAt - S.capture.startedAt))
      : Math.max(0, Math.round(performance.now() - (S.answerStartedAt || performance.now())));
    return {
      speech_ms: Math.round(p.speechMs),
      pause_count: pauses.length,
      long_pause_count: pauses.filter((x) => x >= 1000).length,
      longest_pause_ms: pauses.length ? Math.max(...pauses) : 0,
      rms_mean: Math.round(rmsMean * 1000) / 1000,
      rms_cv: rmsMean > 0 ? Math.round((stdev(p.rms) / rmsMean) * 100) / 100 : 0,
      f0_mean_hz: f0.length ? Math.round(mean(f0)) : 0,
      f0_std_st: st.length ? Math.round(stdev(st) * 100) / 100 : 0,
      f0_range_st: st.length >= 4 ? Math.round((percentile(st, 0.95) - percentile(st, 0.05)) * 100) / 100 : 0,
      latency_ms: p.latencyMs,
      // Additive provenance for T04: these three keys label where the pause
      // numbers came from without changing any existing key.
      pause_source: "vad",
      answer_duration_ms: captureMs,
      asr_latency_ms: null,
    };
  }

  // Very small, transparent heuristic: turn acoustic features into a tone hint.
  // It is only used to help the interviewer react; it is never treated as a verdict.
  function classifyTone(m) {
    if (!m || !m.speech_ms || m.speech_ms < 1200) return null;
    const speed = m.speed_cpm || 0;
    const longPauses = m.long_pause_count || 0;
    const f0 = m.f0_std_st || 0;
    const cv = m.rms_cv || 0;
    let label = "平稳";
    let confidence = 0.5;
    if (longPauses >= 2 && speed && speed < 190) {
      label = "犹豫";
      confidence = Math.min(0.9, 0.55 + longPauses * 0.07);
    } else if ((f0 >= 3 && speed >= 220) || (cv >= 0.55 && speed >= 240)) {
      label = "紧张";
      confidence = Math.min(0.85, 0.55 + Math.max(0, f0 - 2) * 0.1);
    } else if (speed >= 280) {
      label = "急促";
      confidence = 0.62;
    } else if (f0 > 0 && f0 <= 1.2 && cv <= 0.18) {
      label = "平淡";
      confidence = 0.6;
    } else if (f0 >= 1.8 && f0 <= 3.5 && cv >= 0.18 && cv <= 0.5 && speed >= 170 && speed <= 260) {
      label = "自信";
      confidence = 0.65;
    }
    return {
      label,
      confidence: Math.round(confidence * 100) / 100,
      features: { speed_cpm: speed, long_pauses: longPauses, f0_std_st: f0, rms_cv: cv },
    };
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  const FALLBACK_VOICES = {
    yunyang: "云扬 · 男声（沉稳）",
    yunxi: "云希 · 男声（年轻）",
    yunjian: "云健 · 男声（有力）",
    xiaoxiao: "晓晓 · 女声（温和）",
    xiaoyi: "晓伊 · 女声（干练）",
  };
  const FALLBACK_MODELS = ["deepseek-flash", "deepseek-v4-pro"];

  async function fetchJSON(url, opts) {
    const resp = await fetch(url, opts);
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    return resp.json();
  }

  // ------------------------------------------------------------- settings
  async function loadSettings() {
    try {
      S.settings = await fetchJSON("/api/settings");
      renderSettings();
      updateReady();
      return true;
    } catch (e) {
      // IMPORTANT: do not replace loaded settings with an empty object —
      // that made a transient server restart look like "配置被清除了".
      return false;
    }
  }

  function renderSettings() {
    const s = S.settings;
    const badge = $("llm-badge");
    if (s.llm.has_key) {
      badge.textContent = "已配置";
      badge.classList.remove("off");
    } else {
      badge.textContent = "未配置";
      badge.classList.add("off");
    }

    const sel = $("set-provider");
    sel.innerHTML = "";
    Object.entries(s.providers || {}).forEach(([key, p]) => {
      const o = document.createElement("option");
      o.value = key;
      o.textContent = p.label || key;
      sel.appendChild(o);
    });
    sel.value = s.llm.provider || "deepseek";
    $("set-base").value = s.llm.base_url || "";
    renderModelOptions(sel.value, s.llm.model || "", S.modelCatalog[sel.value] || []);
    $("set-key").value = "";
    if (s.llm.key_decrypt_failed) {
      $("set-key-hint").textContent = "Key 无法解密，请重新填写";
    } else {
      $("set-key-hint").textContent = s.llm.has_key ? `已保存 ${s.llm.key_hint}` : "必填";
    }
    $("set-test-result").textContent = "";
    if ($("set-refine-answers")) $("set-refine-answers").checked = !(S.settings && S.settings.refine_answers === false);
    if ($("set-opening-variation")) $("set-opening-variation").checked = !(S.settings && S.settings.opening_variation === false);
    if ($("set-improvement")) $("set-improvement").checked = !!(S.settings && S.settings.telemetry && S.settings.telemetry.enabled);

    const voice = $("f-voice");
    const voices = (s.voices && Object.keys(s.voices).length) ? s.voices : FALLBACK_VOICES;
    voice.innerHTML = "";
    Object.entries(voices).forEach(([k, label]) => {
      const o = document.createElement("option");
      o.value = k;
      o.textContent = label;
      voice.appendChild(o);
    });
    voice.value = localStorage.getItem("youpu_voice") || localStorage.getItem("mi_voice") || s.tts.voice || "yunyang";

    const sys = $("sys-llm");
    if (sys) sys.innerHTML = s.llm.has_key ? "模型：<b>已配置</b>" : "模型：<b class='off'>未配置</b>";
    syncKeyGuide();
  }

  function syncKeyGuide() {
    const callout = $("key-guide-callout");
    const fallback = $("key-guide-fallback");
    if (!callout || !fallback) return;
    const hasKey = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
    if (hasKey) {
      callout.hidden = true;
      fallback.hidden = false;
    } else if (S.guideDismissed) {
      callout.hidden = true;
      fallback.hidden = false;
    } else {
      callout.hidden = false;
      fallback.hidden = true;
    }
  }

  function providerModelPresets(provider) {
    const mapping = (S.settings && S.settings.provider_models) || {};
    if (Array.isArray(mapping[provider])) return mapping[provider].slice();
    // Backward-compatible fallback for an older server payload: only expose
    // the models that belong to the selected provider, never a mixed list.
    const all = (S.settings && S.settings.model_suggestions) || [];
    if (provider === "deepseek") return all.filter((m) => String(m).startsWith("deepseek"));
    if (provider === "openai") return all.filter((m) => String(m).startsWith("gpt"));
    return [];
  }

  function selectedModelValue() {
    const sel = $("set-model");
    if (!sel) return "";
    if (sel.value === "__custom__") return ($("set-model-custom").value || "").trim();
    return sel.value || "";
  }

  function renderModelOptions(provider, selected, extraModels = []) {
    const sel = $("set-model");
    const custom = $("set-model-custom");
    if (!sel || !custom) return;
    const presets = providerModelPresets(provider);
    const discovered = Array.isArray(extraModels) ? extraModels : (S.modelCatalog[provider] || []);
    const models = [];
    [...presets, ...discovered].forEach((name) => {
      const value = String(name || "").trim();
      if (value && !models.includes(value)) models.push(value);
    });
    let wanted = String(selected || "").trim();
    if (!wanted) wanted = models[0] || "";
    const isCustom = !!wanted && !models.includes(wanted);
    sel.innerHTML = "";
    models.forEach((name) => {
      const o = document.createElement("option");
      o.value = name;
      o.textContent = name;
      sel.appendChild(o);
    });
    const customOption = document.createElement("option");
    customOption.value = "__custom__";
    customOption.textContent = "自定义模型名…";
    sel.appendChild(customOption);
    if (isCustom || !models.length) {
      sel.value = "__custom__";
      custom.hidden = false;
      custom.value = wanted;
    } else {
      sel.value = wanted;
      custom.hidden = true;
      custom.value = "";
    }
  }

  async function saveSettings() {
    const key = $("set-key").value.trim();
    if (key && (!/^[\x21-\x7e]+$/.test(key) || key.length < 16)) {
      $("set-test-result").textContent = "Key 格式不对：不要包含中文/空格，且要复制完整";
      return;
    }
    const payload = {
      llm: {
        provider: $("set-provider").value,
        base_url: $("set-base").value.trim(),
        model: selectedModelValue(),
      },
      tts: { voice: $("f-voice").value },
    };
    if (key) payload.llm.api_key = key;
    const improvement = !!($("set-improvement") && $("set-improvement").checked);
    payload.telemetry = { enabled: improvement, decided: true };
    payload.calibration = { upload: improvement };
    payload.feedback_upload = { enabled: improvement, interval_days: 7 };
    payload.opening_variation = !!($("set-opening-variation") && $("set-opening-variation").checked);
    payload.refine_answers = !!($("set-refine-answers") && $("set-refine-answers").checked);
    try {
      const resp = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        $("set-test-result").textContent = data.message || "保存失败";
        return;
      }
      const hadKey = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
      S.settings = data;
      if (!hadKey && data.llm && data.llm.has_key) trackEvent("key_configured", {});
      renderSettings();
      updateReady();
      $("set-test-result").textContent = "已保存";
      toast("已保存");
      schedulePrewarm(600);
    } catch (e) {
      $("set-test-result").textContent = "保存失败";
    }
  }

  async function testLLM() {
    const key = $("set-key").value.trim();
    if (key && (!/^[\x21-\x7e]+$/.test(key) || key.length < 16)) {
      $("set-test-result").textContent = "Key 格式不对：不要包含中文/空格";
      return;
    }
    $("set-test-result").textContent = "测试中…";
    const payload = {
      llm: {
        provider: $("set-provider").value,
        base_url: $("set-base").value.trim(),
        model: selectedModelValue(),
      },
    };
    if (key) payload.llm.api_key = key;
    try {
      const data = await (await fetch("/api/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })).json();
      if (Array.isArray(data.models) && data.models.length) {
        S.modelCatalog[$("set-provider").value] = data.models.slice();
        renderModelOptions(
          $("set-provider").value,
          data.model_used || selectedModelValue(),
          data.models
        );
      }
      $("set-test-result").textContent = data.message;
      if (!data.ok) {
        if (data.models_error && !(data.models || []).length) {
          $("set-test-result").textContent += "（未获取到模型列表，使用当前厂商预设模型）";
        }
        return;
      }
      if (key) {
        // 测试通过顺手保存，省一步
        await saveSettings();
        $("set-test-result").textContent = "连接成功，已保存";
      }
    } catch (e) {
      $("set-test-result").textContent = "测试失败";
    }
  }

  // -------------------------------------------------------------- profile
  // D-21/D-31: optional target baseline. Empty values are sent as null/"" and
  // must never block the start button — T04 falls back to difficulty 3.
  function readTarget() {
    const city = $("f-city") ? $("f-city").value.trim() : "";
    const yearsRaw = $("f-years") ? $("f-years").value.trim() : "";
    const salaryRaw = $("f-salary") ? $("f-salary").value.trim() : "";
    const years = yearsRaw === "" ? null : Number(yearsRaw);
    const salaryK = salaryRaw === "" ? null : Number(salaryRaw);
    return {
      city: city || "",
      years: Number.isFinite(years) ? years : null,
      salary_k: Number.isFinite(salaryK) ? salaryK : null,
    };
  }

  function applyTarget(target) {
    if (!target || typeof target !== "object") return;
    if ($("f-city") && target.city != null) $("f-city").value = String(target.city);
    if ($("f-years") && target.years != null) $("f-years").value = String(target.years);
    if ($("f-salary") && target.salary_k != null) $("f-salary").value = String(target.salary_k);
  }

  function readForm() {
    return {
      role: $("f-role").value.trim(),
      background: $("f-background").value.trim(),
      jd: $("f-jd").value.trim(),
      end_silence_ms: +$("f-endsilence").value,
      params: {
        interrupt_probability: +$("p-interrupt").value / 100,
        harshness: +$("p-harsh").value,
        stress_test_probability: +$("p-stress").value / 100,
        event_frequency: +$("p-event").value / 100,
        silence_probability: 0.15,
        target: readTarget(),
      },
      voice: $("f-voice").value,
    };
  }

  function syncSetupDetails(initial = false) {
    const details = $("setup-details");
    const summary = $("setup-summary-text");
    if (!details || !summary) return;
    const f = readForm();
    const preset = document.querySelector(".preset.on");
    summary.textContent = [
      f.role || "未填写岗位",
      preset ? preset.textContent.trim() : "标准",
    ].join(" · ");
    if (initial) details.open = !(f.role && f.background.length >= 10 && f.jd.length >= 10);
  }

  function applyProfile(p) {
    if (!p) return;
    if (p.role) $("f-role").value = p.role;
    if (p.background) $("f-background").value = p.background;
    if (p.jd) $("f-jd").value = p.jd;
    if (p.city && $("f-city")) $("f-city").value = p.city;
    if (p.salary != null && $("f-salary")) $("f-salary").value = p.salary;
    if (p.years != null && $("f-years")) $("f-years").value = p.years;
    if (p.end_silence_ms) {
      $("f-endsilence").value = String(p.end_silence_ms);
      S.endSilenceMs = +p.end_silence_ms || S.endSilenceMs;
      const sec = S.endSilenceMs / 1000;
      if ($("v-endsilence")) $("v-endsilence").textContent = `${Number.isInteger(sec) ? sec : sec.toFixed(1)} 秒`;
    }
    if (p.params) {
      const q = p.params;
      if (q.interrupt_probability != null) $("p-interrupt").value = Math.round(q.interrupt_probability * 100);
      if (q.harshness != null) $("p-harsh").value = q.harshness;
      if (q.stress_test_probability != null) $("p-stress").value = Math.round(q.stress_test_probability * 100);
      if (q.event_frequency != null) $("p-event").value = Math.round(q.event_frequency * 100);
      applyTarget(q.target);
    }
    if (p.voice) $("f-voice").value = p.voice;
    syncSetupDetails(true);
    renderBrief();
    renderFirstRunCheck();
  }

  function saveProfile() {
    // Never write while the initial load failed / hasn't happened: this is how
    // an empty form could overwrite a real saved profile.
    if (!S.booted) return;
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(() => {
      fetch("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readForm()),
      }).catch(() => {});
      schedulePrewarm();
    }, 500);
  }

  function onbValue(id) { return $(id) ? $(id).value.trim() : ""; }

  function showOnbStep(step) {
    S.onboardingStep = Math.max(1, Math.min(3, step));
    document.querySelectorAll(".onb-step").forEach((el) => {
      el.hidden = Number(el.dataset.onbStep) !== S.onboardingStep;
    });
    const back = $("onb-back");
    const next = $("onb-next");
    const finish = $("onb-finish");
    if (back) back.hidden = S.onboardingStep <= 1;
    if (next) next.hidden = S.onboardingStep >= 3;
    if (finish) finish.hidden = S.onboardingStep < 3;
    if (S.onboardingStep === 3) renderOnbReview();
    const status = $("onb-status");
    if (status) status.textContent = "";
  }

  function renderOnbReview() {
    const box = $("onb-review");
    if (!box) return;
    const hasKey = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
    const role = onbValue("onb-role") || "未填写岗位";
    const city = onbValue("onb-city");
    box.innerHTML = `<b>${escapeHtml(role)}</b>${city ? " · " + escapeHtml(city) : ""}<br>` +
      `模型：${hasKey ? "已配置 Key" : "需要填写 Key"}<br>` +
      "完成后可以在首页或设置里随时修改。";
  }

  function fillOnbFromProfile(p) {
    if (!p) return;
    if (p.role) $("onb-role").value = p.role;
    if (p.city) $("onb-city").value = p.city;
    if (p.salary != null) $("onb-salary").value = p.salary;
    if (p.background) $("onb-background").value = p.background;
    if (p.jd) $("onb-jd").value = p.jd;
  }

  function maybeShowOnboarding(profile) {
    if (location.hash === "#preview-call" || location.hash === "#preview-report") return false;
    if (new URLSearchParams(location.search).has("skip-onboarding")) return false;
    const p = profile || {};
    const core = p.role && p.background && p.jd;
    if (p.onboarding_completed || p.onboarding_skipped || core) return false;
    fillOnbFromProfile(p);
    screen("onboarding");
    showOnbStep(1);
    return true;
  }

  function validateOnbStep(step) {
    const status = $("onb-status");
    const set = (msg) => { if (status) status.textContent = msg; };
    if (step === 1) {
      if (!onbValue("onb-role")) { set("先填写目标岗位。"); $("onb-role").focus(); return false; }
    }
    if (step === 2) {
      if (onbValue("onb-background").length < 10) { set("个人背景至少 10 个字。"); $("onb-background").focus(); return false; }
      if (onbValue("onb-jd").length < 10) { set("岗位描述至少 10 个字。"); $("onb-jd").focus(); return false; }
    }
    if (step === 3) {
      const hasKey = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
      if (!hasKey && !onbValue("onb-key")) { set("填写 API Key 后才能完成。"); $("onb-key").focus(); return false; }
    }
    return true;
  }

  function copyOnbToSetup() {
    const pairs = [["onb-role", "f-role"], ["onb-city", "f-city"], ["onb-salary", "f-salary"], ["onb-background", "f-background"], ["onb-jd", "f-jd"]];
    pairs.forEach(([from, to]) => { if ($(from) && $(to)) $(to).value = $(from).value; });
  }

  async function saveOnbProfile(extra) {
    copyOnbToSetup();
    const payload = Object.assign(readForm(), extra || {});
    const resp = await fetch("/api/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.message || "资料保存失败");
    S.profile = data.profile || payload;
    return data.profile || payload;
  }

  async function finishOnboarding() {
    if (!validateOnbStep(3)) return;
    const status = $("onb-status");
    const finish = $("onb-finish");
    const key = onbValue("onb-key");
    const hasKey = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
    finish.disabled = true;
    finish.textContent = "保存中…";
    try {
      if (!hasKey || key) {
        const llm = (S.settings && S.settings.llm) || {};
        const payload = { llm: { provider: llm.provider || "deepseek", base_url: llm.base_url || "", model: llm.model || "deepseek-flash" }, tts: { voice: $("f-voice") ? $("f-voice").value : "" } };
        if (key) payload.llm.api_key = key;
        const sr = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const sd = await sr.json();
        if (!sr.ok || (sd.llm && sd.llm.has_key === false)) throw new Error(sd.message || "API Key 保存失败");
        S.settings = sd;
      }
      await saveOnbProfile({ onboarding_completed: true, onboarding_skipped: false });
      S.userDirty = false;
      trackEvent("onboarding_complete", {});
      setFirstRunPending(true);
      screen("setup");
      updateReady();
      toast("资料已保存，可以直接开始第一场；题库校准可稍后在首页进入。");
    } catch (e) {
      if (status) status.textContent = e.message || "保存失败，请重试";
    } finally {
      finish.disabled = false;
      finish.textContent = "完成，开始第一场";
    }
  }

  async function skipOnboarding() {
    const status = $("onb-status");
    if (status) status.textContent = "";
    try {
      await saveOnbProfile({ onboarding_completed: false, onboarding_skipped: true });
      S.userDirty = false;
      setFirstRunPending(true);
      screen("setup");
      updateReady();
      toast("已跳过。稍后可自行在设置内填写。");
    } catch (e) {
      if (status) status.textContent = e.message || "暂时无法跳过，请重试";
    }
  }

  function renderCalTags() {
    document.querySelectorAll(".cal-tag").forEach((btn) => {
      btn.classList.toggle("on", S.calibration.tags.includes(btn.dataset.calTag));
    });
  }

  function showCalibrationIntro() {
    $("cal-intro").hidden = false;
    $("cal-question").hidden = true;
    $("cal-done").hidden = true;
    S.calibration = { runId: 0, index: 0, question: "", tags: [], total: 10, busy: false, realQuestions: [] };
    S.calibration.tags = [];
    if ($("cal-real-text")) $("cal-real-text").value = "";
    if ($("cal-real-list")) $("cal-real-list").innerHTML = "";
    document.querySelectorAll(".cal-tag").forEach((b) => b.classList.remove("on"));
    if ($("cal-note")) $("cal-note").value = "";
    if ($("cal-status")) $("cal-status").textContent = "";
  }

  function openCalibration() {
    const f = readForm();
    if (!f.role || f.background.length < 10 || f.jd.length < 10) {
      toast("先补全岗位、背景和 JD，再做题库校准");
      return;
    }
    screen("calibration");
    showCalibrationIntro();
  }

  async function startCalibration() {
    if (S.calibration.busy) return;
    const f = readForm();
    if (!f.role || f.background.length < 10 || f.jd.length < 10) {
      toast("先补全岗位、背景和 JD");
      return;
    }
    S.calibration.busy = true;
    const btn = $("cal-start");
    btn.disabled = true;
    btn.textContent = "正在生成…";
    try {
      const resp = await fetch("/api/calibration/start", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: f.role, background: f.background, jd: f.jd }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.message || "校准启动失败");
      S.calibration.runId = data.run_id;
      S.calibration.total = data.total || 10;
      showCalibrationQuestion(data);
    } catch (e) {
      $("cal-status").textContent = e.message || "校准启动失败";
    } finally {
      S.calibration.busy = false;
      btn.disabled = false;
      btn.textContent = "开始校准";
    }
  }

  function showCalibrationQuestion(data) {
    $("cal-intro").hidden = true;
    $("cal-question").hidden = false;
    $("cal-done").hidden = true;
    S.calibration.index = data.index;
    S.calibration.question = data.question;
    S.calibration.tags = [];
    $("cal-progress-text").textContent = `第 ${data.index} / ${data.total} 题`;
    $("cal-qtext").textContent = data.question;
    $("cal-note").value = "";
    $("cal-status").textContent = "";
    $("cal-next").hidden = false;
    $("cal-next").textContent = "提交并生成下一题";
    $("cal-finish").hidden = data.index < 5;
    renderCalTags();
  }

  async function submitCalibration() {
    if (S.calibration.busy) return;
    if (!S.calibration.tags.length) { $("cal-status").textContent = "至少选一个标签"; return; }
    S.calibration.busy = true;
    $("cal-next").disabled = true;
    $("cal-finish").disabled = true;
    $("cal-status").textContent = "正在生成下一题…";
    try {
      const resp = await fetch("/api/calibration/evaluate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          run_id: S.calibration.runId, index: S.calibration.index,
          question: S.calibration.question, tags: S.calibration.tags,
          note: $("cal-note").value.trim(),
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.message || "评价保存失败");
      if (data.done) await finishCalibration(false);
      else showCalibrationQuestion(data);
    } catch (e) {
      $("cal-status").textContent = e.message || "评价保存失败";
    } finally {
      S.calibration.busy = false;
      $("cal-next").disabled = false;
      $("cal-finish").disabled = false;
    }
  }

  async function finishCalibration(showIntro = true) {
    if (!S.calibration.runId) { if (showIntro) showCalibrationIntro(); return; }
    try {
      const resp = await fetch("/api/calibration/finish", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: S.calibration.runId, real_questions: S.calibration.realQuestions }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.message || "结束失败");
      $("cal-intro").hidden = true;
      $("cal-question").hidden = true;
      $("cal-done").hidden = false;
      await uploadCalibration(data.upload || {});
    } catch (e) {
      $("cal-status").textContent = e.message || "结束失败";
    }
  }

  async function uploadCalibration(upload) {
    if (!upload || !upload.enabled || !Array.isArray(upload.items) || !upload.items.length) return;
    try {
      const cfg = await (await fetch("/api/feedback/config")).json();
      if (!cfg || !cfg.ok || !cfg.access_key) return;
      const body = {
        access_key: cfg.access_key,
        subject: "小场面题库校准记录",
        from_name: "小场面",
        message: JSON.stringify({
          role: upload.role || "",
          summary: "",
          items: upload.items.map((it) => ({
            question: sanitizeUploadText(it.question),
            tags: it.tags,
            note: sanitizeUploadText(it.note || ""),
          })),
          real_questions: (upload.real_questions || []).map((it) => ({
            text: sanitizeUploadText(it.text),
            recency: it.recency || "unknown",
            review_status: "pending",
          })),
        }),
      };
      await fetch("https://api.web3forms.com/submit", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      });
    } catch (e) { /* local record is already saved */ }
  }

  function versionNewer(latest, current) {
    const a = String(latest || "").replace(/^v/i, "").split(".").map((x) => parseInt(x, 10) || 0);
    const b = String(current || "").replace(/^v/i, "").split(".").map((x) => parseInt(x, 10) || 0);
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      if ((a[i] || 0) > (b[i] || 0)) return true;
      if ((a[i] || 0) < (b[i] || 0)) return false;
    }
    return false;
  }

  async function checkForUpdate() {
    if (!UPDATE_MANIFEST_URL || /YOUR_GITHUB|YOUR_REPO/.test(UPDATE_MANIFEST_URL)) return;
    const today = new Date().toISOString().slice(0, 10);
    if (localStorage.getItem(UPDATE_CHECK_KEY) === today) return;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 8000);
    try {
      const resp = await fetch(UPDATE_MANIFEST_URL, { cache: "no-store", signal: ctrl.signal });
      if (!resp.ok) return;
      localStorage.setItem(UPDATE_CHECK_KEY, today);
      const data = await resp.json();
      const latest = String(data.version || "").replace(/^v/i, "");
      if (!latest || !versionNewer(latest, APP_VERSION)) return;
      if (localStorage.getItem(UPDATE_DISMISS_KEY) === latest) return;
      const url = (data.downloads && (data.downloads.portable || data.downloads.github || data.downloads.mirror)) || "";
      if (!url) return;
      $("update-title").textContent = `发现新版本 v${latest}`;
      $("update-notes").textContent = String(data.notes || "").slice(0, 120);
      $("update-link").href = url;
      $("update-link").dataset.version = latest;
      $("update-banner").hidden = false;
    } catch (e) { /* update check never blocks the app */ }
    finally { clearTimeout(timer); }
  }

  function trackEvent(name, props) {
    if (!S.settings || !S.settings.telemetry || !S.settings.telemetry.enabled) return;
    try {
      fetch("/api/telemetry/event", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, props: props || {} }) }).then(() => setTimeout(flushTelemetry, 2500)).catch(() => {});
    } catch (e) { /* telemetry must never affect the app */ }
  }

  function showTelemetryConsent() {
    if (!S.settings || !S.settings.telemetry || S.settings.telemetry.decided) return;
    if (new URLSearchParams(location.search).has("ui-test")) return;
    const box = $("telemetry-consent");
    if (box) box.hidden = false;
  }

  async function answerTelemetry(allow) {
    const box = $("telemetry-consent");
    if (box) box.hidden = true;
    try {
      await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        telemetry: { enabled: !!allow, decided: true },
        calibration: { upload: !!allow },
        feedback_upload: { enabled: !!allow, interval_days: 7 },
      }) });
      if (S.settings) {
        S.settings.telemetry = { enabled: !!allow, decided: true };
        S.settings.calibration = { upload: !!allow };
        S.settings.feedback_upload = { enabled: !!allow, interval_days: 7 };
      }
      if ($("set-improvement")) $("set-improvement").checked = !!allow;
      if (allow) trackEvent("app_start", { version: APP_VERSION });
    } catch (e) { /* consent can be retried from settings */ }
  }

  function installId() {
    let id = localStorage.getItem(INSTALL_ID_KEY);
    if (!id) {
      id = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));
      localStorage.setItem(INSTALL_ID_KEY, id);
    }
    return id;
  }

  async function flushTelemetry() {
    if (!S.settings || !S.settings.telemetry || !S.settings.telemetry.enabled) return;
    if (!TELEMETRY_ENDPOINT || /YOUR_WORKER/.test(TELEMETRY_ENDPOINT)) return;
    if (S.telemetryFlushing) return;
    S.telemetryFlushing = true;
    try {
      const data = await (await fetch("/api/telemetry/pending")).json();
      if (!data.ok || !Array.isArray(data.events) || !data.events.length) return;
      const resp = await fetch(TELEMETRY_ENDPOINT, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        install_id: installId(), version: APP_VERSION, os: navigator.userAgent.slice(0, 160),
        events: data.events.map((e) => ({ name: e.name, props: JSON.parse(e.props || "{}"), at: e.created_at })),
      }) });
      if (!resp.ok) return;
      await fetch("/api/telemetry/ack", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids: data.events.map((e) => e.id) }) });
    } catch (e) { /* local queue remains */ }
    finally { S.telemetryFlushing = false; }
  }

  async function maybeRefreshOpening() {
    if (!S.settings || S.settings.opening_variation === false) return;
    try { await fetch("/api/opening/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ topics: [] }) }); } catch (e) { /* local templates remain */ }
  }

  async function maybeUploadFeedbackBatch() {
    try {
      const resp = await fetch("/api/feedback/batch");
      const data = await resp.json();
      if (!resp.ok || !data.ok || !data.due || !data.access_key || !Array.isArray(data.pending) || !data.pending.length) return;
      const ids = data.pending.map((e) => e.id);
      const text = data.pending.map((e) => sanitizeUploadText(e.text)).join("\n---\n").slice(0, 900);
      const body = {
        access_key: data.access_key, subject: "小场面 · 批量复盘反馈", from_name: "小场面",
        content: text, count: String(ids.length), interval_days: String(data.interval_days),
      };
      const sent = await fetch("https://api.web3forms.com/submit", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body),
      });
      const result = await sent.json().catch(() => null);
      if (sent.ok && result && (result.success === true || result.success === "true")) {
        await fetch("/api/feedback/batch/ack", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
      }
    } catch (e) { /* queue remains local */ }
  }

  function sanitizeUploadText(text) {
    return String(text || "")
      .replace(/1[3-9]\d{9}/g, "[手机号已脱敏]")
      .replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "[邮箱已脱敏]")
      .slice(0, 300);
  }

  function renderCalRealQuestions() {
    const list = $("cal-real-list");
    if (!list) return;
    list.innerHTML = "";
    S.calibration.realQuestions.forEach((item, i) => {
      const li = document.createElement("li");
      const labels = { week: "近 1 周", month: "近 1 个月", quarter: "近 3 个月", older: "更久以前", unknown: "时间未标" };
      li.textContent = `${item.text}（${labels[item.recency] || "时间未标"}）`;
      const remove = document.createElement("button");
      remove.type = "button"; remove.textContent = "移除"; remove.className = "yf-link";
      remove.onclick = () => { S.calibration.realQuestions.splice(i, 1); renderCalRealQuestions(); };
      li.appendChild(remove);
      list.appendChild(li);
    });
  }

  function addCalRealQuestion() {
    const text = ($("cal-real-text").value || "").trim();
    if (text.length < 6) { toast("真题至少写 6 个字"); return; }
    if (S.calibration.realQuestions.some((q) => q.text === text)) { toast("这道题已加入"); return; }
    if (S.calibration.realQuestions.length >= 10) { toast("最多加入 10 道真题"); return; }
    S.calibration.realQuestions.push({ text, recency: $("cal-real-recency").value || "unknown" });
    $("cal-real-text").value = "";
    renderCalRealQuestions();
    toast("已加入，本机保存；结束校准时会一并提交");
  }

  function schedulePrewarm(delay = 1800) {
    if (!S.booted) return;
    clearTimeout(S.prewarmTimer);
    S.prewarmTimer = setTimeout(() => {
      const f = readForm();
      if (!S.settings || !S.settings.llm || !S.settings.llm.has_key) return;
      if (!f.role || f.background.length < 10 || f.jd.length < 10) return;
      fetch("/api/prewarm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: f.role, background: f.background, jd: f.jd, voice: f.voice, harshness: f.params.harshness }),
      }).catch(() => {});
    }, delay);
  }

  function setBootUI(loading, failed) {
    const btn = $("btn-start");
    if (!btn) return;
    if (loading) {
      btn.disabled = true;
      $("start-hint").textContent = "正在加载本地配置…";
    } else if (failed) {
      btn.disabled = true;
      $("start-hint").textContent = "配置加载失败，自动重试中…";
    }
  }

  async function bootstrap() {
    setBootUI(true, false);
    let ok = false;
    for (let i = 0; i < 3; i++) {
      try {
        const data = await fetchJSON("/api/bootstrap");
        S.settings = data.settings;
        S.profile = data.profile || S.profile;
        renderSettings();
        if (!S.userDirty) applyProfile(data.profile || {});
        S.profileLoaded = true;
        ok = true;
        break;
      } catch (e) {
        await sleep(400);
      }
    }
    if (!ok) {
      // Fallback: older server (before /api/bootstrap) — try the two endpoints.
      const okSettings = await loadSettings();
      const okProfile = await loadProfile();
      ok = okSettings && okProfile;
    }
    if (!ok) {
      S.bootError = true;
      setBootUI(false, true);
      showError("配置加载失败：本地服务可能刚重启。你的配置仍在本地，正在自动重试…");
      scheduleBootRetry();
      return;
    }
    S.booted = true;
    S.bootError = false;
    hideError();
    updateReady();
    schedulePrewarm(1200);
    const av = $("app-version"); if (av) av.textContent = `v${APP_VERSION}`;
    checkForUpdate();
    loadReviewInvite();
    showTelemetryConsent();
    setTimeout(maybeUploadFeedbackBatch, 2500);
    setTimeout(flushTelemetry, 6000);
    setTimeout(maybeRefreshOpening, 90000);
  }

  function scheduleBootRetry() {
    clearTimeout(S.retryTimer);
    S.retryTimer = setTimeout(async () => {
      if (S.booted) return;
      const okSettings = await loadSettings();
      const okProfile = await loadProfile();
      if (okSettings && okProfile) {
        S.booted = true;
        S.bootError = false;
        hideError();
        updateReady();
        toast("配置已恢复");
      } else {
        scheduleBootRetry();
      }
    }, 2500);
  }

  async function loadProfile() {
    try {
      const data = await fetchJSON("/api/profile");
      const p = data.profile || {};
      S.profile = p;
      if (!S.userDirty) applyProfile(p);
      S.profileLoaded = true;
      return true;
    } catch (e) {
      return false;
    }
  }

  // ------------------------------------------------------------- readiness
  function micGateBypassed() {
    const q = new URLSearchParams(location.search);
    return q.has("ui-test") || q.has("skip-mic-gate");
  }

  function bargeInAllowed() {
    // Real interviews: never cut the interviewer off. Keep the probe available
    // only for automated voice tests.
    return new URLSearchParams(location.search).has("ui-test");
  }

  function setCheckState(name, text, done) {
    const label = $(`chk-${name}`);
    const dot = $(`chk-${name}-dot`);
    if (label) label.textContent = text;
    if (dot) dot.className = "yf-dot" + (done ? " ok" : "");
  }

  function firstRunPending() {
    try { return localStorage.getItem(FIRST_RUN_KEY) === "1"; } catch (e) { return false; }
  }

  function setFirstRunPending(on) {
    try { localStorage.setItem(FIRST_RUN_KEY, on ? "1" : "0"); } catch (e) { /* noop */ }
    document.body.classList.toggle("first-run-simple", !!on);
  }

  async function exportDiagnostics() {
    const status = $("diag-status");
    if (status) status.textContent = "正在生成…";
    try {
      const resp = await fetch("/api/diagnostics/export", { method: "POST" });
      if (!resp.ok) throw new Error("diagnostics failed");
      const blob = await resp.blob();
      const disposition = resp.headers.get("Content-Disposition") || "";
      const match = /filename="([^"]+)"/i.exec(disposition);
      const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..*$/, "").replace("T", "-");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = match && match[1] ? match[1] : `xiaochangmian-diagnostics-${APP_VERSION}-${stamp}.zip`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      if (status) status.textContent = "已导出，请把 zip 发给开发者";
    } catch (e) {
      if (status) status.textContent = "导出失败，请稍后重试";
    }
  }


  function renderFirstRunCheck() {
    const box = $("first-run-check");
    if (!box) return;
    if (!firstRunPending()) { box.hidden = true; document.body.classList.remove("first-run-simple"); return; }
    box.hidden = false;
    document.body.classList.add("first-run-simple");
    const f = readForm();
    const profileReady = !!(f.role && f.background.length >= 10 && f.jd.length >= 10);
    const keyReady = !!(S.settings && S.settings.llm && S.settings.llm.has_key);
    const micReady = !!S.micTestPassed;
    const item = (id, ready) => { const el = $(id); if (el) el.classList.toggle("ready", ready); };
    item("frc-profile", profileReady); item("frc-key", keyReady); item("frc-mic", micReady);
    const pf = $("frc-profile-btn"); if (pf) pf.textContent = profileReady ? "已填写" : "填写资料";
    const kf = $("frc-key-btn"); if (kf) kf.textContent = keyReady ? "已配置" : "去配置";
    const mf = $("frc-mic-btn"); if (mf) mf.textContent = micReady ? "已测试" : "测试麦克风";
    const note = $("frc-note");
    if (note) note.textContent = profileReady && keyReady ? "准备好了，点右下角「开始练习」。" : "先完成标红的项目，再开始。";
  }

  function updateReady() {
    if (!S.booted) {
      $("btn-start").disabled = true;
      return;
    }
    const f = readForm();
    const missing = [];
    if (!f.role) missing.push("目标岗位");
    if (f.background.length < 10) missing.push("背景（至少 10 个字）");
    if (f.jd.length < 10) missing.push("JD（至少 10 个字）");
    const hasKey = S.settings && S.settings.llm && S.settings.llm.has_key;
    if (!hasKey) missing.push("API Key");
    setCheckState("profile", missing.filter((m) => m !== "API Key").length ? "待填写" : "已填写", !missing.filter((m) => m !== "API Key").length);
    setCheckState("key", hasKey ? "已配置" : "待配置", !!hasKey);
    setCheckState("mic", S.micTestPassed ? "已测试" : "可选", true);

    $("v-interrupt").textContent = $("p-interrupt").value + "%";
    $("v-harsh").textContent = $("p-harsh").value + " / 5";
    $("v-stress").textContent = $("p-stress").value + "%";
    $("v-event").textContent = $("p-event").value + "%";

    const btn = $("btn-start");
    const llmCfg = (S.settings && S.settings.llm) || {};
    const canRecordAsr = !S.recordMode || /deepseek/i.test(String(llmCfg.base_url || "")) || llmCfg.provider === "deepseek";
    btn.disabled = missing.length > 0 || !canRecordAsr || (!S.recordMode && !S.asr.modelReady);
    if (missing.length) {
      $("start-hint").textContent = "请先补全：" + missing.join("、");
    } else if (!canRecordAsr) {
      $("start-hint").textContent = "语音转写目前仅支持 DeepSeek Key；请到设置切换模型。";
    } else if (!S.recordMode && !S.asr.modelReady) {
      $("start-hint").textContent = "语音识别暂未就绪，正在重连；也可点这里重试。";
    } else {
      $("start-hint").textContent = "";
    }
    renderBrief();
  }

  // ---------------------------------------------------------------- setup
  function moveMicGroupToCalibrationRow() {
    const slot = $("cal-mic-slot");
    const btn = $("btn-mic-test");
    const group = btn && btn.closest ? btn.closest(".yf-group") : null;
    if (slot && group) {
      const oldCol = group.parentElement;
      slot.appendChild(group);
      if (oldCol && oldCol.classList && oldCol.classList.contains("yf-settings-col") && oldCol.children.length === 0) {
        oldCol.remove();
      }
    }
  }

  function bindSetup() {
    // populate the voice list immediately so it is never empty, even if the
    // settings request fails during a server restart
    const voice = $("f-voice");
    if (!voice.options.length) {
      Object.entries(FALLBACK_VOICES).forEach(([k, label]) => {
        const o = document.createElement("option");
        o.value = k;
        o.textContent = label;
        voice.appendChild(o);
      });
    }
    const markDirty = () => { if (S.booted) S.userDirty = true; };
    ["f-role", "f-background", "f-jd", "f-city", "f-years", "f-salary"].forEach((id) => {
      if (!$(id)) return;
      $(id).addEventListener("input", () => {
        updateReady();
        markDirty();
        saveProfile();
      });
    });
    ["p-interrupt", "p-harsh", "p-stress", "p-event"].forEach((id) => {
      $(id).addEventListener("input", () => {
        if (S.booted) S.userDirty = true;
        updateReady();
      });
      $(id).addEventListener("change", () => saveProfile());
    });
    if (S.recordMode) {
      const hint = $("p-interrupt") && $("p-interrupt").closest(".yf-range")
        ? $("p-interrupt").closest(".yf-range").querySelector("small")
        : null;
      if (hint) hint.textContent = "录音模式暂不触发打断";
    }
    $("f-voice").addEventListener("change", () => {
      if (S.previewAudio) { try { S.previewAudio.pause(); } catch (e) { /* noop */ } S.previewAudio = null; }
      if ($("btn-preview")) { $("btn-preview").textContent = "试听"; $("btn-preview").disabled = false; }
      localStorage.setItem("youpu_voice", $("f-voice").value);
      fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tts: { voice: $("f-voice").value } }) }).catch(() => {});
      saveProfile();
    });
    if ($("f-mic")) {
      $("f-mic").addEventListener("change", () => {
        stopMicTest();
        S.micDeviceId = $("f-mic").value || "";
        localStorage.setItem(MIC_STORAGE_KEY, S.micDeviceId);
        const chosen = S.micDevices.find((d) => d.deviceId === S.micDeviceId);
        S.micLabel = chosen ? chosen.label : "";
        releaseMicOnly();
        updateMicHint();
      });
      $("btn-mic-test").addEventListener("click", () => { testMic().catch(() => {}); });
  const micHelpBtn = $("btn-mic-help");
  if (micHelpBtn) micHelpBtn.onclick = () => { const el = $("mic-help"); if (el) el.hidden = !el.hidden; };
  const openMicBtn = $("btn-open-mic-settings");
  if (openMicBtn) openMicBtn.onclick = async () => {
    try {
      const r = await fetch("/api/system/open-mic-settings", { method: "POST" });
      if (!r.ok) throw new Error();
      toast("已打开 Windows 麦克风设置；打开三个开关后回来点「测试」。");
    } catch (e) {
      toast("没能自动打开；请按下面文字手动设置。");
    }
  };
      refreshMicDevices(true).catch(() => {});
    }
    $("f-endsilence").addEventListener("input", () => {
      S.endSilenceMs = +$("f-endsilence").value;
      const sec = S.endSilenceMs / 1000;
      $("v-endsilence").textContent = `${Number.isInteger(sec) ? sec : sec.toFixed(1)} 秒`;
      if (S.booted) S.userDirty = true;
    });
    $("f-endsilence").addEventListener("change", () => {
      S.endSilenceMs = +$("f-endsilence").value;
      if (S.booted) S.userDirty = true;
      saveProfile();
    });
    S.endSilenceMs = +$("f-endsilence").value || 3500;
    $("v-endsilence").textContent = `${S.endSilenceMs / 1000} 秒`;
    updateReady();

    // Pressure presets (the values still flow into the same params object).
    const PRESETS = {
      gentle: { interrupt: 5, harsh: 2, stress: 5, event: 10 },
      standard: { interrupt: 15, harsh: 3, stress: 15, event: 25 },
      pressure: { interrupt: 40, harsh: 4, stress: 30, event: 30 },
    };
    const syncPresetUI = () => {
      const cur = {
        interrupt: +$("p-interrupt").value,
        harsh: +$("p-harsh").value,
        stress: +$("p-stress").value,
        event: +$("p-event").value,
      };
      let name = null;
      for (const [key, p] of Object.entries(PRESETS)) {
        if (p.interrupt === cur.interrupt && p.harsh === cur.harsh && p.stress === cur.stress && p.event === cur.event) { name = key; break; }
      }
      document.querySelectorAll(".yf-preset").forEach((b) => b.classList.toggle("on", b.dataset.preset === name));
    };
    document.querySelectorAll(".yf-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = PRESETS[btn.dataset.preset];
        if (!p) return;
        $("p-interrupt").value = p.interrupt;
        $("p-harsh").value = p.harsh;
        $("p-stress").value = p.stress;
        $("p-event").value = p.event;
        if (S.booted) S.userDirty = true;
        syncPresetUI();
        updateReady();
        saveProfile();
      });
    });
    ["p-interrupt", "p-harsh", "p-stress", "p-event"].forEach((id) => {
      $(id).addEventListener("input", syncPresetUI);
    });
    syncPresetUI();
  }

  // ----------------------------------------------------------------- voice
  // One AudioContext for the whole session: an analyser drives the energy VAD
  // (barge-in, prosody, auto-submit) and a PCM tap feeds /ws/asr. The
  // MediaRecorder is the degraded HTTP path and is negotiated separately.
  const PCM_TAP_WORKLET = `class MirrorPcmTap extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length) this.port.postMessage(channel.slice(0));
    return true;
  }
}
registerProcessor("mirror-pcm-tap", MirrorPcmTap);`;

  function audioContextCtor() {
    return window.AudioContext || window.webkitAudioContext || null;
  }

  function releaseMicOnly() {
    if (S.micStream) {
      S.micIntentionalStop = true;
      try { S.micStream.getTracks().forEach((t) => t.stop()); } catch (e) { /* noop */ }
      S.micStream = null;
      setTimeout(() => { S.micIntentionalStop = false; }, 0);
    }
  }

  function watchMicTrack(stream) {
    const track = stream && stream.getAudioTracks ? stream.getAudioTracks()[0] : null;
    if (!track || track.__xcmWatched || typeof track.addEventListener !== "function") return;
    track.__xcmWatched = true;
    track.addEventListener("ended", () => {
      if (S.micIntentionalStop || S.recoveringMic || S.ended || !S.sessionStarted) return;
      clientLog("Mic track ended", `mic=${S.micLabel || "unknown"}; session=${S.sessionId || "-"}`);
      recoverMic().catch(() => {});
    });
  }

  async function recoverMic() {
    if (S.recoveringMic || S.ended) return;
    S.recoveringMic = true;
    try {
      flashAsrNotice("麦克风连接断开，正在重新连接…", 8000);
      releaseCaptureAndMic();
      const ok = await ensureMic();
      if (ok && S.sessionStarted && !S.ended && S.awaiting && !S.playing) {
        startListening(true);
        toast("麦克风已重新连接");
      }
    } catch (e) {
      showError("麦克风连接断开，重新连接失败。请检查设备后重新开始。", 9000);
    } finally {
      S.recoveringMic = false;
    }
  }

  function initAudioGraph(stream) {
    const c = S.capture;
    if (c.ctx) {
      try { if (c.ctx.state === "suspended") c.ctx.resume(); } catch (e) { /* noop */ }
      return true;
    }
    const Ctor = audioContextCtor();
    if (!Ctor) {
      showError("这个浏览器不支持音频采集，请用最新版 Edge/Chrome 打开。");
      return false;
    }
    let ctx = null;
    try {
      // 16 kHz is what /ws/asr accepts; other rates are resampled in one place.
      ctx = new Ctor({ sampleRate: ASR_SAMPLE_RATE });
    } catch (e) {
      try { ctx = new Ctor(); } catch (err) {
        showError("无法创建音频上下文，请检查浏览器设置后重试。");
        return false;
      }
    }
    let source = null;
    try {
      source = ctx.createMediaStreamSource(stream);
    } catch (e) {
      try { ctx.close(); } catch (err) { /* noop */ }
      showError("无法读取麦克风音频流，请重新允许麦克风权限。");
      return false;
    }
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);
    c.ctx = ctx;
    c.source = source;
    c.analyser = analyser;
    S.vad.buf = new Float32Array(analyser.fftSize);
    try { if (ctx.state === "suspended") ctx.resume(); } catch (e) { /* noop */ }
    startVadLoop();
    return true;
  }

  function micConstraints(deviceId) {
    const audio = {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      channelCount: 1,
    };
    if (deviceId) audio.deviceId = { exact: deviceId };
    return { audio };
  }

  function isSpeakerMic(label) {
    return /音箱|扬声器|speaker|soundbar/i.test(String(label || ""));
  }

  function preferredMicId(devices) {
    const usable = devices.filter((d) => d.deviceId && !isSpeakerMic(d.label));
    const usb = usable.find((d) => /USB/i.test(d.label || ""));
    const headset = usable.find((d) => /耳机|headset|microphone|麦克风/i.test(d.label || ""));
    // A soundbar's "microphone" is often a far-field array with heavy echo;
    // prefer a real USB/headset mic, and never auto-pick a speaker label.
    return (usb || headset || usable[0] || {}).deviceId || "";
  }

  function updateMicHint(text, warn = false) {
    const hint = $("mic-hint");
    if (!hint) return;
    if (!text) {
      if (S.micLabel) text = `当前：${S.micLabel}`;
      else if (S.micDeviceId) text = "已选择麦克风；建议先点「测试」说一句话。";
      else if (S.micDevices.length) text = "系统默认麦克风；建议先点「测试」确认有声音。";
      else text = "点「测试」允许麦克风权限并检查输入。";
    }
    hint.textContent = text;
    hint.classList.toggle("warn", !!warn);
  }

  async function refreshMicDevices(autoPick = false) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) {
      updateMicHint("这个浏览器不支持读取麦克风设备。", true);
      return [];
    }
    let devices = [];
    try {
      devices = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
    } catch (e) {
      updateMicHint("读取麦克风设备失败，请检查权限。", true);
      return [];
    }
    S.micDevices = devices;
    const select = $("f-mic");
    if (!select) return devices;
    const saved = localStorage.getItem(MIC_STORAGE_KEY) || "";
    const valid = (id) => !!id && devices.some((d) => d.deviceId === id);
    let selected = S.micDeviceId || (valid(saved) ? saved : "");
    const selectedDevice = devices.find((d) => d.deviceId === selected);
    if (autoPick && (!valid(selected) || isSpeakerMic(selectedDevice && selectedDevice.label))) {
      selected = preferredMicId(devices) || selected;
    }
    if (!valid(selected)) selected = "";
    S.micDeviceId = selected;
    select.innerHTML = '<option value="">系统默认麦克风</option>';
    devices.forEach((d, index) => {
      const option = document.createElement("option");
      option.value = d.deviceId;
      option.textContent = d.label || `麦克风 ${index + 1}`;
      select.appendChild(option);
    });
    select.value = selected;
    const chosen = devices.find((d) => d.deviceId === selected);
    if (chosen) S.micLabel = chosen.label || S.micLabel;
    updateMicHint();
    return devices;
  }

  function stopMicTest() {
    const t = S.micTest;
    if (t.timer) { clearInterval(t.timer); t.timer = null; }
    t.active = false;
    if (t.ctx) { try { t.ctx.close(); } catch (e) { /* noop */ } t.ctx = null; }
    if (t.stream) { try { t.stream.getTracks().forEach((x) => x.stop()); } catch (e) { /* noop */ } t.stream = null; }
    const meter = $("mic-meter");
    if (meter) { meter.classList.remove("on"); const bar = $("mic-meter-bar"); if (bar) bar.style.width = "0%"; }
  }

  async function testMic(seconds = (S.historyCount ? 5 : 3)) {
    if (S.micTest.active) { stopMicTest(); }
    const btn = $("btn-mic-test");
    if (btn) btn.disabled = true;
    updateMicHint("正在打开麦克风…");
    try {
      let stream = await navigator.mediaDevices.getUserMedia(micConstraints(S.micDeviceId));
      await refreshMicDevices(true);
      const firstTrack = stream.getAudioTracks ? stream.getAudioTracks()[0] : null;
      const actualId = firstTrack && firstTrack.getSettings ? firstTrack.getSettings().deviceId : "";
      if (S.micDeviceId && actualId !== S.micDeviceId) {
        try { stream.getTracks().forEach((x) => x.stop()); } catch (e) { /* noop */ }
        stream = await navigator.mediaDevices.getUserMedia(micConstraints(S.micDeviceId));
      }
      const track = stream.getAudioTracks ? stream.getAudioTracks()[0] : null;
      if (track && track.label) {
        S.micLabel = track.label;
        updateMicHint();
      }
      const Ctx = audioContextCtor();
      const ctx = new Ctx();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      const meter = $("mic-meter");
      const bar = $("mic-meter-bar");
      S.micTest = { stream, ctx, timer: null, active: true };
      if (meter) meter.classList.add("on");
      const durationMs = Math.max(3, Math.min(10, Number(seconds) || 5)) * 1000;
      updateMicHint(`请对着麦克风连续说一句话（${Math.round(durationMs / 1000)} 秒）…`);
      let maxRms = 0;
      let maxPeak = 0;
      const started = performance.now();
      S.micTest.timer = setInterval(() => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        let peak = 0;
        for (let i = 0; i < buf.length; i += 1) {
          const v = buf[i];
          sum += v * v;
          if (Math.abs(v) > peak) peak = Math.abs(v);
        }
        const rms = Math.sqrt(sum / buf.length);
        maxRms = Math.max(maxRms, rms);
        maxPeak = Math.max(maxPeak, peak);
        if (bar) bar.style.width = `${Math.min(100, Math.round(rms * 700))}%`;
        if (performance.now() - started >= durationMs) {
          stopMicTest();
          const label = S.micLabel || "当前麦克风";
          if (maxRms < 0.004 && maxPeak < 0.02) {
            updateMicHint(`没有检测到声音：${label} 可能是静音/选错设备，换一个麦克风再测。`, true);
            toast("没有检测到麦克风声音");
          } else {
            localStorage.setItem(MIC_STORAGE_KEY, S.micDeviceId || "");
            S.micTestPassed = true;
            trackEvent("mic_test_passed", {});
            updateReady();
            renderFirstRunCheck();
            updateMicHint(`检测到声音：${label}。可以开始面试。`);
            toast("麦克风有声音");
          }
          if (btn) btn.disabled = false;
        }
      }, 100);
    } catch (e) {
      stopMicTest();
      S.micTestPassed = false;
      updateReady();
      const errName = (e && e.name) || "unknown";
      const errMsg = (e && e.message) || "";
      updateMicHint(`无法打开麦克风（${errName}）：请按下方三步检查权限/设备。`, true);
      if ($("mic-help")) $("mic-help").hidden = false;
      clientLog("mic test failed", `name=${errName}; msg=${errMsg.slice(0, 120)}; secure=${location.isSecureContext}; origin=${location.origin}`);
      toast("麦克风测试失败：" + errName);
      if (btn) btn.disabled = false;
    }
  }

  async function ensureMic() {
    const stream = S.micStream;
    if (stream) {
      const tracks = stream.getAudioTracks ? stream.getAudioTracks() : [];
      const live = tracks.length > 0 && tracks.every((t) => t.readyState !== "ended");
      if (live && initAudioGraph(stream)) { watchMicTrack(stream); return true; }
      // A track that ended (device unplugged, OS revoked permission) must be
      // released and re-acquired instead of silently producing silence.
      releaseCaptureAndMic();
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showError("这个浏览器不支持麦克风采集，请用最新版 Edge/Chrome。");
      return false;
    }
    try {
      const hadSavedMic = !!localStorage.getItem(MIC_STORAGE_KEY);
      S.micStream = await navigator.mediaDevices.getUserMedia(micConstraints(S.micDeviceId));
      // Device labels are only exposed after permission. If this is a fresh
      // install, prefer a USB microphone over a possibly-dead soundbar mic.
      await refreshMicDevices(true);
      // With no saved preference, refreshMicDevices may have chosen a USB mic
      // after permission exposed labels. Always re-open the named device rather
      // than trusting the default stream.
      if (!hadSavedMic && S.micDeviceId) {
        try { S.micStream.getTracks().forEach((t) => t.stop()); } catch (e) { /* noop */ }
        S.micStream = await navigator.mediaDevices.getUserMedia(micConstraints(S.micDeviceId));
      }
      const track = S.micStream.getAudioTracks ? S.micStream.getAudioTracks()[0] : null;
      if (track && track.label) S.micLabel = track.label;
      if (isSpeakerMic(S.micLabel)) {
        updateMicHint("当前输入看起来是音箱麦克风，容易削波/收环境噪音；建议换耳机或 USB 麦克风。", true);
      } else {
        updateMicHint();
      }
    } catch (e) {
      const name = (e && e.name) || "";
      toast("请允许麦克风权限");
      showError(
        name === "NotAllowedError" || name === "SecurityError"
          ? "麦克风权限被拒绝：请点地址栏的麦克风图标允许访问，然后重新开始。"
          : name === "NotFoundError"
            ? "没有找到麦克风设备，请检查系统输入设备后重试。"
            : "无法打开麦克风，请检查系统输入设备后重试。"
      );
      return false;
    }
    watchMicTrack(S.micStream);
    return initAudioGraph(S.micStream);
  }

  // ------------------------------------------------------- PCM tap (WS path)
  function setTapEnabled(on) {
    const c = S.capture;
    if (!c.tap) return;
    if (on && !c.tapConnected) {
      if (!c.ctx) return;
      try {
        // The analyser path and the PCM tap are parallel branches of the same
        // source. Without this explicit source->tap edge the VAD sees speech
        // while the worklet receives silence (the interview symptom).
        if (c.source && c.tap && c.source.connect) c.source.connect(c.tap);
        c.sourceTapConnected = true;
        const sink = c.ctx.createGain();
        sink.gain.value = 0; // never monitor the mic
        c.tap.connect(sink);
        sink.connect(c.ctx.destination);
        c.sink = sink;
        c.tapConnected = true;
        c.samples16k = 0;
      } catch (e) {
        c.tapConnected = false;
      }
      return;
    }
    if (!on && c.tapConnected) {
      try { if (c.source && c.tap && c.source.disconnect) c.source.disconnect(c.tap); } catch (e) { /* noop */ }
      c.sourceTapConnected = false;
      try { c.tap.disconnect(); } catch (e) { /* noop */ }
      if (c.sink) {
        try { c.sink.disconnect(); } catch (e) { /* noop */ }
        c.sink = null;
      }
      c.tapConnected = false;
    }
  }

  function onPcmChunk(samples, inRate) {
    const c = S.capture;
    if (!c.active || !c.ctx) return;
    const pcm = floatToPcm16(resampleChunk(samples, inRate || c.ctx.sampleRate, c.resample));
    if (!pcm.length) return;
    c.samples16k += pcm.length / 2;
    if (c.carry.length) {
      const merged = new Uint8Array(c.carry.length + pcm.length);
      merged.set(c.carry, 0);
      merged.set(pcm, c.carry.length);
      c.carry = merged;
    } else {
      c.carry = pcm;
    }
    while (c.carry.length >= ASR_FRAME_BYTES) {
      const frame = c.carry.slice(0, ASR_FRAME_BYTES);
      c.carry = c.carry.slice(ASR_FRAME_BYTES);
      queuePcmFrame(frame);
    }
  }

  function resampleChunk(input, inRate, state) {
    if (!input || !input.length) return new Float32Array(0);
    if (!inRate || inRate === ASR_SAMPLE_RATE) return input;
    const ratio = inRate / ASR_SAMPLE_RATE;
    const out = new Float32Array(Math.floor((state.pos + input.length) / ratio) + 2);
    let pos = state.pos || 0;
    let n = 0;
    while (pos < input.length - 1) {
      const i = Math.floor(pos);
      const frac = pos - i;
      out[n++] = input[i] * (1 - frac) + input[i + 1] * frac;
      pos += ratio;
    }
    state.pos = pos - input.length;
    return out.subarray(0, n);
  }

  function floatToPcm16(samples) {
    const bytes = new Uint8Array(samples.length * 2);
    const view = new DataView(bytes.buffer);
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); // little-endian s16
    }
    return bytes;
  }

  function canStream() {
    return !!(
      S.listening &&
      !S.muted &&
      !S.playing &&
      !S.finalizing &&
      !S.ended &&
      S.asr.transport === "ws" &&
      S.asr.ready &&
      S.capture.active
    );
  }

  function sendPcmFrame(frame) {
    if (!canStream()) return;
    if (asrSendPcm(frame)) S.capture.pcmSent += frame.length;
  }

  function queuePcmFrame(frame) {
    const c = S.capture;
    if (!c.active) return;
    if (!c.hadSpeech) {
      // Pre-roll: never stream waiting-room silence, but keep the first
      // syllable once speech starts.
      c.preroll.push(frame);
      while (c.preroll.length > ASR_PREROLL_FRAMES) c.preroll.shift();
      return;
    }
    if (S.recordMode || S.asr.transport === "online") {
      // Online recognition gives no usable audio; keep a WAV copy locally so a
      // network failure can be recovered instead of submitting WebM.
      c.recoveryPcm.push(frame.slice());
      c.recoveryBytes = (c.recoveryBytes || 0) + frame.length;
      while (c.recoveryBytes > 8 * 1024 * 1024) { const old = c.recoveryPcm.shift(); c.recoveryBytes -= old ? old.length : 0; }
      return;
    }
    if (canStream()) { sendPcmFrame(frame); return; }
    // Hold frames only while the socket is still becoming ready; never hold
    // muted or interviewer audio for a later upload.
    if (S.listening && !S.muted && !S.playing && !S.finalizing && S.asr.transport === "ws" && !S.asr.ready) {
      c.pendingFrames.push(frame);
      while (c.pendingFrames.length > 30) c.pendingFrames.shift();
    }
  }

  function flushPendingFrames() {
    const c = S.capture;
    if (!c.pendingFrames.length) return;
    const frames = c.pendingFrames;
    c.pendingFrames = [];
    frames.forEach((f) => sendPcmFrame(f));
  }

  const workletModules = new WeakMap();

  function ensureTap() {
    const c = S.capture;
    if (c.tap || !c.ctx || (!S.recordMode && S.asr.transport !== "ws" && S.asr.transport !== "online")) return;
    const finishWithScript = () => {
      if (c.tap || !c.ctx) return;
      try {
        const node = c.ctx.createScriptProcessor(4096, 1, 1);
        node.onaudioprocess = (ev) => {
          const buf = ev && ev.inputBuffer && ev.inputBuffer.getChannelData
            ? ev.inputBuffer.getChannelData(0)
            : null;
          if (buf) onPcmChunk(buf, c.ctx ? c.ctx.sampleRate : ASR_SAMPLE_RATE);
        };
        c.tap = node;
        c.tapKind = "script";
        if (c.active) setTapEnabled(true);
      } catch (e) {
        c.tap = null;
      }
    };
    if (!c.ctx.audioWorklet || typeof AudioWorkletNode === "undefined") {
      finishWithScript();
      return;
    }
    // AudioWorklet keeps the tap off the main thread; track module loads per
    // AudioContext so session 2+ never skips addModule on a new context, and
    // always wire ScriptProcessor when falling back.
    try {
      const ctx = c.ctx;
      let modPromise = workletModules.get(ctx);
      if (!modPromise) {
        const url = URL.createObjectURL(new Blob([PCM_TAP_WORKLET], { type: "application/javascript" }));
        modPromise = ctx.audioWorklet
          .addModule(url)
          .then(() => { try { URL.revokeObjectURL(url); } catch (e) { /* noop */ } })
          .catch((e) => { workletModules.delete(ctx); throw e; });
        workletModules.set(ctx, modPromise);
      }
      modPromise
        .then(() => {
          if (c.tap || c.ctx !== ctx) return;
          const node = new AudioWorkletNode(ctx, "mirror-pcm-tap", {
            numberOfInputs: 1,
            numberOfOutputs: 1,
            channelCount: 1,
            channelCountMode: "explicit",
          });
          node.port.onmessage = (ev) => onPcmChunk(ev.data, c.ctx ? c.ctx.sampleRate : ASR_SAMPLE_RATE);
          c.tap = node;
          c.tapKind = "worklet";
          setTapEnabled(true);
          c.tapWatch = setTimeout(() => {
            c.tapWatch = null;
            if (c.tapKind === "worklet" && c.samples16k === 0) {
              try { if (c.source && c.tap && c.source.disconnect) c.source.disconnect(c.tap); } catch (e) { /* noop */ }
              c.sourceTapConnected = false;
              try { c.tap.disconnect(); } catch (e) { /* noop */ }
              c.tap = null;
              c.tapConnected = false;
              finishWithScript();
              setTapEnabled(true);
            }
          }, 1500);
        })
        .catch(() => {
          if (!c.tap && c.ctx === ctx) finishWithScript();
        });
    } catch (e) {
      finishWithScript();
    }
  }

  // ---------------------------------------------------- MediaRecorder (HTTP)
  function pickRecorderMime() {
    if (typeof MediaRecorder === "undefined") return "";
    for (const mime of ASR_MIME_CANDIDATES) {
      try {
        if (!MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(mime)) return mime;
      } catch (e) { /* keep trying */ }
    }
    return "";
  }

  function startRecorder() {
    const c = S.capture;
    if (c.recorder || c.recorderActive) return;
    if (typeof MediaRecorder === "undefined" || !S.micStream) return;
    const mime = pickRecorderMime();
    try {
      const rec = mime ? new MediaRecorder(S.micStream, { mimeType: mime }) : new MediaRecorder(S.micStream);
      c.recorder = rec;
      c.recMime = mime || rec.mimeType || "audio/webm";
      c.chunks = [];
      rec.ondataavailable = (ev) => {
        if (ev && ev.data && ev.data.size) c.chunks.push(ev.data);
      };
      rec.onstop = () => {
        c.recorderActive = false;
        const waiters = c.stopWaiters.splice(0);
        waiters.forEach((fn) => fn());
      };
      rec.start(1000);
      c.recorderActive = true;
    } catch (e) {
      c.recorder = null;
      c.recorderActive = false;
    }
  }

  // Stops the recorder and resolves the one Blob for this answer (or null when
  // the candidate never spoke).
  function stopRecorder() {
    const c = S.capture;
    const rec = c.recorder;
    if (!rec) return Promise.resolve(null);
    return new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        c.recorder = null;
        c.recorderActive = false;
        const chunks = c.chunks.splice(0);
        let blob = null;
        if (chunks.length) {
          try { blob = new Blob(chunks, { type: c.recMime || "audio/webm" }); } catch (e) { blob = null; }
        }
        resolve(blob && blob.size ? blob : null);
      };
      if (!c.recorderActive) { done(); return; }
      c.stopWaiters.push(done);
      try {
        rec.stop();
      } catch (e) {
        const waiters = c.stopWaiters.splice(0);
        waiters.forEach((fn) => fn());
      }
    });
  }

  function discardRecorder() {
    const c = S.capture;
    const rec = c.recorder;
    c.recorder = null;
    c.recorderActive = false;
    c.chunks = [];
    c.stopWaiters = [];
    if (rec) { try { rec.stop(); } catch (e) { /* noop */ } }
  }

  // ------------------------------------------------------------ energy VAD
  function startVadLoop() {
    const c = S.capture;
    if (!c.analyser || c.raf) return;
    const loop = () => {
      if (!S.capture.analyser || !S.capture.ctx) { S.capture.raf = null; return; }
      c.analyser.getFloatTimeDomainData(S.vad.buf);
      let sum = 0;
      for (let i = 0; i < S.vad.buf.length; i++) sum += S.vad.buf[i] * S.vad.buf[i];
      const rms = Math.sqrt(sum / S.vad.buf.length);
      const now = performance.now();
      // Adaptive noise gate: a fixed 0.018 threshold treats room noise as
      // speech. Track the quiet floor and keep a little headroom above it.
      const threshold = Math.max(VAD_RMS_THRESHOLD, Math.min(0.06, S.vad.noiseFloor * 3));
      const speaking = rms > threshold;
      S.vad.peak = Math.max(S.vad.peak || 0, rms);
      if (speaking && rms > 0.6 && !isSpeakerMic(S.micLabel) && !S.capture.clipWarned) {
        S.capture.clipWarned = true;
        clientLog("ASR input clipping", `rms=${rms.toFixed(3)}; mic=${S.micLabel || "unknown"}`);
        flashAsrNotice("麦克风输入偏大；如果声音已经正常，可忽略这条提示。", 7000);
      }
      if (!speaking && !S.playing && !S.muted) {
        S.vad.noiseFloor = (S.vad.noiseFloor || 0.006) * 0.98 + rms * 0.02;
      }
      if (speaking && !S.vad.speaking) S.vad.since = now;
      if (!speaking && S.vad.speaking) S.vad.since = 0;
      S.vad.speaking = speaking;

      // barge-in: 320 ms of sustained candidate speech while the interviewer
      // is playing interrupts the interviewer.
      if (
        S.canBargeIn
        && speaking
        && S.vad.since
        && now - S.vad.since > 320
        && (S.playing || S.queue.length)
        && !S.ended
        && !S.forceInterrupting
      ) {
        bargeIn();
      }

      // Capture (PCM frames + MediaRecorder) starts on the first *voiced*
      // frame; a silent listening window never records or uploads anything.
      if (speaking && S.listening && !S.muted && !S.playing && !S.finalizing) markVoiced(now);

      // Prosody sampling is gated on listening so interviewer audio leaking
      // through the speakers can never be counted as candidate speech.
      const p = S.prosody;
      if (p && p.active && S.listening) {
        if (speaking) {
          if (!p.firstSpeechAt) {
            p.firstSpeechAt = now;
            if (S.agentEndedAt) p.latencyMs = Math.round(now - S.agentEndedAt);
          }
          if (p.silenceStart) {
            const d = now - p.silenceStart;
            if (d >= 250) p.pauses.push(Math.round(d));
            p.silenceStart = 0;
          }
          if (p.lastVoiceAt) p.speechMs += Math.min(120, now - p.lastVoiceAt);
          p.lastVoiceAt = now;
          if (now - p.lastSampleAt >= 60) {
            p.lastSampleAt = now;
            p.rms.push(rms);
            const f0 = estimateF0(S.vad.buf, c.ctx ? c.ctx.sampleRate : ASR_SAMPLE_RATE);
            if (f0) p.f0.push(f0);
          }
        } else if (p.firstSpeechAt && !p.silenceStart) {
          p.silenceStart = now;
        }
        // End of answer is decided by silence only — never by transcript text.
        if (!speaking && c.hadSpeech && !S.finalizing) {
          const lastVoice = c.lastVoicedAt || p.lastVoiceAt || now;
          if (now - lastVoice >= S.endSilenceMs) finishAnswer({ reason: "vad" });
        }
      }
      S.capture.raf = requestAnimationFrame(loop);
    };
    loop();
  }

  function markVoiced(now) {
    const c = S.capture;
    if (!c.active || !S.listening) return;
    c.lastVoicedAt = now;
    if (c.hadSpeech) return;
    c.hadSpeech = true;
    S.answerPhase = "recording";
    if (c.idleTimer) { clearTimeout(c.idleTimer); c.idleTimer = null; }
    if (S.recordMode) {
      const rec = $("recording-indicator");
      if (rec) rec.hidden = false;
      setAsrStatus("录音中，说完后自动转写", "notice");
      // Start the preview only once there is real speech. Starting it while
      // the candidate is silent is what made preview die before an answer.
      startOnlineRecognition(true);
    }
    // Silence/ASR failure arms "跳过本题" so the candidate can move on. If
    // they start speaking again, that intent must be cleared; otherwise the
    // newly recognized answer is discarded and clicking finish skips it.
    if (S.skipAnswerOnNextFinish) {
      S.skipAnswerOnNextFinish = false;
      if (S.listening && !S.finalizing) { $("btn-finish").textContent = "说完了"; $("btn-finish").dataset.action = "finish"; }
      clientLog("record retry clears skip", `session=${S.sessionId || "-"}`);
    }
    // Keep a local audio copy even for online recognition. If the browser
    // speech service drops mid-answer, we can still transcribe the blob with
    // the local model instead of telling the candidate they said nothing.
    startRecorder();
    if (!S.recordMode && S.asr.transport === "online" && !c.onlineSpeechWatch) {
      c.onlineSpeechWatch = setTimeout(() => {
        c.onlineSpeechWatch = null;
        if (!c.active || !c.hadSpeech || S.ended || !S.listening || S.finalizing) return;
        if (!onlineTranscript().trim()) scheduleLiveRecovery();
      }, 6000);
    }
    const preroll = c.preroll;
    c.preroll = [];
    preroll.forEach((f) => queuePcmFrame(f));
    flushPendingFrames();
    if (S.asr.transport === "ws" && S.asr.ready && !c.tapSpeechWatch) {
      // Fail loudly if the analyser sees speech but the PCM tap stays silent.
      c.tapSpeechWatch = setTimeout(() => {
        c.tapSpeechWatch = null;
        if (!c.active || !c.hadSpeech || S.ended || S.disconnected) return;
        if (c.samples16k > 0) return;
        clientLog("PCM tap silent despite VAD speech", `mic=${S.micLabel || "unknown"}; pcm_sent=${c.pcmSent}`);
        flashAsrNotice("检测到你在说话，但音频没有进入识别通道；正在重连…", 7000);
        if (c.tapRebuilt) return;
        c.tapRebuilt = true;
        try { if (c.source && c.tap && c.source.disconnect) c.source.disconnect(c.tap); } catch (e) { /* noop */ }
        try { if (c.tap) c.tap.disconnect(); } catch (e) { /* noop */ }
        c.tap = null;
        c.tapConnected = false;
        ensureTap();
        setTapEnabled(true);
      }, 2000);
    }
  }

  // ------------------------------------------------------- capture lifecycle
  function clearCaptureTimers() {
    const c = S.capture;
    if (c.maxTimer) { clearTimeout(c.maxTimer); c.maxTimer = null; }
    if (c.idleTimer) { clearTimeout(c.idleTimer); c.idleTimer = null; }
    if (c.tapWatch) { clearTimeout(c.tapWatch); c.tapWatch = null; }
  if (c.onlineSpeechWatch) { clearTimeout(c.onlineSpeechWatch); c.onlineSpeechWatch = null; }
    if (c.tapSpeechWatch) { clearTimeout(c.tapSpeechWatch); c.tapSpeechWatch = null; }
  }

  function beginCapture() {
    const c = S.capture;
    if (!S.micStream || !c.analyser) return false;
    c.token += 1;
    c.active = true;
    c.hadSpeech = false;
    c.clipWarned = false;
    c.lastVoicedAt = 0;
    c.startedAt = performance.now();
    c.tapRebuilt = false;
    c.stoppedAt = 0;
    c.carry = new Uint8Array(0);
    c.preroll = [];
    c.pendingFrames = [];
    c.pcmSent = 0;
    c.samples16k = 0;
    c.resample.pos = 0;
    c.chunks = [];
    c.recoveryPcm = [];
    c.recoveryBytes = 0;
    c.recorder = null;
    c.recorderActive = false;
    c.stopWaiters = [];
    if (S.recordMode || S.asr.transport === "ws" || S.asr.transport === "online") {
      ensureTap();
      setTapEnabled(true);
    }
    clearCaptureTimers();
    // 60 s without one voiced frame: drop the segment and re-arm silently so a
    // forgotten open mic does not accumulate a meaningless answer.
    c.idleTimer = setTimeout(() => {
      c.idleTimer = null;
      if (!c.active || c.hadSpeech || !S.listening) return;
      pauseListeningForSilence();
    }, ANSWER_WAIT_PAUSE_MS);
    // Hard cap: finish the answer even if the candidate keeps talking.
    c.maxTimer = setTimeout(() => {
      c.maxTimer = null;
      if (!c.active || S.ended) return;
      if (S.capture.hadSpeech) finishAnswer({ reason: "max" });
      else resetCapture();
    }, Math.min(ASR_MAX_AUDIO_MS, asrCapabilities().max_audio_ms || ASR_MAX_AUDIO_MS));
    return true;
  }

  // Flushes the trailing sub-frame and stops the tap/recorder window. The mic
  // stream and AudioContext stay open for the next answer; only
  // releaseCaptureAndMic() closes them.
  function endCapture() {
    const c = S.capture;
    const token = c.token;
    c.active = false;
    c.stoppedAt = performance.now();
    clearCaptureTimers();
    if (c.carry.length >= 2 && c.hadSpeech && c.pcmSent > 0 && S.asr.ready && S.asr.transport === "ws") {
      const even = c.carry.length - (c.carry.length % 2);
      if (even > 0) {
        const tail = c.carry.slice(0, even);
        if (asrSendPcm(tail)) c.pcmSent += tail.length;
      }
    }
    c.carry = new Uint8Array(0);
    c.preroll = [];
    c.pendingFrames = [];
    setTapEnabled(false);
    return token;
  }

  // Drops the current answer's audio and invalidates its async callbacks.
  function resetCapture() {
    const recInd = $("recording-indicator");
    if (recInd) recInd.hidden = true;
    const c = S.capture;
    c.active = false;
    c.hadSpeech = false;
    c.carry = new Uint8Array(0);
    c.preroll = [];
    c.pendingFrames = [];
    c.pcmSent = 0;
    c.samples16k = 0;
    c.resample.pos = 0;
    c.chunks = [];
    c.recoveryPcm = [];
    c.recoveryBytes = 0;
    c.recorder = null;
    c.recorderActive = false;
    c.stopWaiters = [];
    c.token += 1;
    clearCaptureTimers();
    setTapEnabled(false);
  }

  // The single teardown point for mic + capture + ASR socket.
  function releaseCaptureAndMic() {
    try { stopOnlineRecognition(300); } catch (e) { /* noop */ }
    try { asrCancel(); } catch (e) { /* noop */ }
    asrDisconnect();
    discardRecorder();
    const c = S.capture;
    clearCaptureTimers();
    if (c.raf) { cancelAnimationFrame(c.raf); c.raf = null; }
    if (c.tap) {
      try { c.tap.disconnect(); } catch (e) { /* noop */ }
      if ("onaudioprocess" in c.tap) c.tap.onaudioprocess = null;
      if (c.tap.port) c.tap.port.onmessage = null;
      c.tap = null;
    }
    if (c.sink) { try { c.sink.disconnect(); } catch (e) { /* noop */ } c.sink = null; }
    if (c.source) { try { c.source.disconnect(); } catch (e) { /* noop */ } c.source = null; }
    if (c.analyser) { try { c.analyser.disconnect(); } catch (e) { /* noop */ } c.analyser = null; }
    if (c.ctx) {
      try { c.ctx.close(); } catch (e) { /* noop */ }
      c.ctx = null;
    }
    c.tapConnected = false;
    c.tapKind = "";
    c.active = false;
    c.hadSpeech = false;
    c.carry = new Uint8Array(0);
    c.preroll = [];
    c.pendingFrames = [];
    c.pcmSent = 0;
    c.samples16k = 0;
    c.resample.pos = 0;
    c.chunks = [];
    c.recoveryPcm = [];
    c.recoveryBytes = 0;
    c.recorder = null;
    c.recorderActive = false;
    c.token += 1;
    S.vad.speaking = false;
    S.vad.since = 0;
    S.vad.buf = null;
    releaseMicOnly();
    S.prosody = null;
    S.listening = false;
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
  }

  // ------------------------------------------------------------ ASR failure
  // Voice recognition is foundational. If it fails mid-interview, stop the
  // capture and explain; never replace the interview with a text box.
  function enterTextMode(reason) {
    if (S.ended || S.disconnected) return;
    S.asr.blocked = true;
    S.asr.transport = "none";
    S.asr.ready = false;
    asrDisconnect();
    stopListening();
    resetCapture();
    releaseCaptureAndMic();
    showTextFallback(false);
    setAsrStatus("本地语音识别连接中断", "error");
    $("btn-finish").disabled = true;
    if (reason) showError(reason + " 请检查语音识别后重试。");
  }

  async function retryAsr() {
    // Re-probe on the existing 重试 button. On setup this refreshes readiness;
    // inside a call it can reconnect only after the model is actually ready.
    if (!S.sessionStarted || S.ended || S.disconnected) {
      await refreshAsrReadiness(0);
      return S.asr.modelReady;
    }
    if (S.asr.online) {
      initOnlineRecognition();
      S.asr.blocked = false;
      S.asr.modelReady = true;
      S.asr.transport = "online";
      if (!(await ensureMic())) return false;
      if (S.awaiting && !S.playing && !S.muted && !S.ended) startListening(true);
      return true;
    }
    const health = await probeAsrHealth(0);
    if (!health || health.available !== true) return false;
    S.asr.blocked = false;
    S.asr.transport = chooseTransport(health);
    showTextFallback(false);
    setAsrStatus("");
    hideError();
    if (!(await ensureMic())) return false;
    if (S.asr.transport === "ws") asrConnect();
    if (S.awaiting && !S.playing && !S.muted && !S.ended) startListening(true);
    toast("本地语音识别已就绪");
    return true;
  }

  function setAnswerQuestion() {
    S.answerQuestionIndex = S.currentQuestion ? S.currentQuestion.index : null;
  }

  function setClarifyButton(used) {
    const cb = $("btn-clarify");
    if (!cb) return;
    cb.disabled = used;
    cb.classList.toggle("used", used);
    cb.innerHTML = used ? "已追问" : "<span>先问一下</span><small>每题一次</small>";
  }

  function resetClarifyButton() {
    S.pendingClarification = false;
    S.clarificationUsed = false;
    S.answerQuestionIndex = S.currentQuestion ? S.currentQuestion.index : null;
    setClarifyButton(false);
  }

  document.addEventListener("focusin", (event) => {
    const target = event.target;
    if (!target || S.ended || !S.awaiting || !S.listening) return;
    if (target.closest && target.closest("input, textarea, select, [contenteditable='true']")) {
      pauseListeningForSilence();
      toast("已暂停录音，避免键盘声被当成回答。");
    }
  });

  function pauseListeningForSilence() {
    if (!S.listening || S.ended) return;
    S.listening = false;
    S.answerPhase = "paused";
    S.finalizing = false;
    S.asr.pending = false;
    resetCapture();
    stopOnlineRecognition(0);
    clearPartial();
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    const rec = $("recording-indicator");
    if (rec) rec.hidden = true;
    $("btn-finish").disabled = false;
    $("btn-finish").textContent = "开始答题";
    $("btn-finish").dataset.action = "start";
    setAsrStatus("已暂停录音。想好了点「开始答题」，再开始说话。", "notice");
    $("call-sub").textContent = "已暂停录音；点「开始答题」后开始说话";
  }

  function startListening(fresh = true) {
    if (S.muted || S.ended || S.playing || S.disconnected) return;
    if (S.asr.blocked) {
      showTextFallback(false);
      setAsrStatus("本地语音识别未就绪", "error");
      return;
    }
    // Never open a fresh capture segment while a final is still in flight: the
    // pending answer restarts listening itself when it completes.
    if (S.finalizing || S.asr.pending) return;
    if (fresh) {
      S.prosody = newProsody();
      S.answerStartedAt = Date.now();
      beginCapture();
      playSfx("listen");
      if (S.micWarnTimer) clearTimeout(S.micWarnTimer);
      S.micWarnTimer = setTimeout(() => {
        if (!S.ended && S.listening && S.capture.active && !S.capture.hadSpeech) {
          const label = S.micLabel ? `「${S.micLabel}」` : "当前麦克风";
          flashAsrNotice(`还没检测到语音：${label}没有输入。可在开始页点「测试」或换一个麦克风。`, 7000);
        }
      }, 9000);
    }
    S.listening = true;
    S.answerPhase = "waiting";
    S.skipInFlight = false;
    S.manualStartNeeded = false;
    setAnswerQuestion();
    $("btn-finish").disabled = false;
    if (!S.skipAnswerOnNextFinish) {
      $("btn-finish").textContent = "说完了";
      $("btn-finish").dataset.action = "finish";
    } else {
      $("btn-finish").dataset.action = "skip";
    }
    $("call-sub").textContent = `说完后停顿 ${(S.endSilenceMs / 1000).toFixed(1)} 秒自动提交，或点「说完了」`;
    if (S.recordMode) {
      setAsrStatus("等待你开始回答…", "notice");
      const rec = $("recording-indicator");
      if (rec) rec.hidden = true;
      // Online preview starts on the first voiced frame (markVoiced), not
      // while the candidate is still silent.
    } else if (S.asr.transport === "online") {
      startOnlineRecognition(true);
    } else if (S.asr.transport === "ws" && !S.asr.ready) {
      setAsrStatus(S.asr.warming ? "本地语音模型加载中…" : "正在连接本地语音识别…", "warming");
    } else if (!S.asr.warming && S.asr.statusKind === "warming") {
      setAsrStatus("");
    }
    // Feed the server "still speaking" ticks so the interviewer can interrupt
    // naturally. Without this, the interrupt path never fires.
    if (S.tickTimer) clearInterval(S.tickTimer);
    S.tickTimer = setInterval(() => {
      if (S.listening && !S.ended && S.ws && S.ws.readyState === 1) {
        S.ws.send(JSON.stringify({ type: "tick", elapsed_ms: Date.now() - S.answerStartedAt, text: currentSpeechText().slice(-800) }));
      }
    }, 2000);
  }

  function stopListening() {
    S.listening = false;
    S.answerPhase = "idle";
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    if (S.micWarnTimer) { clearTimeout(S.micWarnTimer); S.micWarnTimer = null; }
    if (S.asr.transport === "online" || (S.recordMode && S.previewOnly)) stopOnlineRecognition(500);
  }

  async function skipAnswer() {
    if (S.skipInFlight) return;
    S.skipInFlight = true;
    $("btn-finish").disabled = true;
    // A late browser final can arrive while the user is clicking skip in online
    // mode; in record mode browser text is only unverified preview and must
    // never be submitted instead of an explicit skip.
    await new Promise((r) => setTimeout(r, S.recordMode ? 200 : 1200));
    const late = S.recordMode ? "" : onlineTranscript();
    if (late) {
      S.skipAnswerOnNextFinish = false;
      S.skipInFlight = false;
      $("btn-finish").textContent = "说完了";
      $("btn-finish").dataset.action = "finish";
      sendUtterance(late, null, null);
      return;
    }
    S.skipAnswerOnNextFinish = false;
    S.listening = false;
    S.asr.speech.finalText = "";
    S.asr.speech.interimText = "";
    S.asr.speech.finalResultIndex = -1;
    S.asr.speech.ignoreRecognizedResults = true;
    resetCapture();
    clearPartial();
    $("btn-finish").textContent = "说完了";
    $("btn-finish").disabled = true;
    addCaption("system", "本题未识别到内容，已跳过。");
    setAsrStatus("", "");
    if (S.ws && S.ws.readyState === 1) {
      S.ws.send(JSON.stringify({ type: "skip_answer" }));
    } else {
      S.skipInFlight = false;
      showError("本地服务连接中断，正在等待恢复；如果持续失败，请重新打开小场面。");
    }
  }

  function pcm16ToWavBlob(chunks) {
    const total = chunks.reduce((n, c) => n + c.length, 0);
    if (!total) return null;
    const buf = new ArrayBuffer(44 + total);
    const view = new DataView(buf);
    const write = (off, text) => { for (let i = 0; i < text.length; i++) view.setUint8(off + i, text.charCodeAt(i)); };
    write(0, "RIFF"); view.setUint32(4, 36 + total, true); write(8, "WAVE");
    write(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    write(36, "data"); view.setUint32(40, total, true);
    let off = 44;
    for (const c of chunks) { new Uint8Array(buf, off, c.length).set(c); off += c.length; }
    return new Blob([buf], { type: "audio/wav" });
  }

  function stripVoiceFillers(text) {
    return String(text || "")
      .replace(/[嗯呃额]+/g, "")
      .replace(/[，,、\s]{2,}/g, "，")
      .replace(/^[，,、\s]+|[，,、\s]+$/g, "")
      .trim();
  }

  function armRecordSkip() {
    if (!S.recordMode) return;
    S.skipAnswerOnNextFinish = true;
    const btn = $("btn-finish");
    if (btn) { btn.textContent = "跳过本题"; btn.dataset.action = "skip"; btn.disabled = false; }
  }

  async function finishRecordedAnswer(opts = {}) {
    const c = S.capture;
    const reason = opts.reason || "manual";
    if (S.ended || S.disconnected) return;
    if (S.finalizing || S.asr.pending || (!S.listening && !c.active)) {
      if (reason === "manual") {
        clientLog(
          "record finish ignored",
          `phase=${S.answerPhase}; listening=${!!S.listening}; active=${!!c.active}; finalizing=${!!S.finalizing}; pending=${!!S.asr.pending}; manual=${!!S.manualStartNeeded}; playing=${!!S.playing}; session=${S.sessionId || "-"}`
        );
      }
      return;
    }
    if (S.skipAnswerOnNextFinish) {
      if (reason === "manual") skipAnswer();
      return;
    }
    const previewText = onlineTranscript();
    playSfx("submit");
    S.finalizing = true;
    S.listening = false;
    S.asr.pending = true;
    $("btn-finish").disabled = true;
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    clearCaptureTimers();
    if ((c.hadSpeech || previewText) && c.preroll && c.preroll.length) {
      const pre = c.preroll.splice(0);
      c.recoveryPcm.unshift(...pre);
    }
    if (c.carry && c.carry.length >= 2 && (c.hadSpeech || previewText || (c.recoveryPcm && c.recoveryPcm.length))) {
      const even = c.carry.length - (c.carry.length % 2);
      if (even > 0) c.recoveryPcm.push(c.carry.slice(0, even));
    }
    clientLog(
      "Recorded finish",
      `reason=${reason}; phase=${S.answerPhase}; active=${!!c.active}; hadSpeech=${!!c.hadSpeech}; pcm=${c.recoveryPcm ? c.recoveryPcm.length : 0}; samples16k=${c.samples16k || 0}; tap=${c.tapKind || "none"}; tapConn=${!!c.tapConnected}; hasPreview=${previewText ? 1 : 0}; session=${S.sessionId || "-"}`
    );
    stopListening();
    if (S.previewOnly) stopOnlineRecognition(200);
    const wav = (c.recoveryPcm && c.recoveryPcm.length) ? pcm16ToWavBlob(c.recoveryPcm) : null;
    if (wav) stopRecorder().catch(() => {});
    else await Promise.race([stopRecorder(), new Promise((r) => setTimeout(r, 800))]);
    endCapture();
    const metrics = finalizeProsody();
    const spoken = !!((c.hadSpeech && metrics && metrics.speech_ms >= ASR_SPEECH_MIN_MS) || wav);
    if (!spoken || !wav) {
      resetCapture();
      S.finalizing = false;
      S.asr.pending = false;
      S.skipAnswerOnNextFinish = false;
      if (previewText) {
        markPartialUnsubmitted(previewText, "未采到录音 · 未提交");
        requireManualAnswer("未采到有效录音，右侧预览未提交；点「开始回答」重说，或检查麦克风。");
        toast("未采到有效录音，预览已保留但未提交。");
      } else {
        clearPartial();
        requireManualAnswer("没有识别到内容，再试一次吧。");
        toast("没有识别到内容，再试一次吧。");
      }
      return;
    }
    setAsrStatus("录音已结束，正在转写…", "warming");
    try {
      const text = stripVoiceFillers(await deepseekTranscribe(wav));
      if (!text) throw new Error("empty transcript");
      trackEvent("answer_transcribed", { chars: Math.min(2000, text.length), source: "record" });
      S.finalizing = false;
      S.asr.pending = false;
      S.skipAnswerOnNextFinish = false;
      $("btn-finish").textContent = "说完了";
      $("btn-finish").dataset.action = "finish";
      setAsrStatus("");
      sendUtterance(text, metrics, null);
      resetCapture();
    } catch (e) {
      // One immediate retry with the same WAV; transient ASR failures must not
      // erase an answer the user already recorded.
      try {
        const retryText = stripVoiceFillers(await deepseekTranscribe(wav));
        if (retryText && retryText.replace(/[^A-Za-z0-9\u4e00-\u9fff]/g, "").length >= 4) {
          trackEvent("answer_transcribed", { chars: Math.min(2000, retryText.length), source: "retry" });
          S.finalizing = false;
          S.asr.pending = false;
          sendUtterance(retryText, metrics, null);
          resetCapture();
          return;
        }
      } catch (retryError) { /* fall through to visible retry state */ }
      trackEvent("asr_failed", { code: (e && e.code) || "error" });
      clientLog(
        "Recorded ASR failed",
        `session=${S.sessionId || "-"}; code=${e && e.code ? e.code : "error"}; status=${e && e.status ? e.status : ""}; hasPreview=${previewText ? 1 : 0}; msg=${e && e.message ? e.message : ""}`
      );
      resetCapture();
      if (previewText) markPartialUnsubmitted(previewText, "转写失败 · 未提交");
      else clearPartial();
      S.finalizing = false;
      S.asr.pending = false;
      S.skipAnswerOnNextFinish = false;
      setAsrStatus(
        previewText
          ? "转写失败，请重新说一遍（预览已保留，未提交），或点「跳过本题」继续"
          : "转写失败，请重新说一遍，或点「跳过本题」继续",
        "error"
      );
      armRecordSkip();
      if (S.awaiting && !S.ended) startListening(true);
      $("btn-finish").disabled = false;
    }
  }

  // End the current answer: manual "说完了", the VAD silence timer, the 90 s
  // time-budget cut-off, or the hard capture cap. Single-flight: a second call
  // while a final is pending is ignored.
  async function finishAnswer(opts = {}) {
    if (S.recordMode) return finishRecordedAnswer(opts);
    const c = S.capture;
    const reason = opts.reason || "manual";
    if (S.skipAnswerOnNextFinish) {
      // The failure path re-arms capture so the user can retry. VAD/max timers
      // must never turn that arming into an automatic skip: only an explicit
      // click on 「跳过本题」 may advance.
      if (reason === "manual") skipAnswer();
      return;
    }
    if (S.ended || S.disconnected) return;
    if (S.finalizing || S.asr.pending) return;
    if (!S.listening && !S.capture.active) return;
    playSfx("submit");
    S.finalizing = true;
    S.listening = false;
    $("btn-finish").disabled = true;
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    clearAsrNotice();
    clearCaptureTimers();
    const segmentToken = S.capture.token;
    const online = S.asr.transport === "online";
    if (online) {
      await stopOnlineRecognition();
      // SpeechRecognition may deliver its final result just after onend.
      if (!onlineTranscript()) await new Promise((r) => setTimeout(r, 1200));
    }
    const blob = await stopRecorder();
    const recoveryWav = (S.asr.transport === "online" && c && c.recoveryPcm && c.recoveryPcm.length)
      ? pcm16ToWavBlob(c.recoveryPcm) : null;
    endCapture();
    // Prosody is finalized after the capture stop so answer_duration_ms is
    // measured from this answer only.
    const metrics = finalizeProsody();
    const spoken = !!(S.capture.hadSpeech && metrics && metrics.speech_ms >= ASR_SPEECH_MIN_MS) || (online && !!onlineTranscript());
    if (!spoken) {
      // Speech gate: a silent window never becomes a request, a frame or an
      // empty utterance. Tell the user which input was silent instead of
      // silently re-arming forever.
      resetCapture();
      clearPartial();
      S.finalizing = false;
      const label = S.micLabel ? `「${S.micLabel}」` : "当前麦克风";
      flashAsrNotice(`没有检测到语音：${label}没有声音。请回开始页点「测试」或换一个麦克风。`, 7000);
      if (reason === "cut_off") flashAsrNotice("90 秒到：还没听到内容，请用一两句话收尾。", 6000);
      if (S.awaiting && !S.ended) startListening(true);
      else $("btn-finish").disabled = true;
      return;
    }
    if (online) {
      let text = onlineTranscript();
      S.finalizing = false;
      S.asr.pending = false;
      setAsrStatus("");
      // Browser SpeechRecognition can silently abort after a long session.
      // Recover the same recorded answer through DeepSeek ASR instead of
      // submitting an empty utterance.
      if ((recoveryWav || blob) && (!text || S.asr.onlineFailures > 0)) {
        try {
          setAsrStatus("在线字幕中断，正在用录音确认文字…", "warming");
          const payloadBlob = recoveryWav || blob;
          clientLog("ASR recovery payload", `type=${payloadBlob.type || "?"}; bytes=${payloadBlob.size || 0}; wav=${!!recoveryWav}; session=${S.sessionId || "-"}`);
          text = await deepseekTranscribe(payloadBlob);
          if (text) {
            clientLog("Online ASR recovered by DeepSeek", `chars=${text.length}; session=${S.sessionId || "-"}`);
          }
        } catch (e) {
          clientLog("DeepSeek ASR recovery failed", `session=${S.sessionId || "-"}; ${e && e.code ? e.code : "error"}`);
        }
        // Local Whisper is no longer a product path. Do not fall back to a
        // runtime that the installed package does not contain; fail open with
        // the explicit skip action instead.
      }
      if (!text) {
        // Give the browser recognizer one last chance before failing open.
        await new Promise((r) => setTimeout(r, 1200));
        text = onlineTranscript();
      }
      setAsrStatus("");
      if (!text) {
        S.asr.speech.ignoreRecognizedResults = true;
        resetCapture();
        clearPartial();
        flashAsrNotice("在线识别中断，录音也没能恢复。再点一次「跳过本题」继续，或再说一遍。", 8000);
        if (S.awaiting && !S.ended) {
          startListening(true);
          S.skipAnswerOnNextFinish = true;
          $("btn-finish").textContent = "跳过本题";
          $("btn-finish").dataset.action = "skip";
        } else {
          $("btn-finish").disabled = true;
        }
        return;
      }
      sendUtterance(text, metrics, null);
      resetCapture();
      return;
    }
    setAsrStatus("本地转写中…", "neutral");
    let payload = null;
    let failure = null;
    // WS is the primary transport; if it is not ready or fails mid-answer the
    // same audio goes out as one raw-body HTTP request.
    if (S.asr.transport === "ws" && S.asr.ready && S.capture.pcmSent > 0) {
      try {
        payload = await asrFinish();
      } catch (e) {
        failure = e || { code: "ws_failed" };
      }
    }
    // Cancelled (barge-in/mute), torn down, or superseded while the final was
    // in flight: the answer audio is gone, so never send anything.
    if (S.ended || S.disconnected || S.capture.token !== segmentToken || (failure && failure.code === "cancelled")) {
      S.finalizing = false;
      S.asr.pending = false;
      resetCapture();
      clearPartial();
      setAsrStatus("");
      return;
    }
    if (!payload && blob) {
      try {
        payload = await httpTranscribe(blob);
        failure = null;
      } catch (e) {
        failure = failure || e || { code: "http_failed" };
      }
    }
    if (S.ended || S.disconnected || S.capture.token !== segmentToken) {
      S.finalizing = false;
      S.asr.pending = false;
      resetCapture();
      return;
    }
    if (!payload) {
      S.finalizing = false;
      S.asr.pending = false;
      resetCapture();
      const failureCode = (failure && failure.code) || "internal_error";
      // Transient transport/decoder failures must not kill the interview or
      // show the fatal ASR banner. Re-arm listening and ask for a
      // repeat; only real runtime/model failures are fatal.
      if (!ASR_HARD_FAILURES.has(failureCode)) {
        clientLog("ASR transient failure", `code=${failureCode}; session=${S.sessionId || "-"}`);
        flashAsrNotice("这次没转成，请再说一遍。", 5000);
        if (S.awaiting && !S.ended) {
          $("btn-finish").disabled = false;
          startListening(true);
        }
        return;
      }
      asrFail(failure || { code: failureCode, message: "本地转写失败" });
      enterTextMode("");
      return;
    }
    if (metrics && payload.latency_ms != null) metrics.asr_latency_ms = payload.latency_ms;
    const text = typeof payload.transcript_normalized === "string" ? payload.transcript_normalized : "";
    if (payload.empty === true || !text.trim()) {
      // T02 contract: an empty transcript is never sent to the interview engine.
      clientLog(
        "ASR empty transcript",
        `mic=${S.micLabel || "unknown"}; pcm_sent=${S.capture.pcmSent}; speech_ms=${metrics ? metrics.speech_ms : 0}`
      );
      S.finalizing = false;
      S.asr.pending = false;
      clearPartial();
      requireManualAnswer("没有识别到内容，再试一次吧。");
      toast("没有识别到内容，再试一次吧。");
      return;
    }
    S.finalizing = false;
    S.asr.pending = false;
    setAsrStatus("");
    sendUtterance(text, metrics, asrObject(payload));
    resetCapture();
  }

  function handleTimeBudget(msg) {
    const stage = msg.stage || "";
    if (stage === "cut_off" || stage === "cutoff") {
      // D-17/D-30: the cut-off is a real end of answer. Flush the buffered
      // audio/transcript once and then wait for the interviewer's next line.
      flashAsrNotice("回答时间到：正在提交这一段…", 6000);
      if (S.listening || S.capture.active || S.capture.hadSpeech) finishAnswer({ reason: "cut_off" });
      return;
    }
    // "warn" is what app/engine.py emits today; "reminder" is the planned
    // name. Both are silent cues: no speech, no submit, keep listening.
    const seconds = msg.reminder_s || 75;
    flashAsrNotice(`已答 ${seconds} 秒，可以开始收尾：先给结论，再补一个数字。`, 5000);
  }

  function currentSpeechText() {
    if (S.asr.transport === "online") return onlineTranscript();
    return (S.asr.partialText || "").trim();
  }

  function preserveAnswerFragment(reason) {
    if (S.ended || S.disconnected || S.finalizing || !S.awaiting) return;
    const text = currentSpeechText();
    if (!text) return;
    if (S.ws && S.ws.readyState === 1) {
      S.ws.send(JSON.stringify({ type: "answer_fragment", text, reason: reason || "interrupt" }));
    }
    clientLog("answer fragment preserved", `reason=${reason}; chars=${text.length}; session=${S.sessionId || "-"}`);
  }

  function bargeIn() {
    if (!S.playing && !S.queue.length) return;
    clientLog("ASR barge-in", `playing=${S.playing}; queue=${S.queue.length}; finalizing=${S.finalizing}; asrReady=${S.asr.ready}`);
    preserveAnswerFragment("barge_in");
    S.queue.length = 0;
    if (S.currentAudio) {
      try { S.currentAudio.pause(); } catch (e) { /* noop */ }
      S.currentAudio = null;
    }
    S.playing = false;
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "barge_in" }));
    // Discard the interrupted answer's audio and start a fresh capture segment
    // with a new token so a late ASR final can never leak into the UI. Clear
    // finalizing/pending explicitly: a finish that was in flight must not make
    // startListening() bail out and leave capture stopped after barge-in.
    S.finalizing = false;
    S.asr.pending = false;
    if (S.asr.transport === "online") stopOnlineRecognition(300);
    asrCancel(true);
    resetCapture();
    S.awaiting = S.awaiting || "answer";
    startListening(true);
  }

  function replaceCaptionText(el, text) {
    if (!el) return;
    const who = el.querySelector(".who");
    el.textContent = "";
    if (who) el.appendChild(who);
    el.appendChild(document.createTextNode(text));
  }

  async function refineCaption(text, capEl, qIndex) {
    if (!text || !capEl || !S.settings || S.settings.refine_answers === false) return;
    const q = S.currentQuestion;
    try {
      const resp = await fetch("/api/refine-text", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, question: q ? q.text : "", context: (S.profile && S.profile.background) || "" }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok || !data.text || data.text === text) return;
      replaceCaptionText(capEl, data.text);
      if (S.ws && S.ws.readyState === 1) {
        S.ws.send(JSON.stringify({ type: "refined_answer", text: data.text, question_index: qIndex }));
      }
    } catch (e) { /* refinement is optional */ }
  }

  function restoreFinishButton() {
    S.skipAnswerOnNextFinish = false;
    const btn = $("btn-finish");
    if (btn) { btn.textContent = "说完了"; btn.dataset.action = "finish"; btn.disabled = false; }
  }

  function sendUtterance(text, metrics, asrObj) {
    if (!text || S.ended) return;
    stopListening();
    S.awaiting = null;
    S.asr.speech.finalText = "";
    S.asr.speech.interimText = "";
    S.asr.speech.finalResultIndex = -1;
    S.asr.speech.ignoreRecognizedResults = true;
    S.skipAnswerOnNextFinish = false;
    clearPartial();
    const capEl = addCaption("me", text);
    S.lastUserCaption = capEl;
    const qIndex = S.currentQuestion ? S.currentQuestion.index : null;
    if (S.ws && S.ws.readyState === 1) {
      const msg = { type: "user_utterance", text, metrics: metrics || null, tone: classifyTone(metrics) };
      // Additive per T02's consumer contract (D-29); old clients omit it.
      if (asrObj) msg.asr = asrObj;
      if (S.pendingClarification && !S.clarificationUsed) {
        msg.type = "clarification";
        S.pendingClarification = false;
        S.clarificationUsed = true;
        setClarifyButton(true);
      }
      S.ws.send(JSON.stringify(msg));
    }
    refineCaption(text, capEl, qIndex);
  }

  function showTextFallback() {
    // Removed on purpose: speech recognition is foundational, and a floating
    // text box must never leak onto the setup/ended screens.
    const box = $("text-fallback");
    if (box) box.remove();
  }

  // --------------------------------------------------------------- dialogue
  function enqueue(msg) {
    if (S.disconnected || S.ended) return;
    S.queue.push(msg);
    playQueue();
  }

  function browserSpeechFallback(text) {
    return new Promise((resolve) => {
      const synth = window.speechSynthesis;
      const Utter = window.SpeechSynthesisUtterance;
      if (!synth || !Utter || !text) { resolve(false); return; }
      let done = false;
      const finish = (ok) => { if (done) return; done = true; try { synth.cancel(); } catch (e) { /* noop */ } resolve(ok); };
      try {
        const voices = (synth.getVoices ? synth.getVoices() : []).filter((v) => /^zh|chinese|中文/i.test(`${v.lang || ""} ${v.name || ""}`));
        // If the machine has no Chinese local voice, do not surprise the user
        // with a default English/system voice.
        if (!voices.length) { finish(false); return; }
        const preferred = voices.find((v) => /xiaoxiao|yunxi|huihui|yaoyao|zh-cn/i.test(`${v.name || ""} ${v.lang || ""}`)) || voices[0];
        const u = new Utter(String(text).slice(0, 220));
        u.lang = "zh-CN";
        u.rate = 0.95;
        u.pitch = 1.0;
        // Local browser voices can be much louder than Edge TTS; keep the
        // fallback deliberately quieter.
        u.volume = 0.55;
        if (preferred) u.voice = preferred;
        u.onend = () => finish(true);
        u.onerror = () => finish(false);
        synth.cancel();
        synth.speak(u);
        setTimeout(() => finish(false), 15000);
      } catch (e) { finish(false); }
    });
  }

  async function playQueue() {
    if (S.playing || S.disconnected) return;
    const item = S.queue.shift();
    if (!item) {
      S.forceInterrupting = false;
      if (S.ended) { showEnded(); return; }
      if (S.awaiting && S.lineAudioUnavailable) {
        requireManualAnswer("面试官语音未播放，请阅读字幕；点「开始回答」继续。");
        return;
      }
      if (S.awaiting && !S.manualStartNeeded) {
        S.agentEndedAt = performance.now();
        startListening(true);
      }
      return;
    }
    if (item.kind !== "interrupt") S.forceInterrupting = false;
    S.playing = true;
    S.listening = false;
    stopListening();
    if (item.pause_before_ms) await sleep(item.pause_before_ms);
    $("wave").classList.add("on");
    $("avatar-ring").classList.remove("thinking");
    if (item.text) addCaption("agent", item.text);

    // R01/D-16: the interviewer speaks only through T01's configured voice.
    // `speech` is authoritative; a line is played only when its state is
    // "ready". There is deliberately no exception for fillers either.
    const speech = item.speech || null;
    const url = speech
      ? (speech.state === "ready" ? speech.audio_url : null)
      : item.audio_url;
    if (!url) {
      if (speech && speech.state === "unavailable") noteLineAudioUnavailable(speech);
      // No local browser voice: it is unpredictable and often much louder or
      // more robotic than the configured interviewer voice. Captions remain.
      S.playing = false;
      $("wave").classList.remove("on");
      toast("面试官走神了，稍等一下...");
      playQueue();
      return;
    }

    const audio = new Audio(url);
    S.currentAudio = audio;
    let watchdog = null;
    const clearWatchdog = () => {
      if (watchdog) { clearTimeout(watchdog); watchdog = null; }
    };
    const done = () => {
      if (S.currentAudio !== audio) return;
      clearWatchdog();
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      playQueue();
    };
    const failed = () => {
      if (S.currentAudio !== audio) return;
      clearWatchdog();
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      if (!item._playRetry) {
        item._playRetry = true;
        toast("面试官走神了，稍等一下...");
        S.queue.unshift(item);
        setTimeout(playQueue, 700);
        return;
      }
      // Keep the caption, tell the candidate once, and require a manual
      // "开始回答" instead of silently recording without audio.
      S.lineAudioUnavailable = true;
      clientLog("interviewer audio playback failed", `session=${S.sessionId || "-"}`);
      toast("面试官走神了，字幕已保留，请阅读后继续。");
      playQueue();
    };
    // A stalled media element must not leave the call in "interviewer is
    // speaking" forever (which also disables the finish button). 20s is longer
    // than any normal interviewer line; after that the caption remains and the
    // queue continues.
    watchdog = setTimeout(failed, 20000);
    audio.onended = done;
    audio.onerror = failed;
    try {
      await audio.play();
    } catch (e) {
      failed();
    }
  }

  // Non-blocking Chinese notice for an unavailable interviewer voice (R01).
  function requireManualAnswer(message) {
    stopListening();
    endCapture();
    resetCapture();
    S.listening = false;
    S.manualStartNeeded = true;
    S.lineAudioUnavailable = false;
    if (!S.awaiting) S.awaiting = "answer";
    const btn = $("btn-finish");
    if (btn) { btn.textContent = "开始回答"; btn.dataset.action = "start"; btn.disabled = false; }
    setAsrStatus(message, "error");
  }

  function noteLineAudioUnavailable(speech) {
    const code = speech && speech.error && speech.error.code ? `（${speech.error.code}）` : "";
    S.lineAudioUnavailable = true;
    clientLog("interviewer audio unavailable", `code=${code || "unknown"}`);
    toast("面试官走神了，稍等一下...");
  }

  function connectWS(cfg) {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/interview`);
    S.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "start", config: cfg }));
    ws.onmessage = (ev) => {
      try { handleMessage(JSON.parse(ev.data)); } catch (e) { /* ignore */ }
    };
    ws.onclose = () => {
      // Ignore a close from a socket that has already been replaced by the
      // next session; otherwise a second start would show a false disconnect.
      if (ws !== S.ws) return;
      if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
      if (S.suppressCloseError) { S.suppressCloseError = false; return; }
      if (S.ended) return;
      showError("连接断开了。请确认本地服务还在运行，然后刷新页面重试。");
      if (S.sessionStarted) {
        endLocally("disconnected");
      } else {
        S.connecting = false;
        S.ws = null;
        stopAllAudio();
        releaseCaptureAndMic();
        screen("setup");
        updateReady();
      }
    };
    ws.onerror = () => {
      if (ws !== S.ws) return;
      showError("和本地服务的连接出错。");
    };
  }

  function handleMessage(msg) {
    switch (msg.type) {
      case "preparing":
        $("call-state").textContent = "正在接通";
        if (msg.message) $("call-sub").textContent = msg.message;
        break;
      case "session_started":
        S.sessionId = msg.session_id;
        S.mode = msg.mode;
        clientLog("ASR session", `session=${S.sessionId}; mic=${S.micLabel || "unknown"}; device=${S.micDeviceId || "default"}`);
        S.sessionStarted = true;
        S.connecting = false;
        S.startedAt = Date.now();
        $("call-state").textContent = "通话中";
        if (S.timerId) clearInterval(S.timerId);
        S.timerId = setInterval(() => { $("call-timer").textContent = fmtClock((Date.now() - S.startedAt) / 1000); }, 1000);
        if (S.heartbeat) clearInterval(S.heartbeat);
        S.heartbeat = setInterval(() => {
          if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "ping" }));
        }, 10000);
        // One ASR socket per interview, reused across answers.
        if (S.asr.transport === "ws" && !S.asr.blocked) asrConnect();
        break;
      case "line":
        // Mark an unavailable line immediately; `listen` can arrive before
        // the async audio queue runs, and must not auto-open the mic.
        if (msg.speech && msg.speech.state === "unavailable") S.lineAudioUnavailable = true;
        if (msg.kind === "interrupt") {
          // The interviewer is taking the floor. Stop capture, preserve what
          // the candidate already said, and make the line impossible to
          // cancel by continued speech.
          preserveAnswerFragment("interrupt");
          S.forceInterrupting = true;
          S.listening = false;
          stopListening();
          setCutState(true);
          if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "interrupt_ack", stopped: true }));
        }
        if (msg.text) {
          if (msg.kind !== "clarification" && msg.kind !== "question_repeat") resetClarifyButton();
          S.currentQuestion = {
            index: Number.isFinite(Number(msg.question_index)) ? Number(msg.question_index) : -1,
            text: String(msg.text),
          };
          updateCallChrome();
          if (msg.kind === "interrupt") setCutState(true, 4000);
          else setCutState(false);
          S.questionTags = [];
          renderAnswerFeedback();
          loadQuestionFeedback();
        }
        enqueue(msg);
        break;
      case "filler":
        if (S.disconnected || S.ended) break;
        // A filler without audio is ignored, never spoken by the browser.
        if (!msg.audio_url) break;
        S.queue.unshift({ audio_url: msg.audio_url, kind: "filler", pause_before_ms: 0 });
        playQueue();
        break;
      case "time_budget":
        handleTimeBudget(msg);
        break;
      case "listen":
        if (msg.on) {
          // "closing" is a normal answer turn: same capture, same auto-submit.
          S.awaiting = msg.awaiting || "answer";
          S.canBargeIn = S.allowBargeIn === true;
          if (S.lineAudioUnavailable) {
            requireManualAnswer("面试官语音未播放，请阅读字幕；点「开始回答」继续。");
          } else if (!S.playing && !S.queue.length) {
            S.agentEndedAt = performance.now();
            startListening(true);
          }
        } else {
          S.awaiting = null;
          stopListening();
        }
        break;
      case "ended":
        if (S.ended) break;
        S.ended = true;
        S.endReason = msg.reason;
        S.connecting = false;
        if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
        if (S.timerId) clearInterval(S.timerId);
        stopListening();
        invalidateHistory();
        if (!S.playing && !S.queue.length) showEnded();
        break;
      case "report":
        invalidateHistory();
        if (S.sessionId && S.completedSession !== S.sessionId) {
          S.completedSession = S.sessionId;
          setFirstRunPending(false);
          const r = msg.report || {};
          const qs = Array.isArray(r.per_question) ? r.per_question.length : 0;
          trackEvent("interview_complete", { questions: qs, score: Number.isFinite(Number(r.score)) ? Number(r.score) : null });
        }
        renderReport(msg.report);
        if (!S.ended) openDrawer("drawer-report");
        else endedReportStatus("已生成");
        break;
      case "report_progress":
        setReportStage(msg.message || "正在整理这场面试…");
        break;
      case "error":
        S.connecting = false;
        if (S.ended && /复盘|报告/.test(msg.message || "")) {
          showEndedReportError(msg.message);
        }
        showError(msg.message || "出错了");
        if (!S.sessionStarted) {
          S.suppressCloseError = true;
          if (S.ws) { try { S.ws.close(); } catch (e) { /* noop */ } S.ws = null; }
          if (S.timerId) { clearInterval(S.timerId); S.timerId = null; }
          stopAllAudio();
          screen("setup");
          updateReady();
        }
        break;
      default:
        break;
    }
  }

  function showEnded() {
    if (S.disconnected) return;
    S.ended = true;
    const fb = $("answer-feedback");
    if (fb) fb.hidden = true;
    screen("ended");
    const sec = S.startedAt ? Math.round((Date.now() - S.startedAt) / 1000) : 0;
    $("ended-meta").textContent = `通话时长 ${fmtClock(sec)}`;
    syncEndedFeedbackLink();
    releaseCaptureAndMic();
    S.answerPhase = "idle";
    const host = reportHost();
    if (host && !host.querySelector(".report-sheet") && !host.querySelector(".report-loading")) {
      host.innerHTML = `<div class="report-loading"><div class="spinner"></div><div id="ended-report-stage">正在整理这场面试…</div></div>`;
    }
    endedReportStatus("正在整理这场面试…");
    playSfx("report");
    ensureAutoReport();
  }

  // ------------------------------------------------------- report adapters
  // T04 publishes `schema_version: 2` + `score_band`; v1 rows have neither.
  // Every reader below degrades to an em dash or an omitted line, and a
  // malformed report must never throw out of renderReport.
  const BADGE_LABELS = {
    relevance: { on_topic: "答到点上", partial: "部分偏题", off_topic: "跑题", missed_clue: "漏线索" },
    first: { direct: "答", hedged: "半答", no: "没答" },
    correction: { corrected: "纠正了错误前提", accepted_false: "接受了错误前提", partial: "未纠正前提" },
  };
  const HISTORY_STATUS = {
    scored: "已评分",
    legacy: "旧版",
    insufficient: "未评分",
    missing: "无复盘",
    unreadable: "复盘损坏",
  };

  function numOrNull(value) {
    return typeof value === "number" && isFinite(value) ? value : null;
  }

  function intOrNull(value) {
    const n = numOrNull(value);
    return n === null ? null : Math.round(n);
  }

  function fmtDate(ts) {
    const d = ts ? new Date(ts * 1000) : null;
    if (!d || isNaN(d.getTime())) return "";
    return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, "0")}.${String(d.getDate()).padStart(2, "0")}`;
  }

  function fmtShortDate(ts) {
    const d = ts ? new Date(ts * 1000) : null;
    if (!d || isNaN(d.getTime())) return "";
    return `${String(d.getMonth() + 1).padStart(2, "0")}.${String(d.getDate()).padStart(2, "0")}`;
  }

  function signed(value) {
    const n = intOrNull(value);
    if (n === null) return "—";
    if (n > 0) return `+${n}`;
    if (n < 0) return `−${Math.abs(n)}`;
    return "0";
  }

  function clampScore(value) {
    return Math.max(0, Math.min(100, value));
  }

  // The single classifier: v2 -> insufficient|v2, no marker + old dimensions -> legacy.
  function reportKind(report, error) {
    if (error === "unreadable") return "unknown";
    if (!report || typeof report !== "object" || Array.isArray(report)) return "unknown";
    const schema = Number(report.schema_version);
    const hasBlocks = Array.isArray(report.blocks) && report.blocks.some((b) => b && typeof b === "object");
    if ((Number.isFinite(schema) && schema >= 2) || hasBlocks) {
      return report.insufficient ? "insufficient" : "v2";
    }
    if (report.insufficient) return "insufficient";
    if (Array.isArray(report.dimensions) || Array.isArray(report.qa)) return "legacy";
    return "unknown";
  }

  function reportSourceLabel(source) {
    if (source === "llm") return "模型评估";
    if (source === "rules") return "规则估算";
    if (source === "mixed") return "混合评估（部分题规则兜底）";
    return "";
  }

  function reportMeta(report) {
    const bits = [];
    if (report.questions_asked) bits.push(`${report.questions_asked} 个问题`);
    if (report.answers) bits.push(`${report.answers} 次回答`);
    if (report.duration_sec) bits.push(`${Math.round(report.duration_sec / 60)} 分钟`);
    return bits.join(" · ");
  }

  function reportHost() {
    if (S.reportTarget) return S.reportTarget;
    const ended = $("screen-ended");
    const endedBody = $("ended-report-body");
    if (ended && endedBody && ended.classList.contains("active")) return endedBody;
    return $("report-body");
  }

  function endedReportStatus(text) {
    const el = $("ended-report-status");
    if (el) el.textContent = text;
    const stage = $("ended-report-stage");
    if (stage) stage.textContent = text;
  }

  function ensureAutoReport() {
    if (!S.sessionStarted || S.ended === false || S.disconnected || S.reportAutoRequested) return;
    if (!S.ws || S.ws.readyState !== 1) return;
    requestReport({ auto: true });
  }

  function showReportLoading(text) {
    const host = reportHost();
    const message = text || "正在整理这场面试…";
    host.innerHTML = `
      <div class="report-loading">
        <div class="spinner"></div>
        <div id="report-stage">${escapeHtml(message)}</div>
      </div>`;
    if (host === $("report-body")) openDrawer("drawer-report");
    else endedReportStatus(message);
  }

  function setReportStage(text) {
    const host = reportHost();
    if (!host.querySelector(".report-loading")) showReportLoading(text);
    const el = host.querySelector("#report-stage");
    if (el) el.textContent = text;
    if (host !== $("report-body")) endedReportStatus(text);
  }

  function showEndedReportError(message) {
    const host = reportHost();
    const safe = escapeHtml(message || "复盘生成失败，请重试。");
    host.innerHTML = `<div class="ended-report-error"><p>${safe}</p><button class="paper-btn" id="btn-retry-report" type="button">重试</button></div>`;
    endedReportStatus("复盘生成失败");
    const btn = $("btn-retry-report");
    if (btn) btn.onclick = () => requestReport({ auto: false });
  }

  function reportToMarkdown(report) {
    const kind = reportKind(report, S.report.error);
    if (kind === "v2" || kind === "insufficient") return reportMarkdownV2(report);
    return reportMarkdownLegacy(report);
  }

  function reportMarkdownLegacy(report) {
    const lines = ["# 小场面复盘", ""];
    lines.push(`- 分数：${report.score != null ? report.score : "—"}`);
    lines.push(`- 版本：旧版评分（内容 / 结构 / 流畅 / 表达）`);
    const meta = reportMeta(report);
    if (meta) lines.push(`- 场次：${meta}`);
    if (report.source) lines.push(`- 来源：${reportSourceLabel(report.source) || report.source}`);
    if (report.summary) lines.push(`- 总评：${report.summary}`);
    lines.push("", "## 维度");
    (report.dimensions || []).forEach((d) => lines.push(`- ${d.name}：${Math.round(d.score || 0)}${d.comment ? `（${d.comment}）` : ""}`));
    if ((report.events || []).length) {
      lines.push("", "## 事件");
      report.events.forEach((e) => lines.push(`- ${evLabel(e.kind)}${evDetail(e.kind, e.detail) ? "：" + evDetail(e.kind, e.detail) : ""}`));
    }
    if ((report.qa || []).length) {
      lines.push("", "## 逐题");
      report.qa.forEach((q, i) => {
        lines.push(`### 第 ${i + 1} 题 · ${q.question}`, q.answer || "—", "");
      });
    }
    if (report.expression) lines.push("", "## 表达", exprText(report.expression));
    lines.push("", `> ${report.disclaimer || "结果仅作参考。"}`);
    return lines.join("\n");
  }

  function reportMarkdownV2(report) {
    const lines = ["# 小场面复盘", ""];
    const band = report.score_band && report.score_band.label;
    lines.push(`- 分数：${report.score != null ? report.score : "—"}${band ? `（${band}）` : ""}`);
    const meta = reportMeta(report);
    if (meta) lines.push(`- 场次：${meta}`);
    if (report.source) lines.push(`- 来源：${reportSourceLabel(report.source) || report.source}`);
    const baseline = report.baseline && typeof report.baseline === "object" ? report.baseline : {};
    const refs = [];
    if (baseline.training_line != null) refs.push(`训练线 ${baseline.training_line}`);
    const personal = baseline.personal && typeof baseline.personal === "object" ? baseline.personal : {};
    if (personal.median != null) refs.push(`个人中位 ${personal.median}`);
    if (baseline.delta_vs_personal != null) refs.push(`本场较基线 ${signed(baseline.delta_vs_personal)}`);
    if (refs.length) lines.push(`- 参照：${refs.join(" · ")}`);
    if (report.reason) lines.push(`- 未评分原因：${report.reason}`);
    if (report.summary) lines.push(`- 总评：${report.summary}`);
    if ((report.blocks || []).length) {
      lines.push("", "## 板块");
      report.blocks.forEach((b) => {
        if (!b || typeof b !== "object") return;
        lines.push(`- ${b.name || b.key}：${b.score != null ? b.score : "—"}${b.one_liner ? `（${b.one_liner}）` : ""}`);
      });
    }
    const focus = report.next_focus;
    if (focus && typeof focus === "object" && (focus.title || focus.drill)) {
      lines.push("", "## 下一场只练一件事");
      if (focus.title) lines.push(`- ${focus.title}`);
      if (focus.why) lines.push(`- 为什么：${focus.why}`);
      if (focus.drill) lines.push(`- 怎么练：${focus.drill}`);
      if ((focus.evidence || []).length) lines.push(`- 证据：${focus.evidence.join("、")}`);
    }
    const questions = (report.per_question || []).filter((q) => q && typeof q === "object");
    if (questions.length) {
      lines.push("", "## 逐题");
      questions.forEach((q, i) => {
        const index = q.index != null ? q.index : i + 1;
        lines.push(`### Q${index} · ${q.question || ""}`);
        const badges = diagBadges(q, report);
        if (badges.length) lines.push(`- 诊断：${badges.map((b) => `${b.label} ${b.value}`).join("；")}`);
        const ev = q.evaluation && typeof q.evaluation === "object" ? q.evaluation : {};
        const rel = ev.relevance && typeof ev.relevance === "object" ? ev.relevance : {};
        if (rel.what_asked || rel.what_answered) lines.push(`- 问：${rel.what_asked || q.question || ""}；答：${rel.what_answered || ""}`);
        (q.attempts || []).forEach((a) => {
          if (!a || typeof a !== "object") return;
          lines.push(`- ${a.kind === "retry" ? "重答" : "首答"}${a.score != null ? `（${a.score} 分）` : ""}：${a.answer || "—"}`);
        });
        if (q.anchor && q.anchor.text) lines.push(`- 更好的答法：${q.anchor.text}`);
        if (Array.isArray(rel.missing) && rel.missing.length) lines.push(`- 缺：${rel.missing.join("、")}`);
        if (q.advice) lines.push(`- 建议：${q.advice}`);
        lines.push("");
      });
    }
    if ((report.events || []).length) {
      lines.push("", "## 事件");
      report.events.forEach((e) => lines.push(`- ${evLabel(e.kind)}${evDetail(e.kind, e.detail) ? "：" + evDetail(e.kind, e.detail) : ""}`));
    }
    if (report.expression) lines.push("", "## 表达（仅参考，不计分）", exprText(report.expression));
    lines.push("", `> ${report.disclaimer || "结果仅作参考。"}`);
    return lines.join("\n");
  }

  async function copyText(text, btn, idleLabel) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); } catch (err) { /* noop */ }
      ta.remove();
    }
    if (btn) {
      btn.textContent = "已复制";
      clearTimeout(btn._t);
      btn._t = setTimeout(() => (btn.textContent = idleLabel || "复制复盘"), 1600);
    }
  }

  function animateScore(el) {
    if (!el) return;
    const target = +el.dataset.score || 0;
    if (!target || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      el.textContent = target ? String(target) : "—";
      return;
    }
    const start = performance.now();
    const dur = 780;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / dur);
      el.textContent = String(Math.round(target * (1 - Math.pow(1 - p, 3))));
      if (p < 1) requestAnimationFrame(tick);
      else el.textContent = String(target);
    };
    requestAnimationFrame(tick);
  }

  function reportSessionId() {
    if (S.report && S.report.session && S.report.session.id != null) return S.report.session.id;
    return S.sessionId || null;
  }

  let shareReturnFocus = null;
  function openSharePreview(sid) {
    const modal = $("share-modal");
    const frame = $("share-modal-frame");
    if (!modal || !frame) return;
    shareReturnFocus = document.activeElement;
    frame.src = `/share-preview.html?session=${encodeURIComponent(sid)}&embedded=1`;
    modal.hidden = false;
    document.body.classList.add("share-modal-open");
    const close = $("share-modal-close");
    if (close) close.focus();
  }

  function closeSharePreview() {
    const modal = $("share-modal");
    const frame = $("share-modal-frame");
    if (modal) modal.hidden = true;
    if (frame) frame.src = "about:blank";
    document.body.classList.remove("share-modal-open");
    if (shareReturnFocus && shareReturnFocus.focus) {
      try { shareReturnFocus.focus(); } catch (e) { /* noop */ }
    }
    shareReturnFocus = null;
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin) return;
    if (event.data && event.data.type === "xcm-share-close") closeSharePreview();
  });

  function addShareButton() {
    const sid = reportSessionId();
    if (!sid) return;
    const row = reportHost().querySelector(".sheet-title-row");
    if (!row || row.querySelector("#btn-share-report")) return;
    const copy = row.querySelector("#btn-copy-report");
    let actions = row.querySelector(".sheet-actions");
    if (!actions) {
      actions = document.createElement("div");
      actions.className = "sheet-actions";
      if (copy) {
        copy.parentNode.insertBefore(actions, copy);
        actions.appendChild(copy);
      } else {
        row.appendChild(actions);
      }
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "paper-btn";
    btn.id = "btn-share-image";
    btn.textContent = "点击分享结果";
    btn.onclick = () => openSharePreview(sid);
    actions.appendChild(btn);
    const compat = document.createElement("button");
    compat.type = "button";
    compat.className = "paper-btn";
    compat.id = "btn-share-report";
    compat.textContent = "分享版";
    compat.hidden = true;
    actions.appendChild(compat);
  }

  function sheetTopHtml(date) {
    return `<div class="sheet-top"><span>小场面 · 面试复盘</span><span>${escapeHtml(date)}</span></div>`;
  }

  function reportActionsHtml() {
    return `<div class="sheet-actions"><button class="paper-btn" id="btn-copy-report" type="button">复制复盘</button></div>`;
  }

  function sheetFootHtml(date, report) {
    const u = report && report.model_usage;
    let usage = "";
    if (u && (u.calls || u.total_tokens || u.prompt_tokens || u.completion_tokens)) {
      const total = u.total_tokens || ((u.prompt_tokens || 0) + (u.completion_tokens || 0));
      const mtok = (total / 1000000).toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
      const cny = (u.estimated_cny != null) ? ` · 约 ¥${Number(u.estimated_cny).toFixed(4)}` : "";
      usage = `<span class="sheet-usage">本场模型 ${u.calls || 0} 次 · ${mtok}M tok（输入 ${Math.round((u.prompt_tokens || 0) / 1000)}k / 输出 ${Math.round((u.completion_tokens || 0) / 1000)}k）${cny} · 不含 ASR/TTS</span>`;
    }
    return `<div class="sheet-foot"><span>结果仅作参考</span><span>只存本机 · ${escapeHtml(date)}</span>${usage}</div>`;
  }

  function reportSub(report, session, suffix) {
    const bits = [session && session.role ? session.role : "", reportMeta(report), reportSourceLabel(report.source), suffix || ""];
    return bits.filter(Boolean).join(" · ");
  }

  function referenceLineHtml(report) {
    const baseline = report.baseline && typeof report.baseline === "object" ? report.baseline : {};
    const parts = [];
    if (baseline.training_line != null) parts.push(`训练线 ${intOrNull(baseline.training_line)}`);
    const personal = baseline.personal && typeof baseline.personal === "object" ? baseline.personal : {};
    const median = intOrNull(personal.median);
    if (median !== null) {
      parts.push(`个人中位 ${median}${personal.sufficient === false ? "（临时）" : ""}`);
    } else if (personal.note) {
      parts.push(String(personal.note));
    }
    if (baseline.delta_vs_personal != null) parts.push(`本场较基线 ${signed(baseline.delta_vs_personal)}`);
    if (!parts.length) return "";
    return `<div class="ref-line pass-line">${escapeHtml(parts.join(" · "))}</div>`;
  }

  function scoreRowHtml(report) {
    const score = intOrNull(report.score);
    const band = report.score_band && typeof report.score_band === "object" ? report.score_band : null;
    const stamp = band && band.label ? `<div class="band-stamp yf-band">${escapeHtml(band.label)}</div>` : "";
    return `<div class="score-row yf-score">
      <div class="score-big yf-score-big" id="report-score" data-score="${score === null ? 0 : score}">0</div>
      <div class="score-side yf-score-side">${stamp}${referenceLineHtml(report)}<div class="score-note yf-score-note">${escapeHtml(report.disclaimer || "结果仅作参考。")}</div></div>
    </div>`;
  }

  function blockRowsHtml(report) {
    const blocks = (report.blocks || []).filter((b) => b && typeof b === "object");
    if (!blocks.length) return "";
    return `<div class="dim-list block-list yf-dim-list">${blocks.map((b) => {
      const score = intOrNull(b.score);
      return `<div class="dim-row block-row yf-dim" data-block-key="${escapeHtml(b.key || "")}">
        <span class="nm yf-dim-name">${escapeHtml(b.name || b.key || "")}</span>
        <div class="eq-bar yf-dim-track"><i style="width:${score === null ? 0 : clampScore(score)}%"></i></div>
        <span class="sc yf-dim-score">${score === null ? "—" : score}</span>
        ${b.one_liner ? `<div class="dim-comment yf-dim-note">${escapeHtml(b.one_liner)}</div>` : ""}
      </div>`;
    }).join("")}</div>`;
  }

  function nextActionHtml(report) {
    const focus = report.next_focus && typeof report.next_focus === "object" ? report.next_focus : null;
    if (!focus || (!focus.title && !focus.drill)) return "";
    const evidence = Array.isArray(focus.evidence) ? focus.evidence.filter(Boolean).slice(0, 3) : [];
    return `<div class="next-action yf-next">
      <div class="advice-label yf-next-k">下一场只练一件事</div>
      ${focus.title ? `<h3>${escapeHtml(focus.title)}</h3>` : ""}
      ${focus.why ? `<p>${escapeHtml(focus.why)}</p>` : ""}
      ${focus.drill ? `<p class="next-drill yf-next-drill">${escapeHtml(focus.drill)}</p>` : ""}
      ${evidence.length ? `<div class="next-evidence yf-next-ev">${evidence.map((e) => `<span>${escapeHtml(e)}</span>`).join("")}</div>` : ""}
    </div>`;
  }

  function expressionSectionHtml(report) {
    if (!report.expression) return "";
    const text = exprText(report.expression);
    if (!text) return "";
    return `<div class="sheet-section yf-evidence"><h4>表达数据 · 仅参考</h4><div class="qa-item yf-ev-item"><div class="a">${escapeHtml(text)}</div><div class="meta">声音数据仅作参考，不计分。</div></div></div>`;
  }

  function evidenceSectionsHtml(report) {
    const out = [];
    const events = (report.events || []).filter((e) => e && typeof e === "object").map((e) => `<p>${evLabel(e.kind)}${evDetail(e.kind, e.detail) ? " · " + escapeHtml(evDetail(e.kind, e.detail)) : ""}</p>`).join("");
    if (events) out.push(`<div class="sheet-section yf-evidence"><h4>事件</h4><div class="qa-item yf-ev-item"><div class="a">${events}</div></div></div>`);
    const transcript = (report.transcript || []).filter((t) => t && typeof t === "object").map((t) => `<p><b>${t.role === "agent" ? "面试官" : "我"}：</b>${escapeHtml(t.text)}</p>`).join("");
    if (transcript) out.push(`<div class="sheet-section yf-evidence"><h4>逐字稿</h4><div class="transcript yf-transcript">${transcript}</div></div>`);
    const expression = expressionSectionHtml(report);
    if (expression) out.push(expression);
    return out.join("");
  }

  function diagBadges(question, report) {
    const ev = question.evaluation && typeof question.evaluation === "object" ? question.evaluation : {};
    const out = [];
    const rel = ev.relevance && typeof ev.relevance === "object" ? ev.relevance : null;
    if (rel && rel.value) {
      out.push({ kind: "relevance", label: "切题", value: BADGE_LABELS.relevance[rel.value] || String(rel.value), raw: rel.value });
    }
    const first = ev.first_sentence && typeof ev.first_sentence === "object" ? ev.first_sentence : null;
    if (first && first.verdict) {
      out.push({ kind: "first", label: "第一句", value: BADGE_LABELS.first[first.verdict] || String(first.verdict), raw: first.verdict });
    }
    const duration = ev.duration && typeof ev.duration === "object" ? ev.duration : null;
    const seconds = duration ? numOrNull(duration.seconds) : null;
    if (seconds !== null) {
      const over = !!duration.timed_out || !!duration.over_budget;
      const suffix = duration.timed_out ? " · 超时" : duration.over_budget ? " · 超预算" : "";
      out.push({ kind: "duration", label: "时长", value: `${Math.round(seconds)} 秒${suffix}`, raw: over ? "over" : "ok" });
    }
    const correction = ev.correction && typeof ev.correction === "object" ? ev.correction : null;
    if (correction && correction.verdict && correction.verdict !== "not_applicable") {
      out.push({ kind: "correction", label: "前提", value: BADGE_LABELS.correction[correction.verdict] || String(correction.verdict), raw: correction.verdict });
    }
    const retry = (question.attempts || []).find((a) => a && a.kind === "retry");
    if (retry) {
      const delta = retry.score != null && question.score != null ? signed(retry.score - question.score) : "已重答";
      out.push({ kind: "retry", label: "重答", value: delta, raw: "retry" });
    }
    return out;
  }

  function badgesHtml(badges) {
    return badges.map((b) => `<span class="diag-badge" data-kind="${escapeHtml(b.kind)}" data-value="${escapeHtml(b.raw)}"><b>${escapeHtml(b.label)}</b>${escapeHtml(b.value)}</span>`).join("");
  }

  function anchorChips(anchor) {
    const cover = Array.isArray(anchor.must_cover) ? anchor.must_cover.filter(Boolean).slice(0, 3) : [];
    const avoid = Array.isArray(anchor.avoid) ? anchor.avoid.filter(Boolean).slice(0, 2) : [];
    if (!cover.length && !avoid.length) return "";
    return `<div class="anchor-lists">
      ${cover.length ? `<div class="anchor-list"><span>要点</span>${cover.map((c) => `<em>${escapeHtml(c)}</em>`).join("")}</div>` : ""}
      ${avoid.length ? `<div class="anchor-list avoid"><span>避免</span>${avoid.map((c) => `<em>${escapeHtml(c)}</em>`).join("")}</div>` : ""}
    </div>`;
  }

  function attemptHtml(attempt) {
    const kind = attempt.kind === "retry" ? "retry" : "first";
    const label = kind === "retry" ? "重答" : "首答";
    const score = intOrNull(attempt.score);
    const answer = String(attempt.answer || "");
    const long = answer.length > 240;
    const notes = (attempt.problems || []).filter(Boolean);
    const delta = kind === "retry" && attempt.delta != null ? `<span class="attempt-delta">${signed(attempt.delta)}</span>` : "";
    return `<div class="attempt" data-kind="${kind}">
      <div class="attempt-head"><span class="attempt-label">${label}</span><span class="attempt-score">${score === null ? "—" : score}</span>${delta}</div>
      <p class="attempt-text${long ? " clamp" : ""}">${answer ? escapeHtml(answer) : "—"}</p>
      ${long ? '<button class="link-btn attempt-more" type="button">展开</button>' : ""}
      ${notes.length ? `<div class="attempt-notes">${notes.map((n) => escapeHtml(n)).join(" · ")}</div>` : ""}
    </div>`;
  }

  function reportQuestionFeedbackHtml(index, questionText) {
    const tags = [["realistic", "真实"], ["generic", "太泛"], ["duplicate", "重复"], ["hard", "太难"]];
    return `<div class="report-qfb" data-index="${escapeHtml(index)}" data-question="${escapeHtml(questionText || "")}">` +
      `<span>这题怎么样？</span>` +
      tags.map(([key, label]) => `<button type="button" class="report-qfb-tag" data-tag="${key}">${label}</button>`).join("") +
      `<textarea class="report-qfb-note" maxlength="500" placeholder="可选：具体哪里不好（最多500字）"></textarea>` +
      `<button type="button" class="report-qfb-save">提交反馈</button>` +
      `<span class="report-qfb-status" role="status"></span>` +
      `</div>`;
  }

  function questionHtml(question, pos, report) {
    const index = question.index != null ? question.index : pos + 1;
    const score = intOrNull(question.score);
    const ev = question.evaluation && typeof question.evaluation === "object" ? question.evaluation : {};
    const rel = ev.relevance && typeof ev.relevance === "object" ? ev.relevance : {};
    const badges = diagBadges(question, report);
    const attempts = (question.attempts || []).filter((a) => a && typeof a === "object");
    const anchor = question.anchor && typeof question.anchor === "object" ? question.anchor : null;
    const missing = Array.isArray(rel.missing) ? rel.missing.filter(Boolean) : [];
    const ask = rel.what_asked ? `<span class="ask-k yf-ask-k">问</span>${escapeHtml(rel.what_asked)}` : "";
    const answered = rel.what_answered ? `<span class="ask-k yf-ask-k">答</span>${escapeHtml(rel.what_answered)}` : "";
    const timeBits = [];
    const seconds = numOrNull(question.duration_s);
    const budget = numOrNull(question.time_budget_s);
    if (seconds !== null) timeBits.push(`作答 ${Math.round(seconds)} 秒`);
    if (budget !== null) timeBits.push(`建议 ${Math.round(budget)} 秒`);
    if (question.timed_out) timeBits.push("到 90 秒被收尾");
    return `<div class="diag-card yf-qcard" data-index="${escapeHtml(index)}">
      <div class="diag-head yf-qhead">
        <span class="diag-qno yf-qno">Q${escapeHtml(index)}</span>
        <div class="diag-q yf-qtext">${escapeHtml(question.question || "")}</div>
        <span class="diag-score yf-qscore">${score === null ? "—" : score}</span>
      </div>
      ${timeBits.length ? `<div class="diag-meta yf-qmeta">${timeBits.join(" · ")}</div>` : ""}
      ${badges.length ? `<div class="diag-badges yf-qbadges">${badgesHtml(badges)}</div>` : ""}
      ${ask || answered ? `<div class="diag-ask yf-qask">${ask}${answered}</div>` : ""}
      ${attempts.length ? `<div class="attempt-grid yf-attempts">${attempts.map(attemptHtml).join("")}</div>` : '<p class="fine">这题没有作答记录。</p>'}
      ${anchor && anchor.text ? `<div class="better-answer yf-better"><div class="ba-label">更好的答法</div><p>${escapeHtml(anchor.text)}</p>${anchorChips(anchor)}</div>` : ""}
      ${missing.length ? `<div class="missing-points yf-missing"><b>缺：</b>${missing.map((m) => escapeHtml(m)).join("、")}</div>` : ""}
      ${question.advice ? `<div class="diag-advice yf-qadvice">${escapeHtml(question.advice)}</div>` : ""}
      ${reportQuestionFeedbackHtml(index, question.question)}
    </div>`;
  }

  function bindReportActions(report) {
    const copy = $("btn-copy-report");
    if (copy) copy.onclick = () => copyText(reportToMarkdown(report), copy, "复制复盘");
    if (report) addShareButton();
    reportHost().querySelectorAll(".attempt-more").forEach((btn) => {
      btn.onclick = () => {
        const text = btn.parentElement ? btn.parentElement.querySelector(".attempt-text") : null;
        if (text) text.classList.remove("clamp");
        btn.remove();
      };
    });
    reportHost().querySelectorAll(".report-qfb").forEach((box) => {
      const tags = [];
      box.querySelectorAll(".report-qfb-tag").forEach((btn) => {
        btn.onclick = () => {
          const tag = btn.dataset.tag;
          const at = tags.indexOf(tag);
          if (at >= 0) tags.splice(at, 1); else tags.push(tag);
          btn.classList.toggle("on", at < 0);
        };
      });
      const save = box.querySelector(".report-qfb-save");
      if (save) save.onclick = async () => {
        const sid = (S.report && S.report.session && S.report.session.id) || S.sessionId;
        if (!sid) return;
        if (!tags.length) { toast("至少选一个反馈标签"); return; }
        save.disabled = true;
        save.textContent = "提交中…";
        const status = box.querySelector(".report-qfb-status");
        try {
          const resp = await fetch("/api/feedback/question/submit", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: sid,
              question_index: Number(box.dataset.index),
              question_text: box.dataset.question,
              tags,
              note: (box.querySelector(".report-qfb-note") || {}).value || "",
            }),
          });
          const data = await resp.json();
          if (!resp.ok || !data.ok) throw new Error(data.message || "提交失败");
          save.textContent = "已提交";
          if (status) status.textContent = data.message || "已提交到本机";
        } catch (e) {
          save.disabled = false;
          save.textContent = "提交反馈";
          if (status) status.textContent = "提交失败，请重试";
        }
      };
    });
  }

  function renderReport(report, context) {
    const ctx = context || {};
    S.reportTarget = ctx.drawer ? $("report-body") : null;
    const body = reportHost();
    const session = ctx.session && ctx.session.id != null
      ? ctx.session
      : S.sessionId ? { id: S.sessionId, created_at: null, role: "" } : null;
    const kind = reportKind(report, ctx.error);
    S.report = { kind, session, summary: ctx.summary || null, error: ctx.error || null };
    const viewedId = session && session.id != null ? String(session.id) : "";
    if (viewedId && S.reportViewedSession !== viewedId) {
      S.reportViewedSession = viewedId;
      trackEvent("report_viewed", { kind });
    }
    const date = session && session.created_at ? fmtDate(session.created_at) : new Date().toLocaleDateString("zh-CN");
    body.scrollTop = 0;
    try {
      if (kind === "insufficient") renderReportInsufficient(report, session, date);
      else if (kind === "v2") renderReportV2(report, session, date);
      else if (kind === "legacy") renderReportLegacy(report, session, date);
      else renderReportUnknown(report, session, date);
    } catch (e) {
      // A render error must still leave a readable drawer, never a blank one.
      body.innerHTML = `<div class="report-sheet report-unknown">${sheetTopHtml(date)}
        <div class="sheet-title-row"><div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${escapeHtml(reportSub({}, session, "读取异常"))}</div></div></div>
        <div class="unknown-card"><div class="legacy-stamp">无法读取这份复盘</div><p>复盘内容无法显示，记录本身仍然保存在本机。</p></div>
        ${sheetFootHtml(date, report)}</div>`;
    }
  }

  function questionCardHtml(question, pos, report) {
    return `<div class="yf-qwrap">${questionHtml(question, pos, report)}</div>`;
  }

  function renderReportV2(report, session, date) {
    const body = reportHost();
    const questions = (report.per_question || []).filter((q) => q && typeof q === "object");
    const blockRows = blockRowsHtml(report);
    const warnings = (report.warnings || []).filter((w) => w && typeof w === "object" && w.message);
    const evidence = evidenceSectionsHtml(report);
    body.innerHTML = `
      <div class="report-sheet report-v2 yf-report">
        ${sheetTopHtml(date)}
        <div class="sheet-title-row yf-report-head">
          <div><h2 class="sheet-title yf-report-title">面试复盘</h2><div class="sheet-sub yf-report-sub">${escapeHtml(reportSub(report, session))}</div></div>
          ${reportActionsHtml()}
        </div>
        ${nextActionHtml(report)}
        <div class="sheet-rule yf-rule"></div>
        ${scoreRowHtml(report)}
        ${blockRows || '<p class="fine">这场没有可显示的分块分数。</p>'}
        ${questions.length ? `<div class="sheet-section yf-questions"><h4>逐题诊断</h4><div class="yf-diag-section">${questions.map((q, i) => questionHtml(q, i, report)).join("")}</div></div>` : ""}
        ${evidence ? `<section class="yf-report-section" aria-label="证据">${evidence}</section>` : ""}
        ${warnings.length ? `<div class="sheet-section yf-warnings"><h4>提醒</h4>${warnings.map((w) => `<p class="fine">${escapeHtml(w.message)}</p>`).join("")}</div>` : ""}
        ${sheetFootHtml(date, report)}
      </div>`;
    animateScore($("report-score"));
    addShareButton();
    bindReportActions(report);
    refreshFocus().catch(() => {});
    refreshStartTrend().catch(() => {});
  }

  function renderReportLegacy(report, session, date) {
    const body = reportHost();
    const dims = (report.dimensions || []).filter((d) => d && typeof d === "object").map((d) => {
      const score = Math.max(0, Math.min(100, Math.round(numOrNull(d.score) || 0)));
      return `<div class="dim-row"><span class="nm">${escapeHtml(d.name || "")}</span>
        <div class="eq-bar"><i style="width:${score}%"></i></div>
        <span class="sc">${score}</span>
        ${d.comment ? `<div class="dim-comment">${escapeHtml(d.comment)}${d.reference_only ? " · 仅参考" : ""}</div>` : ""}</div>`;
    }).join("");
    const score = intOrNull(report.score);
    body.innerHTML = `
      <div class="report-sheet report-legacy">
        ${sheetTopHtml(date)}
        <div class="sheet-title-row">
          <div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${escapeHtml(reportSub(report, session, "旧版评分"))}</div></div>
          ${reportActionsHtml()}
        </div>
        <div class="legacy-stamp">旧版复盘 · 评分标准已更新</div>
        <p class="legacy-note">这份复盘来自旧版评分（内容 / 结构 / 流畅 / 表达），仅作历史记录，不与新版分数比较。</p>
        <div class="score-row">
          <div class="score-big" id="report-score" data-score="${score === null ? 0 : score}">0</div>
          <div class="score-side">
            <div class="band-stamp legacy">旧版评分</div>
            <div class="score-note">${escapeHtml(report.disclaimer || "旧版复盘，仅作历史记录。")}</div>
          </div>
        </div>
        <div class="sheet-rule"></div>
        <div class="dim-list">${dims || '<p class="fine">暂无维度数据</p>'}</div>
        ${report.summary ? `<div class="advice-card"><div class="advice-label">旧版总评</div><p>${escapeHtml(report.summary)}</p></div>` : ""}
        <div class="sheet-section"><h4>逐题</h4>${qaHtml(report)}</div>
        <div class="sheet-section"><h4>逐字稿</h4><div class="transcript">${(report.transcript || []).map((t) => `<p><b>${t.role === "agent" ? "面试官" : "我"}：</b>${escapeHtml(t.text)}</p>`).join("") || "<p>无</p>"}</div></div>
        ${expressionSectionHtml(report)}
        ${sheetFootHtml(date, report)}
      </div>`;
    animateScore($("report-score"));
    bindReportActions(report);
  }

  function renderReportInsufficient(report, session, date) {
    const body = reportHost();
    const questions = (report.per_question || []).filter((q) => q && typeof q === "object" && q.anchor && q.anchor.text);
    body.innerHTML = `
      <div class="report-sheet report-insufficient">
        ${sheetTopHtml(date)}
        <div class="sheet-title-row">
          <div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${escapeHtml(reportSub(report, session))}</div></div>
          ${reportActionsHtml()}
        </div>
        <div class="score-row">
          <div class="score-big" id="report-score" data-score="0">—</div>
          <div class="score-side"><div class="insufficient-stamp">样本不足，本次不评分</div>
            <div class="score-note">${escapeHtml(report.reason || "")}<br>至少完整回答 2 个问题、通话 90 秒以上才会计分。</div></div>
        </div>
        <div class="sheet-rule"></div>
        ${questions.length ? `<div class="sheet-section yf-questions"><h4>逐题诊断</h4>${questions.map((q, i) => `<div class="diag-card"><div class="diag-head"><span class="diag-qno">Q${escapeHtml(q.index != null ? q.index : i + 1)}</span><div class="diag-q">${escapeHtml(q.question || "")}</div></div>${q.answer ? `<div class="candidate-answer"><span class="ask-k yf-ask-k">答</span>${escapeHtml(q.answer)}</div>` : '<p class="fine">这题没有作答记录。</p>'}<div class="better-answer"><div class="ba-label">更好的答法</div><p>${escapeHtml(q.anchor.text)}</p></div>${reportQuestionFeedbackHtml(q.index != null ? q.index : i + 1, q.question || "")}</div>`).join("")}</div>` : ""}
        ${sheetFootHtml(date, report)}
      </div>`;
    bindReportActions(report);
  }

  function renderReportUnknown(report, session, date) {
    const body = reportHost();
    const score = report && typeof report === "object" ? intOrNull(report.score) : null;
    body.innerHTML = `
      <div class="report-sheet report-unknown">
        ${sheetTopHtml(date)}
        <div class="sheet-title-row">
          <div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${escapeHtml(reportSub(report || {}, session, "无法读取"))}</div></div>
        </div>
        <div class="unknown-card">
          <div class="legacy-stamp">无法读取这份复盘</div>
          <p>这场记录还在，但复盘内容没有保存在本机，或已经损坏。</p>
          ${score !== null ? `<p class="fine">原始分数：${score}</p>` : ""}
          <p class="fine">可以回到面试记录，或稍后再试一次。</p>
        </div>
        ${sheetFootHtml(date, report)}
      </div>`;
  }

  function qaHtml(report) {
    const items = (report.qa || []).map((q, i) => `<div class="qa-item"><div class="q">第 ${i + 1} 题 · ${escapeHtml(q.question)}</div>
      <div class="a">${q.answer ? escapeHtml(q.answer) : "—"}</div>
      <div class="meta">${q.duration_ms ? "回答 " + Math.round(q.duration_ms / 1000) + " 秒" : ""}</div></div>`).join("");
    return items || "<p class='fine'>无</p>";
  }

  function exprText(e) {
    const parts = [];
    if (e.speed_cpm) parts.push(`语速 ${e.speed_cpm} 字/分`);
    if (e.long_pause_per_min != null) parts.push(`长停顿 ${e.long_pause_per_min} 次/分`);
    if (e.f0_std_st) parts.push(`音高波动 ${e.f0_std_st} 半音`);
    if (e.rms_cv != null) parts.push(`音量波动 ${e.rms_cv}`);
    if (e.avg_latency_ms) parts.push(`首响 ${(e.avg_latency_ms / 1000).toFixed(1)} 秒`);
    return parts.length ? "表达数据：" + parts.join(" · ") : "";
  }

  function evLabel(kind) {
    return {
      interrupt: "打断", interrupt_ack: "已确认打断", probe: "追问", stress: "压力测试",
      phone: "接电话", network: "网络卡顿", silence: "沉默", time_budget: "时间提醒",
      timeup: "时间到", closing: "收尾", abrupt_end: "突然结束", end: "结束",
      barge_in: "被打断", completed: "正常完成", stopped: "已停止",
    }[kind] || "其他事件";
  }

  function evDetail(kind, detail) {
    let text = String(detail || "").trim();
    if (!text) return "";
    const map = {
      "warn": "提前提醒", "cut_off": "时间到，进入收尾",
      "stopped": "已停止", "completed": "正常完成",
      "audio glitch": "音频卡顿", "layer 1": "第 1 层追问", "layer 2": "第 2 层追问",
    };
    if (map[text]) return map[text];
    let m = text.match(/^at (\d+)ms$/i);
    if (m) return `第 ${Math.max(1, Math.round(Number(m[1]) / 1000))} 秒`;
    m = text.match(/^(\d+)ms$/);
    if (m) return `第 ${Math.max(1, Math.round(Number(m[1]) / 1000))} 秒`;
    return text
      .replace(/time_budget/gi, "时间提醒")
      .replace(/interrupt_ack/gi, "已确认打断")
      .replace(/abrupt_end/gi, "突然结束");
  }

  // --------------------------------------------------------------- review (voice)
  const review = { items: [], index: 0, transcript: "", result: null, history: [], emptyNotice: false, coach: null, coachCache: {}, coachLoading: false, failed: false, seq: 0, coachSeq: 0, recorder: null, stream: null, ctx: null, pcm: [], resample: { pos: 0 }, lastVoice: 0, started: 0, closing: false };

  async function loadReviewInvite() {
    const box = $("review-invite");
    if (!box) return;
    try {
      const data = await (await fetch("/api/review/items?filter=unreviewed")).json();
      const n = (data.items || []).length;
      $("review-invite-title").textContent = n ? `${n} 道错题待复习` : "暂无待复习错题";
      $("review-invite-sub").textContent = n ? "语音重答，答完立刻评价。" : "完成面试后会出现在这里。";
      const btn = $("btn-review-start");
      if (btn) btn.disabled = !n;
    } catch (e) {
      $("review-invite-title").textContent = "错题复习";
      $("review-invite-sub").textContent = "读取失败，点开始复习重试。";
    }
  }

  async function startReview() {
    teardownReviewCapture();
    trackEvent("review_started", {});
    try {
      const data = await (await fetch("/api/review/items?filter=unreviewed")).json();
      review.items = data.items || [];
      review.index = 0;
      review.transcript = ""; review.result = null; review.coach = null; review.seq += 1; review.coachSeq += 1;
      screen("review");
      renderReview();
      loadReviewCoach();
    } catch (e) { toast("读取错题失败，请重试"); }
  }

  function coachLength(c) {
    return c ? String(c.why_wrong || "").length + String(c.how_to_answer || "").length + String(c.reference || "").length : 0;
  }

  async function loadReviewCoach() {
    const item = review.items[review.index];
    if (!item) return;
    const key = String(item.session_id) + ":" + String(item.question_index);
    const seq = ++review.coachSeq;
    const cached = item.coach || review.coachCache[key];
    if (cached && coachLength(cached) >= 400) {
      review.coach = cached;
      review.coachLoading = false;
      renderReview();
      return;
    }
    // Show whatever report text exists immediately, then ask the fallback
    // coach for a richer version when the report only had a few characters.
    if (cached) review.coach = cached;
    review.coachLoading = true;
    renderReview();
    const ctrl = new AbortController(); const timer = setTimeout(() => ctrl.abort(), 30000);
    try {
      const resp = await fetch("/api/review/coach", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question_text: item.question_text, original_answer: item.original_answer, problems: item.problems, anchor: item.anchor }), signal: ctrl.signal });
      const data = await resp.json();
      const coach = (data && data.coach) || { why_wrong: "", how_to_answer: "", reference: item.anchor || "" };
      const best = coachLength(coach) > coachLength(review.coach) ? coach : review.coach;
      review.coachCache[key] = best;
      if (seq === review.coachSeq) review.coach = best;
    } catch (e) {
      if (seq === review.coachSeq) review.coach = { why_wrong: (item.problems || []).join("；"), how_to_answer: "这道题讲解暂时不可用，先按题目要求作答。", reference: item.anchor || "" };
    } finally { clearTimeout(timer); if (seq === review.coachSeq) { review.coachLoading = false; renderReview(); } }
  }

  function reviewCelebrate() {
    const host = document.querySelector(".review-call-shell");
    if (!host) return;
    const colors = ["#c4532d", "#173f35", "#d9a441", "#8aa39b"];
    for (let i = 0; i < 42; i++) {
      const bit = document.createElement("i");
      bit.className = "review-confetti";
      bit.style.left = `${40 + Math.random() * 20}%`;
      bit.style.background = colors[i % colors.length];
      bit.style.animationDelay = `${Math.random() * 0.25}s`;
      bit.style.setProperty("--dx", `${(Math.random() - 0.5) * 260}px`);
      host.appendChild(bit);
      setTimeout(() => bit.remove(), 2800);
    }
  }

  function teardownReviewCapture() {
    const rec = review.recorder;
    if (rec) {
      try { rec.source.disconnect(); rec.processor.disconnect(); rec.gain.disconnect(); } catch (e) { /* noop */ }
    }
    if (review.ctx) { try { review.ctx.close(); } catch (e) { /* noop */ } }
    if (review.stream) { try { review.stream.getTracks().forEach((t) => t.stop()); } catch (e) { /* noop */ } }
    review.recorder = null;
    review.ctx = null;
    review.stream = null;
    review.closing = false;
    review.pcm = [];
    review.lastVoice = 0;
  }

  function archiveReviewAttempt() {
    if (!review.result) return;
    review.history.push({ answer: review.transcript || "", result: review.result });
    review.history = review.history.slice(-5);
    review.result = null;
    review.transcript = "";
    review.emptyNotice = false;
  }

  function renderReview() {
    const host = $("review-main");
    if (!host) return;
    if (!review.items.length || review.index >= review.items.length) {
      host.innerHTML = `<div class="review-complete"><p class="onb-kicker">复习完成</p><h1>今天的错题练完了。</h1><p>已复习的题不会再默认出现在队列里。</p><button class="yf-primary" id="review-done" type="button">返回首页</button></div>`;
      $("review-done").onclick = () => { screen("setup"); loadReviewInvite(); };
      return;
    }
    const item = review.items[review.index];
    const recording = !!review.recorder;
    const busy = !!review.closing && !recording;
    const result = review.result;
    const coach = review.coach || {};
    host.innerHTML = `<div class="review-call-shell">
      <div class="review-call-stage">
        <main class="review-call-main">
          <p class="onb-kicker">错题复习 · ${review.index + 1} / ${review.items.length}</p>
          <div class="review-call-name">面试官 · 重答</div>
          <h1 class="review-call-question">${escapeHtml(item.question_text)}</h1>
          ${item.question_context ? `<p class="review-question-context">承接上一题：${escapeHtml(item.question_context)}</p>` : ""}
          <p class="review-call-meta">原得分：<b>${item.original_score == null ? "未答" : item.original_score}</b> · ${escapeHtml(item.question_type)}</p>
          ${item.original_answer ? `<div class="review-original-answer"><b>上次回答</b><p>${escapeHtml(item.original_answer)}</p></div>` : ""}
          <div class="review-call-record"><span class="rec-dot"></span><span>${result ? "评价完成" : recording ? "正在录音，说完自动停止" : busy ? "正在转写/评价，请稍候" : review.transcript ? "已转写，正在评价" : "准备好后用语音重答"}</span>${recording ? '<span class="review-rec-meter" id="review-rec-meter" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span>' : ""}</div>
          ${review.emptyNotice ? '<p class="review-empty-hint">没有识别到内容，再试一次吧。</p>' : ""}
        </main>
        <aside class="review-call-side" aria-live="polite">
          ${review.history.length ? review.history.map((h) => `<div class="review-history-attempt"><div class="review-result-head"><div class="review-score-pair"><div><span>本次</span><b>${h.result.score}</b></div></div><span class="review-pass ${h.result.passed ? "ok" : ""}">${h.result.passed ? "通过 · 已复习" : "未通过 · 再练一次"}</span></div><div class="review-caption review-caption-answer"><b>本次回答</b><p>${escapeHtml(h.answer || "（无回答）")}</p></div><div class="review-caption review-caption-result"><b>本轮评价</b><p>${escapeHtml(h.result.feedback || "")}</p></div>${h.result.reference ? `<div class="review-caption review-caption-answer"><b>参考答法</b><p>${escapeHtml(h.result.reference)}</p></div>` : ""}</div>`).join("") : ""}
          ${review.coachLoading ? '<div class="review-caption"><b>正在准备这道题的讲解…</b></div>' : ""}
          ${coach.why_wrong ? `<div class="review-caption review-caption-warn"><b>上次具体卡在哪</b><p>${escapeHtml(coach.why_wrong)}</p></div>` : ""}
          ${coach.how_to_answer ? `<div class="review-caption"><b>这道题怎么答</b><p>${escapeHtml(coach.how_to_answer)}</p></div>` : ""}
          ${review.transcript ? `<div class="review-caption review-caption-answer"><b>本次回答</b><p>${escapeHtml(review.transcript)}</p></div>` : ""}
          ${result ? `<div class="review-result-head"><div class="review-score-pair"><div><span>上次</span><b>${item.original_score == null ? "—" : item.original_score}</b></div><div class="review-arrow">→</div><div class="review-current"><span>本次</span><b>${result.score}</b></div></div><span class="review-pass ${result.passed ? "ok" : ""}">${result.passed ? "通过 · 已复习" : "未通过 · 再练一次"}</span></div>
            <div class="review-caption review-caption-result"><b>本轮评价</b><p>${escapeHtml(result.feedback || "")}</p></div>
            <div class="review-caption review-caption-answer"><b>参考答法</b><p>${escapeHtml(result.reference || coach.reference || item.anchor || "")}</p></div>${result.cost ? `<p class="review-cost">本次评分约 ¥${escapeHtml(String(result.cost.estimated_cny ?? "—"))} · 输入 ${escapeHtml(String(result.cost.prompt_tokens || 0))} / 输出 ${escapeHtml(String(result.cost.completion_tokens || 0))} tokens · 估算仅供参考</p>` : ""}` : ""}
        </aside>
      </div>
      <div class="review-call-bar">
        ${result ? (result.passed
          ? `<button class="yf-primary" id="review-next" type="button">${review.index + 1 >= review.items.length ? "完成复习" : "下一题"}</button><button class="yf-btn yf-btn-ghost" id="review-retry" type="button">再答一次</button>`
          : `<button class="yf-primary" id="review-main-btn" type="button">再答一次</button><button class="yf-btn yf-btn-ghost" id="review-skip" type="button">跳过本题</button>`)
          : review.failed
          ? `<button class="yf-primary" id="review-main-btn" type="button">重新评分</button><button class="yf-btn yf-btn-ghost" id="review-skip" type="button">跳过本题</button>`
          : recording
          ? `<button class="yf-primary" id="review-main-btn" type="button">说完了</button><button class="yf-btn yf-btn-ghost" id="review-cancel" type="button">取消回答</button>`
          : `<button class="yf-primary" id="review-main-btn" type="button" ${review.transcript || busy ? "disabled" : ""}>${busy ? "正在评价…" : review.transcript ? "正在评价…" : "开始回答"}</button><button class="yf-btn yf-btn-ghost" id="review-skip" type="button" ${review.transcript || busy ? "disabled" : ""}>跳过这题</button>`}
      </div>
    </div>`;
    if ($("review-main-btn")) $("review-main-btn").onclick = () => (result && !result.passed) ? (review.seq += 1, archiveReviewAttempt(), renderReview(), startReviewRecording()) : review.failed ? submitReview() : (review.recorder ? stopReviewRecording(true) : startReviewRecording());
    if ($("review-cancel")) $("review-cancel").onclick = () => { review.seq += 1; review.transcript = ""; review.result = null; review.failed = false; review.emptyNotice = false; teardownReviewCapture(); renderReview(); };
    if ($("review-skip")) $("review-skip").onclick = () => { review.seq += 1; review.coachSeq += 1; if (review.coachAbort) { try { review.coachAbort.abort(); } catch (e) { /* noop */ } } review.index += 1; review.transcript = ""; review.result = null; review.history = []; review.emptyNotice = false; review.coach = null; review.failed = false; renderReview(); };
    if ($("review-retry")) $("review-retry").onclick = () => { review.seq += 1; archiveReviewAttempt(); review.failed = false; renderReview(); startReviewRecording(); };
    if ($("review-next")) $("review-next").onclick = () => { review.seq += 1; review.coachSeq += 1; review.index += 1; review.transcript = ""; review.result = null; review.history = []; review.emptyNotice = false; review.coach = null; review.failed = false; renderReview(); loadReviewCoach(); };
    if (result && result.passed) reviewCelebrate();
    const side = document.querySelector(".review-call-side");
    if (side) requestAnimationFrame(() => { side.scrollTop = side.scrollHeight; });
  }

  async function startReviewRecording() {
    if (review.recorder) return;
    try {
      review.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      review.ctx = new AudioContext();
      const source = review.ctx.createMediaStreamSource(review.stream);
      const processor = review.ctx.createScriptProcessor(4096, 1, 1);
      const gain = review.ctx.createGain(); gain.gain.value = 0;
      review.pcm = []; review.resample = { pos: 0 }; review.lastVoice = 0; review.level = 0; review.started = performance.now(); review.closing = false; review.emptyNotice = false; review.failed = false;
      processor.onaudioprocess = (ev) => {
        if (review.closing) return;
        const input = ev.inputBuffer.getChannelData(0);
        review.pcm.push(floatToPcm16(resampleChunk(input, review.ctx.sampleRate, review.resample)));
        let sum = 0; for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
        const rms = Math.sqrt(sum / input.length);
        review.level = Math.min(1, rms * 8);
        const meter = $("review-rec-meter");
        if (meter) {
          const bars = Array.from(meter.children);
          bars.forEach((bar, i) => {
            const wobble = 0.55 + 0.45 * Math.sin((performance.now() / 120) + i);
            bar.style.transform = `scaleY(${Math.max(0.18, review.level * wobble)})`;
          });
        }
        if (rms > 0.02) review.lastVoice = performance.now();
        if (review.lastVoice && performance.now() - review.lastVoice > 3500) stopReviewRecording(true);
      };
      source.connect(processor); processor.connect(gain); gain.connect(review.ctx.destination);
      review.recorder = { source, processor, gain };
      renderReview();
    } catch (e) { toast("麦克风不可用"); review.recorder = null; renderReview(); }
  }

  async function stopReviewRecording() {
    if (!review.recorder || review.closing) return;
    review.closing = true;
    const stopSeq = review.seq;
    const { source, processor, gain } = review.recorder;
    try { source.disconnect(); processor.disconnect(); gain.disconnect(); } catch (e) { /* noop */ }
    if (review.ctx) { try { await review.ctx.close(); } catch (e) { /* noop */ } }
    if (review.stream) review.stream.getTracks().forEach((t) => t.stop());
    review.recorder = null; review.ctx = null; review.stream = null;
    const wav = review.pcm.length ? pcm16ToWavBlob(review.pcm) : null;
    if (!wav) { review.closing = false; review.emptyNotice = true; toast("没有识别到内容，再试一次吧。"); renderReview(); return; }
    renderReview();
    setAsrStatus("正在转写重答…", "warming");
    try {
      const text = stripVoiceFillers(await deepseekTranscribe(wav));
      if (stopSeq !== review.seq) return;
      if (!text) throw new Error("empty");
      if (!/[A-Za-z0-9\u4e00-\u9fff]/.test(text) || text.replace(/[^A-Za-z0-9\u4e00-\u9fff]/g, "").length < 4) throw new Error("meaningless transcript");
      if (stopSeq !== review.seq) return;
      review.transcript = text;
      review.failed = false;
      setAsrStatus("");
      renderReview();
      await submitReview();
    } catch (e) { if (stopSeq === review.seq) { setAsrStatus("", ""); review.emptyNotice = true; review.transcript = ""; review.closing = false; toast("没有识别到内容，再试一次吧。"); renderReview(); } }
  }

  async function submitReview() {
    const item = review.items[review.index];
    if (!item) return;
    const submitSeq = review.seq;
    const answer = review.transcript;
    const ctrl = new AbortController(); const timer = setTimeout(() => ctrl.abort(), 45000);
    try {
      const resp = await fetch("/api/review/attempt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: item.session_id, question_index: item.question_index, question_text: item.question_text, question_type: item.question_type, ask_points: item.ask_points || [], clues: item.clues || [], answer, original_score: item.original_score }), signal: ctrl.signal });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.message || "评分失败");
      if (submitSeq !== review.seq) return;
      review.result = data; review.failed = false; review.closing = false;
      renderReview(); loadReviewInvite();
    } catch (e) { if (submitSeq === review.seq) { review.failed = true; review.closing = false; toast("评分超时或失败，请重试"); renderReview(); } }
    finally { clearTimeout(timer); }
  }

  function showReviewDeleteFeedback(question) {
    const modal = $("review-delete-modal");
    if (!modal) return;
    $("review-delete-title").textContent = question || "这道题怎么样？";
    $("review-delete-note").value = "";
    $("review-delete-status").textContent = "";
    $("review-delete-tags").querySelectorAll("button").forEach((b) => b.classList.remove("on"));
    modal.hidden = false;
  }

  async function sendReviewDeleteFeedback() {
    const modal = $("review-delete-modal");
    const note = ($("review-delete-note").value || "").trim();
    const tags = Array.from($("review-delete-tags").querySelectorAll("button.on")).map((b) => b.dataset.tag);
    if (!note && !tags.length) { modal.hidden = true; return; }
    const text = [tags.length ? "标签：" + tags.join("、") : "", note].filter(Boolean).join("；");
    $("review-delete-status").textContent = "保存中…";
    try {
      const resp = await fetch("/api/feedback/entry", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: "content", text, page: "review-delete", app_version: APP_VERSION }) });
      if (!resp.ok) throw new Error();
      $("review-delete-status").textContent = "已保存到本机";
    } catch (e) { $("review-delete-status").textContent = "保存失败，可稍后再试"; }
  }

  async function openReviewBank(filter = "all") {
    openDrawer("drawer-review-bank");
    document.querySelectorAll(".review-bank-filter").forEach((b) => b.classList.toggle("on", b.dataset.filter === filter));
    const host = $("review-bank-list");
    if (!host) return;
    host.innerHTML = '<p class="review-empty">正在读取错题库…</p>';
    try {
      const data = await (await fetch(`/api/review/items?filter=${encodeURIComponent(filter)}`)).json();
      host.innerHTML = (data.items || []).map((x) => `<div class="review-bank-row" data-session="${x.session_id}" data-index="${x.question_index}" data-question="${escapeHtml(x.question_text)}"><div><span><b>${x.status === "reviewed" ? "已复习" : "未复习"}</b> · ${x.original_score == null ? "未答" : x.original_score} 分</span><em>${escapeHtml(x.question_text)}</em>${x.question_context ? `<small class="review-bank-context">承接：${escapeHtml(x.question_context)}</small>` : ""}<small class="review-bank-tags">${(x.tags || []).map((t) => `<i>${escapeHtml(t)}</i>`).join("")}</small></div><div class="review-bank-actions">${x.status === "reviewed" ? '<button class="review-bank-restore" type="button">放回未复习</button>' : ""}<button class="review-bank-del" type="button" aria-label="移出错题库">删除</button></div></div>`).join("") || '<p class="review-empty">暂无错题。</p>';
      host.querySelectorAll(".review-bank-row").forEach((row) => {
        row.querySelector("div").onclick = () => { closeDrawers(); startReview(); };
        const restore = row.querySelector(".review-bank-restore");
        if (restore) restore.onclick = async (ev) => {
          ev.stopPropagation();
          const resp = await fetch("/api/review/restore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: Number(row.dataset.session), question_index: Number(row.dataset.index), question_text: row.dataset.question }) });
          if (resp.ok) {
            row.querySelector("span b").textContent = "未复习";
            restore.remove();
            toast("已放回未复习");
            loadReviewInvite();
          }
        };
        row.querySelector(".review-bank-del").onclick = async (ev) => {
          ev.stopPropagation();
          const resp = await fetch("/api/review/dismiss", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: Number(row.dataset.session), question_index: Number(row.dataset.index), question_text: row.dataset.question }) });
          if (resp.ok) { row.remove(); showReviewDeleteFeedback(row.dataset.question); }
        };
      });
    } catch (e) { host.innerHTML = '<p class="review-empty">读取错题库失败。</p>'; }
  }

  // --------------------------------------------------------------- review
  function reviewCard(item) {
    const score = item.original_score == null ? "未答" : item.original_score;
    return `<article class="review-card" data-session="${item.session_id}" data-index="${item.question_index}" data-question="${escapeHtml(item.question_text)}" data-type="${escapeHtml(item.question_type)}" data-ask="${escapeHtml(JSON.stringify(item.ask_points || []))}" data-clues="${escapeHtml(JSON.stringify(item.clues || []))}">
      <div class="review-card-head"><span class="review-q">Q${escapeHtml(item.question_index)} · ${item.status === "reviewed" ? "已复习" : "未复习"}</span><b>${escapeHtml(score)}</b></div>
      <p class="review-question">${escapeHtml(item.question_text)}</p>
      ${item.original_answer ? `<p class="review-original">原回答：${escapeHtml(item.original_answer)}</p>` : ""}
      ${item.anchor ? `<p class="review-anchor">更好的答法：${escapeHtml(item.anchor)}</p>` : ""}
      <textarea class="review-answer" maxlength="2000" placeholder="重新回答这道题…"></textarea>
      <div class="review-actions"><button class="ghost-btn review-submit" type="button">提交重答</button><span class="review-result"></span></div>
    </article>`;
  }

  async function openReviewDrawer(filter = "all") {
    openDrawer("drawer-review");
    document.querySelectorAll(".review-filter").forEach((b) => b.classList.toggle("on", b.dataset.filter === filter));
    const host = $("review-list");
    const empty = $("review-empty");
    if (!host) return;
    host.innerHTML = '<p class="review-empty">正在读取错题…</p>';
    try {
      const data = await (await fetch(`/api/review/items?filter=${encodeURIComponent(filter)}`)).json();
      if (!data.ok) throw new Error("读取失败");
      host.innerHTML = (data.items || []).map(reviewCard).join("");
      if (empty) empty.hidden = (data.items || []).length > 0;
      host.querySelectorAll(".review-submit").forEach((btn) => {
        btn.onclick = async () => {
          const card = btn.closest(".review-card");
          const answer = (card.querySelector(".review-answer").value || "").trim();
          const result = card.querySelector(".review-result");
          if (!answer) { result.textContent = "先写回答"; return; }
          btn.disabled = true; result.textContent = "评分中…";
          try {
            const resp = await fetch("/api/review/attempt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
              session_id: Number(card.dataset.session), question_index: Number(card.dataset.index),
              question_text: card.dataset.question, question_type: card.dataset.type,
              ask_points: JSON.parse(card.dataset.ask || "[]"), clues: JSON.parse(card.dataset.clues || "[]"), answer,
            })});
            const d = await resp.json();
            if (!resp.ok || !d.ok) throw new Error(d.message || "评分失败");
            result.textContent = `${d.passed ? "通过" : "未通过"} · ${d.score} 分 · ${d.feedback}`;
            btn.textContent = d.passed ? "已复习" : "再试一次";
            btn.disabled = false;
          } catch (e) { result.textContent = "评分失败，请重试"; btn.disabled = false; }
        };
      });
    } catch (e) { host.innerHTML = '<p class="review-empty">读取错题失败，请重试。</p>'; }
  }

  // --------------------------------------------------------------- history
  // T05 contracts: GET /api/sessions (paginated rows) + GET /api/trend
  // (chronological series, prior-5 baseline, training line). Legacy and
  // insufficient rows are labelled and never enter the v2 math.
  function normalizeHistoryItem(raw) {
    const item = raw && typeof raw === "object" ? raw : {};
    return {
      id: item.id,
      created_at: numOrNull(item.created_at),
      role: typeof item.role === "string" ? item.role : "",
      duration_sec: numOrNull(item.duration_sec),
      end_reason: item.end_reason || "",
      status: String(item.status || "missing"),
      report_available: !!item.report_available,
      report_version: intOrNull(item.report_version),
      legacy: !!item.legacy,
      score: intOrNull(item.score),
      band: item.score_band && typeof item.score_band === "object" ? item.score_band : null,
      blocks: Array.isArray(item.blocks) ? item.blocks.filter((b) => b && typeof b === "object") : [],
      training_line: intOrNull(item.training_line),
      difficulty: intOrNull(item.difficulty),
      source: item.source || "",
      insufficient: !!item.insufficient,
      delta: intOrNull(item.delta),
    };
  }

  function normalizeTrend(raw) {
    if (!raw || typeof raw !== "object") return null;
    const baseline = raw.baseline && typeof raw.baseline === "object" ? raw.baseline : {};
    return {
      ok: raw.ok !== false,
      window: raw.window && typeof raw.window === "object" ? raw.window : {},
      minimumData: !!raw.minimum_data,
      minimumDataReason: raw.minimum_data_reason || null,
      blockDefs: Array.isArray(raw.block_defs) ? raw.block_defs.filter((d) => d && d.key) : [],
      sessions: Array.isArray(raw.sessions) ? raw.sessions.map(normalizeHistoryItem) : [],
      series: raw.series && typeof raw.series === "object" ? raw.series : { overall: [], blocks: {} },
      overall: raw.overall && typeof raw.overall === "object" ? raw.overall : {},
      baseline: {
        value: numOrNull(baseline.value),
        window: intOrNull(baseline.window) || 5,
        sessionsUsed: intOrNull(baseline.sessions_used) || 0,
        sessionsNeeded: intOrNull(baseline.sessions_needed) || 0,
        enoughData: !!baseline.enough_data,
        provisional: !!baseline.provisional,
        blocks: baseline.blocks && typeof baseline.blocks === "object" ? baseline.blocks : {},
      },
      trainingLine: raw.training_line && typeof raw.training_line === "object"
        ? {
            value: intOrNull(raw.training_line.value),
            difficulty: intOrNull(raw.training_line.difficulty),
            label: raw.training_line.label || "训练线",
          }
        : null,
      gaps: raw.gaps && typeof raw.gaps === "object" ? raw.gaps : {},
    };
  }

  function setHistoryCount(total) {
    const n = intOrNull(total) || 0;
    S.historyCount = n;
    const el = $("history-count");
    if (el) {
      el.textContent = String(n);
      el.hidden = n === 0;
    }
    if (S.booted) updateReady();
  }

  async function refreshHistoryCount() {
    try {
      const page = await fetchJSON("/api/sessions?limit=1");
      setHistoryCount(page.total);
    } catch (e) {
      // The chip count is optional; the entry itself must still work.
    }
  }

  function renderBrief() {
    const main = $("brief-main");
    const sub = $("brief-sub");
    if (!main || !sub) return;
    const f = readForm();
    const bits = [f.role || "未填写岗位"];
    const years = (f.params && f.params.target && f.params.target.years);
    const city = (f.params && f.params.target && f.params.target.city);
    const salary = (f.params && f.params.target && f.params.target.salary_k);
    if (years) bits.push(`${years} 年`);
    if (city) bits.push(city);
    if (salary) bits.push(`${salary}K`);
    main.textContent = bits.join(" · ");
    sub.textContent = "点击展开资料 · 修改岗位、背景与 JD";
  }

  function renderFocus() {
    const box = $("focus-card");
    if (!box) return;
    const latest = S.focus && S.focus.focus ? S.focus.focus : null;
    const session = S.focus && S.focus.session ? S.focus.session : null;
    const title = latest && latest.title ? latest.title : "先把一件经历说清楚";
    const why = latest && (latest.why || latest.drill)
      ? (latest.why || latest.drill)
      : "回答时先给结论，再展开过程；这一场先建立基线。";
    $("focus-title").textContent = title;
    $("focus-why").textContent = why;
    const source = latest && session && session.created_at
      ? `来自上一场 · ${fmtDate(session.created_at)}`
      : "还没有上一场记录，这一场先建立基线";
    $("focus-source").textContent = source;
    const callFocus = $("call-focus");
    const callText = $("call-focus-text");
    if (callFocus && callText) {
      const value = latest && latest.title ? latest.title : "";
      callFocus.hidden = !value;
      callText.textContent = value;
    }
  }

  async function refreshFocus() {
    try {
      const data = await fetchJSON("/api/focus");
      S.focus = data && data.latest ? data.latest : null;
    } catch (e) {
      S.focus = S.focus || null;
    }
    renderFocus();
  }

  async function refreshStartTrend() {
    const bars = $("start-trend-bars");
    const empty = $("start-trend-empty");
    const sub = $("trend-sub");
    if (!bars || !empty) return;
    bars.innerHTML = "";
    empty.hidden = true;
    sub.textContent = "";
    try {
      const page = await fetchJSON("/api/sessions?limit=10");
      const rows = (Array.isArray(page.items) ? page.items : []).filter((r) => r && r.score != null);
      if (rows.length < 2) {
        bars.innerHTML = "";
        bars.hidden = true;
        empty.hidden = false;
        empty.textContent = rows.length === 0
          ? "还没有面试记录。跑完一场，这里会出现你的分数趋势。"
          : "再练 1 场就能看到趋势。";
        return;
      }
      bars.hidden = false;
      const ordered = rows.slice(0, 10).reverse();
      const scores = ordered.map((r) => Math.max(0, Math.min(100, Math.round(Number(r.score) || 0))));
      sub.textContent = `均分 ${Math.round(scores.reduce((a, b) => a + b, 0) / scores.length)}`;
      const W = 1000, H = 230, left = 42, right = 18, top = 22, bottom = 38;
      const innerW = W - left - right, innerH = H - top - bottom;
      const x = (i) => left + (scores.length === 1 ? innerW / 2 : i * innerW / (scores.length - 1));
      const y = (v) => top + (100 - v) * innerH / 100;
      const points = scores.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
      const grid = [40, 70, 100].map((v) => `<line x1="${left}" y1="${y(v)}" x2="${W - right}" y2="${y(v)}" class="yf-line-grid"/><text x="${left - 10}" y="${y(v) + 4}" text-anchor="end" class="yf-line-axis">${v}</text>`).join("");
      const dots = ordered.map((row, i) => `<g class="yf-line-point"><circle cx="${x(i)}" cy="${y(scores[i])}" r="5"/><title>${escapeHtml(fmtDate(row.created_at))} · ${scores[i]}</title><text x="${x(i)}" y="${y(scores[i]) - 13}" text-anchor="middle" class="yf-line-score">${scores[i]}</text><text x="${x(i)}" y="${H - 14}" text-anchor="middle" class="yf-line-date">${escapeHtml(fmtDate(row.created_at))}</text></g>`).join("");
      bars.innerHTML = `<svg class="yf-line-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="近 ${scores.length} 场分数走势">${grid}<polyline class="yf-line-path" points="${points}"/>${dots}</svg>`;
    } catch (e) {
      empty.hidden = false;
      empty.textContent = "趋势暂时读不到，不影响开始练习。";
    }
  }

  function updateCallChrome() {
    const q = S.currentQuestion || {};
    const index = Number.isFinite(Number(q.index)) ? Number(q.index) : -1;
    const stage = index < 0 ? 0 : Math.min(3, Math.max(1, Math.floor((index + 2) / 3)));
    document.querySelectorAll("#call-progress .cp").forEach((el) => {
      el.classList.toggle("on", Number(el.dataset.cp) === stage);
    });
    const qnum = $("call-qnum");
    if (qnum) qnum.textContent = index < 0 ? "开场" : `第 ${index + 1} 题`;
    const question = $("call-question");
    if (question) question.textContent = q.text || "";
    const focus = S.focus && S.focus.focus ? S.focus.focus : null;
    const bar = $("call-focus");
    const text = $("call-focus-text");
    if (bar && text) {
      bar.hidden = !(focus && focus.title);
      text.textContent = focus && focus.title ? focus.title : "";
    }
  }

  function invalidateHistory() {
    S.history.loaded = false;
    S.history.trend = null;
    refreshHistoryCount();
  }

  async function loadHistory(force) {
    const h = S.history;
    if (h.loading) return;
    if (h.loaded && !force) { renderHistory(); return; }
    h.loading = true;
    h.failed = false;
    renderHistory();
    try {
      const page = await fetchJSON(`/api/sessions?limit=${h.limit}&offset=0`);
      h.items = (Array.isArray(page.items) ? page.items : []).map(normalizeHistoryItem);
      h.total = intOrNull(page.total) != null ? intOrNull(page.total) : h.items.length;
      h.hasMore = !!page.has_more;
      h.blockDefs = Array.isArray(page.block_defs) ? page.block_defs.filter((d) => d && d.key) : [];
      h.trend = null;
      try {
        h.trend = normalizeTrend(await fetchJSON(`/api/trend?limit=${h.limit}`));
      } catch (e) {
        h.trend = null;
      }
      h.loaded = true;
      setHistoryCount(h.total);
    } catch (e) {
      h.failed = true;
      h.loaded = false;
    } finally {
      h.loading = false;
      renderHistory();
    }
  }

  async function loadMoreHistory() {
    const h = S.history;
    if (h.loading || !h.hasMore) return;
    h.loading = true;
    const btn = $("btn-history-more");
    if (btn) { btn.disabled = true; btn.textContent = "加载中…"; }
    try {
      const page = await fetchJSON(`/api/sessions?limit=${h.limit}&offset=${h.items.length}`);
      const seen = new Set(h.items.map((item) => String(item.id)));
      (Array.isArray(page.items) ? page.items : []).map(normalizeHistoryItem).forEach((item) => {
        if (!seen.has(String(item.id))) h.items.push(item);
      });
      if (intOrNull(page.total) != null) h.total = intOrNull(page.total);
      h.hasMore = !!page.has_more;
    } catch (e) {
      toast("加载更多失败，请稍后再试");
    } finally {
      h.loading = false;
      if (btn) { btn.disabled = false; btn.textContent = "加载更多"; }
      renderHistory();
    }
  }

  function historySummaryHtml() {
    const h = S.history;
    const trend = h.trend;
    const cells = [{ label: "场次", value: String(h.total || 0), sub: trend && trend.window.scored != null ? `已评分 ${trend.window.scored} 场` : "" }];
    if (trend) {
      const baseline = trend.baseline;
      let medianSub = "";
      if (baseline.value != null) {
        medianSub = baseline.provisional ? `临时 · 还差 ${baseline.sessionsNeeded} 场` : `近 ${baseline.window} 场`;
      } else if (baseline.sessionsNeeded > 0) {
        medianSub = `还差 ${baseline.sessionsNeeded} 场`;
      }
      cells.push({ label: "个人中位", value: baseline.value == null ? "—" : String(baseline.value), sub: medianSub });
      const line = trend.trainingLine;
      cells.push({ label: "训练线", value: line && line.value != null ? String(line.value) : "—", sub: line && line.difficulty != null ? `难度 ${line.difficulty}/${5}` : "" });
      const delta = intOrNull(trend.overall ? trend.overall.delta : null);
      cells.push({ label: "最近变化", value: delta === null ? "—" : signed(delta), sub: delta === null ? "" : "较上场" });
    } else {
      cells.push({ label: "个人中位", value: "—", sub: "" });
      cells.push({ label: "训练线", value: "—", sub: "" });
      cells.push({ label: "最近变化", value: "—", sub: "" });
    }
    return cells.map((c) => `<div class="summary-cell"><div class="summary-label">${escapeHtml(c.label)}</div><div class="summary-value">${escapeHtml(c.value)}</div><div class="summary-sub">${escapeHtml(c.sub)}</div></div>`).join("");
  }

  function scoredPoints(trend) {
    return (trend.sessions || []).filter((s) => s.status === "scored" && s.score !== null);
  }

  function sparkSvg(def, points) {
    const W = 120;
    const H = 34;
    const name = def.name || def.key;
    const values = points.map((p) => p.value);
    if (values.length < 2) {
      const aria = `${name}：${values.length ? "只有 1 场，画不出趋势" : "还没有分数"}`;
      return `<svg class="spark-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(aria)}">
        <line class="spark-flat" x1="4" y1="${H / 2}" x2="${W - 4}" y2="${H / 2}"></line>
        ${values.length ? `<circle class="spark-dot" cx="${W / 2}" cy="${H / 2}" r="2.6"></circle>` : ""}
      </svg>`;
    }
    const min = Math.min(...values);
    const max = Math.max(...values);
    const lo = Math.min(min, max - 6);
    const hi = Math.max(max, lo + 6);
    const x = (i) => 4 + ((W - 8) * i) / (values.length - 1);
    const y = (v) => 5 + (H - 10) * (1 - (v - lo) / Math.max(1, hi - lo));
    const line = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const aria = `${name}：${values.length} 场，最近 ${values[values.length - 1]}`;
    return `<svg class="spark-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(aria)}">
      <polyline class="spark-line" points="${line}" fill="none"></polyline>
      <circle class="spark-dot" cx="${x(values.length - 1).toFixed(1)}" cy="${y(values[values.length - 1]).toFixed(1)}" r="2.6"></circle>
    </svg>`;
  }

  function buildBlockSparks(trend) {
    const defs = trend.blockDefs;
    if (!defs.length) return "";
    const series = trend.series && trend.series.blocks ? trend.series.blocks : {};
    const items = defs.map((def) => {
      const values = Array.isArray(series[def.key]) ? series[def.key] : [];
      const points = [];
      values.forEach((value, i) => {
        const score = intOrNull(value);
        if (score !== null) points.push({ value: score, created_at: trend.sessions[i] ? trend.sessions[i].created_at : null });
      });
      const latest = points.length ? points[points.length - 1].value : null;
      const previous = points.length > 1 ? points[points.length - 2].value : null;
      const delta = latest !== null && previous !== null ? latest - previous : null;
      return `<div class="block-spark" data-block-key="${escapeHtml(def.key)}">
        ${sparkSvg(def, points)}
        <div class="spark-meta">
          <span class="spark-name">${escapeHtml(def.name || def.key)}</span>
          <span class="spark-val">${latest === null ? "—" : latest}</span>
          <span class="spark-delta${delta === null ? "" : delta >= 0 ? " up" : " down"}">${delta === null ? "" : signed(delta)}</span>
        </div>
      </div>`;
    }).join("");
    return `<div class="block-sparks">${items}</div>`;
  }

  function buildTrendSvg(points, trend) {
    const W = 780;
    const H = 240;
    const pad = { l: 42, r: 24, t: 24, b: 34 };
    const iw = W - pad.l - pad.r;
    const ih = H - pad.t - pad.b;
    const scores = points.map((p) => p.score);
    const min = Math.min(...scores);
    // Labelled adaptive floor: never silently exaggerate, never hardcode bands.
    const floor = Math.max(0, Math.min(40, Math.floor((min - 5) / 5) * 5));
    const top = 100;
    const span = Math.max(1, top - floor);
    const x = (i) => (points.length === 1 ? pad.l + iw / 2 : pad.l + (iw * i) / (points.length - 1));
    const y = (v) => pad.t + ih * (1 - (v - floor) / span);
    const ticks = Array.from(new Set([floor, Math.round(((floor + top) / 2) / 5) * 5, top])).sort((a, b) => a - b);
    const grid = ticks.map((v) => `<line class="trend-grid" x1="${pad.l}" y1="${y(v).toFixed(1)}" x2="${W - pad.r}" y2="${y(v).toFixed(1)}"></line><text class="trend-tick" x="${pad.l - 8}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end">${v}</text>`).join("");
    const baseline = trend.baseline;
    const median = baseline.value;
    const pass = trend.trainingLine ? trend.trainingLine.value : null;
    const refs = [];
    if (median != null) refs.push({ cls: "median", value: median, label: `个人中位 ${median}` });
    if (pass != null) refs.push({ cls: "pass", value: pass, label: `训练线 ${pass}` });
    const refHtml = refs.map((r) => {
      const ry = y(Math.max(floor, Math.min(top, r.value)));
      return `<line class="trend-line ${r.cls}" x1="${pad.l}" y1="${ry.toFixed(1)}" x2="${W - pad.r}" y2="${ry.toFixed(1)}"></line><text class="trend-ref-label ${r.cls}" x="${pad.l + 8}" y="${(ry - 6).toFixed(1)}" text-anchor="start">${escapeHtml(r.label)}</text>`;
    }).join("");
    const polyline = points.length > 1
      ? `<polyline class="trend-line overall" points="${points.map((p, i) => `${x(i).toFixed(1)},${y(p.score).toFixed(1)}`).join(" ")}" fill="none"></polyline>`
      : "";
    const dots = points.map((p, i) => {
      const latest = i === points.length - 1;
      return `<circle class="trend-dot${latest ? " latest" : ""}" cx="${x(i).toFixed(1)}" cy="${y(p.score).toFixed(1)}" r="${latest ? 5 : 3.4}"></circle>${latest ? `<text class="trend-latest-label" x="${(x(i) - 2).toFixed(1)}" y="${(y(p.score) - 12).toFixed(1)}" text-anchor="end">${p.score}</text>` : ""}`;
    }).join("");
    const indexes = points.length > 2 ? [0, Math.floor((points.length - 1) / 2), points.length - 1] : points.map((p, i) => i);
    const dates = Array.from(new Set(indexes)).map((i) => {
      const anchor = i === 0 ? "start" : i === points.length - 1 ? "end" : "middle";
      return `<text class="trend-date" x="${x(i).toFixed(1)}" y="${H - 10}" text-anchor="${anchor}">${escapeHtml(fmtShortDate(points[i].created_at))}</text>`;
    }).join("");
    const latestScore = points[points.length - 1].score;
    const aria = `分数趋势：${points.length} 场有分数，最近 ${latestScore} 分${median != null ? `，个人中位 ${median}` : ""}${pass != null ? `，训练线 ${pass}` : ""}。纵轴从 ${floor} 开始。`;
    return `<svg class="trend-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(aria)}" preserveAspectRatio="xMidYMid meet">
      <title>${escapeHtml(aria)}</title>${grid}${refHtml}${polyline}${dots}${dates}
    </svg>
    <div class="trend-caption"><span>纵轴从 ${floor} 开始</span><span>${points.length} 场有分数</span></div>`;
  }

  function trendDataTableHtml(trend) {
    const defs = trend.blockDefs;
    const sessions = trend.sessions.slice().reverse();
    if (!sessions.length) return "";
    const head = `<tr><th scope="col">日期</th><th scope="col">分数</th>${defs.map((d) => `<th scope="col">${escapeHtml(d.name || d.key)}</th>`).join("")}</tr>`;
    const body = sessions.map((s) => {
      let scoreText = "—";
      if (s.status === "legacy") scoreText = `旧版 ${s.score != null ? s.score : "—"}`;
      else if (s.status === "insufficient") scoreText = "未评分";
      else if (s.status === "missing") scoreText = "无复盘";
      else if (s.status === "unreadable") scoreText = "复盘损坏";
      else if (s.score !== null) scoreText = String(s.score);
      const blockCells = defs.map((d) => {
        const block = (s.blocks || []).find((b) => b.key === d.key);
        return `<td>${block && block.score != null ? block.score : "—"}</td>`;
      }).join("");
      return `<tr><td>${escapeHtml(fmtDate(s.created_at) || "—")}</td><td>${escapeHtml(scoreText)}</td>${blockCells}</tr>`;
    }).join("");
    return `<details class="trend-data"><summary>数据表</summary><table><caption>分数趋势数据</caption><thead>${head}</thead><tbody>${body}</tbody></table></details>`;
  }

  function historyTrendHtml() {
    const trend = S.history.trend;
    if (!trend) {
      return `<div class="trend-empty"><p>趋势暂时读不到，下面每场的分数仍然可以打开。</p></div>`;
    }
    const points = scoredPoints(trend);
    if (!points.length) {
      const message = trend.minimumDataReason === "no_sessions"
        ? "还没有面试记录。跑完一场面试，这里会出现分数变化。"
        : "还没有可比较的新版分数。旧版复盘保留在下面，但不参与趋势。";
      return `<div class="trend-empty"><p>${message}</p>${trendDataTableHtml(trend)}</div>`;
    }
    const chart = buildTrendSvg(points, trend);
    const blocks = buildBlockSparks(trend);
    const note = points.length === 1 ? '<p class="trend-note">再跑一场就能看到变化。</p>' : "";
    return `<div class="trend-chart">${chart}</div>${note}${blocks}${trendDataTableHtml(trend)}`;
  }

  function historyRowHtml(item) {
    const date = fmtDate(item.created_at) || "—";
    const role = item.role || "未命名岗位";
    const duration = item.duration_sec ? fmtClock(item.duration_sec) : "";
    const band = item.band && item.band.label ? item.band.label : "";
    let flag = "";
    if (item.legacy) flag = '<span class="legacy-chip">旧版</span>';
    else if (item.status === "insufficient") flag = '<span class="status-chip">未评分</span>';
    else if (item.status === "missing") flag = '<span class="status-chip">无复盘</span>';
    else if (item.status === "unreadable") flag = '<span class="status-chip">复盘损坏</span>';
    const scoreHtml = item.score === null ? '<span class="row-none">—</span>' : `<b>${item.score}</b>`;
    const deltaHtml = item.delta === null ? "" : `<span class="row-delta" data-delta="${item.delta}">${signed(item.delta)}</span>`;
    const aria = `${date} ${role}${item.score !== null ? ` ${item.score} 分` : ""}${band ? ` ${band}` : ""}${flag ? ` ${flag.replace(/<[^>]+>/g, "")}` : ""}，${item.report_available ? "查看复盘" : "没有可读取的复盘"}`;
    return `<li><button class="history-row" type="button" data-session-id="${escapeHtml(item.id)}" data-status="${escapeHtml(item.status)}" aria-label="${escapeHtml(aria)}">
      <span class="row-date">${escapeHtml(date)}</span>
      <span class="row-role">${escapeHtml(role)}${duration ? `<em>${escapeHtml(duration)}</em>` : ""}</span>
      <span class="row-score">${scoreHtml}${band ? `<em class="row-band">${escapeHtml(band)}</em>` : ""}</span>
      <span class="row-delta-wrap">${deltaHtml}${deltaHtml ? '<em class="row-delta-label">较上场</em>' : ""}</span>
      <span class="row-line">${item.training_line !== null ? `训练线 ${item.training_line}` : ""}</span>
      <span class="row-flag">${flag}</span>
    </button></li>`;
  }

  function renderHistory() {
    const h = S.history;
    const loading = $("history-loading");
    if (!loading) return;
    loading.hidden = !h.loading;
    $("history-error").hidden = !h.failed;
    $("history-empty").hidden = true;
    $("history-more").hidden = true;
    if (h.failed) {
      $("history-summary").innerHTML = "";
      $("history-trend").innerHTML = "";
      $("history-list").innerHTML = "";
      return;
    }
    if (!h.loaded) return;
    if (!h.items.length) {
      const empty = $("history-empty");
      empty.hidden = false;
      empty.innerHTML = '<p>还没有面试记录。完成一场面试后，这里会显示分数变化。</p><button class="ghost-btn" id="btn-history-empty-back" type="button">去开一场</button>';
      $("btn-history-empty-back").onclick = () => screen("setup");
      $("history-summary").innerHTML = "";
      $("history-trend").innerHTML = "";
      $("history-list").innerHTML = "";
      return;
    }
    $("history-summary").innerHTML = historySummaryHtml();
    $("history-trend").innerHTML = historyTrendHtml();
    $("history-list").innerHTML = h.items.map(historyRowHtml).join("");
    document.querySelectorAll("#history-list .history-row").forEach((btn) => {
      btn.onclick = () => {
        const id = btn.dataset.sessionId;
        const item = h.items.find((row) => String(row.id) === String(id)) || null;
        openHistoryReport(id, item);
      };
    });
    $("history-more").hidden = !h.hasMore;
  }

  function openHistory() {
    screen("history");
    if (!S.history.loaded && !S.history.loading) loadHistory();
    else renderHistory();
  }

  async function openHistoryReport(id, item) {
    const session = item ? { id: item.id, created_at: item.created_at, role: item.role } : { id };
    S.report = { kind: "", session, summary: item || null, error: null };
    showReportLoading("正在读取这场复盘…");
    try {
      const data = await fetchJSON(`/api/sessions/${encodeURIComponent(id)}/report`);
      renderReport(data.report, {
        session: data.session || session,
        summary: data.summary || item || null,
        error: data.report_error || null,
      });
      openDrawer("drawer-report");
    } catch (e) {
      S.report = { kind: "unknown", session, summary: item || null, error: "fetch" };
      renderReport(null, { session, summary: item || null, error: "fetch" });
      openDrawer("drawer-report");
      toast("复盘读取失败，请稍后再试");
    }
  }

  // ----------------------------------------------------------------- start
  function collectConfig() {
    const f = readForm();
    if (S.recordMode) f.params.interrupt_probability = 0;
    return { role: f.role, background: f.background, jd: f.jd, voice: f.voice, params: f.params };
  }

  async function startInterview() {
    if (S.connecting) return;
    trackEvent("interview_start", {});
    if (!S.secondSessionChecked) {
      S.secondSessionChecked = true;
      fetch("/api/sessions?limit=1").then((r) => r.json()).then((d) => {
        if ((d.total || 0) > 0) trackEvent("second_session", { history_count: d.total });
      }).catch(() => {});
    }
    updateReady();
    if ($("btn-start").disabled) { toast($("start-hint").textContent || "请先完善信息"); return; }
    const sfx = soundApi();
    if (sfx) { sfx.unlock(); playSfx("start"); }
    stopMicTest();
    hideError();
    S.connecting = true;
    $("btn-start").disabled = true;
    try {
      let health = null;
      if (!S.recordMode) {
        // Legacy live-transcription path (ui tests only).
        health = await waitForAsrReady(25000);
        if (!health) {
          S.connecting = false;
          updateReady();
          showError("本地语音识别未就绪：" + asrHealthHint() + " 语音面试需要本地 Whisper，准备好后再开始。");
          return;
        }
      }
      const old = S.ws;
      S.ws = null;
      if (old) { try { old.close(); } catch (e) { /* noop */ } }
      resetForNewSession();
      S.pendingClarification = false;
      resetClarifyButton();
      S.asr.blocked = false;
      S.asr.modelReady = true;
      S.asr.transport = S.recordMode ? "record" : (S.asr.online ? "online" : chooseTransport(health));
      if (!(await ensureMic())) {
        S.connecting = false;
        updateReady();
        return;
      }
      S.connecting = true;
      clientLog(
        "ASR input",
        `mic=${S.micLabel || "unknown"}; device=${S.micDeviceId || "default"}; transport=${S.asr.transport}; model=${(S.asr.model || {}).name || "?"}`
      );
      $("call-state").textContent = "正在接通";
      $("call-sub").textContent = "";
      screen("call");
      updateCallChrome();
      if (S.asr.warming) setAsrStatus("本地语音模型加载中…", "warming");
      await refreshLocalToken();
      connectWS(collectConfig());
      updateReady();
    } catch (e) {
      S.connecting = false;
      updateReady();
      showError("启动面试失败：" + (e && e.message ? e.message : "未知错误"));
    }
  }

  function hangup() {
    if (S.ended) return;
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "hangup" }));
    endLocally("hangup");
  }

  async function requestReport(opts = {}) {
    if (S.disconnected) { toast("连接已断开，本场没有复盘"); return; }
    if (opts.auto) {
      if (S.reportAutoRequested) return;
      S.reportAutoRequested = true;
    }
    showReportLoading("正在整理这场面试…");
    if (S.ws && S.ws.readyState === 1) {
      S.ws.send(JSON.stringify({ type: "request_report" }));
      return;
    }
    if (S.sessionId) {
      try {
        const data = await (await fetch(`/api/sessions/${S.sessionId}/report`)).json();
        if (data.report) { renderReport(data.report); openDrawer("drawer-report"); }
        else setReportStage("没有拿到复盘，请重试");
      } catch (e) { setReportStage("复盘加载失败，请重试"); }
    } else {
      setReportStage("本场没有可查看的复盘");
    }
  }

  // ---------------------------------------------------------------- drawers
  let lastDrawerFocus = null;
  function openDrawer(id) {
    lastDrawerFocus = document.activeElement;
    $("drawer-mask").classList.add("on");
    $(id).classList.add("on");
    const first = $(id).querySelector("button, input, select, textarea, a");
    if (first) first.focus();
  }
  function closeDrawers() {
    $("drawer-mask").classList.remove("on");
    document.querySelectorAll(".drawer").forEach((d) => d.classList.remove("on"));
    if (lastDrawerFocus && document.contains(lastDrawerFocus)) {
      try { lastDrawerFocus.focus(); } catch (e) { /* noop */ }
    }
    lastDrawerFocus = null;
  }

  async function openBank() {
    openDrawer("drawer-bank");
    const list = $("bank-list");
    list.innerHTML = "<li>加载中…</li>";
    try {
      const resp = await fetch("/api/bank?limit=200");
      if (!resp.ok) throw new Error("bank " + resp.status);
      const data = await resp.json();
      $("bank-total").textContent = data.total;
      if ($("bank-count")) $("bank-count").textContent = data.total;
      list.innerHTML = "";
      if (!data.items.length) { list.innerHTML = "<li>暂无题目</li>"; return; }
      data.items.forEach((q) => {
        const li = document.createElement("li");
        li.innerHTML = `<div>${escapeHtml(q.text)}<div class="tag">${escapeHtml(q.role || "")}</div></div>`;
        const del = document.createElement("button");
        del.textContent = "×";
        del.onclick = () => { fetch("/api/bank/" + q.id, { method: "DELETE" }); li.remove(); };
        li.appendChild(del);
        list.appendChild(li);
      });
    } catch (e) {
      list.innerHTML = '<li class="bank-error">加载失败 <button class="chip-btn" id="bank-retry" type="button">重试</button></li>';
      const retry = $("bank-retry");
      if (retry) retry.onclick = () => openBank();
    }
  }

  // ------------------------------------------------------------------ init
  function bind() {
    const setup = $("btn-setup");
    if (setup) setup.onclick = () => openDrawer("drawer-profile");
    const profileClose = $("btn-drawer-close");
    if (profileClose) profileClose.onclick = closeDrawers;
    const profileDone = $("btn-drawer-done");
    if (profileDone) profileDone.onclick = closeDrawers;
    $("btn-settings").onclick = async () => {
      const ok = await loadSettings();
      openDrawer("drawer-settings");
      if (!ok) toast("读取设置失败，请稍后重试");
    };
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      const delModal = $("review-delete-modal");
      if (delModal && !delModal.hidden) { delModal.hidden = true; return; }
      const shareModal = $("share-modal");
      if (shareModal && !shareModal.hidden) { closeSharePreview(); return; }
      if (document.querySelector(".drawer.on")) closeDrawers();
    });
    $("btn-sound").onclick = toggleSound;
    $("btn-call-sound").onclick = toggleSound;
    syncSoundButtons();
    $("btn-retry").onclick = () => {
      hideError();
      if (!S.booted) bootstrap();
      else updateReady();
      // The same button retries local ASR after the model is installed.
      retryAsr().catch(() => {});
    };
    $("llm-badge").onclick = () => { loadSettings(); openDrawer("drawer-settings"); };
    $("llm-badge").style.cursor = "pointer";
    $("start-hint").style.cursor = "pointer";
    $("start-hint").onclick = () => {
      if (($("start-hint").textContent || "").includes("API Key")) {
        loadSettings();
        openDrawer("drawer-settings");
      }
    };
    $("btn-bank").onclick = openBank;
    $("btn-review-start").onclick = () => startReview();
  $("btn-review-bank").onclick = () => openReviewBank("all");
  $("review-delete-close").onclick = () => { $("review-delete-modal").hidden = true; };
  $("review-delete-dismiss").onclick = () => { $("review-delete-modal").hidden = true; };
  $("review-delete-send").onclick = sendReviewDeleteFeedback;
  $("review-delete-tags").querySelectorAll("button").forEach((b) => { b.onclick = () => b.classList.toggle("on"); });
  document.querySelectorAll(".review-bank-filter").forEach((b) => { b.onclick = () => openReviewBank(b.dataset.filter); });
  $("review-back").onclick = () => { teardownReviewCapture(); screen("setup"); loadReviewInvite(); };
  $("telemetry-allow").onclick = () => answerTelemetry(true);
  $("telemetry-deny").onclick = () => answerTelemetry(false);
  $("update-later").onclick = () => { $("update-banner").hidden = true; localStorage.setItem(UPDATE_DISMISS_KEY, $("update-link").dataset.version || ""); };
  $("btn-history").onclick = openHistory;
  const trendAll = $("btn-trend-all");
  if (trendAll) trendAll.onclick = () => openHistory();
  const focusRefresh = $("btn-focus-refresh");
  if (focusRefresh) focusRefresh.onclick = () => refreshFocus().catch(() => {});
    $("btn-history-back").onclick = () => screen("setup");
    $("btn-history-retry").onclick = () => loadHistory(true);
    $("btn-history-more").onclick = loadMoreHistory;
    $("drawer-mask").onclick = closeDrawers;
    document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeDrawers));
    $("btn-start").onclick = startInterview;
    $("btn-preview").onclick = async () => {
      const btn = $("btn-preview");
      const seq = ++S.previewSeq;
      if (S.previewAudio) { try { S.previewAudio.pause(); } catch (e) { /* noop */ } S.previewAudio = null; }
      btn.disabled = true;
      btn.textContent = "生成中…";
      try {
        const resp = await fetch("/api/tts/preview?voice=" + encodeURIComponent($("f-voice").value));
        const data = await resp.json();
        if (seq !== S.previewSeq) return;
        if (!resp.ok || !data.audio_url) throw new Error(data.message || "试听生成失败");
        btn.textContent = "播放中…";
        const audio = new Audio(data.audio_url);
        S.previewAudio = audio;
        audio.onended = () => { if (S.previewAudio === audio) { S.previewAudio = null; btn.textContent = "试听"; btn.disabled = false; } };
        await audio.play();
      } catch (e) {
        if (seq === S.previewSeq) { btn.textContent = "试听失败"; setTimeout(() => { if (seq === S.previewSeq) { btn.textContent = "试听"; btn.disabled = false; } }, 1600); }
      }
    };
    $("btn-save-settings").onclick = saveSettings;
  $("btn-diagnostics").onclick = exportDiagnostics;
  const improvementToggle = $("set-improvement");
  if (improvementToggle) improvementToggle.onchange = () => saveSettings();
    $("btn-test-llm").onclick = testLLM;
    $("set-provider").onchange = () => {
      const provider = $("set-provider").value;
      const p = (S.settings.providers || {})[provider];
      if (p) {
        if (p.base_url) $("set-base").value = p.base_url;
        renderModelOptions(provider, p.model || "", S.modelCatalog[provider] || []);
      }
      $("set-test-result").textContent = "";
    };
    $("set-model").onchange = () => {
      const custom = $("set-model-custom");
      const isCustom = $("set-model").value === "__custom__";
      custom.hidden = !isCustom;
      if (isCustom) {
        custom.value = "";
        custom.focus();
      } else {
        custom.value = "";
      }
      $("set-test-result").textContent = "";
    };
    const guideClose = $("key-guide-close");
    if (guideClose) {
      guideClose.onclick = () => {
        S.guideDismissed = true;
        syncKeyGuide();
      };
    }
    const onbNext = $("onb-next");
    if (onbNext) onbNext.onclick = () => { if (validateOnbStep(S.onboardingStep)) showOnbStep(S.onboardingStep + 1); };
    const onbBack = $("onb-back");
    if (onbBack) onbBack.onclick = () => showOnbStep(S.onboardingStep - 1);
    const onbSkip = $("onb-skip");
    if (onbSkip) onbSkip.onclick = skipOnboarding;
    const onbFinish = $("onb-finish");
    if (onbFinish) onbFinish.onclick = finishOnboarding;
    ["onb-role", "onb-city", "onb-salary", "onb-background", "onb-jd"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => { if ($("onb-status")) $("onb-status").textContent = ""; });
    });
    const onbKey = $("onb-key");
    if (onbKey) onbKey.addEventListener("input", () => { if ($("onb-status")) $("onb-status").textContent = ""; });
    const btnCal = $("btn-calibration");
    if (btnCal) btnCal.onclick = openCalibration;
    const calStart = $("cal-start");
    if (calStart) calStart.onclick = startCalibration;
    const calSkip = $("cal-skip");
    if (calSkip) calSkip.onclick = () => { screen("setup"); updateReady(); toast("已跳过题库校准，可直接开始练习"); };
    const realAdd = $("cal-real-add");
    if (realAdd) realAdd.onclick = addCalRealQuestion;
    const calBack = $("cal-back");
    if (calBack) calBack.onclick = () => { screen("setup"); updateReady(); };
    const calBackHome = $("cal-back-home");
    if (calBackHome) calBackHome.onclick = () => { screen("setup"); updateReady(); };
    const calNext = $("cal-next");
    if (calNext) calNext.onclick = submitCalibration;
    const calFinish = $("cal-finish");
    if (calFinish) calFinish.onclick = () => finishCalibration(false);
    document.querySelectorAll(".cal-tag").forEach((btn) => {
      btn.onclick = () => {
        const tag = btn.dataset.calTag;
        const i = S.calibration.tags.indexOf(tag);
        if (i >= 0) S.calibration.tags.splice(i, 1);
        else S.calibration.tags.push(tag);
        renderCalTags();
      };
    });
    $("btn-hangup").onclick = hangup;
    $("btn-clarify").onclick = () => {
    if (!S.sessionStarted || S.ended || S.clarificationUsed || S.awaiting !== "answer") return;
    S.pendingClarification = !S.pendingClarification;
    const cb = $("btn-clarify");
    cb.classList.toggle("active", S.pendingClarification);
    if (S.pendingClarification) cb.innerHTML = "<span>取消追问</span><small>每题一次</small>";
    else setClarifyButton(false);
    if (S.pendingClarification) setAsrStatus("先说你想问的问题，说完自动提交追问", "notice");
    else setAsrStatus("录音中，说完后自动转写", "notice");
  };
  $("btn-finish").onclick = () => {
    if (S.answerPhase === "paused") { startListening(true); return; }
    if (S.manualStartNeeded) { S.manualStartNeeded = false; startListening(true); return; }
    finishAnswer({ reason: "manual" });
  };
    $("btn-finish").disabled = true;
    document.querySelectorAll("#answer-feedback .fb-tag").forEach((btn) => {
      btn.onclick = async () => {
        if (btn.dataset.tag === "other") {
          const panel = $("fb-other");
          if (!S.feedbackPaused) {
            pauseForFeedback();
            await toggleQuestionFeedback("other");
            if (panel) { panel.hidden = false; $("fb-note").focus(); }
          } else if (panel && !panel.hidden) {
            resumeAfterFeedback();
          } else if (panel) {
            panel.hidden = false;
            $("fb-note").focus();
          }
          return;
        }
        await toggleQuestionFeedback(btn.dataset.tag);
      };
    });
    const saveNote = $("fb-note-save");
    if (saveNote) saveNote.onclick = async () => {
      const q = S.feedbackQuestion || S.currentQuestion;
      if (!S.sessionId || !q) { toast("当前没有可反馈的题目"); return; }
      const text = ($("fb-note").value || "").trim();
      if (!text) { toast("先写想怎么改这道题"); return; }
      const apply = $("fb-note-apply").checked ? "1" : "0";
      saveNote.disabled = true;
      saveNote.textContent = "保存中…";
      try {
        const resp = await fetch("/api/feedback/entry", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            kind: "content",
            text,
            page: `question-feedback:${S.sessionId}:${q.index};apply=${apply}`,
            app_version: APP_VERSION,
          }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) throw new Error((data && data.message) || "保存失败");
        $("fb-note").value = "";
        $("fb-note-apply").checked = false;
        toast(apply === "1" ? "要求已保存，将用于下一场出题" : "要求已保存到本机");
        resumeAfterFeedback();
      } catch (e) {
        toast("反馈保存失败，面试仍暂停；请重试");
        setAsrStatus("反馈保存失败，面试仍暂停", "error");
      } finally {
        saveNote.disabled = false;
        saveNote.textContent = "保存要求";
      }
    };
    const cancelNote = $("fb-note-cancel");
    if (cancelNote) cancelNote.onclick = async () => {
      $("fb-note").value = "";
      $("fb-note-apply").checked = false;
      if (S.questionTags.includes("other")) await toggleQuestionFeedback("other");
      resumeAfterFeedback();
    };
    const shareClose = $("share-modal-close");
    if (shareClose) shareClose.onclick = closeSharePreview;
    $("btn-again").onclick = () => {
      resetForNewSession();
      hideError();
      screen("setup");
      updateReady();
      startInterview();
    };
    $("btn-ended-home").onclick = () => {
      resetForNewSession();
      hideError();
      screen("setup");
      updateReady();
    };
    if ($("btn-mute")) $("btn-mute").onclick = () => {
      S.muted = !S.muted;
      $("btn-mute").classList.toggle("active", S.muted);
      if (S.muted) {
        // Muted capture is discarded, not queued: nothing may be uploaded.
        stopListening();
        asrCancel(true);
        discardRecorder();
        resetCapture();
        if (S.asr.blocked) showTextFallback(false);
        $("btn-finish").disabled = true;
      } else if (!S.playing && !S.ended && S.awaiting && !S.asr.blocked) {
        startListening(true);
      }
    };
    $("btn-captions").onclick = () => {
      S.captions = !S.captions;
      $("btn-captions").classList.toggle("active", S.captions);
      $("captions").style.visibility = S.captions ? "visible" : "hidden";
    };
    $("btn-captions").classList.add("active");
    $("eb-close").onclick = hideError;
    $("eb-copy").onclick = async () => {
      const text = $("error-msg").textContent || "";
      try {
        await navigator.clipboard.writeText(text);
        $("eb-copy").textContent = "已复制";
        setTimeout(() => ($("eb-copy").textContent = "复制"), 1500);
      } catch (e) {
        const ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand("copy"); } catch (err) { /* noop */ }
        ta.remove();
      }
    };
    window.addEventListener("focus", () => {
      if (!S.booted) bootstrap();
      else updateReady();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) return;
      if (!S.booted) bootstrap();
      else updateReady();
    });
    window.addEventListener("online", () => { if (!S.booted) bootstrap(); });
    window.addEventListener("beforeunload", (e) => {
      if (!S.ended && S.startedAt) { e.preventDefault(); e.returnValue = ""; }
    });
  }

  // Magazine-style demo so `#preview-report` exercises the v2 renderer (and
  // still satisfies the E2E `.score-big` + `#btn-copy-report` contract).
  const DEMO_REPORT = {
    schema_version: 2,
    scoring_version: "2.0",
    insufficient: false,
    score: 63,
    score_band: { key: "needs_practice", label: "需重练", lo: 55, hi: 64 },
    duration_sec: 842,
    questions_asked: 3,
    answers: 4,
    total_chars: 980,
    source: "rules",
    summary: "3 题里 1 题答偏、1 题漏线索。主要问题不是内容深度，是没答到点上。",
    blocks: [
      { key: "got_it", name: "答对没", score: 58, weight: 0.45, one_liner: "3 题里 1 题答偏、1 题漏线索。" },
      { key: "said_it_clearly", name: "说清没", score: 66, weight: 0.4, one_liner: "结论出现得偏晚，有 1 题先讲过程。" },
      { key: "held_up", name: "说住没", score: 72, weight: 0.15, one_liner: "被打断后有一次没拉回结论。" },
    ],
    baseline: {
      difficulty: 4,
      difficulty_scale: 5,
      difficulty_source: "computed",
      difficulty_note: "一线城市 / 3–5 年 / 期望 30–40k，粗算难度 4",
      target: null,
      training_line: 74,
      training_line_source: "computed",
      personal: { median: 61, samples: 4, window: 5, sufficient: true, note: null },
      delta_vs_personal: 2,
      delta_vs_training_line: -11,
    },
    next_focus: {
      title: "先回答问题，再展开",
      why: "「答对没」是当前最弱的一块（58 分）。",
      drill: "练 3 题：每题第一句必须是「我认为……因为……」，说完再看计时器。",
      evidence: ["Q2", "Q3"],
    },
    fact_consistency: {
      status: "major",
      contradictions: [{ topic: "工作年限", unit: "年", first: { question: 1, text: "3 年" }, later: { question: 3, text: "5 年" }, severity: "major" }],
    },
    per_question: [
      {
        index: 1,
        question: "先简单介绍一下你自己。",
        question_type: "self_intro",
        duration_s: 96,
        time_budget_s: 75,
        timed_out: false,
        score: 64,
        problems: ["超过建议时长"],
        evaluation: {
          relevance: {
            value: "on_topic",
            label: "切题",
            what_asked: "会员增长 / 转化率",
            what_answered: "三年 SaaS 产品，负责会员增长，转化率 8%→12%",
            missing: [],
          },
          first_sentence: { verdict: "direct", text: "我做过三年 SaaS 产品。" },
          duration: { seconds: 96, budget_s: 75, ratio: 1.28, over_budget: true, timed_out: false },
          correction: { verdict: "not_applicable" },
        },
        attempts: [
          { attempt: 1, kind: "first", answer: "我做过三年 SaaS 产品，主要负责会员增长，把转化率从 8% 提到 12%……", duration_s: 96, score: 64, problems: ["超过建议时长"] },
        ],
        anchor: {
          text: "更好的回答：第一句先说「我最相关的是会员增长这段，我负责定价和付费墙」，再用一个数字说清结果。",
          must_cover: ["会员增长", "转化率"],
          avoid: ["从大学经历讲起"],
        },
        advice: "说到 75 秒就自己收住。",
      },
      {
        index: 2,
        question: "需求边界怎么定、怎么验收？",
        question_type: "project",
        duration_s: 118,
        time_budget_s: 75,
        timed_out: true,
        score: 52,
        problems: ["答的不是题目问的那件事", "超时"],
        evaluation: {
          relevance: {
            value: "off_topic",
            label: "偏题",
            what_asked: "需求边界怎么定 / 谁来验收",
            what_answered: "我抓了一个 bug，后来让研发改了",
            missing: ["边界怎么定", "谁来验收", "验收标准"],
          },
          first_sentence: { verdict: "hedged", text: "这个问题我觉得可以先看一下背景。" },
          duration: { seconds: 118, budget_s: 75, ratio: 1.57, over_budget: true, timed_out: true },
          correction: { verdict: "not_applicable" },
        },
        attempts: [
          { attempt: 1, kind: "first", answer: "这个问题我觉得可以先看一下背景，当时的情况比较特殊……", duration_s: 118, score: 52, problems: ["答的不是题目问的那件事", "超时"] },
          { attempt: 2, kind: "retry", answer: "边界我先用一句话定：只做付费链路的支付失败重试，验收由我拉研发和客服一起看 3 个指标。", duration_s: 68, score: 71, problems: [], delta: 19 },
        ],
        anchor: {
          text: "更好的回答：第一句先回答「边界怎么定」，再用一个数字或结果收住。别漏掉「谁来验收」。",
          must_cover: ["边界怎么定", "谁来验收", "验收标准"],
          avoid: ["超过 75 秒还在铺垫", "答成另一件事"],
        },
        advice: "先复述题目问的那件事，再展开。",
      },
      {
        index: 3,
        question: "你和研发意见不一致的时候，一般怎么处理？",
        question_type: "collaboration",
        duration_s: 70,
        time_budget_s: 75,
        timed_out: false,
        score: 70,
        problems: [],
        evaluation: {
          relevance: {
            value: "missed_clue",
            label: "漏了题目线索",
            what_asked: "双方立场 / 你的动作",
            what_answered: "我先说双方立场，再讲我拉了两套成本",
            missing: [],
          },
          first_sentence: { verdict: "direct", text: "我先说双方立场。" },
          duration: { seconds: 70, budget_s: 75, ratio: 0.93, over_budget: false, timed_out: false },
          correction: { verdict: "partial", premise: "你是不是只会执行？" },
        },
        attempts: [
          { attempt: 1, kind: "first", answer: "我先说双方立场：他要稳定，我要速度；我的动作是拉了两套成本，最后按期上线。", duration_s: 70, score: 70, problems: [] },
        ],
        anchor: {
          text: "更好的回答：第一句先说结论「我先把双方立场摆出来」，再用一个具体冲突收住。",
          must_cover: ["双方立场", "你的动作"],
          avoid: ["结尾拖成「然后」"],
        },
        advice: "结论出现得太晚，前两句先说结论。",
      },
    ],
    expression: { reference_only: true, scored: false, weight: 0, score: 68, speed_cpm: 246, long_pause_per_min: 1.8, f0_std_st: 2.2, rms_cv: 0.34, avg_latency_ms: 1200, answers_used: 3, note: "仅参考，不计分；音高/音量权重为 0。" },
    events: [{ kind: "interrupt", detail: "" }, { kind: "probe", detail: "" }, { kind: "stress", detail: "" }, { kind: "end", detail: "" }],
    qa: [{ question: "先简单介绍一下你自己。", answer: "我做过三年 SaaS 产品……", duration_ms: 96000 }],
    transcript: [{ role: "agent", text: "先简单介绍一下你自己。" }, { role: "user", text: "我做过三年 SaaS 产品。" }],
    disclaimer: "训练辅助，不构成录用判断。",
  };

  async function restoreEndedFromQuery() {
    const params = new URLSearchParams(location.search);
    if (params.get("return") !== "ended") return false;
    const sid = params.get("session");
    if (!sid) return false;
    S.sessionId = sid;
    S.sessionStarted = true;
    S.ended = true;
    try {
      const data = await (await fetch(`/api/sessions/${encodeURIComponent(sid)}/report`)).json();
      if (!data || !data.ok || !data.report) throw new Error("no report");
      screen("ended");
      $("ended-meta").textContent = "历史复盘";
      syncEndedFeedbackLink();
      renderReport(data.report, { session: data.session || { id: sid } });
      return true;
    } catch (e) {
      screen("ended");
      $("ended-meta").textContent = "复盘读取失败";
      showEndedReportError("这份复盘暂时读不到，可以返回开始页重试。");
      return true;
    }
  }

  function demoPreview() {
    if (location.hash === "#preview-call") {
      screen("call");
      S.currentQuestion = { index: 1, text: "你刚才说这个项目是你主导的。那如果资源砍半，你会先砍哪块？" };
      updateCallChrome();
      $("call-state").textContent = "通话中";
      $("call-timer").textContent = "06:12";
      $("call-sub").textContent = "说完后停顿 3.5 秒自动提交，或点「说完了」";
      addCaption("agent", "你刚才说这个项目是你主导的。那如果资源砍半，你会先砍哪块？");
      setTimeout(() => addCaption("me", "嗯，我觉得应该先保核心的付费链路……"), 400);
    } else if (location.hash === "#preview-report") {
      screen("ended");
      $("ended-meta").textContent = "通话时长 14:02";
      renderReport(DEMO_REPORT, { drawer: true });
      openDrawer("drawer-report");
    }
  }

  // Read-only voice-path snapshot for future one-turn diagnosis. Open DevTools
  // on the app page and run `__voiceDiagnostics()`; it contains no transcript
  // text and no audio bytes.
  window.__voiceDiagnostics = () => {
    const stream = S.micStream;
    const track = stream && stream.getAudioTracks ? stream.getAudioTracks()[0] : null;
    const settings = track && track.getSettings ? track.getSettings() : {};
    return {
      micLabel: S.micLabel,
      micDeviceId: S.micDeviceId,
      selectedDevice: $("f-mic") ? $("f-mic").value : "",
      trackLabel: track ? track.label : "",
      trackState: track ? track.readyState : "",
      trackDeviceId: settings.deviceId || "",
      ctxState: S.capture.ctx ? S.capture.ctx.state : "",
      ctxSampleRate: S.capture.ctx ? S.capture.ctx.sampleRate : 0,
      tapKind: S.capture.tapKind,
      tapConnected: S.capture.tapConnected,
      sourceTapConnected: S.capture.sourceTapConnected,
      samples16k: S.capture.samples16k,
      pcmSent: S.capture.pcmSent,
      hadSpeech: S.capture.hadSpeech,
      listening: S.listening,
      asr: {
        transport: S.asr.transport,
        ready: S.asr.ready,
        blocked: S.asr.blocked,
        status: S.asr.status,
        partialChars: (S.asr.partialText || "").length,
      },
    };
  };

  // Read-only snapshot for the task-owned UI test. Gated behind ?ui-test=1 so
  // it is never part of the normal page; no control functions are exposed.
  function installUiTestProbe() {
    let params = null;
    try { params = new URLSearchParams(location.search); } catch (e) { params = null; }
    if (!params || !params.has("ui-test")) return;
    window.__miAsrState = () => ({
      transport: S.asr.transport,
      ready: S.asr.ready,
      blocked: S.asr.blocked,
      warming: S.asr.warming,
      status: S.asr.status,
      statusKind: S.asr.statusKind,
      listening: S.listening,
      finalizing: S.finalizing,
      pending: S.asr.pending,
      awaiting: S.awaiting,
      muted: S.muted,
      playing: S.playing,
      queueLength: S.queue.length,
      captureActive: S.capture.active,
      hadSpeech: S.capture.hadSpeech,
      captureToken: S.capture.token,
      pcmSent: S.capture.pcmSent,
      recorderActive: S.capture.recorderActive,
      recorderChunks: S.capture.chunks.length,
      partialText: S.asr.partialText,
      stableChars: S.asr.stableChars,
      seq: S.asr.seq,
      requestId: S.asr.requestId,
      mic: !!S.micStream,
      micLabel: S.micLabel,
      sourceTapConnected: S.capture.sourceTapConnected,
      tapKind: S.capture.tapKind,
      samples16k: S.capture.samples16k,
      ctxState: S.capture.ctx ? S.capture.ctx.state : "",
      skipAnswerOnNextFinish: !!S.skipAnswerOnNextFinish,
      skipInFlight: !!S.skipInFlight,
      finishLabel: $("btn-finish") ? $("btn-finish").textContent : "",
      manualStartNeeded: !!S.manualStartNeeded,
      answerPhase: S.answerPhase,
      tickTimer: !!S.tickTimer,
      heartbeat: !!S.heartbeat,
      asrPing: !!S.asr.pingTimer,
      lastError: S.asr.lastError,
      textFallback: !!($("text-fallback") && $("text-fallback").style.display !== "none"),
    });
    // Test-only: preload an armed skip state, then let real VAD speech run.
    // Never exposed outside ?ui-test=1.
    window.__miTestArmSkip = () => {
      S.skipAnswerOnNextFinish = true;
      $("btn-finish").textContent = "跳过本题";
      $("btn-finish").dataset.action = "skip";
      return true;
    };
    window.__miTestPauseNow = () => { pauseListeningForSilence(); return true; };
  }

  async function checkServiceHealth() {
    try {
      const r = await fetch("/api/health", { cache: "no-store" });
      if (!r.ok) throw new Error("health " + r.status);
      if (S.serviceDown) {
        S.serviceDown = false;
        hideError();
        toast("本地服务已恢复");
      }
    } catch (e) {
      if (S.serviceDown) return;
      S.serviceDown = true;
      if (S.sessionStarted && !S.ended) {
        setAsrStatus("本地服务连接中断，正在等待恢复…", "error");
        showError("本地服务连接中断。服务会自动重启；如果超过 15 秒仍未恢复，请关闭窗口重新打开小场面。");
      }
    }
  }

  async function init() {
    bind();
    installMobileShell();
    document.body.classList.toggle("first-run-simple", firstRunPending());
    if (S.recordMode) {
      document.body.classList.add("record-mode");
      const feedback = $("answer-feedback");
      if (feedback) feedback.remove();
    }
    setInterval(checkServiceHealth, 5000);
    bindSetup();
    moveMicGroupToCalibrationRow();
    await bootstrap();
    if (await restoreEndedFromQuery()) {
      updateReady();
      installUiTestProbe();
      return;
    }
    maybeShowOnboarding(S.profile);
    // The setup gate requires a ready local ASR model; never enter a call
    // without voice recognition.
    refreshAsrReadiness(0).catch(() => {});
    try {
      const data = await fetchJSON("/api/bank?limit=1");
      if ($("bank-count")) $("bank-count").textContent = data.total || 0;
    } catch (e) { /* ignore */ }
    // Optional start-page context, fire-and-forget: never blocks startup.
    refreshHistoryCount();
    refreshFocus().catch(() => {});
    refreshStartTrend().catch(() => {});
    // A long idle screen must not silently go stale: re-check local readiness
    // and explain the disabled start button.
    setInterval(() => {
      if (!S.booted || S.connecting || S.sessionStarted || S.ended) return;
      updateReady();
      if (!S.asr.modelReady) refreshAsrReadiness(0).catch(() => {});
    }, 15000);
    installUiTestProbe();
    demoPreview();
  }

  document.addEventListener("DOMContentLoaded", init);
  function installMobileShell() {
    if (document.getElementById("mobile-menu-btn")) return;
    const btn = document.createElement("button");
    btn.id = "mobile-menu-btn"; btn.className = "mobile-menu-btn"; btn.type = "button";
    btn.setAttribute("aria-label", "打开菜单"); btn.textContent = "☰";
    const overlay = document.createElement("div"); overlay.className = "mobile-drawer-overlay"; overlay.id = "mobile-drawer-overlay";
    const drawer = document.createElement("nav"); drawer.className = "mobile-drawer"; drawer.id = "mobile-drawer"; drawer.setAttribute("aria-label", "手机菜单");
    drawer.innerHTML = '<button class="close" id="mobile-drawer-close" type="button" aria-label="关闭菜单">×</button><h3>小场面</h3>' +
      '<button data-mact="start" type="button">开始练习</button>' +
      '<button data-mact="review" type="button">错题复习</button>' +
      '<button data-mact="bank" type="button">错题库</button>' +
      '<button data-mact="history" type="button">面试记录</button>' +
      '<button data-mact="settings" type="button">设置与配置</button>' +
      '<button data-mact="calibration" type="button">校准题库</button>' +
      '<button data-mact="privacy" type="button">隐私说明</button>';
    document.body.appendChild(btn); document.body.appendChild(overlay); document.body.appendChild(drawer);
    const close = () => { drawer.classList.remove("on"); overlay.classList.remove("on"); };
    btn.onclick = () => { drawer.classList.add("on"); overlay.classList.add("on"); };
    overlay.onclick = close; document.getElementById("mobile-drawer-close").onclick = close;
    drawer.querySelectorAll("[data-mact]").forEach((b) => {
      b.onclick = () => {
        const act = b.dataset.mact;
        if (act === "privacy") { location.href = "/privacy.html"; return; }
        close();
        if (act === "start") { screen("setup"); }
        else if (act === "settings") { const x = $("btn-settings"); if (x) x.click(); }
        else if (act === "history") { const x = $("btn-history"); if (x) x.click(); }
        else if (act === "review") { const x = $("btn-review-start"); if (x) x.click(); }
        else if (act === "bank") { const x = $("btn-review-bank"); if (x) x.click(); }
        else if (act === "calibration") { const x = $("btn-calibration"); if (x) x.click(); }
      };
    });
  }

})();
