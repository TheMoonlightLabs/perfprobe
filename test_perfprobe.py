import http.server
import threading
import unittest
from perfprobe import percentile, run_benchmark


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok","items":[1,2,3]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "public, max-age=60")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class TestPerfProbe(unittest.TestCase):
    def test_percentile_interpolation(self):
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertEqual(percentile(vals, 0), 10.0)
        self.assertEqual(percentile(vals, 50), 30.0)
        self.assertEqual(percentile(vals, 100), 50.0)
        self.assertAlmostEqual(percentile(vals, 95), 48.0)
        self.assertEqual(percentile([], 50), 0.0)

    def test_end_to_end_local_benchmark(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            res = run_benchmark(f"http://127.0.0.1:{port}/health", requests=12, concurrency=4, warmup=2)
            self.assertEqual(res["cold_status"], 200)
            self.assertEqual(res["error_count"], 0)
            self.assertEqual(res["statuses"], {200: 12})
            self.assertGreater(res["rps"], 0)
            self.assertEqual(res["headers_audit"]["cache_control"], "public, max-age=60")
            self.assertLessEqual(res["latency_ms"]["min"], res["latency_ms"]["p50"])
            self.assertLessEqual(res["latency_ms"]["p50"], res["latency_ms"]["p95"])
            self.assertLessEqual(res["latency_ms"]["p95"], res["latency_ms"]["p99"])
            self.assertLessEqual(res["latency_ms"]["p99"], res["latency_ms"]["max"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_http_error_reads_payload_and_closes(self):
        import http.server

        class ErrHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"error":"bad_gw"}'
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), ErrHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            res = run_benchmark(f"http://127.0.0.1:{port}/", requests=3, concurrency=1)
            self.assertEqual(res["statuses"], {502: 3})
            self.assertEqual(res["error_count"], 3)
            self.assertEqual(res["avg_payload_bytes"], 18)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
