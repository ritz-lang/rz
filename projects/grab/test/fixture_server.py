#!/usr/bin/env python3
# test/fixture_server.py - the hermetic HTTP server the live grab tests fetch.
#
# Binds 127.0.0.1 on an ephemeral port, prints that port as its first line,
# then serves until killed or 60 seconds pass (so a failed test cannot leave
# a server behind). Every endpoint is a fixed response; no network, no files.
# Stateful endpoints (a 500 then a 200, a reset then a 200) and a per-path
# hit counter let a test prove how many attempts a fetch made.

import gzip
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BODY = b"hello grab\n"
GZIPPED = gzip.compress(b"gzipped body\n", 9, mtime=0)

# Requests served per path, so a retry test can read how many attempts ran.
_hits = {}
_hits_lock = threading.Lock()


def bump(path):
    with _hits_lock:
        _hits[path] = _hits.get(path, 0) + 1
        return _hits[path]


def count_of(path):
    with _hits_lock:
        return _hits.get(path, 0)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            self.respond(head=False)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        try:
            self.respond(head=True)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def respond(self, head):
        # /hits/<path> reports the count for /<path> without counting itself.
        if self.path.startswith("/hits/"):
            target = "/" + self.path[len("/hits/"):]
            self.plain(200, str(count_of(target)).encode(), head)
            return
        tries = bump(self.path)
        if self.path == "/body":
            self.plain(200, BODY, head)
        elif self.path == "/head":
            self.plain(200, BODY, head)
        elif self.path == "/chunked":
            self.chunked(head)
        elif self.path == "/gzip":
            self.encoded(GZIPPED, "gzip", head)
        elif self.path == "/redirect1":
            self.redirect(302, "/redirect2")
        elif self.path == "/redirect2":
            self.redirect(301, "/body")
        elif self.path == "/loop":
            self.redirect(302, "/loop")
        elif self.path == "/notfound":
            self.plain(404, b"missing\n", head)
        elif self.path == "/slow":
            time.sleep(5)
            self.plain(200, BODY, head)
        elif self.path == "/huge":
            self.huge(head)
        elif self.path == "/flaky500":
            if tries == 1:
                self.plain(500, b"try later\n", head)
            else:
                self.plain(200, BODY, head)
        elif self.path == "/flaky429":
            if tries == 1:
                self.with_retry(429, "0", head)
            else:
                self.plain(200, BODY, head)
        elif self.path == "/reset":
            if tries == 1:
                self.reset_connection()
            else:
                self.plain(200, BODY, head)
        elif self.path == "/named":
            self.named(head, "report.txt")
        elif self.path == "/evil":
            self.named(head, "../escape")
        else:
            self.plain(404, b"not found\n", head)

    def huge(self, head):
        size = 16 * 1024 * 1024 + 1
        self.send_response(200)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        if head:
            return
        chunk = b"x" * 65536
        left = size
        while left > 0:
            n = min(len(chunk), left)
            self.wfile.write(chunk[:n])
            left -= n

    def plain(self, code, body, head):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def encoded(self, body, coding, head):
        self.send_response(200)
        self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def with_retry(self, code, after, head):
        self.send_response(code)
        self.send_header("Retry-After", after)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def named(self, head, filename):
        self.send_response(200)
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        if not head:
            self.wfile.write(BODY)

    def redirect(self, code, location):
        self.send_response(code)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def chunked(self, head):
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        if head:
            return
        for part in (b"hello ", b"grab\n"):
            self.wfile.write(("%x\r\n" % len(part)).encode() + part + b"\r\n")
        self.wfile.write(b"0\r\n\r\n")

    def reset_connection(self):
        # SO_LINGER {1, 0} makes close() send RST, so the client sees a
        # connection reset rather than a clean end of stream.
        try:
            self.connection.setsockopt(
                socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
            )
            self.connection.close()
        except OSError:
            pass
        self.close_connection = True


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    print(server.server_address[1], flush=True)
    threading.Timer(60, lambda: os._exit(0)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
