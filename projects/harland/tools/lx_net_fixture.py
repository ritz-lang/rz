#!/usr/bin/env python3
"""The host's half of the lx network boot test (test_lx_linux_boot.sh, stage=net).

`certs DIR` makes the run's certificates: ca.pem, a CA for the guest to trust;
server.pem and server.key, for 10.0.2.2 (the guest's name for the host) and
signed by it; and untrusted.pem and untrusted.key, for the same address and
signed by a CA the guest is never given.

`serve` serves, over HTTPS with DIR's server certificate, on 127.0.0.1:PORT

  /hello.txt         one line, HELLO_TEXT, for `curl` and `wget`
  /repo.git/         a dumb-HTTP git repository (git update-server-info) with
                     one commit holding hello.txt and its C counter with a Python check

and the same files on --untrusted-port with the untrusted certificate, where a
client that verifies asks for nothing. With --probe HOSTPORT it connects to 127.0.0.1:HOSTPORT (QEMU's hostfwd to
a server in the guest) every half second until a connection delivers
PROBE_TEXT.

  lx_net_fixture.py certs DIR
  lx_net_fixture.py serve --certs DIR --port PORT --log FILE
                    [--untrusted-port PORT] [--probe HOSTPORT] [--lifetime S]

Prints `ready` once it listens. Every request is logged to FILE as
`GET <path> <status> <bytes>`, one on the untrusted port with `untrusted `
before it, the probe's success as `probe <text>`. Exit 3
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
# QEMU's user network shows the guest the host's 127.0.0.1 here.
HOST_ADDRESS = "10.0.2.2"
CERT_DAYS = "2"
NEW_KEY = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]


def run(argv):
    subprocess.run(argv, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make_ca(work, name):
    """A CA's certificate and key, `name`.pem and `name`.key in `work`."""
    cert, key = (os.path.join(work, name + ext) for ext in (".pem", ".key"))
    run(["openssl", "req", "-x509", *NEW_KEY, "-days", CERT_DAYS, "-subj", "/CN=lx test " + name,
         "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign", "-keyout", key, "-out", cert])
    return cert, key


def make_leaf(work, name, ca):
    """A server certificate for HOST_ADDRESS signed by `ca`, `name`.pem and
    `name`.key in `work`."""
    cert, key, request, ext = (os.path.join(work, name + e) for e in (".pem", ".key", ".csr", ".ext"))
    with open(ext, "w", encoding="ascii") as f:
        f.write("subjectAltName=IP:" + HOST_ADDRESS + "\nbasicConstraints=CA:FALSE\n")
    run(["openssl", "req", *NEW_KEY, "-subj", "/CN=" + HOST_ADDRESS, "-keyout", key, "-out", request])
    run(["openssl", "x509", "-req", "-in", request, "-CA", ca[0], "-CAkey", ca[1], "-CAcreateserial",
         "-days", CERT_DAYS, "-extfile", ext, "-out", cert])


def certs(work):
    need_tools()
    os.makedirs(work, exist_ok=True)
    make_leaf(work, "server", make_ca(work, "ca"))
    make_leaf(work, "untrusted", make_ca(work, "untrusted-ca"))


def need_tools():
    if shutil.which("openssl") is None or shutil.which("git") is None:
        print("openssl or git not found", file=sys.stderr)
        sys.exit(EXIT_SETUP)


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

    def __init__(self, port, root, log, cert, prefix=""):
        self.root = root
        self.log = log
        self.log_lock = threading.Lock()
        self.prefix = prefix
        super().__init__(("127.0.0.1", port), Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert + ".pem", cert + ".key")
        self.socket = tls.wrap_socket(self.socket, server_side=True)

    def record(self, line):
        with self.log_lock:
            self.log.write(self.prefix + line + "\n")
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
    need_tools()
    work = tempfile.mkdtemp(prefix="lx-net-fixture-")
    try:
        root = make_root(work)
        log = open(args.log, "a", encoding="utf-8")
        try:
            server = Fixture(args.port, root, log, os.path.join(args.certs, "server"))
            if args.untrusted_port:
                other = Fixture(args.untrusted_port, root, log,
                                os.path.join(args.certs, "untrusted"), "untrusted ")
                threading.Thread(target=other.serve_forever, daemon=True).start()
        except OSError as e:
            print("ports %d and %d: %s" % (args.port, args.untrusted_port, e), file=sys.stderr)
            sys.exit(EXIT_SETUP)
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
    c = sub.add_parser("certs")
    c.add_argument("dir")
    s = sub.add_parser("serve")
    s.add_argument("--certs", required=True, help="the directory `certs` filled")
    s.add_argument("--untrusted-port", type=int, default=0)
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--log", required=True)
    s.add_argument("--probe", type=int, default=0, help="the hostfwd port of the guest's server")
    s.add_argument("--lifetime", type=int, default=0, help="seconds, then exit (0: until killed)")
    args = parser.parse_args()
    if args.cmd == "certs":
        certs(args.dir)
    else:
        serve(args)


if __name__ == "__main__":
    main()
