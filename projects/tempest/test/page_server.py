#!/usr/bin/env python3
# test/page_server.py - the hermetic HTTP server tempest-dump's tests fetch.
#
# Binds 127.0.0.1 on an ephemeral port, prints that port as its first line,
# then serves until killed or 60 seconds pass, so a failed test cannot leave
# a server behind. Every endpoint is a fixed response; no network.
# `--lifetime SECONDS` serves longer, for tools/test_indium_boot.sh, whose
# guest reaches it through QEMU's user network.
#
#   /page      a page, gzip-encoded, declared UTF-8 in Content-Type
#   /moved     302 to /page
#   /sjis      a page whose Content-Type declares Shift_JIS
#   /styled    a page linking /sheet.css by a relative address
#   /sheet.css its stylesheet
#   /scripted  a page whose script, /app.js, is fetched by a relative address
#   /app.js    that script
#   /missing   404

import gzip
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = (
    "<html><head><title>t</title></head><body>"
    "<h1>Served</h1><p>Over <a href=\"/next\">HTTP</a>, café.</p>"
    "</body></html>"
).encode("utf-8")
GZIPPED_PAGE = gzip.compress(PAGE, 9, mtime=0)
STYLED = b'<link rel="stylesheet" href="sheet.css"><p>styled</p>'
SHEET = b"p { width: 7px; border: 1px solid }"
SCRIPTED = (
    b'<h1 id="t">static</h1><script src="app.js"></script>'
    b'<script src="missing.js"></script><p>end</p>'
)
APP_JS = b"document.getElementById('t').textContent = 'from ' + 'app.js';"
LIFETIME = 60


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/page":
            self.reply(200, GZIPPED_PAGE, "text/html; charset=utf-8", "gzip")
        elif self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/page")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/styled":
            self.reply(200, STYLED, "text/html; charset=utf-8", None)
        elif self.path == "/sheet.css":
            self.reply(200, SHEET, "text/css", None)
        elif self.path == "/scripted":
            self.reply(200, SCRIPTED, "text/html; charset=utf-8", None)
        elif self.path == "/app.js":
            self.reply(200, APP_JS, "text/javascript", None)
        elif self.path == "/sjis":
            self.reply(200, b"<p>x</p>", "text/html; charset=Shift_JIS", None)
        else:
            self.reply(404, b"not here\n", "text/plain", None)

    def reply(self, code, body, content_type, coding):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        if coding:
            self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    lifetime = LIFETIME
    if len(sys.argv) == 3 and sys.argv[1] == "--lifetime":
        lifetime = int(sys.argv[2])
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    print(server.server_address[1], flush=True)
    threading.Timer(lifetime, lambda: os._exit(0)).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
