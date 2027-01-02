#!/usr/bin/env python3
"""indium_version.py - the Indium image's one version, and where it goes.

R-D1 (AGAST #6473): one SemVer for the whole image. Kernel, loader and init
carry the image's version, not their own.

  tagged commit           the tag: indium-v1.0.0 is `1.0.0`
  untagged commit         `<next>-dev+<sha12>`; <next> is the last
                          indium-v* tag's next patch, or 1.0.0 before any
  tracked edits           `.dirty` after the build metadata, which a tagged
                          commit then gains: `1.0.0+<sha12>.dirty`
  INDIUM_VERSION=<semver> overrides the above (tests, and a build with no
                          git, such as the builder image's)

BUILD_ID is the commit's sha12: the override's +<sha12> build metadata
when it has one, else git's HEAD. BUILD_TIME in os-release is the time of the
commit git has checked out, in unix seconds, left out with no git: `updated`
checks no package's dates against a time before it. Nothing here reads a
clock: one commit gives the same bytes.

  indium_version.py version [--root DIR]        the version
  indium_version.py os-release [--root DIR]     /etc/os-release
  indium_version.py motd [--root DIR]           /etc/motd
  indium_version.py kernel-line [--root DIR]    /sys/boot/version's text
  indium_version.py stamp-kernel IN OUT [--root DIR]
                                                copy harland.elf IN to OUT
                                                with its version slot filled

The kernel's slot (harland kernel/src/build_version.ritz) is a 128-byte
array named HARLAND_VERSION_SLOT, filled with 0xFF when built. Stamping
writes the kernel line's length in byte 0, the line after it and zeros to
the end; the kernel reads an unstamped slot as "unstamped". Stamping a copy
leaves the build's own harland.elf (and the cache behind it) untouched.

DIR defaults to the repository holding this file. Exit: 0 done; 1 no
version (no git and no INDIUM_VERSION, a malformed one, an ELF with no
slot); 2 usage. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

VERSION_ENV = "INDIUM_VERSION"
TAG_PREFIX = "indium-v"
FIRST_RELEASE = "1.0.0"
HOME_URL = "https://github.com/ritz-lang/rz"
SHA_LEN = 12

SLOT_SYMBOL = "HARLAND_VERSION_SLOT"
SLOT_SIZE = 128

# SemVer 2.0.0: core, optional pre-release, optional build metadata.
_IDENT = r"[0-9A-Za-z-]+"
SEMVER = re.compile(rf"(\d+)\.(\d+)\.(\d+)(?:-({_IDENT}(?:\.{_IDENT})*))?"
                    rf"(?:\+({_IDENT}(?:\.{_IDENT})*))?")
SHA12 = re.compile(r"[0-9a-f]{12}")


class VersionError(Exception):
    """No version can be given, or it cannot be put where it goes."""


@dataclass(frozen=True)
class Version:
    version: str        # the full SemVer: VERSION=, the kernel line, uname -r
    version_id: str     # its X.Y.Z core: os-release's VERSION_ID
    build_id: str       # the commit's sha12
    built: str | None = None    # when the commit was made, in unix seconds


def default_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args],
                           capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _parse(text: str) -> re.Match:
    m = SEMVER.fullmatch(text)
    if m is None:
        raise VersionError(f"{text!r} is not a SemVer version (X.Y.Z[-pre][+build])")
    return m


def _core(m: re.Match) -> str:
    return f"{m[1]}.{m[2]}.{m[3]}"


def _head(root: Path) -> str | None:
    head = _git(root, "rev-parse", "HEAD")
    return head[:SHA_LEN] if head else None


def _from_override(text: str, head: str | None, built: str | None) -> Version:
    m = _parse(text)
    meta = (m[5] or "").split(".")[0]
    build_id = meta if SHA12.fullmatch(meta) else head
    if not build_id:
        raise VersionError(f"{VERSION_ENV}={text}: no git to name the commit, and "
                           f"no +<sha12> build metadata")
    return Version(text, _core(m), build_id, built)


def _last_tag(root: Path) -> tuple[str, bool] | None:
    """The nearest indium-v* tag's version, and whether it is on HEAD."""
    described = _git(root, "describe", "--tags", "--long", "--match", f"{TAG_PREFIX}*")
    if not described:
        return None
    tag, distance, _sha = described.rsplit("-", 2)
    return tag.removeprefix(TAG_PREFIX), distance == "0"


def _dirty(root: Path) -> bool:
    return _git(root, "diff-index", "--quiet", "HEAD", "--") is None and \
        _git(root, "rev-parse", "HEAD") is not None


