#!/usr/bin/env python3
"""The files the lx boot suites need that are not checked in.

  lx_fixtures.py island BUSYBOX OUT.tar.gz   the rootfs islandinit unpacks:
                                             BUSYBOX, /bin/sh a link to it,
                                             and an /etc/os-release
  lx_fixtures.py hosted BUSYBOX TREE         the root suite lx's `hosted` runs:
                                             hosted Ritz tests built with
                                             ritz1, their reports from this
                                             host, and BUSYBOX
  lx_fixtures.py ubuntu TREE                 the root suite lx-alpine's `ubuntu` runs:
                                             of Ubuntu's image, pinned by
                                             digest, the Rust coreutils ls
                                             and cat, GNU cp, gnuls and
                                             gnucat, dash, what they load,
                                             and /suite/run
  lx_fixtures.py alpine TREE HELLO GDBPROG   into an unpacked Alpine tree:
                                             l5init's python script and the
                                             file it must not change, the
                                             package l6init installs (HELLO
                                             as /usr/bin/l6hello, built by
                                             the tree's own apk), the C
                                             file l8init compiles,
                                             /suite/strace, and /suite/gdb
                                             with the program it debugs
                                             (GDBPROG and GDBPROG.c)
"""

from __future__ import annotations

import io
import json
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import lx_hosted
import oci_registry_fixture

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


def alpine(tree: Path, hello: Path, gdbprog: Path) -> None:
    (tree / "l5-keep").write_text("keep\n")
    (tree / "l5-mmap.py").write_text(MMAP_PY)
    (tree / "src").mkdir(exist_ok=True)
    (tree / "src" / "hello.c").write_text(HELLO_C)
    (tree / "suite").mkdir(exist_ok=True)
    (tree / "suite" / "strace").write_text(STRACE_RUN)
    (tree / "suite" / "gdb").write_text(GDB_RUN)
    for program in (gdbprog, gdbprog.with_name("gdbprog-pie"), gdbprog.with_suffix(".c")):
        shutil.copy(program, tree / "suite" / program.name)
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


# Each a line `<run>-exit <status>` after its output, which suite_checks.py's
# lx-alpine/strace reads: a pipeline, an exit status, Docker's static CLI
# and terraform (Go programs: threads and their SIGURG preemption),
# untraced and under `strace -f`, then what strace saw. terraform is
# 130 MB, so its sha256 says the image's loader read it whole first, and
# CHECKPOINT_DISABLE keeps `version` off the network. The tree has busybox
# but not its applets' links, so each program is named by its path; suite
# lx-alpine runs this with /bin/busybox sh. A count of execve lines that is
# not the three Linux gives prints the trace it counted, and so do calls that
# read a clock, which Go makes through the vDSO.
STRACE_RUN = """\
bb=/bin/busybox
st="/usr/bin/strace -f -o"
$bb sh -c "$bb echo strace-hi | $bb wc -c"; echo "pipe-exit $?"
$st /tmp/pipe.trace $bb sh -c "$bb echo strace-hi | $bb wc -c"; echo "traced-pipe-exit $?"
$bb sh -c 'exit 3'; echo "three-exit $?"
$st /tmp/three.trace $bb sh -c 'exit 3'; echo "traced-three-exit $?"
/usr/bin/docker --version; echo "go-exit $?"
$st /tmp/go.trace /usr/bin/docker --version; echo "traced-go-exit $?"
$bb sha256sum /usr/bin/terraform
export CHECKPOINT_DISABLE=1
/usr/bin/terraform version; echo "tf-exit $?"
$st /tmp/tf.trace /usr/bin/terraform version; echo "traced-tf-exit $?"
execs=$($bb grep -c '^[0-9]* *execve(' /tmp/pipe.trace); echo "$execs"
[ "$execs" = 3 ] || $bb cat /tmp/pipe.trace
$bb grep -q '+++ exited with 0 +++' /tmp/pipe.trace && echo strace-saw-exit
$bb grep -q '+++ exited with 3 +++' /tmp/three.trace && echo strace-saw-three
clocks=$($bb cat /tmp/go.trace /tmp/tf.trace | $bb grep -cE 'clock_gettime|gettimeofday|getcpu')
echo "clock-calls $clocks"
[ "$clocks" = 0 ] || $bb grep -nE 'clock_gettime|gettimeofday|getcpu' /tmp/go.trace /tmp/tf.trace
echo strace-complete
"""


