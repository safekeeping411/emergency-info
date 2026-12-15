#!/usr/bin/env python3
"""A tiny static web server that answers HTTP Range requests (as nginx does on the laptop), for the map
page tests: Python's own http.server ignores Range, and PMTiles needs it.

    range_server.py DIR [PORT]      serves DIR at http://127.0.0.1:PORT/files/ and a stub home page at /

Read-only, local only (127.0.0.1), standard library only.
"""
import http.server
import os
import re
import sys
import threading
from functools import partial
from pathlib import Path

TYPES = {".pmtiles": "application/vnd.pmtiles", ".mjs": "text/javascript", ".js": "text/javascript",
         ".json": "application/json", ".css": "text/css", ".html": "text/html; charset=utf-8",
         ".png": "image/png", ".pbf": "application/x-protobuf", ".gz": "application/gzip"}


class Handler(http.server.BaseHTTPRequestHandler):
    def __init__(self, *args, root, **kw):
        self.root = Path(root).resolve()
        super().__init__(*args, **kw)

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.do_GET(body=False)

    def do_GET(self, body=True):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            data = b"<!DOCTYPE html><title>Home</title><p>Home page stub</p>"
            return self._send(200, "text/html", data, body)
        if not path.startswith("/files/"):
            return self._send(404, "text/plain", b"not found", body)
        from urllib.parse import unquote
        target = (self.root / unquote(path[len("/files/"):])).resolve()
        if self.root not in target.parents and target != self.root:
            return self._send(403, "text/plain", b"no", body)
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self._send(404, "text/plain", b"not found", body)
        size = target.stat().st_size
        ctype = TYPES.get(target.suffix, "application/octet-stream")
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "") or "")
        with open(target, "rb") as f:
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start, end = max(0, size - int(m.group(2))), size - 1
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return None
                f.seek(start)
                data = f.read(end - start + 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                data = f.read()
                self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if body:
            self.wfile.write(data)
        return None

    def _send(self, code, ctype, data, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if body:
            self.wfile.write(data)


def start(root, port=0):
    """Start the server in a thread; return (server, base URL)."""
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, root=root))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    s, url = start(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8099)
    print(f"serving {os.path.abspath(sys.argv[1])} at {url}/files/", flush=True)
    threading.Event().wait()