def compute(root: Path, env: dict | None = None) -> Version:
    """The image's version for the tree at `root`."""
    env = os.environ if env is None else env
    head = _head(root)
    built = _git(root, "log", "-1", "--format=%ct", "HEAD")
    override = env.get(VERSION_ENV)
    if override is not None:
        return _from_override(override, head, built)
    if head is None:
        raise VersionError(f"{root} is not a git checkout; set {VERSION_ENV}")
    dirty = ".dirty" if _dirty(root) else ""
    last = _last_tag(root)
    if last is not None and last[1]:
        m = _parse(last[0])
        version = f"{last[0]}+{head}{dirty}" if dirty else last[0]
        return Version(version, _core(m), head, built)
    if last is None:
        nxt = FIRST_RELEASE
    else:
        m = _parse(last[0])
        nxt = _core(m) if m[4] else f"{m[1]}.{m[2]}.{int(m[3]) + 1}"
    return Version(f"{nxt}-dev+{head}{dirty}", nxt, head, built)


# --- what the image carries ---------------------------------------------------


def os_release(v: Version) -> str:
    """/etc/os-release, os-release(5)."""
    return "".join(f"{k}={val}\n" for k, val in (
        ("NAME", '"Indium"'),
        ("ID", "indium"),
        ("VERSION_ID", v.version_id),
        ("VERSION", f'"{v.version}"'),
        ("PRETTY_NAME", f'"Indium {v.version}"'),
        ("BUILD_ID", v.build_id),
        ("HOME_URL", f'"{HOME_URL}"'),
        ("BUILD_TIME", v.built),
    ) if val is not None)


def motd(v: Version) -> str:
    return f"Welcome to Harland!\nIndium {v.version} ({v.build_id})\n"


def kernel_line(v: Version) -> str:
    """What the kernel's banner prints and /sys/boot/version serves."""
    return f"Harland {v.version} ({v.build_id})"


# --- the kernel stamp ---------------------------------------------------------


def slot_offset(elf: bytes) -> int:
    """The file offset of the kernel's version slot: its .symtab entry's
    value, placed through the section that holds it."""
    if elf[:4] != b"\x7fELF" or elf[4] != 2 or elf[5] != 1:
        raise VersionError(f"not a little-endian ELF64 file, so no {SLOT_SYMBOL}")
    shoff, = struct.unpack_from("<Q", elf, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", elf, 0x3A)
    sections = [struct.unpack_from("<IIQQQQIIQQ", elf, shoff + i * shentsize)
                for i in range(shnum)]
    for sh in sections:
        if sh[1] != 2:      # SHT_SYMTAB
            continue
        strtab = sections[sh[6]]
        for at in range(sh[4], sh[4] + sh[5], 24):
            name, _info, _other, shndx, value, size = struct.unpack_from("<IBBHQQ", elf, at)
            start = strtab[4] + name
            if elf[start:elf.index(b"\0", start)] != SLOT_SYMBOL.encode():
                continue
            if size != SLOT_SIZE or not 0 < shndx < len(sections):
                raise VersionError(f"{SLOT_SYMBOL} is {size} bytes in section {shndx}, "
                                   f"not {SLOT_SIZE} bytes of file data")
            home = sections[shndx]
            if home[1] == 8:    # SHT_NOBITS: .bss has no bytes to stamp
                raise VersionError(f"{SLOT_SYMBOL} is in .bss; it must be initialized")
            return home[4] + value - home[3]
    raise VersionError(f"no {SLOT_SYMBOL} symbol in the ELF's .symtab")


def stamp_kernel(src: Path, dest: Path, line: str) -> None:
    """Copy `src` to `dest` with the version slot holding `line`."""
    text = line.encode()
    if len(text) >= SLOT_SIZE:
        raise VersionError(f"{line!r} does not fit the {SLOT_SIZE}-byte slot")
    elf = bytearray(src.read_bytes())
    off = slot_offset(bytes(elf))
    elf[off:off + SLOT_SIZE] = bytes([len(text)]) + text + bytes(SLOT_SIZE - 1 - len(text))
    tmp = dest.with_name(dest.name + ".stamping")
    tmp.write_bytes(bytes(elf))
    tmp.chmod(src.stat().st_mode & 0o777)
    tmp.replace(dest)


# --- the command line ---------------------------------------------------------


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("version", "os-release", "motd", "kernel-line"):
        sub.add_parser(name).add_argument("--root", type=Path, default=default_root())
    p = sub.add_parser("stamp-kernel")
    p.add_argument("src", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--root", type=Path, default=default_root())
    args = parser.parse_args(argv)
    try:
        v = compute(args.root)
        if args.cmd == "version":
            print(v.version)
        elif args.cmd == "os-release":
            sys.stdout.write(os_release(v))
        elif args.cmd == "motd":
            sys.stdout.write(motd(v))
        elif args.cmd == "kernel-line":
            print(kernel_line(v))
        else:
            stamp_kernel(args.src, args.dest, kernel_line(v))
            print(f"stamped {args.dest}: {kernel_line(v)}")
    except (OSError, VersionError) as e:
        print(f"FAIL: indium_version: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
