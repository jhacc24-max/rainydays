"""
Local HTTP server for the Trujillo rain forecast PWA.

Serves the web/ directory as static files, /forecast.json from the root,
and POST /api/refresh to trigger a live pipeline run.

Usage:
  python server.py [--host 0.0.0.0] [--port 8080] [--out forecast.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Root and web directories
ROOT_DIR = Path(__file__).parent
WEB_DIR = ROOT_DIR / "web"

# MIME types
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".webp": "image/webp",
    ".apk": "application/vnd.android.package-archive",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json",
}

# Pipeline refresh lock (only one run at a time)
_refresh_lock = threading.Lock()

# CLI args (set in main())
_out_path = "forecast.json"
_history_path = "forecast_history.json"
_gcp_project: str | None = None


def _cors_headers(handler: BaseHTTPRequestHandler) -> None:
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")


def _send_json(handler: BaseHTTPRequestHandler, code: int, body: dict) -> None:
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(payload)))
    _cors_headers(handler)
    handler.end_headers()
    handler.wfile.write(payload)


def _serve_file(handler: BaseHTTPRequestHandler, path: Path) -> None:
    ext = path.suffix.lower()
    mime = MIME.get(ext, "application/octet-stream")
    data = path.read_bytes()
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(data)))
    _cors_headers(handler)
    handler.end_headers()
    handler.wfile.write(data)


class ForecastHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:  # noqa: ANN001
        # Quiet log — only errors
        if args and str(args[1]) not in ("200", "304"):
            super().log_message(fmt, *args)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        _cors_headers(self)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]

        # /forecast.json — serve from root
        if path == "/forecast.json":
            fp = ROOT_DIR / _out_path
            if fp.exists():
                _serve_file(self, fp)
            else:
                _send_json(self, 404, {"error": "forecast.json not found"})
            return

        # / and /index.html
        if path in ("/", "/index.html"):
            fp = WEB_DIR / "index.html"
            if fp.exists():
                _serve_file(self, fp)
            else:
                _send_json(self, 404, {"error": "index.html not found"})
            return

        # Static files from web/
        relative = path.lstrip("/")
        fp = WEB_DIR / relative
        if fp.is_file():
            _serve_file(self, fp)
            return

        _send_json(self, 404, {"error": f"Not found: {path}"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path != "/api/refresh":
            _send_json(self, 404, {"error": "Not found"})
            return

        # Try to acquire the lock (non-blocking check)
        acquired = _refresh_lock.acquire(blocking=False)
        if not acquired:
            _send_json(self, 409, {"error": "refresh already in progress"})
            return

        try:
            from weathernext_pipeline import run_pipeline
            result = run_pipeline(
                out_path=_out_path,
                project=_gcp_project,
                history_path=_history_path,
            )
            # Return a compact summary (not the full forecast)
            summary = {
                "ok": True,
                "generatedAt": result.get("generatedAt"),
                "horizons": {
                    k: {
                        "totalMmMean": v.get("totalMmMean"),
                        "maxProb": v.get("maxProb"),
                    }
                    for k, v in result.get("horizons", {}).items()
                    if isinstance(v, dict)
                },
                "alertsCount": len(result.get("alerts", [])),
                "sourcesStatus": result.get("sourcesStatus", {}),
            }
            _send_json(self, 200, summary)
        except Exception as exc:
            _send_json(self, 500, {"error": str(exc)})
        finally:
            _refresh_lock.release()


def main() -> None:
    global _out_path, _history_path, _gcp_project

    parser = argparse.ArgumentParser(description="Trujillo rain forecast PWA server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--out", default="forecast.json")
    parser.add_argument("--history", default="forecast_history.json")
    parser.add_argument("--project", default=None, help="GCP project (optional)")
    args = parser.parse_args()

    _out_path = args.out
    _history_path = args.history
    _gcp_project = args.project

    server = ThreadingHTTPServer((args.host, args.port), ForecastHandler)
    print(
        f"✓ Servidor iniciado en http://{args.host}:{args.port}/\n"
        f"  PWA:            http://localhost:{args.port}/\n"
        f"  Forecast JSON:  http://localhost:{args.port}/forecast.json\n"
        f"  Refresh:        POST http://localhost:{args.port}/api/refresh\n"
        "  (Ctrl+C para detener)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
        server.shutdown()


if __name__ == "__main__":
    main()
