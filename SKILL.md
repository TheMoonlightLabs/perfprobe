---
name: perfprobe
description: Zero-dependency HTTP & Cloudflare Worker latency (cold-hit, p50/p95/p99), throughput (RPS), and caching/compression header profiler.
---

# perfprobe Skill

Use `perfprobe.py` to generate reproducible before/after latency & throughput benchmarks for live Cloudflare Workers, APIs, and optimization PRs.

## Quick Run
```bash
python3 perfprobe.py <URL> -n 30 -c 5 -w 2
```

## Output Fields
- `cold_hit_ms`, `cold_status`: First-request latency before warmup
- `rps`: Steady-state throughput (requests/sec)
- `latency_ms`: `{min, p50, p95, p99, max, mean}`
- `headers_audit`: `{content_encoding, cache_control, cf_cache_status, server}`
- `error_count`, `statuses`: HTTP status distribution
