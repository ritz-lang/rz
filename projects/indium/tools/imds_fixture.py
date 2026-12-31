#!/usr/bin/env python3
"""One connection of an EC2 instance metadata service, on stdin and stdout,
as QEMU's `guestfwd=...-cmd:` runs it (test_setup_boot.sh).

    imds_fixture.py [--key PUBKEY_FILE] [--hostname NAME] [--pages DIR]
                    [--user-data FILE] --log FILE

IMDSv2 only, as Indium's AMI asks for: a PUT of /latest/api/token with a TTL
header gives a token, and a GET without that token is refused with 401. Each
request's method, path and answered status go to FILE, one line each.

With --pages, /latest/meta-data/<path> is answered with the file DIR/<path>,
and a listing, a path ending in `/`, with DIR/<path>/index. The file is read
at each request, so a test can change an answer while the guest runs; a
missing file is a 404. --key and --hostname answer their two paths when
DIR has no file for them. /latest/user-data is --user-data's FILE, and a 404
without one.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

TOKEN = "AQAEAfixtureToken=="
TOKEN_PATH = "/latest/api/token"
TTL_HEADER = "x-aws-ec2-metadata-token-ttl-seconds"
TOKEN_HEADER = "x-aws-ec2-metadata-token"
META_PREFIX = "/latest/meta-data/"
USER_DATA_PATH = "/latest/user-data"
LISTING_FILE = "index"


class PageDir(Mapping[str, str]):
    """The pages under DIR, each file read when it is looked up, over the
    fixed pages `fallback`."""

    def __init__(self, root: Path, fallback: Mapping[str, str]) -> None:
        self.root = root.resolve()
        self.fallback = fallback

    def _file(self, path: str) -> Path | None:
        if not path.startswith(META_PREFIX):
            return None
        rel = path[len(META_PREFIX):]
        if rel == "" or rel.endswith("/"):
            rel += LISTING_FILE
        file = (self.root / rel).resolve()
        return file if file.is_relative_to(self.root) and file.is_file() else None

    def __getitem__(self, path: str) -> str:
        file = self._file(path)
        if file is not None:
            return file.read_text()
        return self.fallback[path]

    def __contains__(self, path: object) -> bool:
        return isinstance(path, str) and (self._file(path) is not None or path in self.fallback)

    def __iter__(self) -> Iterator[str]:
        return iter(self.fallback)

    def __len__(self) -> int:
        return len(self.fallback)


def answer(method: str, path: str, headers: dict[str, str], pages: Mapping[str, str]) -> tuple[int, str]:
    if method == "PUT" and path == TOKEN_PATH:
        return (200, TOKEN) if headers.get(TTL_HEADER, "").isdigit() else (400, "")
    if method != "GET":
        return 405, ""
    if headers.get(TOKEN_HEADER) != TOKEN:
        return 401, ""
    return (200, pages[path]) if path in pages else (404, "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--key", type=Path)
    ap.add_argument("--hostname")
    ap.add_argument("--pages", type=Path)
    ap.add_argument("--user-data", type=Path)
    ap.add_argument("--log", type=Path, required=True)
    args = ap.parse_args()
    fixed: dict[str, str] = {}
    if args.key is not None:
        fixed[META_PREFIX + "public-keys/0/openssh-key"] = args.key.read_text()
    if args.hostname is not None:
        fixed[META_PREFIX + "local-hostname"] = args.hostname
    if args.user_data is not None:
        fixed[USER_DATA_PATH] = args.user_data.read_text()
    pages: Mapping[str, str] = fixed if args.pages is None else PageDir(args.pages, fixed)

    first = sys.stdin.buffer.readline().decode("latin-1").split()
    if len(first) != 3:
        return 1
    headers = {}
    while line := sys.stdin.buffer.readline().decode("latin-1").strip():
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    status, body = answer(first[0], first[1], headers, pages)
    with args.log.open("a") as log:
        log.write(f"{first[0]} {first[1]} {status}\n")
    data = body.encode()
    head = f"HTTP/1.1 {status} Fixture\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n"
    sys.stdout.buffer.write(head.encode() + data)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
