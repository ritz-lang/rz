#!/bin/bash
# L6: stock musl apk installs one unsigned package, then that program runs.
# The package is a static hello built on the host. apk and its libraries
# are Alpine's, unpacked into the image. The namespace has no symlinks, so
# the package contains only regular files.
#
# l6init is init. Each guest's stdin is a pipe with no writer and its
# stdout is a pty. The transcript is the serial line.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_l6_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        ALPINE_ROOT=D  unpacked Alpine root with sbin/apk and its libraries
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"
export RITZ_RLLVM="${RITZ_RLLVM:-$ROOT_DIR/projects/ritz/build/producers/6d09671a75b8/rllvm}"
export RITZ_RAZM="${RITZ_RAZM:-$ROOT_DIR/projects/ritz/build/producers/6d09671a75b8/razm}"
export RITZ_RLD="${RITZ_RLD:-$ROOT_DIR/projects/rld/build/debug/rld}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
command -v musl-gcc >/dev/null || setup_error "musl-gcc not found"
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
# qemu64 does not advertise RDRAND. libcrypto's startup asks GetRandom,
# and the kernel answers only when the CPU has it.
accel_tcg "svm" "qemu64,+svm,+npt,+ssse3,+sse4.1,+sse4.2,+popcnt,+rdrand"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# ritz1 is the self-hosted compiler. ritz1_bootstrap only builds ritz1.
export COMPILER=ritz1
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
L6_ELF="$ROOT_DIR/projects/lx/build/debug/l6init.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L6_ELF" "$RITZ_RLD"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l6_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_l6_boot.log"
fi
SAVED="$ROOT_DIR/projects/lx/guest/l6-serial.log"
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

# Packages land in $WORK/alpine/root when ALPINE_ROOT is unset or has no apk.
if [ -n "${ALPINE_ROOT:-}" ] && [ -f "${ALPINE_ROOT}/sbin/apk" ] && [ -f "${ALPINE_ROOT}/lib/ld-musl-x86_64.so.1" ]; then
    TREE="$ALPINE_ROOT"
else
    python3 - "$WORK/alpine" <<'PY' || { echo "FAIL: alpine fetch failed"; exit 1; }
import gzip
import io
import os
import shutil
import sys
import tarfile
import urllib.request
import zlib

work = sys.argv[1]
mirror = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/main/x86_64/"
seeds = ["apk-tools", "musl", "zlib"]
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

def split_gz(data):
    rest = data
    out = []
    while rest[:2] == b"\x1f\x8b":
        dec = zlib.decompressobj(31)
        payload = dec.decompress(rest) + dec.flush()
        rest = dec.unused_data
        out.append(payload)
    return out

def safe_name(name):
    name = name.lstrip("./")
    parts = name.split("/")
    if not name or name.startswith("/") or ".." in parts:
        return None
    if "PaxHeaders" in parts:
        return None
    return name

for name in want:
    if name == "ca-certificates-bundle":
        continue
    ver = by_name[name]["V"][0]
    fn = name + "-" + ver + ".apk"
    path = os.path.join(pkgs_dir, fn)
    if not os.path.exists(path):
        print("get", fn, flush=True)
        urllib.request.urlretrieve(mirror + fn, path)
    data = open(path, "rb").read()
    for payload in split_gz(data):
        tf = tarfile.open(fileobj=io.BytesIO(payload), mode="r:")
        names = tf.getnames()
        if any(".SIGN." in n or n.endswith(".rsa.pub") for n in names):
            continue
        if all(safe_name(n) in (None, ".PKGINFO") for n in names):
            continue
        for member in tf.getmembers():
            rel = safe_name(member.name)
            if rel is None:
                continue
            dest = os.path.join(root, rel)
            if member.isdir():
                os.makedirs(dest, exist_ok=True)
            elif member.isreg():
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with open(dest, "wb") as out:
                    out.write(src.read())
                os.chmod(dest, member.mode & 0o777)
            elif member.issym() or member.islnk():
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.lexists(dest):
                    os.remove(dest)
                os.symlink(member.linkname, dest)
