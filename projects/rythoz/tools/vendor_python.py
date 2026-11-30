#!/usr/bin/env python3
"""Fetch and verify the pinned CPython source, and find a matching binary.

The pin lives in one place, vendor/cpython/PIN:

    version      the release Rythoz emulates (3.15.2)
    url          its source tarball on python.org
    sha256       the tarball's digest, checked before anything is unpacked
    source_dir   the top directory inside the tarball
    lib_subdir   the pure-Python standard library, Lib/test included

Commands:

    pin [--format version|url|sha256|lib_subdir|all]
    fetch [--cache DIR] [--version V] [--sha256 HEX] [--lib-only] [--force]
    check [--cache DIR]
    interpreter [--cache DIR]
    build [--cache DIR] [--jobs N]

`fetch` caches `<cache>/Python-<version>.tgz` and unpacks the library to
`<cache>/cpython-<version>/Lib` (the default cache is $RYTHOZ_CACHE, else
~/.cache/rythoz/cpython). `check` re-verifies the cached tarball against the
pin. `interpreter` finds a python3 for that release: $RITZ_REF_CPYTHON first,
then the cache, then PATH only if its version matches. `build` compiles the
pinned source into the cache when no prebuilt binary is available.

`--version` overrides the pin for the reference-check runs; another version
needs its own `--sha256` (or a matching PIN). A tarball whose members would
escape the unpack directory is refused.

This is a host tool (a build-time step), not part of the interpreter.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN_FILE = ROOT / "vendor" / "cpython" / "PIN"


class PinError(Exception):
    """The pin is malformed or the download does not match it."""


def load_pin(path: Path = PIN_FILE) -> dict[str, str]:
    pin: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise PinError(f"{path}:{number}: expected `key = \"value\"`")
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) < 2 or value[0] != '"' or value[-1] != '"':
            raise PinError(f"{path}:{number}: value is not a quoted string")
        pin[key.strip()] = value[1:-1]
    for required in ("version", "url", "sha256", "source_dir", "lib_subdir", "test_subdir"):
        if required not in pin:
            raise PinError(f"{path}: missing `{required}`")
    digest = pin["sha256"]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise PinError(f"{path}: sha256 is not 64 lowercase hex digits")
    return pin


def cache_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("RYTHOZ_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "rythoz" / "cpython"


def tarball_path(cache: Path, version: str) -> Path:
    return cache / f"Python-{version}.tgz"


def lib_dir(cache: Path, version: str) -> Path:
    return cache / f"cpython-{version}" / "Lib"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "rythoz-vendor/1"})
    with urllib.request.urlopen(request) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    partial.replace(dest)


def verify_tarball(path: Path, expected: str) -> None:
    actual = sha256_of(path)
    if actual != expected:
        raise PinError(f"{path}: SHA-256 is {actual}, the pin says {expected}")


def safe_extract(tar: tarfile.TarFile, root: Path, prefix: str) -> None:
    """Extract members under `prefix` only, refusing anything outside `root`."""
    root_resolved = root.resolve()
    for member in tar.getmembers():
        target = (root / member.name).resolve()
        if root_resolved not in target.parents and target != root_resolved:
            raise PinError(f"{tar.name}: member {member.name!r} escapes {root}")
        if member.name == prefix or member.name.startswith(prefix + "/"):
            tar.extract(member, root, filter="data")


def extract_lib(path: Path, cache: Path, version: str, pin: dict[str, str], lib_only: bool) -> Path:
    # The layout inside the tarball is named after the release, whichever
    # version was asked for; only the pinned version's paths come from PIN.
    source_dir = f"Python-{version}"
    lib_prefix = f"{source_dir}/Lib"
    if version == pin["version"]:
        source_dir = pin["source_dir"]
        lib_prefix = pin["lib_subdir"]
    target = lib_dir(cache, version)
    if target.is_dir() and not lib_only:
        return target
    staging = cache / f"cpython-{version}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    with tarfile.open(path, "r:gz") as tar:
        safe_extract(tar, staging, lib_prefix)
    unpacked = staging / lib_prefix
    if not unpacked.is_dir():
        raise PinError(f"{path}: {lib_prefix} is not a directory")
    target = staging / "Lib"
    if unpacked != target:
        unpacked.rename(target)
    if not (target / "test").is_dir():
        raise PinError(f"{target}: the Lib/test tree is missing")
    return target


def command_pin(pin: dict[str, str], argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py pin")
    parser.add_argument("--format", default="all",
                        choices=("version", "url", "sha256", "lib_subdir", "all"))
    args = parser.parse_args(argv)
    if args.format == "all":
        for key in ("version", "url", "sha256", "lib_subdir"):
            print(f"{key} = {pin[key]}")
        return 0
    print(pin[args.format])
    return 0


def command_fetch(pin: dict[str, str], argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py fetch")
    parser.add_argument("--cache")
    parser.add_argument("--version", default=pin["version"])
    parser.add_argument("--sha256")
    parser.add_argument("--url")
    parser.add_argument("--lib-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.version == pin["version"]:
        expected = args.sha256 or pin["sha256"]
        url = args.url or pin["url"]
    else:
        if not args.sha256:
            parser.error("another --version needs its own --sha256 (and usually --url)")
        expected = args.sha256
        url = args.url or f"https://www.python.org/ftp/python/{args.version}/Python-{args.version}.tgz"
    cache = cache_root(args.cache)
    path = tarball_path(cache, args.version)
    if not path.exists() or args.force:
        download(url, path)
    verify_tarball(path, expected)
    target = extract_lib(path, cache, args.version, pin, args.lib_only)
    print(target)
    return 0


def command_check(pin: dict[str, str], argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py check")
    parser.add_argument("--cache")
    args = parser.parse_args(argv)
    cache = cache_root(args.cache)
    path = tarball_path(cache, pin["version"])
    if not path.exists():
        print(f"not cached: {path}", file=sys.stderr)
        return 1
    try:
        verify_tarball(path, pin["sha256"])
    except PinError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"ok {path}")
    return 0


def command_interpreter(pin: dict[str, str], argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py interpreter")
    parser.add_argument("--cache")
    args = parser.parse_args(argv)
    candidates: list[Path] = []
    override = os.environ.get("RITZ_REF_CPYTHON")
    if override:
        candidates.append(Path(override))
    cache = cache_root(args.cache)
    installed = cache / f"cpython-{pin['version']}" / "bin" / "python3"
    candidates.append(installed)
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    want = tuple(int(part) for part in pin["version"].split("."))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            out = subprocess.run(
                [str(candidate), "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                capture_output=True, text=True, timeout=20, check=True)
        except (OSError, subprocess.SubprocessError):
            continue
        if tuple(int(part) for part in out.stdout.strip().split(".")) == want:
            print(candidate)
            return 0
    print(f"no python3 {pin['version']} found (set RITZ_REF_CPYTHON or run `build`)",
          file=sys.stderr)
    return 1


def command_build(pin: dict[str, str], argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py build")
    parser.add_argument("--cache")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args(argv)
    cache = cache_root(args.cache)
    prefix = cache / f"cpython-{pin['version']}"
    if (prefix / "bin" / "python3").is_file():
        print(prefix / "bin" / "python3")
        return 0
    path = tarball_path(cache, pin["version"])
    if not path.exists():
        download(pin["url"], path)
    verify_tarball(path, pin["sha256"])
    source = cache / pin["source_dir"]
    if not source.is_dir():
        extract_lib(path, cache, pin["version"], pin, lib_only=True)
        with tarfile.open(path, "r:gz") as tar:
            safe_extract(tar, cache, pin["source_dir"])
    subprocess.run(["./configure", f"--prefix={prefix}"], cwd=source, check=True)
    subprocess.run(["make", f"-j{args.jobs}"], cwd=source, check=True)
    subprocess.run(["make", "install"], cwd=source, check=True)
    print(prefix / "bin" / "python3")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vendor_python.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("pin", "fetch", "check", "interpreter", "build"))
    known, rest = parser.parse_known_args(argv)
    try:
        pin = load_pin()
        handler = {
            "pin": command_pin,
            "fetch": command_fetch,
            "check": command_check,
            "interpreter": command_interpreter,
            "build": command_build,
        }[known.command]
        return handler(pin, rest)
    except PinError as error:
        print(f"vendor_python.py: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
