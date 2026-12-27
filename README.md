# perfprobe

Zero-dependency Python 3 CLI for reproducible **Cloudflare Worker & HTTP API latency/throughput profiling**.

## Features
- **Cold-hit vs steady-state separation:** Captures first-hit latency before warmup, then measures concurrent steady-state `min / p50 / p95 / p99 / max / mean` (ms) and throughput (`rps`).
- **Header & compression audit:** Reports `content-encoding`, `cache-control`, `cf-cache-status`, and `server` alongside average payload bytes.
- **Zero external dependencies:** Pure Python 3 standard library (`urllib.request`, `concurrent.futures`, `time.perf_counter`).

## Usage
```bash
python3 perfprobe.py https://your-worker.workers.dev/health -n 50 -c 10 -w 3
```

## Tests
```bash
python3 -m unittest test_perfprobe.py -v
```
