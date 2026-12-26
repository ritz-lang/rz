#!/usr/bin/env python3
"""The files the lx boot suites need that are not checked in.

  lx_fixtures.py island BUSYBOX OUT.tar.gz   the rootfs islandinit unpacks:
                                             BUSYBOX, /bin/sh a link to it,
                                             and an /etc/os-release
  lx_fixtures.py hosted BUSYBOX TREE         the root suite lx's `hosted` runs:
                                             hosted Ritz tests built with
                                             ritz1, their reports from this
                                             host, and BUSYBOX
  lx_fixtures.py alpine TREE HELLO           into an unpacked Alpine tree:
                                             l5init's python script and the
                                             file it must not change, the
                                             package l6init installs (HELLO
                                             as /usr/bin/l6hello, built by
                                             the tree's own apk) and the C
                                             file l8init compiles
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import lx_hosted

OS_RELEASE = b'NAME="Alpine Linux"\nID=alpine\nPRETTY_NAME="island rootfs"\n'

MMAP_PY = """\
print(1)
import mmap, os
fd = os.open('/l5-keep', os.O_RDONLY)
try:
    m = mmap.mmap(fd, 0, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    m[0:4] = b'GONE'
    m.flush()
    got = 'mapped'
except PermissionError:
    got = 'eacces'
print('l5-mmap', got, open('/l5-keep').read().strip())
"""

HELLO_C = '#include <stdio.h>\nint main(void){puts("l8-hello");return 0;}\n'


def _entry(name: str, kind: bytes = tarfile.REGTYPE, mode: int = 0o755) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.mode = mode
    return info


def island(busybox: Path, out: Path) -> None:
    with tarfile.open(out, "w:gz", format=tarfile.USTAR_FORMAT) as tar:
        for d in ("bin", "etc"):
            tar.addfile(_entry(d, tarfile.DIRTYPE))
        tar.add(busybox, arcname="bin/busybox")
        link = _entry("bin/sh", tarfile.SYMTYPE)
        link.linkname = "busybox"
        tar.addfile(link)
        text = _entry("etc/os-release", mode=0o644)
        text.size = len(OS_RELEASE)
        tar.addfile(text, io.BytesIO(OS_RELEASE))


def alpine(tree: Path, hello: Path) -> None:
    (tree / "l5-keep").write_text("keep\n")
    (tree / "l5-mmap.py").write_text(MMAP_PY)
    (tree / "src").mkdir(exist_ok=True)
    (tree / "src" / "hello.c").write_text(HELLO_C)
    (tree / "repo").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        program = Path(tmp) / "usr" / "bin" / "l6hello"
        program.parent.mkdir(parents=True)
        shutil.copy(hello, program)
        program.chmod(0o755)
        info = {"name": "l6hello", "version": "1.0.0-r0", "description": "hello",
                "arch": "x86_64", "license": "MIT", "url": "https://example.invalid"}
        subprocess.run(
            [tree / "lib" / "ld-musl-x86_64.so.1", "--library-path",
             f"{tree}/lib:{tree}/usr/lib", _apk(tree), "mkpkg", "--files", tmp,
             *(word for k, v in info.items() for word in ("--info", f"{k}:{v}")),
             "--output", tree / "repo" / "l6hello-1.0.0-r0.apk"],
            check=True)


def _apk(tree: Path) -> Path:
    """apk in `tree`: Alpine moved it from /sbin to /usr/bin."""
    for name in ("sbin/apk", "usr/bin/apk"):
        if (tree / name).is_file():
            return tree / name
    raise SystemExit(f"{tree}: no apk")


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "island":
        island(Path(argv[2]), Path(argv[3]))
        return 0
    if len(argv) == 4 and argv[1] == "hosted":
        lx_hosted.stage_gate(Path(argv[2]), Path(argv[3]))
        return 0
    if len(argv) == 4 and argv[1] == "alpine":
        alpine(Path(argv[2]), Path(argv[3]))
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
