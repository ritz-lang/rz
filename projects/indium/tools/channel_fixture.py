#!/usr/bin/env python3
"""A `main` channel of the package repository for a boot test: signed by the
publisher's own code (indium_repo.py) with keys made for the test, kept in a
directory, and served over HTTPS by this machine.

    channel_fixture.py serve DIR [--lifetime SECS]

makes in DIR ca.pem, a throwaway certificate authority, a server certificate
for the address a QEMU guest reaches its host at, and the channel's own root,
keys/repository-root.pub, then serves DIR/store until killed or its lifetime
passes. It prints its port. The test changes what is
served through Fixture, while the guest runs.

Standard library and openssl(1).
"""

from __future__ import annotations

import argparse
import functools
import os
import ssl
import subprocess
import sys
import threading
import time
import tomllib
from dataclasses import replace
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))
import indium_repo  # noqa: E402
import make_rzpkg  # noqa: E402
import pkgkeys  # noqa: E402
import repo_store  # noqa: E402
import rzpkg  # noqa: E402

CHANNEL = "main"
GUEST_HOST = "10.0.2.2"
STORE = "store"
KEYS = "keys"
CERT_DAYS = 14


def make_keys(keys: Path) -> None:
    """A channel's root, and the release key and certificate it signs with."""
    keys.mkdir()
    now = int(time.time())
    root_key, release_key = keys / "root.key", keys / "release.key"
    pkgkeys.generate_key_file(root_key)
    public = pkgkeys.generate_key_file(release_key)
    signer = pkgkeys.open_signer(f"file:{root_key}")
    root = pkgkeys.make_root(signer, dev=False, created=now)
    (keys / indium_repo.channel_rules(CHANNEL).root).write_bytes(root)
    (keys / "release.cert").write_bytes(
        pkgkeys.issue_release(root, signer, public, 1, now, now + CERT_DAYS * indium_repo.DAY))


class Fixture:
    """The channel in DIR/store, signed with the keys in DIR/keys."""

    def __init__(self, directory: Path):
        self.store = directory / STORE
        self._index = self.store / CHANNEL / indium_repo.INDEX_KEY
        now = int(time.time())
        keys = directory / KEYS
        rules = indium_repo.channel_rules(CHANNEL)
        signer = indium_repo.open_signer(
            f"file:{keys / 'release.key'}", (keys / "release.cert").read_bytes(),
            indium_repo.read_root(keys, rules), rules, now)
        self.channel = indium_repo.Channel(CHANNEL, rules, repo_store.DirStore(self.store, CHANNEL),
                                           signer, directory / "state", now)

    def publish(self, name: str, sequence: int, files: list[tuple[str, str, bytes]]) -> None:
        """Publish release `sequence` of `name`, of `files` as
        make_rzpkg.index_text takes them."""
        before = self.channel.load()
        repo = before.repo if before else indium_repo.Repo(CHANNEL, 0, 0, 0, "", "", {}, {})
        change = self.channel.next_of(repo)
        text = make_rzpkg.index_text(name, f"{sequence}.0", sequence, files)
        release, data = self.channel.sign(tomllib.loads(text), text.encode(),
                                          tuple(rzpkg.File(*one) for one in files))
        change.uploads[release.path] = data
        change.repo.packages[name] = indium_repo.Listed(name, release.sha256, release)
        self.channel.put(change, before.tag if before else None)

    def index(self) -> bytes:
        """The signed index as it is served now."""
        return self._index.read_bytes()

    def serve_index(self, signed: bytes) -> None:
        """Serve `signed` as the index, whatever it is."""
        partial = self._index.with_suffix(".served")
        partial.write_bytes(signed)
        os.replace(partial, self._index)

    def expired(self) -> bytes:
        """The index as it is, had nobody published for too long."""
        signer = self.channel.signer
        now = int(time.time())
        created = pkgkeys.decode_cert(signer.cert).not_before
        stale = replace(self.channel.load().repo, created=created, expires=max(created + 1, now - 1))
        return pkgkeys.sign_repo(signer.cert, signer.key, indium_repo.render(stale), now)


def _openssl(*args: str | Path) -> None:
    subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True)


def make_certificates(directory: Path) -> tuple[Path, Path]:
    """ca.pem in `directory`, and a server's certificate under it and key."""
    ca, ca_key = directory / "ca.pem", directory / "ca.key"
    leaf, leaf_key, request = directory / "leaf.pem", directory / "leaf.key", directory / "leaf.csr"
    for key in (ca_key, leaf_key):
        _openssl("genpkey", "-algorithm", "ed25519", "-out", key)
    _openssl("req", "-new", "-x509", "-key", ca_key, "-out", ca, "-days", "2", "-subj", "/CN=Channel Test CA")
    _openssl("req", "-new", "-key", leaf_key, "-out", request, "-subj", f"/CN={GUEST_HOST}")
    _openssl("x509", "-req", "-in", request, "-CA", ca, "-CAkey", ca_key, "-set_serial", "1",
             "-out", leaf, "-days", "2")
    return leaf, leaf_key


def serve(directory: Path, lifetime: int) -> None:
    (directory / STORE).mkdir(parents=True, exist_ok=True)
    make_keys(directory / KEYS)
    cert, key = make_certificates(directory)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(directory / STORE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    print(server.server_address[1], flush=True)
    threading.Timer(lifetime, lambda: os._exit(0)).start()
    server.serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("serve")
    one.add_argument("dir", type=Path)
    one.add_argument("--lifetime", type=int, default=3600)
    args = parser.parse_args()
    serve(args.dir, args.lifetime)
    return 0


if __name__ == "__main__":
    sys.exit(main())
