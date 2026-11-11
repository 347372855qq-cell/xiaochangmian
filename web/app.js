/* Mirror Interview — front-end controller. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const S = {
    settings: null,
    ws: null,
    queue: [],
    playing: false,
    currentAudio: null,
    awaiting: null,
    listening: false,
    recActive: false,
    muted: false,
    captions: true,
    startedAt: 0,
    timerId: null,
    speaking: false,
    ended: false,
    endReason: "",
    sessionId: null,
    recognition: null,
    micStream: null,
    vad: { ctx: null, analyser: null, buf: null, raf: null, speaking: false, since: 0 },
    lastFiller: null,
    mode: "llm",
    sessionStarted: false,
    suppressCloseError: false,
    disconnected: false,
    connecting: false,
    heartbeat: null,
    saveTimer: null,
    // answer collection: don't send on every "final" result; wait for a long pause
    answerBuf: "",
    answerInterim: "",
    endSilenceMs: 3500,
    finalizing: false,
    agentEndedAt: 0,
    ignoreResultsUntil: 0,
    prosody: null,
    booted: false,
    bootError: false,
    profileLoaded: false,
    userDirty: false,
    retryTimer: null,
    tickTimer: null,
    answerStartedAt: 0,
    prewarmTimer: null,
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
    if (name !== "call") stopAllAudio();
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
    S.answerBuf = "";
    S.answerInterim = "";
    S.prosody = null;
    S.finalizing = false;
    stopAllAudio();
    stopListening();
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
    S.ended = false;
    S.disconnected = false;
    S.connecting = false;
    S.sessionStarted = false;
    S.awaiting = null;
    S.listening = false;
    S.startedAt = 0;
    S.suppressCloseError = false;
    S.answerBuf = "";
    S.answerInterim = "";
    S.prosody = null;
    S.finalizing = false;
    S.agentEndedAt = 0;
    S.endSilenceMs = +$("f-endsilence").value || S.endSilenceMs;
    if (S.timerId) { clearInterval(S.timerId); S.timerId = null; }
    if (S.heartbeat) { clearInterval(S.heartbeat); S.heartbeat = null; }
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
    const pauses = p.pauses.filter((x) => x >= 300);
    const f0 = p.f0.filter((x) => x > 60 && x < 400);
    const st = f0.map((x) => 12 * Math.log2(x / 100));
    const rmsMean = mean(p.rms);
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
    ["f-role", "f-background", "f-jd"].forEach((id) => {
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
  async function ensureMic() {
    if (S.micStream) return true;
    try {
      S.micStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      });
      initVAD(S.micStream);
      return true;
    } catch (e) {
      toast("请允许麦克风权限");
      return false;
    }
  }

  function initVAD(stream) {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      S.vad.ctx = ctx;
      S.vad.analyser = analyser;
      S.vad.buf = new Float32Array(analyser.fftSize);
      const loop = () => {
        analyser.getFloatTimeDomainData(S.vad.buf);
        let sum = 0;
        for (let i = 0; i < S.vad.buf.length; i++) sum += S.vad.buf[i] * S.vad.buf[i];
        const rms = Math.sqrt(sum / S.vad.buf.length);
        const now = performance.now();
        const speaking = rms > 0.018;
        if (speaking && !S.vad.speaking) S.vad.since = now;
        if (!speaking && S.vad.speaking) S.vad.since = 0;
        S.vad.speaking = speaking;

        // barge-in: candidate starts talking while interviewer is speaking
        if (speaking && S.vad.since && now - S.vad.since > 320 && (S.playing || S.queue.length) && !S.ended) {
          bargeIn();
        }

        // prosody sampling + delayed end-of-answer detection
        const p = S.prosody;
        if (p && p.active) {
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
              const f0 = estimateF0(S.vad.buf, ctx.sampleRate);
              if (f0) p.f0.push(f0);
            }
          } else if (p.firstSpeechAt && !p.silenceStart) {
            p.silenceStart = now;
          }
          const hasText = (S.answerBuf + S.answerInterim).trim().length > 0;
          if (S.listening && hasText && !speaking && !S.finalizing) {
            const silentFor = now - (p.lastVoiceAt || now);
            if (silentFor >= S.endSilenceMs) finishAnswer();
          }
        }
        S.vad.raf = requestAnimationFrame(loop);
      };
      loop();
    } catch (e) {
      console.warn("VAD failed", e);
    }
  }

  function initRecognition() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return null;
    const rec = new SR();
    rec.lang = "zh-CN";
    rec.continuous = true;
    rec.interimResults = true;
    rec.onstart = () => { S.recActive = true; };
    rec.onresult = (e) => {
      if (performance.now() < S.ignoreResultsUntil) return;
      let interim = "";
      let finals = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finals += r[0].transcript;
        else interim += r[0].transcript;
      }
      if (finals) S.answerBuf += finals;
      S.answerInterim = interim;
      const display = (S.answerBuf + " " + interim).trim();
      if (display) addInterim(display);
      // explicit end phrases: "我说完了" / "回答完毕" / "就这些"
      const tail = (S.answerBuf + interim).trim();
      if (/(我说完了|回答完毕|说完了|就这些)[。.!！]?$/.test(tail) && !S.vad.speaking && !S.finalizing) {
        setTimeout(() => { if (S.listening && !S.finalizing) finishAnswer(); }, 250);
      }
    };
    rec.onerror = (e) => {
      if (["no-speech", "aborted", "network"].includes(e.error)) return;
      toast("语音识别错误：" + e.error);
    };
    rec.onend = () => {
      S.recActive = false;
      // Chrome/Edge stops recognition after a short silence — restart it, but
      // do NOT end the answer: end-of-answer is decided by our own VAD timer.
      if (S.listening && !S.playing && !S.ended && !S.muted && !S.finalizing) {
        setTimeout(() => startRecognition(), 150);
      }
    };
    return rec;
  }

  function startRecognition(retry = 0) {
    if (!S.recognition) { showTextFallback(true); return; }
    if (S.recActive) return;
    try {
      S.recognition.start();
    } catch (e) {
      // Chrome throws InvalidStateError if the previous session hasn't fully
      // stopped yet; retry a few times instead of silently losing the rest of
      // the answer.
      if (retry < 5 && S.listening && !S.ended) {
        setTimeout(() => startRecognition(retry + 1), 250);
      }
    }
  }

  function addInterim(text) {
    let el = $("interim-cap");
    if (!el) {
      el = document.createElement("div");
      el.id = "interim-cap";
      el.className = "cap me";
      $("captions").appendChild(el);
    }
    el.textContent = text;
  }

  function clearInterim() {
    const el = $("interim-cap");
    if (el) el.remove();
  }

  function startListening(fresh = true) {
    if (S.muted || S.ended || S.playing || S.disconnected) return;
    if (fresh) {
      S.answerBuf = "";
      S.answerInterim = "";
      S.prosody = newProsody();
      S.answerStartedAt = Date.now();
    }
    S.listening = true;
    $("btn-finish").disabled = false;
    $("call-sub").textContent = `说完后停顿 ${(S.endSilenceMs / 1000).toFixed(1)} 秒自动提交，或点「说完了」`;
    startRecognition();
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
    clearInterim();
    if (S.tickTimer) { clearInterval(S.tickTimer); S.tickTimer = null; }
    if (S.recognition && S.recActive) {
      try { S.recognition.stop(); } catch (e) { /* noop */ }
    }
  }

  // End the current answer: either after a long silence, or when the user
  // clicks "说完了", or when they say an explicit end phrase.
  function finishAnswer() {
    if (S.finalizing || S.ended || S.disconnected) return;
    S.finalizing = true;
    stopListening();
    const raw = (S.answerBuf + " " + S.answerInterim).trim();
    const text = raw.replace(/(我说完了|回答完毕|说完了|就这些)[。.!！]?$/, "").trim();
    const metrics = finalizeProsody();
    S.answerBuf = "";
    S.answerInterim = "";
    S.prosody = null;
    S.ignoreResultsUntil = performance.now() + 800;
    S.finalizing = false;
    if (!text) {
      if (S.awaiting) startListening(true);
      return;
    }
    sendUtterance(text, metrics);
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
    S.awaiting = S.awaiting || "answer";
    startListening(true);
  }

  function sendUtterance(text, metrics) {
    if (!text || S.ended) return;
    stopListening();
    S.awaiting = null;
    clearInterim();
    addCaption("me", text);
    if (S.ws && S.ws.readyState === 1) {
      const tone = classifyTone(metrics);
      S.ws.send(JSON.stringify({ type: "user_utterance", text, metrics: metrics || null, tone }));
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

    if (!item.audio_url) {
      await speakBrowser(item.text, item.style);
      S.playing = false;
      $("wave").classList.remove("on");
      playQueue();
      return;
    }

    const audio = new Audio(item.audio_url);
    S.currentAudio = audio;
    const done = () => {
      if (S.currentAudio !== audio) return;
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      playQueue();
    };
    audio.onended = done;
    audio.onerror = async () => {
      if (S.currentAudio !== audio) return;
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      await speakBrowser(item.text, item.style);
      playQueue();
    };
    try {
      await audio.play();
    } catch (e) {
      if (S.currentAudio !== audio) return;
      S.currentAudio = null;
      S.playing = false;
      $("wave").classList.remove("on");
      await speakBrowser(item.text, item.style);
      playQueue();
    }
  }

  function speakBrowser(text, style) {
    return new Promise((resolve) => {
      if (!text || !window.speechSynthesis) { resolve(); return; }
      try {
        const u = new SpeechSynthesisUtterance(text);
        u.lang = "zh-CN";
        u.rate = Math.max(0.7, Math.min(1.3, (style && style.rate) || 1));
        u.pitch = Math.max(0.6, Math.min(1.4, 1 + ((style && style.pitch) || 0) / 100));
        u.onend = resolve;
        u.onerror = resolve;
        speechSynthesis.speak(u);
      } catch (e) {
        resolve();
      }
    });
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
        break;
      case "line":
        enqueue(msg);
        break;
      case "filler":
        if (S.disconnected || S.ended) break;
        S.queue.unshift({ audio_url: msg.audio_url, kind: "filler", pause_before_ms: 0 });
        playQueue();
        break;
      case "listen":
        if (msg.on) {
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
    if (!(await ensureMic())) { S.connecting = false; updateReady(); return; }
    if (S.ws) { try { S.ws.close(); } catch (e) { /* noop */ } S.ws = null; }
    S.recognition = initRecognition();

    resetForNewSession();
    S.connecting = true;
    $("call-state").textContent = "正在接通";
    $("call-sub").textContent = "";
    screen("call");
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
    $("btn-finish").onclick = finishAnswer;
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
      if (S.muted) stopListening();
      else if (!S.playing) startListening();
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

  async function init() {
    bind();
    bindSetup();
    await bootstrap();
    try {
      const data = await fetchJSON("/api/bank?limit=1");
      $("bank-count").textContent = data.total || 0;
    } catch (e) { /* ignore */ }
    demoPreview();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
