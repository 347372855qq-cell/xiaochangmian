/* Mirror Interview — front-end controller. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ------------------------------------------------------------- ASR adapter
  // Local Whisper client (T02 contract). Every URL, audio format constant,
  // timeout and typed error code lives in this one section so a backend change
  // is a single-place reconciliation instead of a hunt through the call loop.
  const ASR_HEALTH_URL = "/api/asr/health";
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
  const ASR_IDLE_LIMIT_MS = 60000; // no voiced frame => discard + re-arm
  const VAD_RMS_THRESHOLD = 0.018; // client energy VAD (T02's server VAD is separate)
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
    micStream: null,
    // Continuous energy VAD; runs from mic acquisition so barge-in still works
    // while the interviewer speaks.
    vad: { speaking: false, since: 0, buf: null },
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
      tapWatch: null,
      tapConnected: false,
      stopWaiters: [],
    },
    // Local ASR plane (T02). Independent from the interview socket.
    asr: {
      transport: "none", // "ws" | "http" | "none"
      health: null,
      blocked: false, // health says available:false => text mode
      warming: false,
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
    agentEndedAt: 0,
    prosody: null,
    booted: false,
    bootError: false,
    profileLoaded: false,
    userDirty: false,
    retryTimer: null,
    tickTimer: null,
    answerStartedAt: 0,
    prewarmTimer: null,
    asrNoticeTimer: null,
  };

  function toast(msg, ms = 3000) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("on");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("on"), ms);
  }

  function clientLog(message, context = "") {
    fetch("/api/client-log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: String(message).slice(0, 2000), context: String(context).slice(0, 2000) }),
    }).catch(() => {});
  }

  function showError(msg, context = "") {
    $("error-msg").textContent = msg;
    $("error-banner").classList.add("on");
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
    showError("本地语音识别出错：" + detail + (info.code ? `（${info.code}）` : "") + " 可以改用文字输入继续这场面试。");
    return info;
  }

  const ASR_HARD_FAILURES = new Set([
    "asr_disabled",
    "runtime_missing",
    "model_missing",
    "audio_undecodable",
    "unsupported_media_type",
    "unsupported_sample_rate",
    "protocol_error",
  ]);

  // --------------------------------------------------- ASR health/transport
  function asrCapabilities() {
    return (S.asr.health && S.asr.health.capabilities) || {};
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
      asrTransportFailed({ code: "ws_error", message: "本地语音识别连接出错" }, "ws");
    };
    ws.onclose = () => {
      if (token !== asrSockToken) return;
      const wasReady = state.ready;
      state.connecting = false;
      state.ready = false;
      state.ws = null;
      if (state.readyTimer) { clearTimeout(state.readyTimer); state.readyTimer = null; }
      if (state.finalResolve) asrSettleFinal(null, { code: "ws_closed", message: "本地语音识别连接中断" });
      if (wasReady) {
        if (S.sessionStarted && !S.ended && state.reconnectCount < 1) {
          // One transparent reconnect, never a loop.
          state.reconnectCount += 1;
          setTimeout(() => { if (!S.ended && S.sessionStarted) asrConnect(); }, 300);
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
    if (state.blocked) return;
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
          asrSettleFinal(null, { code: "timeout", message: "本地转写超时", hint: "可以重新回答一次，或改用文字输入。" });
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
    const stableEl = el.querySelector(".cap-stable");
    const tentativeEl = el.querySelector(".cap-tentative");
    const k = Math.max(0, Math.min(text.length, stableChars || 0));
    if (stableEl) stableEl.textContent = text.slice(0, k);
    if (tentativeEl) tentativeEl.textContent = text.slice(k);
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
    if (name !== "call") {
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
      ? "连接已断开，本场未保存"
      : `通话时长 ${fmtClock(sec)}`;
    $("btn-report").disabled = S.disconnected || !S.sessionStarted;
  }

  function resetForNewSession() {
    stopAllAudio();
    releaseCaptureAndMic();
    S.ended = false;
    S.disconnected = false;
    S.connecting = false;
    S.sessionStarted = false;
    S.awaiting = null;
    S.listening = false;
    S.startedAt = 0;
    S.suppressCloseError = false;
    S.prosody = null;
    S.finalizing = false;
    S.agentEndedAt = 0;
    S.endSilenceMs = +$("f-endsilence").value || S.endSilenceMs;
    S.asr.blocked = false;
    S.asr.lastError = "";
    S.asr.pending = false;
    S.asr.reconnectCount = 0;
    if (S.timerId) { clearInterval(S.timerId); S.timerId = null; }
    if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
    clearPartial();
    clearAsrNotice();
    setAsrStatus("");
    showTextFallback(false);
    $("btn-report").disabled = false;
    $("btn-finish").disabled = true;
    $("call-timer").textContent = "00:00";
    $("captions").innerHTML = "";
  }

  function addCaption(who, text) {
    if (!S.captions) return;
    const box = $("captions");
    const el = document.createElement("div");
    el.className = "cap" + (who === "me" ? " me" : "");
    const label = document.createElement("span");
    label.className = "who";
    label.textContent = who === "me" ? "我" : "面试官";
    el.appendChild(label);
    el.appendChild(document.createTextNode(text));
    box.appendChild(el);
    while (box.children.length > 4) box.removeChild(box.firstChild);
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
    $("set-model").value = s.llm.model || "";
    $("set-key").value = "";
    $("set-key-hint").textContent = s.llm.has_key ? `已保存 ${s.llm.key_hint}` : "必填";

    const list = $("model-list");
    list.innerHTML = "";
    (s.model_suggestions || []).forEach((m) => {
      const o = document.createElement("option");
      o.value = m;
      list.appendChild(o);
    });

    const voice = $("f-voice");
    const voices = (s.voices && Object.keys(s.voices).length) ? s.voices : FALLBACK_VOICES;
    voice.innerHTML = "";
    Object.entries(voices).forEach(([k, label]) => {
      const o = document.createElement("option");
      o.value = k;
      o.textContent = label;
      voice.appendChild(o);
    });
    voice.value = localStorage.getItem("mi_voice") || s.tts.voice || "yunyang";

    const sys = $("sys-llm");
    if (sys) sys.innerHTML = s.llm.has_key ? "模型：<b>已配置</b>" : "模型：<b class='off'>未配置</b>";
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
        model: $("set-model").value.trim(),
      },
      tts: { voice: $("f-voice").value },
    };
    if (key) payload.llm.api_key = key;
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
      S.settings = data;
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
        model: $("set-model").value.trim(),
      },
    };
    if (key) payload.llm.api_key = key;
    try {
      const data = await (await fetch("/api/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })).json();
      $("set-test-result").textContent = data.message;
      if (data.ok && key) {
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

  function applyProfile(p) {
    if (!p) return;
    if (p.role) $("f-role").value = p.role;
    if (p.background) $("f-background").value = p.background;
    if (p.jd) $("f-jd").value = p.jd;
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
    $("btn-start").disabled = false;
    updateReady();
    schedulePrewarm(1200);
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
      if (!S.userDirty) applyProfile(p);
      S.profileLoaded = true;
      return true;
    } catch (e) {
      return false;
    }
  }

  // ------------------------------------------------------------- readiness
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

    ["v-interrupt", "v-harsh", "v-stress", "v-event"].forEach((id) => {});
    $("v-interrupt").textContent = $("p-interrupt").value + "%";
    $("v-harsh").textContent = $("p-harsh").value + " / 5";
    $("v-stress").textContent = $("p-stress").value + "%";
    $("v-event").textContent = $("p-event").value + "%";

    const btn = $("btn-start");
    btn.disabled = missing.length > 0;
    $("start-hint").textContent = missing.length ? "请先补全：" + missing.join("、") : "";
  }

  // ---------------------------------------------------------------- setup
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
    $("f-voice").addEventListener("change", () => {
      localStorage.setItem("mi_voice", $("f-voice").value);
      fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tts: { voice: $("f-voice").value } }) }).catch(() => {});
      saveProfile();
    });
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
      document.querySelectorAll(".preset").forEach((b) => b.classList.toggle("on", b.dataset.preset === name));
    };
    document.querySelectorAll(".preset").forEach((btn) => {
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
      try { S.micStream.getTracks().forEach((t) => t.stop()); } catch (e) { /* noop */ }
      S.micStream = null;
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
      showError("这个浏览器不支持音频采集，请用最新版 Edge/Chrome 打开，或改用文字输入。");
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

  async function ensureMic() {
    const stream = S.micStream;
    if (stream) {
      const tracks = stream.getAudioTracks ? stream.getAudioTracks() : [];
      const live = tracks.length > 0 && tracks.every((t) => t.readyState !== "ended");
      if (live && initAudioGraph(stream)) return true;
      // A track that ended (device unplugged, OS revoked permission) must be
      // released and re-acquired instead of silently producing silence.
      releaseCaptureAndMic();
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showError("这个浏览器不支持麦克风采集，请用最新版 Edge/Chrome，或改用文字输入。");
      return false;
    }
    try {
      S.micStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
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
    return initAudioGraph(S.micStream);
  }

  // ------------------------------------------------------- PCM tap (WS path)
  function setTapEnabled(on) {
    const c = S.capture;
    if (!c.tap) return;
    if (on && !c.tapConnected) {
      try {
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

  let workletModulePromise = null;

  function ensureTap() {
    const c = S.capture;
    if (c.tap || !c.ctx || S.asr.transport !== "ws") return;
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
      } catch (e) {
        c.tap = null;
      }
    };
    if (!c.ctx.audioWorklet || typeof AudioWorkletNode === "undefined") {
      finishWithScript();
      return;
    }
    // AudioWorklet keeps the tap off the main thread; if the module cannot be
    // loaded or produces no audio quickly, fall back to ScriptProcessor so
    // capture never stays silently dead.
    try {
      if (!workletModulePromise) {
        const url = URL.createObjectURL(new Blob([PCM_TAP_WORKLET], { type: "application/javascript" }));
        workletModulePromise = c.ctx.audioWorklet
          .addModule(url)
          .then(() => { try { URL.revokeObjectURL(url); } catch (e) { /* noop */ } })
          .catch((e) => { workletModulePromise = null; throw e; });
      }
      const ctx = c.ctx;
      workletModulePromise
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
              try { c.tap.disconnect(); } catch (e) { /* noop */ }
              c.tap = null;
              c.tapConnected = false;
              finishWithScript();
              setTapEnabled(true);
            }
          }, 1500);
        })
        .catch(() => {
          if (!c.tap) finishWithScript();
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
      const speaking = rms > VAD_RMS_THRESHOLD;
      if (speaking && !S.vad.speaking) S.vad.since = now;
      if (!speaking && S.vad.speaking) S.vad.since = 0;
      S.vad.speaking = speaking;

      // barge-in: 320 ms of sustained candidate speech while the interviewer
      // is playing interrupts the interviewer.
      if (speaking && S.vad.since && now - S.vad.since > 320 && (S.playing || S.queue.length) && !S.ended) {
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
    startRecorder();
    const preroll = c.preroll;
    c.preroll = [];
    preroll.forEach((f) => queuePcmFrame(f));
    flushPendingFrames();
  }

  // ------------------------------------------------------- capture lifecycle
  function clearCaptureTimers() {
    const c = S.capture;
    if (c.maxTimer) { clearTimeout(c.maxTimer); c.maxTimer = null; }
    if (c.idleTimer) { clearTimeout(c.idleTimer); c.idleTimer = null; }
    if (c.tapWatch) { clearTimeout(c.tapWatch); c.tapWatch = null; }
  }

  function beginCapture() {
    const c = S.capture;
    if (!S.micStream || !c.analyser) return false;
    c.token += 1;
    c.active = true;
    c.hadSpeech = false;
    c.lastVoicedAt = 0;
    c.startedAt = performance.now();
    c.stoppedAt = 0;
    c.carry = new Uint8Array(0);
    c.preroll = [];
    c.pendingFrames = [];
    c.pcmSent = 0;
    c.samples16k = 0;
    c.resample.pos = 0;
    c.chunks = [];
    c.recorder = null;
    c.recorderActive = false;
    c.stopWaiters = [];
    if (S.asr.transport === "ws") {
      ensureTap();
      setTapEnabled(true);
    }
    clearCaptureTimers();
    // 60 s without one voiced frame: drop the segment and re-arm silently so a
    // forgotten open mic does not accumulate a meaningless answer.
    c.idleTimer = setTimeout(() => {
      c.idleTimer = null;
      if (!c.active || c.hadSpeech || !S.listening) return;
      resetCapture();
      if (S.awaiting && !S.ended && !S.muted && !S.playing) startListening(true);
    }, ASR_IDLE_LIMIT_MS);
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
    c.recorder = null;
    c.recorderActive = false;
    c.stopWaiters = [];
    c.token += 1;
    clearCaptureTimers();
    setTapEnabled(false);
  }

  // The single teardown point for mic + capture + ASR socket.
  function releaseCaptureAndMic() {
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

  // ------------------------------------------------------------ text mode
  // D-22: when local ASR is unavailable the interview continues with text
  // input. Voice capture is never armed and no mock/Web-Speech transcript is
  // produced.
  function enterTextMode(reason) {
    if (S.ended || S.disconnected) return;
    S.asr.blocked = true;
    S.asr.transport = "none";
    S.asr.ready = false;
    asrDisconnect();
    stopListening();
    resetCapture();
    releaseCaptureAndMic();
    S.asr.blocked = true;
    showTextFallback(true);
    setAsrStatus("本地语音识别不可用 · 用文字回答", "error");
    $("btn-finish").disabled = true;
    if (reason) showError(reason + " 仍然可以继续：用文字输入作答。");
  }

  async function retryAsr() {
    // Re-probe on the existing 重试 button. Only meaningful inside a live call:
    // on the setup screen the start button already re-probes, and asking for
    // the microphone there would prompt for no reason.
    if (!S.sessionStarted || S.ended || S.disconnected) return false;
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

  function startListening(fresh = true) {
    if (S.muted || S.ended || S.playing || S.disconnected) return;
    if (S.asr.blocked) {
      showTextFallback(true);
      setAsrStatus("本地语音识别不可用 · 用文字回答", "error");
      return;
    }
    // Never open a fresh capture segment while a final is still in flight: the
    // pending answer restarts listening itself when it completes.
    if (S.finalizing || S.asr.pending) return;
    if (fresh) {
      S.prosody = newProsody();
      S.answerStartedAt = Date.now();
      beginCapture();
    }
    S.listening = true;
    $("btn-finish").disabled = false;
    $("call-sub").textContent = `说完后停顿 ${(S.endSilenceMs / 1000).toFixed(1)} 秒自动提交，或点「说完了」`;
    if (S.asr.transport === "ws" && !S.asr.ready) {
      setAsrStatus(S.asr.warming ? "本地语音模型加载中…" : "正在连接本地语音识别…", "warming");
    } else if (!S.asr.warming && S.asr.statusKind === "warming") {
      setAsrStatus("");
    }
    // Feed the server "still speaking" ticks so the interviewer can interrupt
    // naturally. Without this, the interrupt path never fires.
    if (S.tickTimer) clearInterval(S.tickTimer);
    S.tickTimer = setInterval(() => {
      if (S.listening && !S.ended && S.ws && S.ws.readyState === 1) {
        S.ws.send(JSON.stringify({ type: "tick", elapsed_ms: Date.now() - S.answerStartedAt }));
      }
    }, 2000);
  }

  function stopListening() {
    S.listening = false;
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
  }

  // End the current answer: manual "说完了", the VAD silence timer, the 90 s
  // time-budget cut-off, or the hard capture cap. Single-flight: a second call
  // while a final is pending is ignored.
  async function finishAnswer(opts = {}) {
    const reason = opts.reason || "manual";
    if (S.ended || S.disconnected) return;
    if (S.finalizing || S.asr.pending) return;
    if (!S.listening && !S.capture.active) return;
    S.finalizing = true;
    S.listening = false;
    $("btn-finish").disabled = true;
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    clearAsrNotice();
    clearCaptureTimers();
    const segmentToken = S.capture.token;
    const blob = await stopRecorder();
    endCapture();
    // Prosody is finalized after the capture stop so answer_duration_ms is
    // measured from this answer only.
    const metrics = finalizeProsody();
    const spoken = !!(S.capture.hadSpeech && metrics && metrics.speech_ms >= ASR_SPEECH_MIN_MS);
    if (!spoken) {
      // Speech gate: a silent window never becomes a request, a frame or an
      // empty utterance.
      resetCapture();
      clearPartial();
      S.finalizing = false;
      if (reason === "cut_off") flashAsrNotice("90 秒到：还没听到内容，请用一两句话收尾。", 6000);
      if (S.awaiting && !S.ended) startListening(true);
      else $("btn-finish").disabled = true;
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
      const info = asrFail(failure || { code: "internal_error", message: "本地转写失败" });
      if (ASR_HARD_FAILURES.has(info.code) || info.code === "ws_failed" || info.code === "http_failed") {
        enterTextMode("");
      } else if (S.awaiting) {
        $("btn-finish").disabled = false;
        startListening(true);
      }
      return;
    }
    if (metrics && payload.latency_ms != null) metrics.asr_latency_ms = payload.latency_ms;
    const text = typeof payload.transcript_normalized === "string" ? payload.transcript_normalized : "";
    if (payload.empty === true || !text.trim()) {
      // T02 contract: an empty transcript is never sent to the interview engine.
      S.finalizing = false;
      S.asr.pending = false;
      resetCapture();
      clearPartial();
      setAsrStatus("");
      flashAsrNotice("没听清，再说一遍。", 4000);
      if (S.awaiting && !S.ended) startListening(true);
      else $("btn-finish").disabled = true;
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

  function bargeIn() {
    if (!S.playing && !S.queue.length) return;
    S.queue.length = 0;
    if (S.currentAudio) {
      try { S.currentAudio.pause(); } catch (e) { /* noop */ }
      S.currentAudio = null;
    }
    S.playing = false;
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "barge_in" }));
    // Discard the interrupted answer's audio and start a fresh capture segment
    // with a new token so a late ASR final can never leak into the UI.
    asrCancel(true);
    resetCapture();
    S.awaiting = S.awaiting || "answer";
    startListening(true);
  }

  function sendUtterance(text, metrics, asrObj) {
    if (!text || S.ended) return;
    stopListening();
    S.awaiting = null;
    clearPartial();
    addCaption("me", text);
    if (S.ws && S.ws.readyState === 1) {
      const msg = { type: "user_utterance", text, metrics: metrics || null, tone: classifyTone(metrics) };
      // Additive per T02's consumer contract (D-29); old clients omit it.
      if (asrObj) msg.asr = asrObj;
      S.ws.send(JSON.stringify(msg));
    }
  }

  function showTextFallback(on) {
    let box = $("text-fallback");
    if (!box) {
      box = document.createElement("div");
      box.id = "text-fallback";
      box.style.cssText = "position:fixed;left:50%;bottom:110px;transform:translateX(-50%);display:none;gap:8px;z-index:20;width:min(560px,80vw)";
      box.innerHTML = `<input id="fallback-input" placeholder="输入回答，回车发送" style="flex:1" /><button class="primary-btn small" id="fallback-send">发送</button>`;
      document.body.appendChild(box);
    }
    box.style.display = on ? "flex" : "none";
    if (on) {
      $("fallback-send").onclick = () => {
        const v = $("fallback-input").value.trim();
        if (v) { $("fallback-input").value = ""; sendUtterance(v); }
      };
      $("fallback-input").onkeydown = (e) => {
        if (e.key === "Enter") { e.preventDefault(); $("fallback-send").click(); }
      };
    }
  }

  // --------------------------------------------------------------- dialogue
  function enqueue(msg) {
    if (S.disconnected || S.ended) return;
    S.queue.push(msg);
    playQueue();
  }

  async function playQueue() {
    if (S.playing || S.disconnected) return;
    const item = S.queue.shift();
    if (!item) {
      if (S.ended) { showEnded(); return; }
      if (S.awaiting) {
        S.agentEndedAt = performance.now();
        startListening(true);
      }
      return;
    }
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
      S.playing = false;
      $("wave").classList.remove("on");
      playQueue();
      return;
    }

    const audio = new Audio(url);
    S.currentAudio = audio;
    const done = () => {
      if (S.currentAudio !== audio) return;
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      playQueue();
    };
    const failed = () => {
      if (S.currentAudio !== audio) return;
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      // Keep the caption, tell the candidate once, and continue the queue: a
      // failed audio never ends the call and never switches voice.
      toast("这一句面试官语音没播放成功，字幕已保留。");
      playQueue();
    };
    audio.onended = done;
    audio.onerror = failed;
    try {
      await audio.play();
    } catch (e) {
      failed();
    }
  }

  // Non-blocking Chinese notice for an unavailable interviewer voice (R01).
  function noteLineAudioUnavailable(speech) {
    const code = speech && speech.error && speech.error.code ? `（${speech.error.code}）` : "";
    toast("面试官语音暂时不可用" + code + "，字幕继续显示。");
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
    ws.onerror = () => showError("和本地服务的连接出错。");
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
          if (!S.playing && !S.queue.length) {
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
        if (!S.playing && !S.queue.length) showEnded();
        break;
      case "report":
        renderReport(msg.report);
        openDrawer("drawer-report");
        break;
      case "report_progress":
        setReportStage(msg.message || "正在整理这场面试…");
        break;
      case "error":
        S.connecting = false;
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
    screen("ended");
    const sec = S.startedAt ? Math.round((Date.now() - S.startedAt) / 1000) : 0;
    $("ended-meta").textContent = `通话时长 ${fmtClock(sec)}`;
    $("btn-report").disabled = !S.sessionStarted;
  }

  // ---------------------------------------------------------------- report
  function reportMeta(report) {
    return `${report.questions_asked || 0} 个问题 · ${report.answers || 0} 次回答 · ${Math.round((report.duration_sec || 0) / 60)} 分钟`;
  }

  function showReportLoading(text) {
    $("report-body").innerHTML = `
      <div class="report-loading">
        <div class="spinner"></div>
        <div id="report-stage">${escapeHtml(text || "正在整理这场面试…")}</div>
      </div>`;
    openDrawer("drawer-report");
  }

  function setReportStage(text) {
    if (!$("drawer-report").classList.contains("on")) showReportLoading(text);
    const el = $("report-stage");
    if (el) el.textContent = text;
  }

  function reportToMarkdown(report) {
    const lines = ["# 面镜复盘", ""];
    lines.push(`- 分数：${report.score != null ? report.score : "—"}`);
    lines.push(`- 场次：${reportMeta(report)}`);
    if (report.source) lines.push(`- 来源：${report.source === "llm" ? "模型评估" : "规则估算"}`);
    if (report.summary) lines.push(`- 总评：${report.summary}`);
    lines.push("", "## 维度");
    (report.dimensions || []).forEach((d) => lines.push(`- ${d.name}：${Math.round(d.score || 0)}${d.comment ? `（${d.comment}）` : ""}`));
    if ((report.events || []).length) {
      lines.push("", "## 事件");
      report.events.forEach((e) => lines.push(`- ${evLabel(e.kind)}${e.detail ? "：" + e.detail : ""}`));
    }
    if ((report.qa || []).length) {
      lines.push("", "## 逐题");
      report.qa.forEach((q, i) => {
        lines.push(`### 第 ${i + 1} 题 · ${q.question}`, q.answer || "—", "");
      });
    }
    if (report.expression) lines.push("", "## 表达", exprText(report.expression));
    lines.push("", `> ${report.disclaimer || "训练参考，不是能力判定。"}`);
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

  function addShareButton() {
    if (!S.sessionId) return;
    const row = document.querySelector("#report-body .sheet-title-row");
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
    btn.id = "btn-share-report";
    btn.textContent = "分享版";
    btn.onclick = () => window.open(`/share.html?session=${encodeURIComponent(S.sessionId)}`, "_blank", "noopener");
    actions.appendChild(btn);
  }

  function renderReport(report) {
    const body = $("report-body");
    if (!report) { body.innerHTML = '<div class="report-loading">暂无数据</div>'; return; }
    const meta = reportMeta(report);
    const date = new Date().toLocaleDateString("zh-CN");

    if (report.insufficient) {
      body.innerHTML = `
        <div class="report-sheet">
          <div class="sheet-top"><span>面镜 · 面试复盘</span><span>${date}</span></div>
          <div class="sheet-title-row"><div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${meta}</div></div>
            <button class="paper-btn" id="btn-copy-report">复制复盘</button></div>
          <div class="score-row">
            <div class="score-big" id="report-score" data-score="0">—</div>
            <div class="score-side"><div class="insufficient-stamp">样本不足，本次不评分</div>
              <div class="score-note">${escapeHtml(report.reason || "")}<br>至少完整回答 2 个问题、通话 90 秒以上才会计分。</div></div>
          </div>
          <div class="sheet-rule"></div>
          <div class="sheet-section"><h4>逐题</h4>${qaHtml(report)}</div>
          <div class="sheet-foot"><span>训练参考，不是能力判定</span><span>只存本机 · ${date}</span></div>
        </div>`;
      $("btn-copy-report").onclick = () => copyText(reportToMarkdown(report), $("btn-copy-report"), "复制复盘");
      addShareButton();
      return;
    }

    const dims = (report.dimensions || []).map((d) => {
      const score = Math.max(0, Math.min(100, Math.round(d.score || 0)));
      return `<div class="dim-row"><span class="nm">${escapeHtml(d.name || "")}</span>
        <div class="eq-bar"><i style="width:${score}%"></i></div>
        <span class="sc">${score}</span>
        ${d.comment ? `<div class="dim-comment">${escapeHtml(d.comment)}</div>` : ""}</div>`;
    }).join("");
    const weakest = [...(report.dimensions || [])].sort((a, b) => (a.score || 0) - (b.score || 0))[0];
    const advice = report.summary || (weakest && weakest.comment) || "先给结论，再讲过程；每个结论补一个数字。";
    const events = (report.events || []).map((e) => `<p>${evLabel(e.kind)}${e.detail ? " · " + escapeHtml(e.detail) : ""}</p>`).join("") || "<p>无</p>";
    const transcript = (report.transcript || []).map((t) => `<p><b>${t.role === "agent" ? "面试官" : "我"}：</b>${escapeHtml(t.text)}</p>`).join("") || "<p>无</p>";
    const lo = Math.max(0, Math.round((report.score || 0) - 6));
    const hi = Math.min(100, Math.round((report.score || 0) + 6));

    body.innerHTML = `
      <div class="report-sheet">
        <div class="sheet-top"><span>面镜 · 面试复盘</span><span>${date}</span></div>
        <div class="sheet-title-row">
          <div><h2 class="sheet-title">面试复盘</h2><div class="sheet-sub">${meta} · ${report.source === "llm" ? "模型评估" : "规则估算"}</div></div>
          <button class="paper-btn" id="btn-copy-report">复制复盘</button>
        </div>
        <div class="score-row">
          <div class="score-big" id="report-score" data-score="${report.score != null ? report.score : 0}">0</div>
          <div class="score-side">
            <div class="band-stamp">参考区间 ${lo}–${hi}</div>
            <div class="score-note">${escapeHtml(report.disclaimer || "")}</div>
          </div>
        </div>
        <div class="sheet-rule"></div>
        <div class="dim-list">${dims || '<p class="fine">暂无维度数据</p>'}</div>
        <div class="advice-card">
          <div class="advice-label">下一遍怎么改</div>
          <p>${escapeHtml(advice)}</p>
        </div>
        <div class="sheet-section"><h4>事件</h4><div class="qa-item"><div class="a">${events}</div></div></div>
        <div class="sheet-section"><h4>逐题</h4>${qaHtml(report)}</div>
        <div class="sheet-section"><h4>逐字稿</h4><div class="transcript">${transcript}</div></div>
        ${report.expression ? `<div class="sheet-section"><h4>表达数据</h4><div class="qa-item"><div class="a">${escapeHtml(exprText(report.expression))}</div></div></div>` : ""}
        <div class="sheet-foot"><span>训练参考，不是能力判定</span><span>只存本机 · ${date}</span></div>
      </div>`;
    animateScore($("report-score"));
    $("btn-copy-report").onclick = () => copyText(reportToMarkdown(report), $("btn-copy-report"), "复制复盘");
    addShareButton();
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
      interrupt: "打断", probe: "追问", stress: "压力测试", phone: "接电话",
      network: "网络卡顿", silence: "沉默", abrupt_end: "突然结束", end: "结束", barge_in: "被打断",
    }[kind] || kind;
  }

  // ----------------------------------------------------------------- start
  function collectConfig() {
    const f = readForm();
    return { role: f.role, background: f.background, jd: f.jd, voice: f.voice, params: f.params };
  }

  async function startInterview() {
    if (S.connecting) return;
    updateReady();
    if ($("btn-start").disabled) { toast($("start-hint").textContent || "请先完善信息"); return; }
    hideError();
    S.connecting = true;
    $("btn-start").disabled = true;
    // Health first: the transport (WS / raw-body HTTP / text) is chosen before
    // any microphone prompt so a missing local model never opens the mic.
    let health = null;
    try {
      health = await probeAsrHealth(ASR_WARM_WAIT_MS);
    } catch (e) {
      health = null;
    }
    const blocked = !health || (health.available === false && !health.warming);
    if (S.ws) { try { S.ws.close(); } catch (e) { /* noop */ } S.ws = null; }
    resetForNewSession();
    S.asr.blocked = blocked;
    S.asr.transport = blocked ? "none" : chooseTransport(health);
    if (blocked) {
      // D-22: banner + text input, never a silent Web-Speech fallback.
      showError("本地语音识别不可用：" + asrHealthHint() + " 这场可以先用文字输入作答。");
    } else if (!(await ensureMic())) {
      S.connecting = false;
      updateReady();
      return;
    }
    S.connecting = true;
    $("call-state").textContent = "正在接通";
    $("call-sub").textContent = "";
    screen("call");
    if (S.asr.blocked) enterTextMode("");
    else if (S.asr.warming) setAsrStatus("本地语音模型加载中…", "warming");
    connectWS(collectConfig());
    updateReady();
  }

  function hangup() {
    if (S.ended) return;
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "hangup" }));
    endLocally("hangup");
  }

  async function requestReport() {
    if (S.disconnected) { toast("连接已断开，本场没有复盘"); return; }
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
  function openDrawer(id) {
    $("drawer-mask").classList.add("on");
    $(id).classList.add("on");
  }
  function closeDrawers() {
    $("drawer-mask").classList.remove("on");
    document.querySelectorAll(".drawer").forEach((d) => d.classList.remove("on"));
  }

  async function openBank() {
    openDrawer("drawer-bank");
    const list = $("bank-list");
    list.innerHTML = "<li>加载中…</li>";
    try {
      const data = await (await fetch("/api/bank?limit=200")).json();
      $("bank-total").textContent = data.total;
      $("bank-count").textContent = data.total;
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
      list.innerHTML = "<li>加载失败</li>";
    }
  }

  // ------------------------------------------------------------------ init
  function bind() {
    $("btn-settings").onclick = async () => {
      const ok = await loadSettings();
      openDrawer("drawer-settings");
      if (!ok) toast("读取设置失败，请稍后重试");
    };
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
    $("drawer-mask").onclick = closeDrawers;
    document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeDrawers));
    $("btn-start").onclick = startInterview;
    $("btn-preview").onclick = async () => {
      try {
        const data = await (await fetch("/api/tts/preview?voice=" + encodeURIComponent($("f-voice").value))).json();
        if (data.audio_url) new Audio(data.audio_url).play();
      } catch (e) { /* ignore */ }
    };
    $("btn-save-settings").onclick = saveSettings;
    $("btn-test-llm").onclick = testLLM;
    $("set-provider").onchange = () => {
      const p = (S.settings.providers || {})[$("set-provider").value];
      if (p) {
        if (p.base_url) $("set-base").value = p.base_url;
        if (p.model) $("set-model").value = p.model;
      }
    };
    $("btn-hangup").onclick = hangup;
    $("btn-finish").onclick = () => finishAnswer({ reason: "manual" });
    $("btn-finish").disabled = true;
    $("btn-report").onclick = requestReport;
    $("btn-again").onclick = () => {
      resetForNewSession();
      hideError();
      screen("setup");
      updateReady();
    };
    $("btn-mute").onclick = () => {
      S.muted = !S.muted;
      $("btn-mute").classList.toggle("active", S.muted);
      if (S.muted) {
        // Muted capture is discarded, not queued: nothing may be uploaded.
        stopListening();
        asrCancel(true);
        discardRecorder();
        resetCapture();
        if (S.asr.blocked) showTextFallback(true);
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

  const DEMO_REPORT = {
    insufficient: false,
    score: 62,
    duration_sec: 842,
    questions_asked: 6,
    answers: 6,
    total_chars: 980,
    filler_total: 14,
    filler_rate: 1.4,
    dimensions: [
      { name: "内容", score: 68, comment: "例子充分，结果可以再具体。" },
      { name: "结构", score: 57, comment: "两题先讲过程后给结论。" },
      { name: "流畅", score: 58, comment: "填充词偏多。" },
      { name: "表达", score: 71, comment: "语速约 246 字/分；长停顿 1.8 次/分；音高波动 2.2 半音。" },
    ],
    expression: { speed_cpm: 246, long_pause_per_min: 1.8, f0_std_st: 2.2, rms_cv: 0.34, avg_latency_ms: 1200, answers_used: 6 },
    summary: "先给结论，再讲过程；回答再具体一点。",
    unscored_note: null,
    events: [{ kind: "interrupt", detail: "" }, { kind: "probe", detail: "" }, { kind: "stress", detail: "" }, { kind: "end", detail: "" }],
    qa: [{ question: "介绍一下你自己。", answer: "我有三年 SaaS 产品经验……", duration_ms: 96000 }],
    transcript: [{ role: "agent", text: "先简单介绍一下你自己。" }, { role: "user", text: "我有三年 SaaS 产品经验。" }],
    source: "rules",
    disclaimer: "训练辅助，不构成录用判断。",
  };

  function demoPreview() {
    if (location.hash === "#preview-call") {
      screen("call");
      $("call-state").textContent = "通话中";
      $("call-timer").textContent = "06:12";
      $("call-sub").textContent = "说完后停顿 3.5 秒自动提交，或点「说完了」";
      addCaption("agent", "你刚才说这个项目是你主导的。那如果资源砍半，你会先砍哪块？");
      setTimeout(() => addCaption("me", "嗯，我觉得应该先保核心的付费链路……"), 400);
    } else if (location.hash === "#preview-report") {
      screen("ended");
      $("ended-meta").textContent = "通话时长 14:02";
      renderReport(DEMO_REPORT);
      openDrawer("drawer-report");
    }
  }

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
      ctxState: S.capture.ctx ? S.capture.ctx.state : "",
      tickTimer: !!S.tickTimer,
      heartbeat: !!S.heartbeat,
      asrPing: !!S.asr.pingTimer,
      lastError: S.asr.lastError,
      textFallback: !!($("text-fallback") && $("text-fallback").style.display !== "none"),
    });
  }

  async function init() {
    bind();
    bindSetup();
    await bootstrap();
    // Capability probe only: it never blocks the page and never shows an error
    // on the setup screen (the start click surfaces the blocking state).
    probeAsrHealth(0).catch(() => {});
    try {
      const data = await fetchJSON("/api/bank?limit=1");
      $("bank-count").textContent = data.total || 0;
    } catch (e) { /* ignore */ }
    installUiTestProbe();
    demoPreview();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
