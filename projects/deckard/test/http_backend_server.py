#!/usr/bin/env python3
# test/http_backend_server.py - git http-backend behind a minimal CGI host.
#
# Usage: http_backend_server.py <project-root> [<token>] [--tls <cert> <key>]
#                               [--basic <user>:<password>] [--lifetime <seconds>]
#
# Binds 127.0.0.1 on an ephemeral port, prints the port as its first line,
# then runs `git http-backend` as a CGI script for every request until killed
# or --lifetime seconds (default 60) pass (so a failed test cannot leave a
# server behind). With a
# token, a request without `Authorization: Bearer <token>` is answered 401
# before git sees it; with --basic, so is one without RFC 7617's
# `Authorization: Basic` of that user and password. With --tls, every connection is TLS with the given
# certificate chain and key (PEM). Every request's Authorization header is appended to
# <project-root>/seen-authorization, so a test can prove what was sent.
# No network beyond localhost, no files outside <project-root>.

import base64
import os
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LIFETIME_SECONDS = 60


def http_backend():
    exec_path = subprocess.run(
        ["git", "--exec-path"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return os.path.join(exec_path, "git-http-backend")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root = ""
    token = None
    basic = None
    backend = ""

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.run_cgi()

    def do_POST(self):
        self.run_cgi()

    def run_cgi(self):
        auth = self.headers.get("Authorization", "")
        with open(os.path.join(self.root, "seen-authorization"), "a") as log:
            log.write(auth + "\n")
        if self.token is not None and auth != "Bearer " + self.token:
            self.reply(401, [("WWW-Authenticate", 'Bearer realm="deckard"')], b"")
            return
        if self.basic is not None and auth != "Basic " + self.basic:
            self.reply(401, [("WWW-Authenticate", 'Basic realm="deckard"')], b"")
            return
        path, _, query = self.path.partition("?")
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "GIT_PROJECT_ROOT": self.root,
            "GIT_HTTP_EXPORT_ALL": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "REMOTE_ADDR": "127.0.0.1",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "GATEWAY_INTERFACE": "CGI/1.1",
        }
        protocol = self.headers.get("Git-Protocol")
        if protocol is not None:
            env["HTTP_GIT_PROTOCOL"] = protocol
        out = subprocess.run(
            [self.backend], input=body, capture_output=True, env=env
        ).stdout
        head, _, payload = out.partition(b"\r\n\r\n")
        if not _:
            head, _, payload = out.partition(b"\n\n")
        status = 200
        fields = []
        for line in head.decode("latin-1").splitlines():
            name, _, value = line.partition(":")
            value = value.strip()
            if name.lower() == "status":
                status = int(value.split()[0])
            elif name:
                fields.append((name, value))
        self.reply(status, fields, payload)

    def reply(self, status, fields, payload):
        self.send_response(status)
        for name, value in fields:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)
        self.close_connection = True


def main():
    args = sys.argv[1:]
    tls = None
    if "--tls" in args:
        at = args.index("--tls")
        tls = (args[at + 1], args[at + 2])
        args = args[:at] + args[at + 3:]
    if "--basic" in args:
        at = args.index("--basic")
        Handler.basic = base64.b64encode(args[at + 1].encode()).decode()
        args = args[:at] + args[at + 2:]
    lifetime = LIFETIME_SECONDS
    if "--lifetime" in args:
        at = args.index("--lifetime")
        lifetime = int(args[at + 1])
        args = args[:at] + args[at + 2:]
    Handler.root = os.path.abspath(args[0])
    Handler.token = args[1] if len(args) > 1 else None
    Handler.backend = http_backend()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if tls is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls[0], tls[1])
        server.socket = context.wrap_socket(server.socket, server_side=True)
    print(server.server_address[1], flush=True)
    threading.Timer(lifetime, server.shutdown).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
