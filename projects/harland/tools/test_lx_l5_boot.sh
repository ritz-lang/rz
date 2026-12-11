#!/bin/bash
# L5: file mmap and ld-musl. A dynamic busybox echo, then Alpine python
# printing 1 and failing, with EACCES, to map /l5-keep shared and writable
# through a read-only descriptor: the file still reads `keep`. Both are
# stock musl binaries. The interpreter and libraries come from Alpine
# packages unpacked into the image.
#
# l5init is init. Each guest's stdin is a pipe with no writer and its
# stdout is a pty. The transcript is the serial line.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_l5_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        ALPINE_ROOT=D  unpacked Alpine root with busybox and python3.14
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

. "$SCRIPT_DIR/accel.sh"
# KVM would pass -cpu host. This machine has no SVM.
# qemu64 has SSE2. lx is compiled for x86-64-v2, whose copy loops use
# SSE4.1. Without these flags that instruction shuts the guest down.
# qemu64 does not advertise RDRAND. The kernel's GetRandom answers only
# when the CPU has it, and python's startup asks for those bytes.
accel_tcg "the guest runs under SVM and this host CPU has none" "qemu64,+svm,+npt,+ssse3,+sse4.1,+sse4.2,+popcnt,+rdrand"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# ritz1 is the self-hosted compiler. ritz1_bootstrap only builds ritz1.
export COMPILER=ritz1
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
L5_ELF="$ROOT_DIR/projects/lx/build/debug/l5init.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L5_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l5_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_l5_boot.log"
fi
SAVED="$ROOT_DIR/projects/lx/guest/l5-serial.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -f "$LOG" ]; then
        cp "$LOG" "$SAVED" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

# Packages land in $WORK/alpine/root when ALPINE_ROOT is unset. A tree that
# still contains symlinks is copied, with each link replaced by the file.
if [ -n "${ALPINE_ROOT:-}" ] && [ -f "${ALPINE_ROOT}/bin/busybox" ] && [ -f "${ALPINE_ROOT}/usr/bin/python3.14" ]; then
    TREE="$ALPINE_ROOT"
else
    python3 - "$WORK/alpine" <<'PY' || { echo "FAIL: alpine fetch failed"; exit 1; }
import gzip
import os
import sys
import tarfile
import urllib.request

work = sys.argv[1]
mirror = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/main/x86_64/"
seeds = ["busybox", "musl", "python3"]
os.makedirs(work, exist_ok=True)
index_tar = os.path.join(work, "APKINDEX.tar.gz")
print("fetch APKINDEX", flush=True)
urllib.request.urlretrieve(mirror + "APKINDEX.tar.gz", index_tar)
with tarfile.open(index_tar, "r:gz") as tar:
    member = tar.extractfile("APKINDEX")
    if member is None:
        raise SystemExit("APKINDEX missing")
    raw = member.read()
if raw.startswith(b"\x1f\x8b"):
    raw = gzip.decompress(raw)
pkgs = []
cur = {}
for line in raw.decode("utf-8", "replace").split("\n"):
    if line == "":
        if cur.get("P"):
            pkgs.append(cur)
        cur = {}
        continue
    if len(line) > 2 and line[1] == ":":
        cur.setdefault(line[0], []).append(line[2:])
if cur.get("P"):
    pkgs.append(cur)
by_name = {p["P"][0]: p for p in pkgs}
by_so = {}
for p in pkgs:
    for item in p.get("p", []):
        for prov in item.split():
            base = prov.split("=", 1)[0]
            if base.startswith("so:"):
                by_so.setdefault(base, p["P"][0])
want = []
seen = set()

def add(name):
    name = name.split("=", 1)[0].split(">", 1)[0].split("<", 1)[0]
    if name.startswith("cmd:"):
        return
    if name.startswith("so:"):
        owner = by_so.get(name)
        if owner is None:
            raise SystemExit("no provider for " + name)
        name = owner
    if name in seen:
        return
    if name not in by_name:
        raise SystemExit("no package " + name)
    seen.add(name)
    want.append(name)
    for item in by_name[name].get("D", []):
        for dep in item.split():
            add(dep)

for seed in seeds:
    add(seed)
