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
  oci_registry_fixture.py fetch-image NAME:TAG@sha256:HEX
      fill the same cache with the amd64 image Docker Hub holds under that
      digest: its index, manifest, config and layers, each checked
  oci_registry_fixture.py serve --port PORT --log FILE [--transcript PATH]
                                [--repo NAME:TAG] [--image NAME:TAG@sha256:HEX]
                                [--layered NAME:TAG] [--lifetime S]
      each --transcript is served as the --repo in the same place (default
      library/alpine:3.20 for the first), and each --image from the cache
      fetch-image filled, so one registry holds several. --layered is the
      first --transcript's image with one small layer more, LAYERED_FILES

`serve` prints `ready` once it listens. Every request is logged to FILE as
`GET <path> <status> <bytes>`. Exit 3 when PORT is taken or the transcript
cannot be had, 1 on any other failure.
"""

import argparse
import gzip
import hashlib
import http.server
import io
import json
import os
import pathlib
import sys
import tarfile
import threading
import time
import urllib.request

EXIT_SETUP = 3
# What a --layered image's own layer holds.
LAYERED_FILES = {"srv/app": b"the top layer\n"}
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
    with urllib.request.urlopen(url + "/" + asset, timeout=120) as resp:
        body = resp.read()
    if hashlib.sha256(body).hexdigest() != digest:
        raise SystemExit("%s: the download is not sha256 %s" % (asset, digest))
    store(path, body)
    return path


def store(path, body):
    """Put `body` at `path` whole. The name it is written under is this
    process's own: boots started together fetch the same blob."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("%s.%d.part" % (path.name, os.getpid()))
    part.write_bytes(body)
    part.replace(path)


def split_image(ref):
    """(name, tag, digest) of NAME:TAG@sha256:HEX."""
    named, _, digest = ref.partition("@")
    name, _, tag = named.rpartition(":")
    if not name or not tag or not digest.startswith("sha256:"):
        raise SystemExit("%s: not NAME:TAG@sha256:HEX" % ref)
    return name, tag, digest


def blob_path(digest):
    return cache_root() / "sha256" / digest.partition(":")[2]


def cached_blob(digest):
    """The cached bytes whose sha256 is `digest`, or None."""
    path = blob_path(digest)
    if not path.is_file():
        return None
    body = path.read_bytes()
    return body if "sha256:" + hashlib.sha256(body).hexdigest() == digest else None


class DockerHub:
    """Anonymous, digest-checked reads of one Docker Hub repository."""

    def __init__(self, name):
        self.name = name
        self.token = None

    def blob(self, kind, digest):
        """The bytes of `digest`, a `manifests` or `blobs` path, from the
        cache or else from Docker Hub into it."""
        body = cached_blob(digest)
        if body is not None:
            return body
        if self.token is None:
            auth = ("https://auth.docker.io/token?service=registry.docker.io"
                    "&scope=repository:%s:pull" % self.name)
            with urllib.request.urlopen(auth, timeout=60) as resp:
                self.token = json.load(resp)["token"]
        req = urllib.request.Request("https://registry-1.docker.io/v2/%s/%s/%s" % (self.name, kind, digest))
        # Unredirected: a layer's storage host refuses a second credential.
        req.add_unredirected_header("Authorization", "Bearer " + self.token)
        req.add_header("Accept", ", ".join(INDEX_TYPES + MANIFEST_TYPES))
        with urllib.request.urlopen(req, timeout=300) as resp:
            body = resp.read()
        if "sha256:" + hashlib.sha256(body).hexdigest() != digest:
            raise SystemExit("%s: the download is not %s" % (self.name, digest))
        store(blob_path(digest), body)
        return body


