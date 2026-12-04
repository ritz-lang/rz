#!/usr/bin/env python3
"""Take the guest-built ritz1 out of a selfbuild boot's serial log (M1.6).

indium's selfbuild_check (projects/harland/tier1/src/selfbuild_check.ritz) builds
ritz1 on the Harland guest and writes, on COM1:

    [selfbuild] build ok in <ms> ms
    [selfbuild] elf <bytes> bytes sha256 <hex>
    [selfbuild] b64 <base64 of the next 3000 bytes>      one line per chunk
    [selfbuild] end <lines> lines in <ms> ms

Each b64 line is one console write and reaches the wire whole, but a kernel
log line can fall between two of them, and a kernel line that was still open
can leave text in front of one: the payload is whatever follows the marker.
The ELF is accepted only if every line arrived (the `end` count), the decoded
size is the guest's and its sha256 is the guest's.

    selfbuild_copyout.py LOG OUT     write the ELF to OUT, print the numbers

Exit: 0 written; 1 the log holds no complete, matching copy (the reason is
printed). Standard library only.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

B64 = "[selfbuild] b64 "
BUILD = re.compile(r"\[selfbuild\] build ok in (\d+) ms")
ELF = re.compile(r"\[selfbuild\] elf (\d+) bytes sha256 ([0-9a-f]{64})")
END = re.compile(r"\[selfbuild\] end (\d+) lines in (\d+) ms")


class CopyOutError(Exception):
    """The log holds no complete, verified copy of the ELF."""


@dataclass(frozen=True)
class CopyOut:
    elf: bytes
    sha256: str
    build_ms: int
    send_ms: int
    lines: int


def _one(pattern: re.Pattern[str], text: str, what: str) -> re.Match[str]:
    found = pattern.findall(text)
    if len(found) != 1:
        raise CopyOutError(f"expected one {what} line, found {len(found)}")
    return pattern.search(text)  # type: ignore[return-value]


def decode(log: bytes) -> CopyOut:
    """The ELF the guest sent in `log`, verified against its own size and
    sha256. Raises CopyOutError naming what is missing or wrong."""
    text = log.decode("ascii", errors="replace").replace("\r", "")
    build = _one(BUILD, text, "`build ok`")
    elf_line = _one(ELF, text, "`elf`")
    end = _one(END, text, "`end`")
    chunks = []
    for line in text.split("\n"):
        at = line.find(B64)
        if at >= 0:
            chunks.append(line[at + len(B64):])
    want_lines = int(end.group(1))
    if len(chunks) != want_lines:
        raise CopyOutError(f"{len(chunks)} b64 lines arrived, the guest sent {want_lines}")
    try:
        elf = b"".join(base64.b64decode(c, validate=True) for c in chunks)
    except binascii.Error as e:
        raise CopyOutError(f"a b64 line does not decode: {e}") from None
    want_size, want_sha = int(elf_line.group(1)), elf_line.group(2)
    if len(elf) != want_size:
        raise CopyOutError(f"decoded {len(elf)} bytes, the guest sent {want_size}")
    got_sha = hashlib.sha256(elf).hexdigest()
    if got_sha != want_sha:
        raise CopyOutError(f"decoded sha256 {got_sha}, the guest sent {want_sha}")
    return CopyOut(elf=elf, sha256=got_sha, build_ms=int(build.group(1)),
                   send_ms=int(end.group(2)), lines=want_lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: selfbuild_copyout.py LOG OUT", file=sys.stderr)
        return 1
    try:
        got = decode(Path(argv[0]).read_bytes())
    except (OSError, CopyOutError) as e:
        print(f"FAIL: copy-out: {e}")
        return 1
    Path(argv[1]).write_bytes(got.elf)
    print(f"selfbuild: guest build {got.build_ms} ms; copy-out {got.lines} lines in "
          f"{got.send_ms} ms; ritz1.harland {len(got.elf)} bytes sha256 {got.sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
