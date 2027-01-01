#!/usr/bin/env python3
"""Pack files into a signed .rzpkg for a boot test, without building a project
(`rz package` packs a real one).

    make_rzpkg.py --name echo --version 2.0 --sequence 2 --keys DIR \\
        --file HOST:/bin/echo[:exec|:data] ... -o echo.rzpkg

DIR holds the development chain (pkgkeys.py dev-root); it is made there when
it is missing. The index has no build record, as nothing here was built.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import tarfile
import time
from pathlib import Path

import pkgkeys


def index_text(name: str, version: str, sequence: int, files: list[tuple[str, str, bytes]]) -> str:
    """The package index naming `files`, each (path, mode, bytes)."""
    paths = ", ".join(f'"{path}"' for path, _, _ in files)
    lines = [f'name = "{name}"', f'version = "{version}"', f"sequence = {sequence}", f"replaces = [{paths}]"]
    for path, mode, data in files:
        lines += ["", "[[file]]", f'path = "{path}"', f'sha256 = "{hashlib.sha256(data).hexdigest()}"',
                  f'mode = "{mode}"']
    return "\n".join(lines) + "\n"


def archive(signed: bytes, files: list[tuple[str, str, bytes]]) -> bytes:
    """The ustar archive: the signed index first, then each file."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in [("index.signed", signed)] + [(f"files{path}", data) for path, _, data in files]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def file_spec(text: str) -> tuple[str, str, bytes]:
    host, dest, *mode = text.split(":")
    return dest, mode[0] if mode else "exec", Path(host).read_bytes()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--sequence", required=True, type=int)
    parser.add_argument("--keys", required=True, type=Path)
    parser.add_argument("--file", required=True, action="append", type=file_spec, metavar="HOST:PATH[:MODE]")
    parser.add_argument("-o", "--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if not (args.keys / "root.pub").is_file():
        pkgkeys.make_dev_root(args.keys)
    signer = pkgkeys.open_signer(f"file:{args.keys / 'release.key'}")
    index = index_text(args.name, args.version, args.sequence, args.file).encode()
    signed = pkgkeys.sign_index((args.keys / "release.cert").read_bytes(), signer, index, int(time.time()))
    args.out.write_bytes(archive(signed, args.file))
    return 0


if __name__ == "__main__":
    sys.exit(main())