def image_docs(digest, read):
    """What a pull of the amd64 image under `digest` asks for, as catalog
    gives it. `read(kind, digest)` returns a document's bytes."""
    top = read("manifests", digest)
    doc = json.loads(top)
    docs = {digest: (doc["mediaType"], top)}
    if doc["mediaType"] in INDEX_TYPES:
        amd64 = [m["digest"] for m in doc["manifests"]
                 if m.get("platform", {}).get("architecture") == "amd64"]
        if not amd64:
            raise SystemExit("%s: no amd64 image" % digest)
        body = read("manifests", amd64[0])
        doc = json.loads(body)
        docs[amd64[0]] = (doc["mediaType"], body)
    for part in [doc["config"], *doc["layers"]]:
        docs[part["digest"]] = ("application/octet-stream", read("blobs", part["digest"]))
    return docs


def from_cache(_kind, digest):
    body = cached_blob(digest)
    if body is None:
        raise SystemExit("%s is not cached: run fetch-image" % digest)
    return body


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


def digest_of(body):
    return "sha256:" + hashlib.sha256(body).hexdigest()


def layered(docs, top):
    """catalog's answer for the image under `top` with LAYERED_FILES in one
    layer more. The layers below are the same blobs."""
    kind, body = docs[top]
    if kind in INDEX_TYPES:
        body = docs[next(m["digest"] for m in json.loads(body)["manifests"]
                         if m.get("platform", {}).get("architecture") == "amd64")][1]
    manifest = json.loads(body)
    config = json.loads(docs[manifest["config"]["digest"]][1])
    tar = io.BytesIO()
    with tarfile.open(fileobj=tar, mode="w", format=tarfile.USTAR_FORMAT) as out:
        for name, data in LAYERED_FILES.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    layer = gzip.compress(tar.getvalue(), mtime=0)
    config["rootfs"]["diff_ids"].append(digest_of(tar.getvalue()))
    config_body = json.dumps(config).encode()
    manifest["config"].update(digest=digest_of(config_body), size=len(config_body))
    manifest["layers"].append(dict(manifest["layers"][0], digest=digest_of(layer), size=len(layer)))
    manifest["mediaType"] = MANIFEST_TYPES[0]
    manifest_body = json.dumps(manifest).encode()
    out = {part["digest"]: docs[part["digest"]] for part in manifest["layers"][:-1]}
    out[digest_of(layer)] = ("application/octet-stream", layer)
    out[digest_of(config_body)] = ("application/octet-stream", config_body)
    out[digest_of(manifest_body)] = (MANIFEST_TYPES[0], manifest_body)
    return out, digest_of(manifest_body)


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
    names = args.repo or (["library/alpine:3.20"] if args.transcript else [])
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
    if args.layered:
        if not names:
            print("--layered needs a --transcript", file=sys.stderr)
            return 1
        docs, top, _ = repos[names[0].rpartition(":")[0]]
        name, _, tag = args.layered.rpartition(":")
        repos[name] = (*layered(docs, top), tag)
    for ref in args.image:
        name, tag, digest = split_image(ref)
        repos[name] = (image_docs(digest, from_cache), digest, tag)
    if not repos:
        print("nothing to serve", file=sys.stderr)
        return 1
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
    i = sub.add_parser("fetch-image")
    i.add_argument("image")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--log", required=True)
    s.add_argument("--transcript", action="append", default=[])
    s.add_argument("--repo", action="append")
    s.add_argument("--image", action="append", default=[])
    s.add_argument("--layered")
    s.add_argument("--lifetime", type=int, default=3600)
    args = parser.parse_args()
    if args.cmd == "fetch":
        try:
            print(fetch(args.name))
        except (OSError, SystemExit) as e:
            print("fetch: %s" % e, file=sys.stderr)
            return EXIT_SETUP
        return 0
    if args.cmd == "fetch-image":
        try:
            name, _, digest = split_image(args.image)
            image_docs(digest, DockerHub(name).blob)
        except (OSError, SystemExit) as e:
            print("fetch-image: %s" % e, file=sys.stderr)
            return EXIT_SETUP
        return 0
    return serve(args)


if __name__ == "__main__":
    sys.exit(main())
