#!/usr/bin/env python3
"""Vendor CPython's Lib/ from a local tarball and keep it honest.

The offline half of vendoring: `tools/vendor_python.py` handles the network,
this tool handles a tarball that is already on disk. It verifies the tarball
against the pin, extracts only the pin's `lib_subdir` (CPython's `Lib/`), and
writes a sorted manifest of path, SHA-256 and size. `check` re-reads that
manifest and reports every difference, so a regenerated or hand-edited tree
fails instead of drifting.

    vendor_lib.py extract --tarball T --dest D --manifest M [--pin P]
                                   [--sha256 HEX] [--force]
    vendor_lib.py check --dest D --manifest M
    vendor_lib.py --check --dest D --manifest M     (the same mode)
    vendor_lib.py pin [--pin P] [--format version|sha256|lib_subdir|all]

The pin is a `key = "value"` file (default `vendor/cpython/PIN`); `version`,
`sha256` and `lib_subdir` are required. `--sha256` overrides the pin for a
tarball that is not the pinned release (the tests use it); without it the pin's
digest is mandatory, so a substituted tarball is refused.

The manifest is one tab-separated record per file, sorted by path:

    <sha256>\\t<size>\\t<path relative to D>

Every archive member is checked before anything is written: absolute names,
`..` components, links and special files abort with an `UnsafeArchiveError`.
The tool is a host-side build step, not part of the interpreter, and it is
run as `python3 -I` so nothing beside the standard library is importable.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PIN = ROOT / "vendor" / "cpython" / "PIN"
PIN_KEYS = ("version", "sha256", "lib_subdir")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
WINDOWS_ABSOLUTE_RE = re.compile(r"^[A-Za-z]:")


class VendorError(Exception):
    """Base class: the message is a complete explanation for the user."""


class PinError(VendorError):
    """The pin is malformed or the tarball does not match it."""


class UnsafeArchiveError(VendorError):
    """An archive member could write outside the destination."""


class ManifestError(VendorError):
    """The manifest is malformed."""


class DriftError(VendorError):
    """The tree no longer matches its manifest."""


def load_pin(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise PinError(f"pin not found: {path}")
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
    for key in PIN_KEYS:
        if key not in pin:
            raise PinError(f"{path}: missing `{key}`")
    if not VERSION_RE.match(pin["version"]):
        raise PinError(f"{path}: version {pin['version']!r} is not X.Y.Z")
    if not SHA256_RE.match(pin["sha256"]):
        raise PinError(f"{path}: sha256 is not 64 lowercase hex digits")
    subdir = PurePosixPath(pin["lib_subdir"])
    if (
        subdir.is_absolute()
        or WINDOWS_ABSOLUTE_RE.match(pin["lib_subdir"])
        or ".." in subdir.parts
        or not subdir.parts
    ):
        raise PinError(f"{path}: lib_subdir {pin['lib_subdir']!r} escapes the archive")
    return pin


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _member_path(member: tarfile.TarInfo) -> PurePosixPath:
    name = member.name
    if not name:
        raise UnsafeArchiveError("empty archive member name")
    if name.startswith("/") or WINDOWS_ABSOLUTE_RE.match(name):
        raise UnsafeArchiveError(f"absolute entry: {name!r}")
    path = PurePosixPath(name)
    if ".." in path.parts:
        raise UnsafeArchiveError(f"path traversal entry: {name!r}")
    return path


def _check_lib_member(member: tarfile.TarInfo) -> None:
    """Only regular files and directories can become vendored Lib/ content."""
    if member.issym() or member.islnk():
        raise UnsafeArchiveError(f"link entry: {member.name!r}")
    if not (member.isfile() or member.isdir()):
        raise UnsafeArchiveError(f"special file entry: {member.name!r}")


def _is_under(path: PurePosixPath, prefix: PurePosixPath) -> bool:
    return path.parts[: len(prefix.parts)] == prefix.parts


def _remove_tree(path: Path) -> None:
    resolved = path.resolve()
    for forbidden in (Path("/"), ROOT.resolve(), Path.home().resolve()):
        if resolved == forbidden:
            raise VendorError(f"refusing to replace {resolved}")
    shutil.rmtree(path)


def verify_tarball(path: Path, expected: str) -> None:
    if not SHA256_RE.match(expected):
        raise PinError(f"{expected!r} is not 64 lowercase hex digits")
    actual = sha256_file(path)
    if actual != expected:
        raise PinError(f"{path}: SHA-256 is {actual}, expected {expected}")


def extract(
    tarball: Path,
    dest: Path,
    manifest: Path,
    pin_path: Path,
    sha_override: str | None,
    force: bool,
) -> None:
    if not tarball.is_file():
        raise VendorError(f"tarball not found: {tarball}")
    pin = load_pin(pin_path)
    expected = sha_override or pin["sha256"]
    verify_tarball(tarball, expected)
    prefix = PurePosixPath(pin["lib_subdir"])

    if dest.exists() and not dest.is_dir():
        raise VendorError(f"destination is not a directory: {dest}")
    if dest.exists() and any(dest.iterdir()):
        if not force:
            raise VendorError(f"destination is not empty: {dest} (use --force)")
        _remove_tree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()

    extracted = 0
    try:
        with tarfile.open(tarball, "r:*") as tar:
            extracted = _extract_lib(tar, dest, dest_resolved, prefix)
    except tarfile.TarError as error:
        raise VendorError(f"{tarball}: not a readable tarball: {error}") from None

    if extracted == 0:
        raise PinError(f"{tarball}: no files under {str(prefix)!r}")
    entries = manifest_entries(dest)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        "".join(f"{sha}\t{size}\t{rel}\n" for rel, sha, size in entries),
        encoding="utf-8",
        newline="\n",
    )
    print(f"vendored {extracted} file(s) into {dest}")
    print(f"manifest {manifest}")


def _extract_lib(
    tar: tarfile.TarFile, dest: Path, dest_resolved: Path, prefix: PurePosixPath
) -> int:
    members = tar.getmembers()
    # Absolute and `..` names are refused archive-wide, so no member can even
    # be considered as something to write; only Lib/ content then has to be a
    # regular file or a directory.
    checked = [(member, _member_path(member)) for member in members]
    extracted = 0
    for member, path in checked:
        if not _is_under(path, prefix) or path == prefix:
            continue
        _check_lib_member(member)
        relative = PurePosixPath(*path.parts[len(prefix.parts):])
        target = dest.joinpath(*relative.parts)
        resolved = target.resolve()
        if resolved != dest_resolved and dest_resolved not in resolved.parents:
            raise UnsafeArchiveError(f"entry escapes destination: {member.name!r}")
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        source = tar.extractfile(member)
        if source is None:
            raise UnsafeArchiveError(f"unreadable entry: {member.name!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as out:
            shutil.copyfileobj(source, out)
        target.chmod(member.mode & 0o777)
        extracted += 1
    return extracted


def manifest_entries(root: Path) -> list[tuple[str, str, int]]:
    entries = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise VendorError(f"symlink in tree: {path}")
        if not path.is_file():
            continue
        entries.append((path.relative_to(root).as_posix(), sha256_file(path), path.stat().st_size))
    entries.sort(key=lambda entry: entry[0])
    return entries


def read_manifest(path: Path) -> dict[str, tuple[str, int]]:
    if not path.is_file():
        raise ManifestError(f"manifest not found: {path}")
    entries: dict[str, tuple[str, int]] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 3:
            raise ManifestError(f"{path}:{number}: expected sha256<TAB>size<TAB>path")
        sha, size_text, rel = parts
        if not SHA256_RE.match(sha):
            raise ManifestError(f"{path}:{number}: {sha!r} is not a SHA-256")
        try:
            size = int(size_text)
        except ValueError:
            raise ManifestError(f"{path}:{number}: {size_text!r} is not a size") from None
        if size < 0:
            raise ManifestError(f"{path}:{number}: negative size")
        relative = PurePosixPath(rel)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ManifestError(f"{path}:{number}: unsafe path {rel!r}")
        if rel in entries:
            raise ManifestError(f"{path}:{number}: duplicate path {rel!r}")
        entries[rel] = (sha, size)
    if not entries:
        raise ManifestError(f"{path}: manifest lists no files")
    return entries


def check(dest: Path, manifest: Path) -> None:
    expected = read_manifest(manifest)
    if not dest.is_dir():
        raise DriftError(f"destination missing: {dest}")
    drift: list[str] = []
    actual: set[str] = set()
    for path in dest.rglob("*"):
        if path.is_symlink():
            drift.append(f"unexpected symlink: {path.relative_to(dest).as_posix()}")
        elif path.is_file():
            actual.add(path.relative_to(dest).as_posix())
    for rel in sorted(expected):
        sha, size = expected[rel]
        path = dest / rel
        if not path.is_file():
            drift.append(f"missing: {rel}")
            continue
        found_size = path.stat().st_size
        if found_size != size:
            drift.append(f"size: {rel}: {found_size} != {size}")
        found_sha = sha256_file(path)
        if found_sha != sha:
            drift.append(f"sha256: {rel}: {found_sha} != {sha}")
    for rel in sorted(set(actual) - set(expected)):
        drift.append(f"unexpected: {rel}")
    if drift:
        raise DriftError(f"{manifest} does not match {dest}:\n" + "\n".join(drift))
    print(f"ok: {len(expected)} file(s) match {manifest}")


def command_pin(pin_path: Path, fmt: str) -> None:
    pin = load_pin(pin_path)
    if fmt == "all":
        for key in PIN_KEYS:
            print(f"{key} = {pin[key]}")
    else:
        print(pin[fmt])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vendor_lib.py", description=__doc__.splitlines()[0]
    )
    commands = parser.add_subparsers(dest="command", required=True)

    pin = commands.add_parser("pin", help="print fields of the pin")
    pin.add_argument("--pin", default=str(DEFAULT_PIN))
    pin.add_argument(
        "--format", default="all", choices=("version", "sha256", "lib_subdir", "all")
    )

    extract_parser = commands.add_parser("extract", help="unpack Lib/ and write a manifest")
    extract_parser.add_argument("--tarball", required=True)
    extract_parser.add_argument("--dest", required=True)
    extract_parser.add_argument("--manifest", required=True)
    extract_parser.add_argument("--pin", default=str(DEFAULT_PIN))
    extract_parser.add_argument("--sha256", default=None)
    extract_parser.add_argument("--force", action="store_true")

    check_parser = commands.add_parser("check", help="verify a tree against its manifest")
    check_parser.add_argument("--dest", required=True)
    check_parser.add_argument("--manifest", required=True)
    return parser


def main(argv: list[str]) -> int:
    # `--check` is the same mode as the `check` subcommand: the tool's contract
    # names it as a flag, while a subcommand reads better next to `extract`.
    if "--check" in argv:
        rest = [arg for arg in argv if arg != "--check"]
        argv = rest if rest[:1] == ["check"] else ["check", *rest]
    args = build_parser().parse_args(argv)
    try:
        if args.command == "pin":
            command_pin(Path(args.pin), args.format)
        elif args.command == "extract":
            extract(
                Path(args.tarball),
                Path(args.dest),
                Path(args.manifest),
                Path(args.pin),
                args.sha256,
                args.force,
            )
        else:
            check(Path(args.dest), Path(args.manifest))
    except DriftError as error:
        print(f"vendor_lib.py: DriftError: {error}", file=sys.stderr)
        return 1
    except VendorError as error:
        print(f"vendor_lib.py: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
