#!/usr/bin/env python3
"""A local Alpine main and community mirror for the lx boot tests, over HTTP or HTTPS.

Serves the real, signed APKINDEX.tar.gz of the release a minirootfs comes
from, and the .apk files of the packages named, at

  http://127.0.0.1:PORT/alpine/main/x86_64/APKINDEX.tar.gz
  http://127.0.0.1:PORT/alpine/main/x86_64/<name>-<version>.apk

(https with --tls CERT, the path of a CERT.pem and CERT.key that
`lx_net_fixture.py certs` made), so a guest behind QEMU's user network adds `http://10.0.2.2:PORT/alpine/main`
and its community counterpart to /etc/apk/repositories. The index and the packages are fetched from
dl-cdn once and cached beside alpine_tree.py's (alpine_tree.cache_dir), so
the index and every .apk served always agree. A package's dependencies the
minirootfs does not already provide are served too, so `apk add` fetches
the packages named and what they need, and nothing else.

  alpine_mirror.py serve --port PORT --log FILE --minirootfs TAR
                   [--tls CERT] [--lifetime S] PKG...

Prints `ready <repository path>` once it listens. Every request is logged
to FILE as `GET <path> <status> <bytes>`. Exit 3 when PORT is taken, 1 on
any other failure.
"""

import argparse
import http.server
import os
import ssl
import sys
import tarfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alpine_tree import ARCH, cache_dir, fetch  # noqa: E402

CDN = "https://dl-cdn.alpinelinux.org/alpine/"
REPO = "main"
SERVED_ROOT = "/alpine/" + REPO + "/" + ARCH + "/"
EXIT_PORT_TAKEN = 3


def tar_member(tar, name):
    for candidate in (name, "./" + name):
        try:
            member = tar.extractfile(candidate)
        except KeyError:
            continue
        if member is not None:
            return member.read()
    raise SystemExit("no " + name + " in the minirootfs")


def minirootfs_facts(path):
    """The release branch (`v3.25`) and every name the installed db provides."""
    with tarfile.open(path, "r:gz") as tar:
        release = tar_member(tar, "etc/alpine-release").decode().strip()
        installed = tar_member(tar, "lib/apk/db/installed").decode("utf-8", "replace")
    parts = release.split(".")
    if len(parts) < 2:
        raise SystemExit("not an Alpine release: " + release)
    provided = set()
    for entry in parse_index(installed):
        provided.add(entry["P"][0])
        for item in entry.get("p", []):
            for prov in item.split():
                provided.add(prov.split("=", 1)[0])
    return "v" + parts[0] + "." + parts[1], provided


def parse_index(text):
    entries = []
    cur = {}
    for line in text.split("\n"):
        if line == "":
            if cur.get("P"):
                entries.append(cur)
            cur = {}
        elif len(line) > 2 and line[1] == ":":
            cur.setdefault(line[0], []).append(line[2:])
    if cur.get("P"):
        entries.append(cur)
    return entries


def read_index(path):
    with tarfile.open(path, "r:gz") as tar:
        member = tar.extractfile("APKINDEX")
        if member is None:
            raise SystemExit("APKINDEX missing in " + path)
        return parse_index(member.read().decode("utf-8", "replace"))


def dep_name(dep):
    for sep in ("=", ">", "<", "~"):
        dep = dep.split(sep, 1)[0]
    return dep


def closure(entries, provided, names):
    """`names`, every package they need that `provided` lacks, and every
    package whose install_if they satisfy (`git-init-template` with `git`),
    in order: what `apk add` of `names` fetches."""
    by_name = {e["P"][0]: e for e in entries}
    provider = {}
    for e in entries:
        for item in e.get("p", []):
            for prov in item.split():
                provider.setdefault(dep_name(prov), e["P"][0])
    wanted = []

    def needs(name):
        entry = by_name.get(name)
        if entry is None:
            raise SystemExit(name + " is absent from the Alpine indexes")
        for item in entry.get("D", []):
            for dep in item.split():
                need = dep_name(dep)
                if dep.startswith("!") or need in provided:
                    continue
                source = need if need in by_name else provider.get(need)
                if source is None:
                    raise SystemExit(name + " needs " + dep + ", which no package provides")
                yield source

    todo = list(names)
    while todo:
        while todo:
            name = todo.pop(0)
            if name not in wanted:
                wanted.append(name)
                todo.extend(needs(name))
        have = provided | set(wanted)
        for e in entries:
            conds = [dep_name(c) for item in e.get("i", []) for c in item.split()]
            if conds and e["P"][0] not in have and all(c in have for c in conds):
                todo.append(e["P"][0])
    return [by_name[n] for n in wanted]


def prepare(branch, provided, names):
    """The files to serve: {served name: cached path}."""
    entries = []
    files = {}
    for repo in ("main", "community"):
        root = "/alpine/" + repo + "/" + ARCH + "/"
        upstream = CDN + branch + "/" + repo + "/" + ARCH + "/"
        index_path = fetch(upstream + "APKINDEX.tar.gz",
                           os.path.join(cache_dir(), "APKINDEX-" + branch + "-" + repo + ".tar.gz"))
        files[root + "APKINDEX.tar.gz"] = index_path
        for entry in read_index(index_path):
            entry["root"] = root
            entry["upstream"] = upstream
            entries.append(entry)
    for entry in closure(entries, provided, names):
        apk = entry["P"][0] + "-" + entry["V"][0] + ".apk"
        files[entry["root"] + apk] = fetch(entry["upstream"] + apk, os.path.join(cache_dir(), apk))
    return files


class Mirror(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, files, log):
        self.files = files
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
        source = self.server.files.get(path)
        if source is None:
            body = b"not on this mirror\n"
            self.send_response(404)
        else:
            with open(source, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if with_body:
            self.wfile.write(body)
        self.server.record("%s %s %d %d" % (self.command, path, 200 if source else 404, len(body)))

    def do_GET(self):
        self.send_file(True)

    def do_HEAD(self):
        self.send_file(False)

    def log_message(self, fmt, *args):
        pass


def serve(args):
    branch, provided = minirootfs_facts(args.minirootfs)
    files = prepare(branch, provided, args.packages)
    log = open(args.log, "a", encoding="utf-8")
    try:
        mirror = Mirror(args.port, files, log)
    except OSError as e:
        print("port %d: %s" % (args.port, e), file=sys.stderr)
        sys.exit(EXIT_PORT_TAKEN)
    if args.tls:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(args.tls + ".pem", args.tls + ".key")
        mirror.socket = tls.wrap_socket(mirror.socket, server_side=True)
    mirror.record("serving %s from %s: %s" % (SERVED_ROOT, branch, " ".join(sorted(files))))
    if args.lifetime > 0:
        # A daemon: if the main thread dies (`ready` hits a closed pipe),
        # the process exits instead of waiting out the lifetime.
        timer = threading.Timer(args.lifetime, mirror.shutdown)
        timer.daemon = True
        timer.start()
    print("ready", SERVED_ROOT.rsplit("/" + ARCH + "/", 1)[0], flush=True)
    mirror.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--log", required=True)
    s.add_argument("--minirootfs", required=True)
    s.add_argument("--tls", default="", help="serve HTTPS with this path's .pem and .key")
    s.add_argument("--lifetime", type=int, default=0, help="seconds, then exit (0: until killed)")
    s.add_argument("packages", nargs="+")
    args = parser.parse_args()
    serve(args)


if __name__ == "__main__":
    main()
