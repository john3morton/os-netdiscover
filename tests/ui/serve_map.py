#!/usr/bin/env python3
"""Serve the Network Map page with a sample graph for local preview/screenshots.

    python3 tests/ui/serve_map.py [port]     then open http://127.0.0.1:8099/

Renders map.volt (with {{ cache_safe('/path') }} replaced) against mocked API
endpoints; no OPNsense required. Not part of the unittest suite.
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_graph import sample_graph  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "src" / "opnsense"
JS_ROOT = SRC / "www" / "js"
VOLT = SRC / "mvc" / "app" / "views" / "OPNsense" / "NetDiscover" / "map.volt"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Network Map (preview)</title>
<style>
body{font-family:Helvetica,Arial,sans-serif;font-size:13px;margin:0;padding:12px;background:#f5f6f8;color:#333}
.content-box{background:#fff;border:1px solid #ddd;border-radius:3px}
h1{font-size:24px;margin:0 0 6px} .pull-right{float:right} .text-muted{color:#777}
.label{display:inline-block;padding:2px 6px;border-radius:3px;color:#fff;font-size:75%;font-weight:bold}
.label-default{background:#777}.label-success{background:#5cb85c}.label-warning{background:#f0ad4e}.label-danger{background:#d9534f}
.btn{display:inline-block;padding:3px 8px;border:1px solid #ccc;border-radius:3px;background:#fff;color:#333;text-decoration:none;cursor:pointer;font-size:12px}
.btn-primary{background:#d94f00;border-color:#d94f00;color:#fff}
.form-control{border:1px solid #ccc;border-radius:3px;padding:3px 6px;background:#fff}
.input-group{display:inline-flex}.input-group-addon{border:1px solid #ccc;border-right:0;padding:4px 8px;background:#eee}
.alert{padding:8px 12px;border-radius:3px;margin-bottom:8px}.alert-info{background:#d9edf7}.alert-warning{background:#fcf8e3}.alert-danger{background:#f2dede}.alert-success{background:#dff0d8}
.table{width:100%;border-collapse:collapse}.table td,.table th{padding:2px 4px;text-align:left;vertical-align:top;border-top:1px solid #eee}
.fa{display:none}
</style></head><body>__BODY__
<script>
window.$ = {ajax: function(o){
  var d = {cbs:[], fcbs:[], acbs:[]};
  var p = fetch(o.url, {method:o.type||'GET', body:o.data, headers:o.contentType?{'Content-Type':o.contentType}:{}}).then(function(r){return r.json();});
  var api = {done:function(f){p.then(f);return api;}, fail:function(f){p.catch(f);return api;}, always:function(f){p.then(f,f);return api;}};
  return api;
}};
</script>
</body></html>"""


def render_page() -> str:
    body = VOLT.read_text(encoding="utf-8")
    body = re.sub(r"\{\{\s*cache_safe\('([^']+)'\)\s*\}\}", r"\1", body)
    return PAGE.replace("__BODY__", body)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, data):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/ui/netdiscover/map"):
            return self._send(200, "text/html; charset=utf-8", render_page().encode())
        if path == "/api/netdiscover/topology/graph":
            g = sample_graph()
            g["status"] = "ok"
            return self._send(200, "application/json", json.dumps(g).encode())
        if path.startswith("/ui/js/"):
            f = (JS_ROOT / path[len("/ui/js/"):]).resolve()
            if JS_ROOT in f.parents and f.is_file():
                return self._send(200, "application/javascript", f.read_bytes())
        self._send(404, "text/plain", b"not found")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        path = self.path.split("?")[0]
        if path.endswith("/topology/trace"):
            out = {"status": "success", "reached": True, "hops": []}
        elif path.endswith("/topology/refresh"):
            out = {"status": "success", "traced": 3}
        else:
            return self._send(404, "text/plain", b"not found")
        self._send(200, "application/json", json.dumps(out).encode())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    print(f"Serving preview on http://127.0.0.1:{port}/")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
