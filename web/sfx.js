/* 有谱 YOUPU — tiny synthesized UI sound layer.
 *
 * No audio files are downloaded: every cue is a short Web Audio envelope.
 * AudioContext is created/unlocked only after a user gesture, so autoplay
 * policies never throw and the interview audio keeps priority.
 */
(() => {
  "use strict";

  const KEY = "youpu_sfx_enabled";
  let ctx = null;
  let master = null;
  let enabled = true;
  try { const saved = localStorage.getItem(KEY); const legacy = localStorage.getItem("mi_sfx_enabled"); enabled = (saved == null ? legacy : saved) !== "0"; if (saved == null && legacy != null) localStorage.setItem(KEY, legacy); } catch (e) { /* ignore */ }
  const lastAt = Object.create(null);

  function makeContext() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try {
      ctx = new AC();
      master = ctx.createGain();
      master.gain.value = 0.16;
      master.connect(ctx.destination);
      return ctx;
    } catch (e) {
      ctx = null;
      return null;
    }
  }

  function ensure() {
    if (!enabled) return null;
    const c = ctx || makeContext();
    if (!c) return null;
    if (c.state === "suspended") c.resume().catch(() => {});
    return c;
  }

  function tone(freq, dur, opts = {}) {
    const c = ensure();
    if (!c || !master) return;
    const t0 = c.currentTime + (opts.delay || 0);
    const osc = c.createOscillator();
    const gain = c.createGain();
    osc.type = opts.type || "sine";
    osc.frequency.setValueAtTime(freq, t0);
    if (opts.to) osc.frequency.exponentialRampToValueAtTime(Math.max(40, opts.to), t0 + dur);
    const peak = Math.min(0.12, opts.volume == null ? 0.08 : opts.volume);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.exponentialRampToValueAtTime(peak, t0 + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(gain);
    gain.connect(master);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
  }

  const CUES = {
    start: () => { tone(523.25, 0.16, { volume: 0.075 }); tone(783.99, 0.22, { volume: 0.055, delay: 0.11 }); },
    connected: () => { tone(659.25, 0.12, { volume: 0.045 }); tone(987.77, 0.18, { volume: 0.035, delay: 0.07 }); },
    listen: () => { tone(440, 0.055, { volume: 0.028, type: "triangle" }); },
    submit: () => { tone(392, 0.09, { volume: 0.04, type: "triangle" }); tone(523.25, 0.12, { volume: 0.035, delay: 0.06 }); },
    report: () => { [523.25, 659.25, 783.99].forEach((f, i) => tone(f, 0.2, { volume: 0.04, delay: i * 0.09 })); },
    error: () => { tone(185, 0.18, { volume: 0.045, type: "sine", to: 120 }); },
    toggle: () => { tone(620, 0.045, { volume: 0.025, type: "square" }); },
  };

  function play(name) {
    if (!enabled) return;
    const cue = CUES[name];
    if (!cue) return;
    const now = performance.now();
    if (lastAt[name] && now - lastAt[name] < 180) return;
    lastAt[name] = now;
    try { cue(); } catch (e) { /* audio is best effort */ }
  }

  function setEnabled(value) {
    enabled = !!value;
    try { localStorage.setItem(KEY, enabled ? "1" : "0"); } catch (e) { /* ignore */ }
    if (master) master.gain.value = enabled ? 0.16 : 0.0;
  }

  window.MirrorSFX = {
    get enabled() { return enabled; },
    unlock: () => { ensure(); },
    play,
    setEnabled,
  };
})();
