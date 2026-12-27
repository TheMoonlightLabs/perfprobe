#!/usr/bin/env python3
"""perfprobe — Zero-dependency HTTP/Worker Latency & Throughput Profiler.

Measures cold/warm latency distribution (min, p50, p95, p99, max),
throughput (RPS), payload bytes, compression headers, and error rate
for live Cloudflare Workers and HTTP APIs.
"""

import argparse
import concurrent.futures
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


def percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def probe_once(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 10.0,
) -> Tuple[float, int, int, Dict[str, str], Optional[str]]:
    req_headers = {"Accept-Encoding": "gzip, br", "User-Agent": "perfprobe/0.1"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            dt_ms = (time.perf_counter() - t0) * 1000.0
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return (dt_ms, resp.status, len(data), resp_headers, None)
    except urllib.error.HTTPError as e:
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return (dt_ms, e.code, 0, {k.lower(): v for k, v in e.headers.items()}, f"HTTP {e.code}")
    except Exception as e:
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return (dt_ms, 0, 0, {}, str(e))


def run_benchmark(
    url: str,
    requests: int = 30,
    concurrency: int = 5,
    warmup: int = 2,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    # 1) Cold-start / first-hit probe
    cold_ms, cold_status, cold_bytes, cold_headers, cold_err = probe_once(
        url, method=method, headers=headers, body=body, timeout=timeout
    )

    # 2) Warmup requests
    for _ in range(max(0, warmup)):
        probe_once(url, method=method, headers=headers, body=body, timeout=timeout)

    # 3) Concurrent steady-state benchmark
    latencies: List[float] = []
    statuses: Dict[int, int] = {}
    payload_bytes: List[int] = []
    errors: List[str] = []
    sample_headers: Dict[str, str] = cold_headers

    t_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = [
            pool.submit(probe_once, url, method, headers, body, timeout)
            for _ in range(requests)
        ]
        for fut in concurrent.futures.as_completed(futs):
            dt_ms, status, nbytes, hdrs, err = fut.result()
            latencies.append(dt_ms)
            statuses[status] = statuses.get(status, 0) + 1
            payload_bytes.append(nbytes)
            if hdrs:
                sample_headers = hdrs
            if err:
                errors.append(err)
    total_s = time.perf_counter() - t_start

    latencies.sort()
    return {
        "url": url,
        "method": method,
        "requests": requests,
        "concurrency": concurrency,
        "cold_hit_ms": round(cold_ms, 2),
        "cold_status": cold_status,
        "total_duration_s": round(total_s, 3),
        "rps": round(requests / total_s, 2) if total_s > 0 else 0.0,
        "latency_ms": {
            "min": round(latencies[0], 2) if latencies else 0.0,
            "p50": round(percentile(latencies, 50), 2),
            "p90": round(percentile(latencies, 90), 2),
            "p95": round(percentile(latencies, 95), 2),
            "p99": round(percentile(latencies, 99), 2),
            "max": round(latencies[-1], 2) if latencies else 0.0,
            "mean": round(statistics.mean(latencies), 2) if latencies else 0.0,
        },
        "avg_payload_bytes": round(statistics.mean(payload_bytes), 1) if payload_bytes else 0.0,
        "statuses": statuses,
        "error_count": len(errors),
        "headers_audit": {
            "content_encoding": sample_headers.get("content-encoding", "none"),
            "cache_control": sample_headers.get("cache-control", "none"),
            "cf_cache_status": sample_headers.get("cf-cache-status", "none"),
            "server": sample_headers.get("server", "unknown"),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-dep HTTP/Worker latency & throughput profiler")
    ap.add_argument("url", help="Target HTTP/HTTPS URL")
    ap.add_argument("-n", "--requests", type=int, default=30, help="Total steady-state requests")
    ap.add_argument("-c", "--concurrency", type=int, default=5, help="Concurrent workers")
    ap.add_argument("-w", "--warmup", type=int, default=2, help="Warmup requests before timing")
    ap.add_argument("-X", "--method", default="GET", help="HTTP method")
    ap.add_argument("-H", "--header", action="append", help="Custom request header 'Name: Value'")
    ap.add_argument("--max-p95-ms", type=float, default=None, help="Fail with non-zero exit code if p95 exceeds this threshold")
    ap.add_argument("--timeout", type=float, default=10.0, help="Per-request timeout (s)")
    args = ap.parse_args()

    custom_headers = {}
    if args.header:
        for h in args.header:
            if ":" in h:
                k, v = h.split(":", 1)
                custom_headers[k.strip()] = v.strip()

    res = run_benchmark(
        args.url,
        requests=args.requests,
        concurrency=args.concurrency,
        warmup=args.warmup,
        method=args.method,
        headers=custom_headers if custom_headers else None,
        timeout=args.timeout,
    )
    print(json.dumps(res, indent=2))
    if args.max_p95_ms is not None and res["latency_ms"]["p95"] > args.max_p95_ms:
        sys.stderr.write(f"Threshold exceeded: p95 latency {res['latency_ms']['p95']}ms > {args.max_p95_ms}ms\n")
        return 1
    if res["error_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
