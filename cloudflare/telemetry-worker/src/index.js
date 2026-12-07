const NAMES = new Set([
  "app_start", "onboarding_complete", "key_configured", "mic_test_passed",
  "interview_start", "interview_complete", "answer_transcribed", "asr_failed",
  "tts_failed", "report_viewed", "review_started", "second_session", "feedback_submitted",
]);

function cors() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Content-Type": "application/json; charset=utf-8",
  };
}

function reply(status, body) {
  return new Response(JSON.stringify(body), { status, headers: cors() });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors() });
    const url = new URL(request.url);
    if (request.method !== "POST" || url.pathname !== "/v1/events") return reply(404, { ok: false });
    if (Number(request.headers.get("content-length") || 0) > 64000) return reply(413, { ok: false });
    let body;
    try { body = await request.json(); } catch { return reply(400, { ok: false }); }
    const install = String(body.install_id || "").slice(0, 80);
    const version = String(body.version || "").slice(0, 32);
    const os = String(body.os || "").slice(0, 180);
    const events = Array.isArray(body.events) ? body.events.slice(0, 50) : [];
    if (!install || !version || !events.length) return reply(400, { ok: false });
    const rows = [];
    for (const e of events) {
      const name = String(e && e.name || "");
      if (!NAMES.has(name)) continue;
      let props = e && e.props && typeof e.props === "object" ? e.props : {};
      // Never persist content-like keys even if a client bug sends them.
      for (const key of ["text", "answer", "transcript", "api_key", "role", "jd", "background", "email", "name"]) delete props[key];
      rows.push([
        install, version, os, name,
        JSON.stringify(props).slice(0, 4000),
        Math.floor(Number(e.at) * 1000) || Date.now(),
      ]);
    }
    if (!rows.length) return reply(200, { ok: true, accepted: 0 });
    // Lightweight per-install rate limit. A full WAF/Cloudflare rate rule is
    // still recommended for the public endpoint.
    const minuteAgo = Date.now() - 60_000;
    const recent = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM telemetry_events WHERE install_id = ? AND created_at > ?"
    ).bind(install, minuteAgo).first();
    if (recent && Number(recent.n) >= 120) return reply(429, { ok: false, error: "rate_limited" });
    const stmt = env.DB.prepare(
      "INSERT OR IGNORE INTO telemetry_events (install_id, version, os, name, props, created_at) VALUES (?,?,?,?,?,?)"
    );
    await env.DB.batch(rows.map((r) => stmt.bind(...r)));
    return reply(200, { ok: true, accepted: rows.length });
  },
};
