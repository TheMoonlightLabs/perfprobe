import { Type } from "@sinclair/typebox";

function percentile(sorted, p) {
  if (!sorted.length) return 0;
  if (sorted.length === 1) return sorted[0];
  const k = (sorted.length - 1) * (p / 100);
  const f = Math.floor(k);
  const c = Math.ceil(k);
  return f === c ? sorted[f] : sorted[f] * (c - k) + sorted[c] * (k - f);
}

export default function (pi) {
  pi.registerTool({
    name: "perfprobe_http",
    label: "PerfProbe HTTP Profiler",
    description:
      "Profile any live HTTP/HTTPS endpoint for cold-hit, p50/p90/p95/p99 latency, payload bytes, status counts, and compression/cache headers.",
    parameters: Type.Object({
      url: Type.String({ description: "Target HTTP or HTTPS URL to profile" }),
      requests: Type.Optional(
        Type.Number({ description: "Number of sequential requests (1..20, default 5)" })
      ),
      timeout_ms: Type.Optional(
        Type.Number({ description: "Per-request timeout in ms (500..15000, default 5000)" })
      ),
    }),
    async execute(_toolCallId, params) {
      const count = Math.min(20, Math.max(1, Math.floor(params.requests ?? 5)));
      const timeoutMs = Math.min(15000, Math.max(500, Math.floor(params.timeout_ms ?? 5000)));
      const latencies = [];
      const statuses = {};
      let totalBytes = 0;
      let sampleHeaders = {};

      for (let i = 0; i < count; i++) {
        const t0 = performance.now();
        try {
          const resp = await fetch(params.url, {
            method: "GET",
            redirect: "manual",
            signal: AbortSignal.timeout(timeoutMs),
          });
          const buf = await resp.arrayBuffer();
          latencies.push(performance.now() - t0);
          statuses[resp.status] = (statuses[resp.status] || 0) + 1;
          totalBytes += buf.byteLength;
          sampleHeaders = {
            content_encoding: resp.headers.get("content-encoding") || "none",
            cache_control: resp.headers.get("cache-control") || "none",
            server: resp.headers.get("server") || "unknown",
          };
        } catch (err) {
          latencies.push(performance.now() - t0);
          statuses[0] = (statuses[0] || 0) + 1;
        }
      }

      const coldHit = latencies[0] || 0;
      const sorted = [...latencies].sort((a, b) => a - b);
      const result = {
        ok: true,
        url: params.url,
        requests: count,
        cold_hit_ms: Number(coldHit.toFixed(2)),
        latency_ms: {
          min: Number(sorted[0].toFixed(2)),
          p50: Number(percentile(sorted, 50).toFixed(2)),
          p90: Number(percentile(sorted, 90).toFixed(2)),
          p95: Number(percentile(sorted, 95).toFixed(2)),
          p99: Number(percentile(sorted, 99).toFixed(2)),
          max: Number(sorted[sorted.length - 1].toFixed(2)),
        },
        avg_payload_bytes: Math.round(totalBytes / count),
        statuses,
        headers_audit: sampleHeaders,
      };
      return {
        content: [{ type: "text", text: JSON.stringify(result, null, 2) }],
        details: result,
      };
    },
  });
}