# Each a line `<run>-exit <status>` after its output, which suite_checks.py's
# lx-alpine/gdb reads: gdbprog (lx's guest/gdbprog.c) untraced, then Alpine's
# gdb breaking in it, stepping an instruction, setting a global and the
# return value, and running it to its exit with the status it set; then the
# same with gdbprog-pie, its static PIE build, which gdb must relocate.
# Without a shell in the tree, gdb starts the program itself.
_GDB_COMMANDS = (
    "/usr/bin/gdb -batch -nx -ex 'set startup-with-shell off' -ex 'break add' -ex run -ex bt \\\n"
    "    -ex stepi -ex 'p $pc' -ex 'set var counter = 40' -ex 'p counter' -ex finish \\\n"
    "    -ex 'set var $rax = 7' -ex continue")
GDB_RUN = f"""\
/suite/gdbprog; echo "prog-exit $?"
{_GDB_COMMANDS} /suite/gdbprog; echo "gdb-exit $?"
/suite/gdbprog-pie; echo "pie-prog-exit $?"
{_GDB_COMMANDS} /suite/gdbprog-pie; echo "pie-gdb-exit $?"
echo gdb-complete
"""


def _apk(tree: Path) -> Path:
    """apk in `tree`: Alpine moved it from /sbin to /usr/bin."""
    for name in ("sbin/apk", "usr/bin/apk"):
        if (tree / name).is_file():
            return tree / name
    raise SystemExit(f"{tree}: no apk")


# Ubuntu 26.04.1. Its ls and cat are uutils, one Rust multicall binary;
# cp is GNU's, and stats a source by path and by descriptor.
UBUNTU = "library/ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd"
_UBUNTU_LIBS = "usr/lib/x86_64-linux-gnu/"
# The names kept; a link's target is kept with it. A name ending in `/`
# keeps the directory's files.
UBUNTU_KEEP = (
    "bin", "lib", "lib64", "usr/lib64/ld-linux-x86-64.so.2",
    "etc/os-release", "usr/lib/os-release",
    "usr/bin/sh", "usr/bin/ls", "usr/bin/cat", "usr/bin/cp", "usr/bin/gnuls", "usr/bin/gnucat",
    "usr/share/coreutils/locales/ls/", "usr/share/coreutils/locales/cat/",
    "usr/share/coreutils/locales/uucore/",
    *(_UBUNTU_LIBS + lib for lib in (
        "ld-linux-x86-64.so.2", "libc.so.6", "libm.so.6", "libgcc_s.so.1", "libselinux.so.1",
        "libpcre2-8.so.0", "libsystemd.so.0", "libacl.so.1", "libattr.so.1")),
)
# Each a line `<program>-exit <status>` after its output, which
# suite_checks.py's lx/ubuntu reads.
UBUNTU_RUN = """\
ls /; echo "ls-exit $?"
ls -la /; echo "ls-la-exit $?"
cat /etc/os-release; echo "cat-exit $?"
cp /etc/os-release /tmp/ && gnucat /tmp/os-release; echo "cp-exit $?"
gnuls /usr/bin; echo "gnuls-exit $?"
echo ubuntu-complete
"""


