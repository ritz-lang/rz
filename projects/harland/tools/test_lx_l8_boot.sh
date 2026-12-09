#!/bin/bash
# L8 compiler slice: Alpine's musl tcc compiles one C file inside the guest,
# then that static program runs. gcc's cc1 is larger than the guest's one
# exec image, and tcc writes the ELF itself. The namespace has no symlinks,
# so the image contains only regular files. hello.c is the only source; the
# binary is not in the image until tcc writes it.
#
# l8init is init. Each guest's stdin is a pipe with no writer and its
# stdout is a pty. The transcript is the serial line.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_l8_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        ALPINE_ROOT=D  unpacked Alpine root with usr/bin/tcc and musl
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
L8_ELF="$ROOT_DIR/projects/lx/build/debug/l8init.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L8_ELF" "$RITZ_RLD"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l8_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_l8_boot.log"
fi
SAVED="$ROOT_DIR/projects/lx/guest/l8-serial.log"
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

# Packages land in $WORK/alpine/root when ALPINE_ROOT is unset or has no tcc.
if [ -n "${ALPINE_ROOT:-}" ] && [ -f "${ALPINE_ROOT}/usr/bin/tcc" ] && [ -f "${ALPINE_ROOT}/lib/ld-musl-x86_64.so.1" ] && [ -f "${ALPINE_ROOT}/usr/lib/libc.a" ]; then
    TREE="$ALPINE_ROOT"
else
    python3 - "$WORK/alpine" <<'PY' || { echo "FAIL: alpine fetch failed"; exit 1; }
import gzip
import io
import os
import sys
import tarfile
import urllib.request
import zlib

work = sys.argv[1]
mirrors = {
    "main": "https://dl-cdn.alpinelinux.org/alpine/latest-stable/main/x86_64/",
    "community": "https://dl-cdn.alpinelinux.org/alpine/latest-stable/community/x86_64/",
}
seeds = ["tcc", "musl", "musl-dev"]
os.makedirs(work, exist_ok=True)

def load_index(repo):
    mirror = mirrors[repo]
    index_tar = os.path.join(work, "APKINDEX-" + repo + ".tar.gz")
    print("fetch APKINDEX", repo, flush=True)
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
    return pkgs

by_name = {}
by_so = {}
origin = {}
for repo in ("main", "community"):
    for p in load_index(repo):
        name = p["P"][0]
        if name in by_name:
            continue
        by_name[name] = p
        origin[name] = mirrors[repo]
        for item in p.get("p", []):
            for prov in item.split():
                base = prov.split("=", 1)[0]
                if base.startswith("so:"):
                    by_so.setdefault(base, name)

want = []
seen = set()

def add(name):
    name = name.split("=", 1)[0].split(">", 1)[0].split("<", 1)[0]
    if name.startswith("!") or name.startswith("cmd:"):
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
        urllib.request.urlretrieve(origin[name] + fn, path)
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

hello_c = os.path.join(packed, "src", "hello.c")
os.makedirs(os.path.dirname(hello_c), exist_ok=True)
with open(hello_c, "w") as out:
    out.write('#include <stdio.h>\nint main(void){puts("l8-hello");return 0;}\n')
os.makedirs(os.path.join(packed, "tmp"), exist_ok=True)
built = os.path.join(packed, "tmp", "l8hello")
if os.path.exists(built):
    raise SystemExit("the image already contains the program tcc must write")

need = [
    "usr/bin/tcc",
    "lib/ld-musl-x86_64.so.1",
    "usr/lib/libtcc.so",
    "usr/lib/libc.a",
    "usr/lib/crt1.o",
    "usr/lib/crti.o",
    "usr/lib/crtn.o",
    "usr/lib/tcc/libtcc1.a",
    "usr/include/stdio.h",
    "src/hello.c",
]
for rel in need:
    path = os.path.join(packed, rel)
    if not os.path.isfile(path) or os.path.islink(path):
        raise SystemExit("missing " + rel)
tcc_size = os.path.getsize(os.path.join(packed, "usr/bin/tcc"))
if tcc_size > 2 * 1024 * 1024:
    raise SystemExit("tcc is larger than the guest exec window")
print(packed)
PY
)" || { echo "FAIL: alpine tree not usable"; exit 1; }
TREE="$PACKED"
case "$TREE" in
    *:*) echo "FAIL: alpine root path contains a colon"; exit 1 ;;
esac
[ -f "$TREE/usr/bin/tcc" ] || { echo "FAIL: no tcc"; exit 1; }
[ -f "$TREE/src/hello.c" ] || { echo "FAIL: no source"; exit 1; }
[ ! -e "$TREE/tmp/l8hello" ] || { echo "FAIL: program was packed before the guest compiled it"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L8_ELF" "$BINDIR/l8init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l8init \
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

echo "--- boot: tcc compiles l8hello (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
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
    b"l8: start",
    b"l8: tcc ok",
    b"l8-hello",
    b"l8: hello ok",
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
    ok_at = log.find(b"l8: hello ok")
    exit_at = -1 if ok_at < 0 else log.find(b"[exit] init exited with code 0", ok_at)
    if ok_at < 0 or exit_at < 0:
        print("FAIL: missing [exit] init exited with code 0")
        fail = True
if fail:
    sys.exit(1)
print("PASS: tcc compiled l8hello under lx and it printed l8-hello")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
