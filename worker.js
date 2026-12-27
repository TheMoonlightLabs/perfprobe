const JSON_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const HEALTH_BODY = JSON.stringify({
  status: "ok",
  service: "perfprobe-edge",
  version: "0.2.0",
});

const ROOT_BODY = JSON.stringify({
  service: "perfprobe-edge",
  version: "0.2.0",
  repo: "https://github.com/TheMoonlightLabs/perfprobe",
  endpoints: {
    "GET /health": "Edge health check",
    "GET /echo": "Sub-ms edge RTT calibration endpoint with Server-Timing",
    "POST /probe": "Run live Cloudflare Edge latency & header audit on a public https:// URL",
  },
});

const MAX_BODY_BYTES = 1024 * 1024; // 1 MiB cap to prevent OOM DoS
const FETCH_TIMEOUT_MS = 5000;

function isPublicHttpsUrl(raw) {
  try {
    const u = new URL(raw);
    if (u.protocol !== "https:") return false;
    if (u.username || u.password) return false;
    if (u.port !== "" && u.port !== "443") return false;
    const h = u.hostname.toLowerCase().replace(/\.+$/, "");
    if (
      !h ||
      h === "localhost" ||
      h.endsWith(".localhost") ||
      h.endsWith(".local") ||
      h.endsWith(".internal") ||
      /^0\./.test(h) ||
      /^127\./.test(h) ||
      /^10\./.test(h) ||
      /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(h) ||
      /^192\.168\./.test(h) ||
      /^172\.(1[6-9]|2\d|3[01])\./.test(h) ||
      /^169\.254\./.test(h) ||
      h === "::1" ||
      h.startsWith("[") ||
      /^\d+$/.test(h)
    ) {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

async function readBoundedBytes(resp, maxBytes = MAX_BODY_BYTES) {
  if (!resp.body) return 0;
  const reader = resp.body.getReader();
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value ? value.byteLength : 0;
      if (total > maxBytes) {
        await reader.cancel();
        return maxBytes;
      }
    }
  } finally {
    reader.releaseLock();
  }
  return total;
}

function percentile(sorted, p) {
  if (!sorted.length) return 0;
  if (sorted.length === 1) return sorted[0];
  const k = (sorted.length - 1) * (p / 100);
  const f = Math.floor(k);
  const c = Math.ceil(k);
  return f === c ? sorted[f] : sorted[f] * (c - k) + sorted[c] * (k - f);
}

export default {
  async fetch(request) {
    const t0 = performance.now();
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: JSON_HEADERS });
    }
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return new Response(HEALTH_BODY, { status: 200, headers: JSON_HEADERS });
    }

    if (request.method === "GET" && url.pathname === "/echo") {
      const dur = (performance.now() - t0).toFixed(3);
      return new Response(
        JSON.stringify({ ok: true, ts_ms: Date.now(), edge_ms: Number(dur) }),
        {
          status: 200,
          headers: { ...JSON_HEADERS, "Server-Timing": `edge;dur=${dur}` },
        }
      );
    }

    if (request.method === "POST" && url.pathname === "/probe") {
      let body;
      try {
        body = await request.json();
      } catch {
        return new Response(JSON.stringify({ ok: false, error: "Invalid JSON body" }), {
          status: 400,
          headers: JSON_HEADERS,
        });
      }
      const target = body?.url;
      if (typeof target !== "string" || !isPublicHttpsUrl(target)) {
        return new Response(
          JSON.stringify({ ok: false, error: "Provide a valid public https:// url" }),
          { status: 400, headers: JSON_HEADERS }
        );
      }
      const count = Math.min(8, Math.max(1, Number(body?.requests) || 4));
      const latencies = [];
      let sampleHeaders = {};
      let statuses = {};
      let totalBytes = 0;

      for (let i = 0; i < count; i++) {
        const s = performance.now();
        try {
          const resp = await fetch(target, {
            method: "GET",
            redirect: "manual",
            signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
          });
          const bytes = await readBoundedBytes(resp, MAX_BODY_BYTES);
          const dt = performance.now() - s;
          latencies.push(dt);
          statuses[resp.status] = (statuses[resp.status] || 0) + 1;
          totalBytes += bytes;
          sampleHeaders = {
            content_encoding: resp.headers.get("content-encoding") || "none",
            cache_control: resp.headers.get("cache-control") || "none",
            cf_cache_status: resp.headers.get("cf-cache-status") || "none",
            server: resp.headers.get("server") || "unknown",
          };
        } catch (err) {
          latencies.push(performance.now() - s);
          statuses[0] = (statuses[0] || 0) + 1;
        }
      }

      const coldHit = latencies[0] || 0;
      const sorted = [...latencies].sort((a, b) => a - b);
      return new Response(
        JSON.stringify({
          ok: true,
          url: target,
          requests: count,
          cold_hit_ms: Number(coldHit.toFixed(2)),
          latency_ms: {
            min: Number(sorted[0].toFixed(2)),
            p50: Number(percentile(sorted, 50).toFixed(2)),
            p95: Number(percentile(sorted, 95).toFixed(2)),
            max: Number(sorted[sorted.length - 1].toFixed(2)),
          },
          avg_payload_bytes: Math.round(totalBytes / count),
          statuses,
          headers_audit: sampleHeaders,
        }),
        { status: 200, headers: JSON_HEADERS }
      );
    }

    return new Response(ROOT_BODY, {
      status: 200,
      headers: { ...JSON_HEADERS, "Cache-Control": "public, max-age=3600" },
    });
  },
};