print("packages", len(want), flush=True)
PY
    TREE="$WORK/alpine/root"
fi

PACKED="$(python3 - "$TREE" "$WORK/flat" "$WORK/pkg" <<'PY'
import os
import shutil
import subprocess
import sys

src = sys.argv[1]
dest = sys.argv[2]
pkg_dir = sys.argv[3]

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
        progressed = False
        for link in links:
            raw = os.readlink(link)
            if os.path.isabs(raw):
                target = os.path.normpath(os.path.join(root, raw.lstrip("/")))
            else:
                target = os.path.normpath(os.path.join(os.path.dirname(link), raw))
            if not under(root, target) or not os.path.isfile(target) or os.path.islink(target):
                continue
            os.remove(link)
            shutil.copyfile(target, link)
            os.chmod(link, os.stat(target).st_mode & 0o777)
            progressed = True
        if not progressed:
            break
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

apk = os.path.join(packed, "sbin", "apk")
ld = os.path.join(packed, "lib", "ld-musl-x86_64.so.1")
for path in (apk, ld):
    if not os.path.isfile(path) or os.path.islink(path):
        raise SystemExit("missing " + path)

os.makedirs(pkg_dir, exist_ok=True)
hello_c = os.path.join(pkg_dir, "hello.c")
with open(hello_c, "w") as out:
    out.write('#include <stdio.h>\nint main(void){puts("l6-hello");return 0;}\n')
hello = os.path.join(pkg_dir, "l6hello")
subprocess.check_call(["musl-gcc", "-static", "-Os", "-o", hello, hello_c])
files = os.path.join(pkg_dir, "files")
os.makedirs(os.path.join(files, "usr", "bin"), exist_ok=True)
shutil.copy(hello, os.path.join(files, "usr", "bin", "l6hello"))
os.chmod(os.path.join(files, "usr", "bin", "l6hello"), 0o755)
out_apk = os.path.join(packed, "repo", "l6hello-1.0.0-r0.apk")
os.makedirs(os.path.dirname(out_apk), exist_ok=True)
lib = os.path.join(packed, "lib") + ":" + os.path.join(packed, "usr", "lib")
cmd = [
    ld, "--library-path", lib, apk, "mkpkg",
    "--files", files,
    "--info", "name:l6hello",
    "--info", "version:1.0.0-r0",
    "--info", "description:hello",
    "--info", "arch:x86_64",
    "--info", "license:MIT",
    "--info", "url:https://example.invalid",
    "--output", out_apk,
]
subprocess.check_call(cmd)
if not os.path.isfile(out_apk):
    raise SystemExit("package was not written")
print(packed)
PY
)" || { echo "FAIL: alpine tree not usable"; exit 1; }
TREE="$PACKED"
case "$TREE" in
    *:*) echo "FAIL: alpine root path contains a colon"; exit 1 ;;
esac
[ -f "$TREE/sbin/apk" ] || { echo "FAIL: no apk"; exit 1; }
[ -f "$TREE/repo/l6hello-1.0.0-r0.apk" ] || { echo "FAIL: no package"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L6_ELF" "$BINDIR/l6init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l6init \
    --file "$LXK_ELF:/bin/lxk.elf" \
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

echo "--- boot: apk installs l6hello (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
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
    b"l6: start",
    b"(1/1) Installing l6hello (1.0.0-r0)",
    b"l6: apk ok",
    b"l6-hello",
    b"l6: hello ok",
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
    ok_at = log.find(b"l6: hello ok")
    exit_at = -1 if ok_at < 0 else log.find(b"[exit] init exited with code 0", ok_at)
    if ok_at < 0 or exit_at < 0:
        print("FAIL: missing [exit] init exited with code 0")
        fail = True
if fail:
    sys.exit(1)
print("PASS: apk installed l6hello and it printed l6-hello")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