def _kept(members: dict[str, tarfile.TarInfo]) -> set[str]:
    """UBUNTU_KEEP's names in `members`, with the target of every symbolic
    link that is not a directory. A hard link's data is read through it."""
    want = [name for name in members
            if any(name == keep or (keep.endswith("/") and name.startswith(keep))
                   for keep in UBUNTU_KEEP)]
    kept: set[str] = set()
    while want:
        name = want.pop()
        if name in kept:
            continue
        kept.add(name)
        info = members[name]
        if not info.issym():
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(name), info.linkname))
        if target in members and not members[target].isdir():
            want.append(target)
    missing = [keep for keep in UBUNTU_KEEP if keep.rstrip("/") not in kept
               and not any(name.startswith(keep) for name in kept)]
    if missing:
        raise SystemExit(f"{UBUNTU}: not in the image: {', '.join(missing)}")
    return kept


def _merged(layers: list[tarfile.TarFile]) -> dict[str, tuple[tarfile.TarFile, tarfile.TarInfo]]:
    """Each name the layers leave, bottom first, with the layer that holds
    it: a later layer's entry replaces an earlier one, and its whiteout
    (`.wh.NAME`) removes NAME and what is below it."""
    merged: dict[str, tuple[tarfile.TarFile, tarfile.TarInfo]] = {}
    for layer in layers:
        for info in layer.getmembers():
            name = info.name.removeprefix("./").rstrip("/")
            base = posixpath.basename(name)
            if base.startswith(".wh."):
                gone = posixpath.join(posixpath.dirname(name), base.removeprefix(".wh."))
                for old in [n for n in merged if n == gone or n.startswith(gone + "/")]:
                    del merged[old]
                continue
            merged[name] = (layer, info)
    return merged


def stage_layers(layers: list[tarfile.TarFile], tree: Path) -> None:
    """UBUNTU_KEEP from `layers` into `tree`: hard links to one file stay
    one file, and a link that leaves the tree is refused."""
    merged = _merged(layers)
    written: dict[str, Path] = {}
    for name in sorted(_kept({n: info for n, (_, info) in merged.items()})):
        layer, info = merged[name]
        dest = tree / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if info.issym():
            if info.linkname.startswith("/") or posixpath.normpath(
                    posixpath.join(posixpath.dirname(name), info.linkname)).startswith(".."):
                raise SystemExit(f"{UBUNTU}: {name} links out of the root")
            dest.symlink_to(info.linkname)
        elif info.islnk() and info.linkname in written:
            dest.hardlink_to(written[info.linkname])
        elif info.isfile() or info.islnk():
            written[info.linkname if info.islnk() else name] = dest
            source = layer.extractfile(info)
            if source is None:
                raise SystemExit(f"{UBUNTU}: {name} has no data")
            dest.write_bytes(source.read())
            dest.chmod(info.mode & 0o755)
        elif info.isdir():
            dest.mkdir(exist_ok=True)


def ubuntu(tree: Path) -> None:
    name, _, digest = oci_registry_fixture.split_image(UBUNTU)
    docs = oci_registry_fixture.image_docs(digest, oci_registry_fixture.DockerHub(name).blob)
    manifest = next(json.loads(body) for kind, body in docs.values()
                    if kind in oci_registry_fixture.MANIFEST_TYPES)
    layers = [tarfile.open(fileobj=io.BytesIO(docs[part["digest"]][1]))
              for part in manifest["layers"]]
    try:
        stage_layers(layers, tree)
    finally:
        for layer in layers:
            layer.close()
    (tree / "tmp").mkdir()
    (tree / "suite").mkdir()
    (tree / "suite/run").write_text(UBUNTU_RUN)


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "island":
        island(Path(argv[2]), Path(argv[3]))
        return 0
    if len(argv) == 4 and argv[1] == "hosted":
        lx_hosted.stage_gate(Path(argv[2]), Path(argv[3]))
        return 0
    if len(argv) == 3 and argv[1] == "ubuntu":
        ubuntu(Path(argv[2]))
        return 0
    if len(argv) == 5 and argv[1] == "alpine":
        alpine(Path(argv[2]), Path(argv[3]), Path(argv[4]))
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
