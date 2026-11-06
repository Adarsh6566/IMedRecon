"""Local HTTP server for the review application: standard library only, bound to 127.0.0.1, one working case at a time."""
from __future__ import annotations

import json
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from .service import MAX_FILE, Case, Engines, ReviewError

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class App:
    """Holds the current case and runs analyses in a background thread."""

    def __init__(self, workdir: str, engines_factory=None, demo_mode: str = "auto", whisper_model: str = "small", clock=None):
        self.workdir, self.demo_mode, self.whisper_model, self.clock = workdir, demo_mode, whisper_model, clock
        self.engines_factory = engines_factory or (lambda: Engines(whisper_model))
        self.case = self._new_case("case")
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def _new_case(self, name: str, patient: str = "CASE") -> Case:
        return Case(os.path.join(self.workdir, name), patient, self.clock)

    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def _start(self, fn):
        with self.lock:
            if self.busy():
                raise RuntimeError("an analysis is already running")
            self.thread = threading.Thread(target=fn, daemon=True)
            self.thread.start()

    def start_run(self):
        if not any(e["files"] for e in self.case.encounters):
            raise ValueError("upload at least one file first")
        case, engines = self.case, self.engines_factory()

        def work():
            try:
                case.run(engines)
            except Exception:
                pass
        case.status = {"state": "running", "message": "reading files and extracting medication statements"}
        self._start(work)

    def start_demo(self, wait: bool = False):
        from .demo import build_demo_case
        with self.lock:
            if self.busy():
                raise RuntimeError("an analysis is already running")
        self.case = build_demo_case(os.path.join(self.workdir, "demo"), self.demo_mode, self.clock, self.whisper_model)
        case = self.case
        case.status = {"state": "running", "message": "running the pipeline on the demo files (%s)" % case.label}

        def work():
            try:
                case.run(case.demo_engines)
            except Exception:
                pass
        self._start(work)
        if wait:
            self.thread.join()

    def reset(self):
        if self.busy():
            raise RuntimeError("an analysis is running")
        name = "case_%d" % len([d for d in os.listdir(self.workdir) if d.startswith("case")]) if os.path.isdir(self.workdir) else "case"
        self.case = self._new_case(name)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ClinixMR-review/1"

        def log_message(self, fmt, *args):
            pass

        # ---- helpers
        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost", "[::1]")

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _err(self, code, msg):
            self._json({"error": msg}, code)

        def _body(self, limit=MAX_FILE):
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("body too large")
            return self.rfile.read(n)

        # ---- GET
        def do_GET(self):
            if not self._local():
                return self._err(403, "local requests only")
            path = urlparse(self.path).path
            try:
                if path in ("/", "/index.html"):
                    with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                        body = fh.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path == "/api/view":
                    v = app.case.view()
                    v["busy"] = app.busy()
                    self._json(v)
                elif path == "/api/audit":
                    self._json({"entries": app.case.reviews.entries, "verified": app.case.reviews.verify()})
                elif path.startswith("/api/file/"):
                    self._file(unquote(path[len("/api/file/"):]))
                else:
                    self._err(404, "not found")
            except Exception as exc:
                self._err(500, "%s: %s" % (type(exc).__name__, exc))

        def _file(self, sid):
            p = app.case.source_file(sid)
            if p is None:
                return self._err(404, "no original file for this source")
            size = os.path.getsize(p)
            ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                start = int(a) if a else 0
                end = int(b) if b else size - 1
                end = min(end, size - 1)
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            with open(p, "rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        # ---- POST
        def do_POST(self):
            if not self._local():
                return self._err(403, "local requests only")
            path = urlparse(self.path).path
            try:
                if path == "/api/upload":
                    if app.busy():
                        return self._err(409, "an analysis is running")
                    data = self._body()
                    h = self.headers
                    info = app.case.add_file(unquote(h.get("X-Encounter", "")), unquote(h.get("X-Date", "")) or None, unquote(h.get("X-Filename", "")), data)
                    self._json(info)
                elif path == "/api/run":
                    app.start_run()
                    self._json({"started": True})
                elif path == "/api/demo":
                    app.start_demo()
                    self._json({"started": True})
                elif path == "/api/reset":
                    app.reset()
                    self._json({"reset": True})
                elif path == "/api/review":
                    req = json.loads(self._body(1 << 20).decode("utf-8"))
                    if not isinstance(req.get("fingerprint"), str) or not req["fingerprint"]:
                        raise ReviewError("the fingerprint of the finding you reviewed is required")
                    entry = app.case.review(req.get("finding_id", ""), req.get("action", ""), req.get("reviewer", ""), req.get("corrected_value"), req.get("note"), req["fingerprint"])
                    self._json({"audit": entry})
                else:
                    self._err(404, "not found")
            except ReviewError as exc:
                self._err(400, str(exc))
            except KeyError as exc:
                self._err(404, "unknown finding %s" % exc)
            except (ValueError, json.JSONDecodeError) as exc:
                self._err(400, str(exc))
            except RuntimeError as exc:
                self._err(409, str(exc))
            except Exception as exc:
                self._err(500, "%s: %s" % (type(exc).__name__, exc))
    return Handler


def serve(app: App, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    return httpd
