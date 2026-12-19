#!/usr/bin/env python3
"""The host's half of the lx container boot test (test_lx_oci_boot.sh).

A local OCI registry for `lx pull`, serving the real alpine:3.20 that
Docker Hub served when projects/oci recorded its pull transcript. The
transcript is pinned in projects/oci/test/fixtures/transcripts.lock and
cached by sha256, as the oci tests cache it. The registry answers as a pull
mirror does: no authentication, plain HTTP, on 127.0.0.1:PORT, which QEMU's
user network shows the guest as 10.0.2.2:PORT.

  oci_registry_fixture.py fetch NAME
      print the cached path of transcript NAME, downloading it on a miss
  oci_registry_fixture.py serve --port PORT --log FILE --transcript PATH
                                [--repo NAME:TAG] [--lifetime S]
      each --transcript is served as the --repo in the same place (default
      library/alpine:3.20 for the first), so one registry holds several

`serve` prints `ready` once it listens. Every request is logged to FILE as
`GET <path> <status> <bytes>`. Exit 3 when PORT is taken or the transcript
cannot be had, 1 on any other failure.
"""

import argparse
import hashlib
import http.server
import os
import pathlib
import sys
import threading
import time
import urllib.request

EXIT_SETUP = 3
LOCK = pathlib.Path(__file__).resolve().parents[2] / "oci/test/fixtures/transcripts.lock"
INDEX_TYPES = ("application/vnd.oci.image.index.v1+json",
               "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFEST_TYPES = ("application/vnd.oci.image.manifest.v1+json",
                  "application/vnd.docker.distribution.manifest.v2+json")


def cache_root():
    if os.environ.get("OCI_FIXTURE_CACHE"):
        return pathlib.Path(os.environ["OCI_FIXTURE_CACHE"])
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return pathlib.Path(base) / "oci"


def fetch(name):
    """The cached transcript NAME, its sha256 checked; downloaded on a miss."""
    url, pin = None, None
    for line in LOCK.read_text().splitlines():
        words = line.split()
        if len(words) == 2 and words[0] == "url":
            url = os.environ.get("OCI_FIXTURE_URL", words[1])
        elif len(words) == 3 and words[0] == name:
            pin = words
    if url is None or pin is None:
        raise SystemExit("no pin for %s in %s" % (name, LOCK))
    digest, asset = pin[1], pin[2]
    path = cache_root() / "sha256" / digest
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url + "/" + asset, timeout=120) as resp:
        body = resp.read()
    if hashlib.sha256(body).hexdigest() != digest:
        raise SystemExit("%s: the download is not sha256 %s" % (asset, digest))
    tmp = path.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    return path


def responses(data):
    """Each recorded response as (content type, body), in order."""
    out, at = [], 0
    while at < len(data):
        end = data.index(b"\r\n\r\n", at)
        head = data[at:end].decode("latin-1").split("\r\n")
        at = end + 4
        fields = {}
        for line in head[1:]:
            key, _, value = line.partition(":")
            fields[key.strip().lower()] = value.strip()
        if fields.get("transfer-encoding", "").lower() == "chunked":
            body = bytearray()
            while True:
                nl = data.index(b"\r\n", at)
                size = int(data[at:nl].split(b";")[0], 16)
                at = nl + 2
                body += data[at:at + size]
                at += size + 2
                if size == 0:
                    break
            body = bytes(body)
        else:
            size = int(fields.get("content-length", "0"))
            body = data[at:at + size]
            at += size
        out.append((fields.get("content-type", ""), body))
    return out


def catalog(data):
    """Every manifest, index and blob in the transcript, by `sha256:<hex>`,
    and the digest of the top manifest the tag named."""
    docs, top = {}, None
    for ctype, body in responses(data):
        if not body:
            continue
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        kind = ctype.split(";")[0].strip()
        if kind not in INDEX_TYPES + MANIFEST_TYPES:
            kind = "application/octet-stream"
        if top is None and kind in INDEX_TYPES + MANIFEST_TYPES:
            top = digest
        docs[digest] = (kind, body)
    if top is None:
        raise SystemExit("the transcript holds no manifest")
    return docs, top


class Registry(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, repos, log):
        """repos: {name: (docs, top digest, tag)}"""
        super().__init__(("127.0.0.1", port), Handler)
        self.repos = repos
        self.log_path = log
        self.lock = threading.Lock()

    def record(self, line):
        with self.lock, open(self.log_path, "a") as f:
            f.write(line + "\n")


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, kind, body, digest=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if digest:
            self.send_header("Docker-Content-Digest", digest)
        self.end_headers()
        self.wfile.write(body)
        self.server.record("GET %s %d %d" % (self.path, status, len(body)))

    def do_GET(self):
        if self.path == "/v2/":
            return self.reply(200, "application/json", b"{}")
        found = None
        for name, repo in self.server.repos.items():
            if self.path.startswith("/v2/" + name + "/"):
                found = (len("/v2/" + name + "/"), repo)
        if found is None:
            return self.reply(404, "application/json", b'{"errors":[{"code":"NAME_UNKNOWN"}]}')
        at, (docs, top, tag) = found
        kind, _, ref = self.path[at:].partition("/")
        digest = top if ref == tag else ref
        doc = docs.get(digest)
        if kind not in ("manifests", "blobs") or doc is None:
            return self.reply(404, "application/json", b'{"errors":[{"code":"MANIFEST_UNKNOWN"}]}')
        self.reply(200, doc[0], doc[1], digest)


def serve(args):
    names = args.repo or ["library/alpine:3.20"]
    if len(names) != len(args.transcript):
        print("give one --repo for each --transcript", file=sys.stderr)
        return 1
    repos = {}
    for path, repo in zip(args.transcript, names):
        try:
            data = pathlib.Path(path).read_bytes()
        except OSError as e:
            print("transcript: %s" % e, file=sys.stderr)
            return EXIT_SETUP
        docs, top = catalog(data)
        name, _, tag = repo.rpartition(":")
        repos[name] = (docs, top, tag)
    try:
        server = Registry(args.port, repos, args.log)
    except OSError as e:
        print("port %d: %s" % (args.port, e), file=sys.stderr)
        return EXIT_SETUP
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("ready", flush=True)
    time.sleep(args.lifetime)
    server.shutdown()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("name")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--log", required=True)
    s.add_argument("--transcript", required=True, action="append")
    s.add_argument("--repo", action="append")
    s.add_argument("--lifetime", type=int, default=3600)
    args = parser.parse_args()
    if args.cmd == "fetch":
        try:
            print(fetch(args.name))
        except (OSError, SystemExit) as e:
            print("fetch: %s" % e, file=sys.stderr)
            return EXIT_SETUP
        return 0
    return serve(args)


if __name__ == "__main__":
    sys.exit(main())
