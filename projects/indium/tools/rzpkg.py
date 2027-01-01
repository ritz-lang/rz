"""rzpkg.py - read and write an `.rzpkg` (docs/PACKAGES.md section 2.1).

The package index first, then each file under `files/` at its install path,
sorted by path: a ustar archive with every time and owner 0. One set of
contents has one archive, byte for byte the one rz writes
(projects/rz/src/ustar.ritz), and `unpack` refuses every other spelling of
it. So a link, an extra member, a name no index lists or bytes after the end
need no rule of their own: the archive they are in is not the one its
contents pack to.

Standard library only.
"""

from __future__ import annotations

import io
import tarfile
from dataclasses import dataclass

UNSIGNED_INDEX = "index.toml"
SIGNED_INDEX = "index.signed"
FILES_DIR = "files"
SUFFIX = ".rzpkg"
MODES = {"exec": 0o755, "data": 0o644}
MODE_NAMES = {bits: name for name, bits in MODES.items()}


class PackageFormatError(Exception):
    """Bytes that are not an `.rzpkg`."""


@dataclass(frozen=True)
class File:
    path: str           # its install path, "/bin/steven"
    mode: str           # a key of MODES
    data: bytes


@dataclass(frozen=True)
class Package:
    index_name: str     # UNSIGNED_INDEX or SIGNED_INDEX
    index: bytes        # the index's text, or its signed envelope
    files: tuple[File, ...]


def _member(name: str, mode: int, data: bytes) -> bytes:
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), mode
    header = info.tobuf(tarfile.USTAR_FORMAT, "ascii", "strict")
    return header + data + bytes(-len(data) % tarfile.BLOCKSIZE)


def pack(package: Package) -> bytes:
    """The archive of `package`."""
    parts = [_member(package.index_name, MODES["data"], package.index)]
    parts += [_member(FILES_DIR + f.path, MODES[f.mode], f.data)
              for f in sorted(package.files, key=lambda f: f.path)]
    return b"".join(parts) + bytes(2 * tarfile.BLOCKSIZE)


def unpack(data: bytes) -> Package:
    """The package in `data`, or PackageFormatError."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            members = [(m, tar.extractfile(m).read() if m.isreg() else None) for m in tar]
    except (tarfile.TarError, OSError, ValueError) as err:
        raise PackageFormatError(f"not a tar archive: {err}") from None
    if not members or members[0][0].name not in (UNSIGNED_INDEX, SIGNED_INDEX):
        raise PackageFormatError("its first member is no package index")
    files: dict[str, File] = {}
    for info, content in members[1:]:
        if content is None:
            raise PackageFormatError(f"{info.name!r} is not a regular file")
        if not info.name.startswith(f"{FILES_DIR}/"):
            raise PackageFormatError(f"{info.name!r} is not under {FILES_DIR}/")
        if info.mode not in MODE_NAMES:
            raise PackageFormatError(f"{info.name!r} has mode {info.mode:o}")
        path = info.name[len(FILES_DIR):]
        files[path] = File(path, MODE_NAMES[info.mode], content)
    index_info, index = members[0]
    if index is None:
        raise PackageFormatError("its index is not a regular file")
    package = Package(index_info.name, index, tuple(files.values()))
    try:
        canonical = pack(package)
    except ValueError as err:       # a name ustar or ASCII can't spell
        raise PackageFormatError(str(err)) from None
    if canonical != data:
        raise PackageFormatError("not the archive its contents pack to")
    return package
