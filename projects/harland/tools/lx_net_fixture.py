#!/usr/bin/env python3
"""The host's half of the lx network boot test (test_lx_linux_boot.sh, stage=net).

Serves, over HTTPS with a fresh self-signed certificate, on 127.0.0.1:PORT

  /hello.txt         one line, HELLO_TEXT, for `curl` and `wget`
  /repo.git/         a dumb-HTTP git repository (git update-server-info) with
                     one commit holding hello.txt and its C counter with a Python check

and, with --probe HOSTPORT, connects to 127.0.0.1:HOSTPORT (QEMU's hostfwd to
a server in the guest) every half second until a connection delivers
PROBE_TEXT.

  lx_net_fixture.py serve --port PORT --log FILE [--probe HOSTPORT] [--lifetime S]

Prints `ready` once it listens. Every request is logged to FILE as
`GET <path> <status> <bytes>`, the probe's success as `probe <text>`. Exit 3
when PORT is taken or openssl or git is missing, 1 on any other failure.
"""

import argparse
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

HELLO_TEXT = b"lx-https-ok\n"
PROBE_TEXT = b"lx-served"
PROBE_EVERY_S = 0.5
EXIT_SETUP = 3


def run(argv):
    subprocess.run(argv, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make_cert(work):
    """A self-signed certificate and key for 10.0.2.2, the guest's name for us."""
    cert = os.path.join(work, "cert.pem")
    key = os.path.join(work, "key.pem")
    run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "2", "-subj", "/CN=10.0.2.2",
         "-addext", "subjectAltName=IP:10.0.2.2", "-keyout", key, "-out", cert])
    return cert, key


def make_repo(work, bare):
    """A one-commit repository whose bare copy `bare` a dumb HTTP server can serve."""
    tree = os.path.join(work, "tree")
    os.mkdir(tree)
    source = os.path.join(os.path.dirname(__file__), "lx_count")
    for name in ("Makefile", "main.c", "count.c", "count.h", "verify.py"):
        shutil.copyfile(os.path.join(source, name), os.path.join(tree, name))
    with open(os.path.join(tree, "hello.txt"), "wb") as f:
        f.write(HELLO_TEXT)
    env = dict(os.environ, GIT_AUTHOR_NAME="lx", GIT_AUTHOR_EMAIL="lx@example.invalid",
               GIT_COMMITTER_NAME="lx", GIT_COMMITTER_EMAIL="lx@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    for argv in (["git", "init", "-q", "-b", "main"], ["git", "add", "."],
                 ["git", "commit", "-q", "-m", "lx"],
                 ["git", "clone", "-q", "--bare", ".", bare]):
        subprocess.run(argv, cwd=tree, env=env, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "update-server-info"], cwd=bare, env=env, check=True)


def make_root(work):
    """The directory served: hello.txt and repo.git."""
    served = os.path.join(work, "www")
    os.mkdir(served)
    with open(os.path.join(served, "hello.txt"), "wb") as f:
        f.write(HELLO_TEXT)
    make_repo(work, os.path.join(served, "repo.git"))
    return served


class Fixture(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, root, log):
        self.root = root
        self.log = log
        self.log_lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)

    def record(self, line):
        with self.log_lock:
            self.log.write(line + "\n")
            self.log.flush()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send_file(self, with_body):
        path = self.path.split("?", 1)[0]
        rel = os.path.normpath(path.lstrip("/"))
        full = os.path.join(self.server.root, rel)
        if rel.startswith("..") or os.path.isabs(rel) or not os.path.isfile(full):
            body = b"not here\n"
            status = 404
        else:
            with open(full, "rb") as f:
                body = f.read()
            status = 200
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if with_body:
            self.wfile.write(body)
        self.server.record("%s %s %d %d" % (self.command, path, status, len(body)))

    def do_GET(self):
        self.send_file(True)

    def do_HEAD(self):
        self.send_file(False)

    def log_message(self, fmt, *args):
        pass


def probe(port, server):
    """Connect to the guest's server until it says PROBE_TEXT."""
    while True:
        got = b""
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                while PROBE_TEXT not in got:
                    chunk = s.recv(256)
                    if not chunk:
                        break
                    got += chunk
        except OSError:
            pass
        if PROBE_TEXT in got:
            server.record("probe " + PROBE_TEXT.decode())
            return
        time.sleep(PROBE_EVERY_S)


def serve(args):
    if shutil.which("openssl") is None or shutil.which("git") is None:
        print("openssl or git not found", file=sys.stderr)
        sys.exit(EXIT_SETUP)
    work = tempfile.mkdtemp(prefix="lx-net-fixture-")
    try:
        cert, key = make_cert(work)
        root = make_root(work)
        log = open(args.log, "a", encoding="utf-8")
        try:
            server = Fixture(args.port, root, log)
        except OSError as e:
            print("port %d: %s" % (args.port, e), file=sys.stderr)
            sys.exit(EXIT_SETUP)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        if args.probe:
            threading.Thread(target=probe, args=(args.probe, server), daemon=True).start()
        if args.lifetime > 0:
            # A daemon: if the main thread dies (`ready` hits a closed
            # pipe), the process exits instead of waiting out the lifetime.
            timer = threading.Timer(args.lifetime, server.shutdown)
            timer.daemon = True
            timer.start()
        print("ready", flush=True)
        server.serve_forever()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--log", required=True)
    s.add_argument("--probe", type=int, default=0, help="the hostfwd port of the guest's server")
    s.add_argument("--lifetime", type=int, default=0, help="seconds, then exit (0: until killed)")
    args = parser.parse_args()
    serve(args)


if __name__ == "__main__":
    main()
