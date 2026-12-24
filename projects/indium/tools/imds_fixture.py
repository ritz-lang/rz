#!/usr/bin/env python3
"""One connection of an EC2 instance metadata service, on stdin and stdout,
as QEMU's `guestfwd=...-cmd:` runs it (test_setup_boot.sh).

    imds_fixture.py --key PUBKEY_FILE --hostname NAME --log FILE

IMDSv2 only, as Indium's AMI asks for: a PUT of /latest/api/token with a TTL
header gives a token, and a GET without that token is refused with 401. Each
request's method, path and answered status go to FILE, one line each.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

TOKEN = "AQAEAfixtureToken=="
TOKEN_PATH = "/latest/api/token"
TTL_HEADER = "x-aws-ec2-metadata-token-ttl-seconds"
TOKEN_HEADER = "x-aws-ec2-metadata-token"


def answer(method: str, path: str, headers: dict[str, str], pages: dict[str, str]) -> tuple[int, str]:
    if method == "PUT" and path == TOKEN_PATH:
        return (200, TOKEN) if headers.get(TTL_HEADER, "").isdigit() else (400, "")
    if method != "GET":
        return 405, ""
    if headers.get(TOKEN_HEADER) != TOKEN:
        return 401, ""
    return (200, pages[path]) if path in pages else (404, "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--key", type=Path, required=True)
    ap.add_argument("--hostname", required=True)
    ap.add_argument("--log", type=Path, required=True)
    args = ap.parse_args()
    pages = {"/latest/meta-data/public-keys/0/openssh-key": args.key.read_text(),
             "/latest/meta-data/local-hostname": args.hostname}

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