pkgs_dir = os.path.join(work, "pkgs")
root = os.path.join(work, "root")
os.makedirs(pkgs_dir, exist_ok=True)
os.makedirs(root, exist_ok=True)
for name in want:
    ver = by_name[name]["V"][0]
    fn = name + "-" + ver + ".apk"
    path = os.path.join(pkgs_dir, fn)
    if not os.path.exists(path):
        print("get", fn, flush=True)
        urllib.request.urlretrieve(mirror + fn, path)
    with tarfile.open(path, "r:gz") as tar:
        tar.extractall(root)
print("packages", len(want), flush=True)
PY
    TREE="$WORK/alpine/root"
fi

PACKED="$(python3 - "$TREE" "$WORK/flat" <<'PY'
import os
import shutil
import sys

src = sys.argv[1]
dest = sys.argv[2]

def under(root, path):
    root = os.path.abspath(root)
    path = os.path.abspath(path)
    return path == root or path.startswith(root + os.sep)

def has_link(root):
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            if os.path.islink(os.path.join(dirpath, name)):
                return True
    return False

def replace_links(root):
    for _pass in range(8):
        links = []
        for dirpath, dirnames, filenames in os.walk(root):
            for name in dirnames + filenames:
                path = os.path.join(dirpath, name)
                if os.path.islink(path):
                    links.append(path)
        if not links:
            return
        for link in links:
            raw = os.readlink(link)
            if os.path.isabs(raw):
                target = os.path.normpath(os.path.join(root, raw.lstrip("/")))
            else:
                target = os.path.normpath(os.path.join(os.path.dirname(link), raw))
            if not under(root, target):
                raise SystemExit("link escapes the tree: " + link)
            if not os.path.isfile(target) or os.path.islink(target):
                continue
            os.remove(link)
            with open(target, "rb") as inp, open(link, "wb") as out:
                out.write(inp.read())
            os.chmod(link, os.stat(target).st_mode & 0o777)
    if has_link(root):
        raise SystemExit("symlinks remain")

if has_link(src):
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest, symlinks=True)
    replace_links(dest)
    packed = dest
else:
    packed = src
busy = os.path.join(packed, "bin", "busybox")
interp = os.path.join(packed, "lib", "ld-musl-x86_64.so.1")
program = os.path.join(packed, "usr", "bin", "python3.14")
for path in (busy, interp, program):
    if not os.path.isfile(path) or os.path.islink(path):
        raise SystemExit("missing " + path)
for name in ("python", "python3", "python3.14"):
    path = os.path.join(packed, "usr", "bin", name)
    if os.path.isfile(path) and not os.path.islink(path):
        mode = os.stat(path).st_mode
        os.chmod(path, mode | 0o111)
print(packed)
PY
)" || { echo "FAIL: alpine tree not usable"; exit 1; }
TREE="$PACKED"
case "$TREE" in
    *:*) echo "FAIL: alpine root path contains a colon"; exit 1 ;;
esac
[ -f "$TREE/bin/busybox" ] || { echo "FAIL: no busybox"; exit 1; }
[ -f "$TREE/usr/bin/python3.14" ] || { echo "FAIL: no python3.14"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L5_ELF" "$BINDIR/l5init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
printf 'keep\n' > "$WORK/l5-keep"
cat > "$WORK/l5-mmap.py" <<'PY'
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
PY
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l5init \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --file "$WORK/l5-keep:/l5-keep" \
    --file "$WORK/l5-mmap.py:/l5-mmap.py" \
    --dir "$TREE:/" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: dynamic busybox and python (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    exit 1
fi

if [ ! -f "$LOG" ]; then
    echo "FAIL: no serial log"
    exit 1
fi

python3 - "$LOG" <<'PY'
import sys
log = open(sys.argv[1], "rb").read()
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
lines = []
for raw in log.split(b"\n"):
    if raw.endswith(b"\r"):
        raw = raw[:-1]
    lines.append(raw)
marks = [
    b"l5: start",
    b"l5-busybox",
    b"l5: busybox ok",
    b"1",
    b"l5-mmap eacces keep",
    b"l5: python ok",
]
pos = 0
for mark in marks:
    found = -1
    for i in range(pos, len(lines)):
        if lines[i] == mark:
            found = i
            break
    if found < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found + 1
if not fail:
    ok_at = log.find(b"l5: python ok")
    exit_at = -1 if ok_at < 0 else log.find(b"[exit] init exited with code 0", ok_at)
    if ok_at < 0 or exit_at < 0:
        print("FAIL: missing [exit] init exited with code 0")
        fail = True
if fail:
    sys.exit(1)
print("PASS: dynamic busybox, python print(1) and a refused writable map")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
