#!/bin/bash
# `linux`: Alpine from a terminal, with packages from the network, kept
# across a reboot. linuxinit is init and drives /bin/linux from
# /home/harland the way a user would. Boot 1 (`-- stage=install`):
#
#   linux uname -a                 the first run makes the Alpine root
#   linux sh -c 'echo hi > ~/x'    then ~/x is read natively, on the host
#   linux                          an interactive ash: ls, uname -m, a key
#                                  typed with the terminal raw and left
#                                  unread across a write to ~/raw, a busy
#                                  loop and then a sleep that Ctrl-C ends
#                                  (status 130), exit
#   linux on a 40x132 terminal     `stty size` says so; a job gets one
#                                  SIGWINCH and `50 160` when the
#                                  terminal grows; a line wider than the
#                                  window shows every letter on prism's
#                                  screen
#   linux sh -c RA_READER          a guest reads two files ahead, the
#                                  host rewrites one and a second guest
#                                  the other, and it reads the new bytes
#   linux id ada                   the last account of the image's authd
#                                  store, over 2048 bytes long, by its id
#   linux --root sh -c 'echo ... > /etc/apk/repositories'
#   linux --root apk update        refused: the mirror's CA is unknown
#   linux --root sh -c 'cat ... >> /etc/ssl/cert.pem'
#   linux --root apk add --no-progress tree   fetched over HTTPS from
#                                  tools/alpine_mirror.py, verified
#   linux tree /etc/apk            the package runs
#   rzsh, with ~/.rzshrc putting Alpine's bins on PATH: a native echo
#     piped into Linux `wc -w > wc.out`, `sh -c 'exit 7'` and a Ctrl-C'd
#     `sleep 30` in `$?`
#
# Boot 2 (`-- stage=persisted`) boots the same /home disk and runs
# `linux tree /etc/apk` again: the root is not made again and the mirror
# serves no package.
#
# Boot 3 (`-- stage=net`), the same disk again: lx/guest/nettest, as root, checks
# /proc/net/dev, the interface ioctls and AF_INET6 servers, and sends an
# echo to the gateway from each kind of ICMP socket; `linux ip addr` and
# `linux ifconfig` show eth0 on netd's lx0 bridge, and `linux ping -c 3`
# reaches the gateway and QEMU's router past the NIC; `nc -l` on 127.0.0.1
# serves a client in the same guest, again after it exits and after one is
# killed; then `linux --root apk add
# git curl` (the mirror serves them and what they need). `curl`, `wget` and `git` refuse
# tools/lx_net_fixture.py's server on 127.0.0.1:UNTRUSTED_PORT, whose
# certificate comes from a CA the guest does not have; then `curl` and `wget`
# fetch a file over HTTPS from its server on 127.0.0.1:FIXTURE_PORT and
# `git clone` copies a C project. make builds it with tcc and ar,
# Python checks its output, then `nc -l`
# in the guest, started by `linux -p`, serves one connection,
# which the fixture makes through QEMU's hostfwd of 127.0.0.1:SERVE_PORT.
# The kernel's `place-ap` word homes every user spawn of that boot on an
# AP. Each boot has three CPUs, so under svm lx's vCPUs run from runners
# off lx's home, the APs before the BSP (vm/runner.ritz runner_cpu), where
# the kicks and, on netd's AP, the NIC's vectors land; the log has to show
# a guest entering on an AP (each boot's `log-vcpus` word logs the entries).
#
# /home persists on a fresh qcow2, the machine's second virtio-blk disk; the ESP is its first. The
# NIC is a virtio-net behind the IOMMU, so the kernel hands it to /bin/netd,
# on QEMU's user network: the guest reaches the mirror, which listens on
# the host's 127.0.0.1:MIRROR_PORT, at 10.0.2.2. The ports are free ones
# picked per run and handed to linuxinit as init's `mirror=`,
# `fixture=` and `untrusted=` words, so two runs on one host do not collide. The mirror serves the real signed index of the minirootfs's release
# and the package's .apk, both cached under ~/.cache/ritz/alpine.
#
# The image carries Alpine's minirootfs where an Indium image does, and an
# account store made by authd's host adduser, which the gate builds with
# every other package before its boots. Every
# pty transcript is copied to the serial line.
#
# `svm` (the default) runs harland's SVM backend on TCG's HARLAND_SVM_CPU
# (accel.sh), since a KVM host CPU here has no SVM. `vmx` runs its VMX
# backend under KVM with the host CPU, and skips without KVM or VMX. The
# tier-1 list does not name this boot.
#
# Boot 4 (`-- stage=storm`), the same disk on four CPUs: lx's runners are
# then two APs, so its vCPUs run at once (under TCG, vm/runner.ritz
# RunnerHost keeps runners off the BSP). `linux sh -c` runs /bin/true 200 times, and
# each vfork child moves to the other vCPU at its exec while the shell
# waits; the log has to show vCPUs entering on two APs and none on the BSP.
#
# Boot 5 (`-- stage=serve`) needs none of the others. A shell from `linux --root -p
# 8080:80` shows an address of its own on lx0 in `ip addr`, installs nginx
# from the mirror and starts it, all in the default guest memory; the host
# gets nginx's answer through QEMU's hostfwd of 127.0.0.1:SERVE_PORT. The
# config is the package's own, which listens on 0.0.0.0:80 and [::]:80 and
# answers 404 to everything.
#
# A sixth boot logs in to Prism and repeats the clone and build from a tile.
#
# STAGES picks the boots, which run in the order above on one /home: the
# gate runs `install,reboot,storm,serve` and `install,net,prism` as two steps, each
# on a disk of its own. reboot and net need install in the same run (the
# repository it sets), and prism needs net (the tools it installs).
#
# Usage: tools/test_lx_linux_boot.sh [svm|vmx]   (default svm; vmx needs KVM on a VMX host)
#        STAGES=a,b,...   of install, reboot, net, storm, serve, prism (default: all)
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds each boot may take (default 1000; TCG: x4)
#        KEEP_WORK=DIR    the serial logs (written as qemu runs) and the
#                         mirror's request logs go there
#        MINIROOTFS=F     alpine-minirootfs-*.tar.gz (default: fetched, cached)
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing
# or the mirror's port is taken.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"


# linuxinit's PACKAGE names this package.
PACKAGE=tree
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
# The store's accounts, whose ids count up from 1000. linuxinit's ACCOUNT is
# the last.
ACCOUNTS="operator ben cai dee eve ada"
# The guest must list accounts past the first 2 KiB of the store.
STORE_MIN_BYTES=2048
NET_PACKAGES="git curl make tcc musl-dev binutils python3"
WEB_PACKAGE=nginx
# linuxinit publishes its servers on GUEST_SERVE_PORT, which QEMU forwards
# from SERVE_PORT.
GUEST_SERVE_PORT=8080

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v curl >/dev/null || setup_error "curl not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
command -v openssl >/dev/null || setup_error "openssl not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# MIRROR_PORT FIXTURE_PORT SERVE_PORT UNTRUSTED_PORT: four distinct free TCP ports on
# 127.0.0.1, held together while they are picked.
read -r MIRROR_PORT FIXTURE_PORT SERVE_PORT UNTRUSTED_PORT < <(python3 -I -c 'import socket
held = []
for _ in range(4):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    held.append(s)
print(" ".join(str(s.getsockname()[1]) for s in held))')
[ -n "${UNTRUSTED_PORT:-}" ] || setup_error "no free ports on 127.0.0.1"

BACKEND="${1:-svm}"
case "$BACKEND" in
    svm|vmx) ;;
    *) echo "usage: $0 [svm|vmx] (got '$BACKEND')" >&2; exit 2 ;;
esac

STAGES="${STAGES:-install,reboot,net,storm,serve,prism}"
for stage in ${STAGES//,/ }; do
    case "$stage" in
        install|reboot|net|storm|serve|prism) ;;
        *) echo "usage: STAGES is a comma list of install, reboot, net, storm, serve, prism (got '$stage')" >&2; exit 2 ;;
    esac
done
# wants STAGE: STAGES names it.
wants() { [[ ",$STAGES," == *",$1,"* ]]; }
for needs_install in reboot net; do
    if wants "$needs_install" && ! wants install; then
        echo "usage: STAGES=$STAGES: $needs_install needs what install leaves on /home, so it needs install" >&2; exit 2
    fi
done
if wants prism && ! wants net; then
    echo "usage: STAGES=$STAGES: prism builds with what net installed, so it needs net" >&2; exit 2
fi

. "$SCRIPT_DIR/accel.sh"
if [ "$BACKEND" = svm ]; then
    # KVM would pass -cpu host, and an Intel host has no SVM. qemu64 does not
    # advertise RDRAND; apk's libcrypto asks getrandom for it.
    accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU,+rdrand"
else
    accel_vmx
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-1000}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/esp_disk.sh"
. "$SCRIPT_DIR/server_ready.sh"
os_out_build

# Use the exact binaries covered by the OS manifest for every boot.
LX_ELF="$INITRAMFS_BIN/lx.elf"
LXK_ELF="$INITRAMFS_BIN/lxk.elf.elf"
LINUX_ELF="$INITRAMFS_BIN/linux.elf"
INIT_ELF="$INITRAMFS_BIN/linuxinit.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
RZSH_ELF="$INITRAMFS_BIN/rzsh.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$LINUX_ELF" "$INIT_ELF" "$NETD_ELF" "$RZSH_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOGDIR="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOGDIR="$KEEP_WORK"
fi
MIRROR_PID=""
FIXTURE_PID=""
FETCH_PID=""
# stop_mirror: end this boot's mirror, fixture and fetch loop.
stop_mirror() {
    if [ -n "$MIRROR_PID" ]; then
        kill "$MIRROR_PID" 2>/dev/null
        wait "$MIRROR_PID" 2>/dev/null
        MIRROR_PID=""
    fi
    if [ -n "$FIXTURE_PID" ]; then
        kill "$FIXTURE_PID" 2>/dev/null
        wait "$FIXTURE_PID" 2>/dev/null
        FIXTURE_PID=""
    fi
    if [ -n "$FETCH_PID" ]; then
        kill "$FETCH_PID" 2>/dev/null
        wait "$FETCH_PID" 2>/dev/null
        FETCH_PID=""
    fi
}
cleanup() {
    stop_mirror
    rm -rf "$WORK"
}
trap cleanup EXIT

ROOTFS="${MINIROOTFS:-}"
if [ -z "$ROOTFS" ]; then
    ROOTFS="$(python3 "$SCRIPT_DIR/alpine_tree.py" minirootfs "$WORK/minirootfs.tar.gz")" || { echo "FAIL: minirootfs fetch failed"; exit 1; }
fi
[ -f "$ROOTFS" ] || { echo "FAIL: no minirootfs at $ROOTFS"; exit 1; }

[ -x "$ADDUSER" ] || { echo "FAIL: not built: $ADDUSER (./rz build authd)"; exit 1; }
mkdir -p "$WORK/authd"
for name in $ACCOUNTS; do
    if [ "$name" = operator ]; then
        printf '%s\n' "operator-pw" | "$ADDUSER" --store "$WORK/authd" --admin operator >/dev/null
    else
        printf '%s\n' "$name-pw" "operator-pw" | "$ADDUSER" --store "$WORK/authd" --as operator "$name" >/dev/null
    fi || { echo "FAIL: adduser could not make the $name account"; exit 1; }
done
[ "$(stat -c %s "$WORK/authd/accounts")" -gt "$STORE_MIN_BYTES" ] \
    || { echo "FAIL: the account store is no longer than $STORE_MIN_BYTES bytes"; exit 1; }

CERTS="$WORK/certs"
python3 -I "$SCRIPT_DIR/lx_net_fixture.py" certs "$CERTS" || { echo "FAIL: the test's certificates were not made"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/linuxinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$LINUX_ELF" "$BINDIR/linux.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
cp "$RZSH_ELF" "$BINDIR/rzsh.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init linuxinit \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --file "$ROOTFS:/share/linux/alpine-minirootfs.tar.gz" \
    --file "$PROJECTS_DIR/lx/guest/nettest:/share/lx/nettest" \
    --file "$PROJECTS_DIR/lx/guest/loopback.sh:/share/lx/loopback.sh" \
    --dir "$WORK/authd:/etc/authd" \
    --file "$CERTS/ca.pem:/share/lx/test-ca.pem" \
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

HOME_DISK="$WORK/home.qcow2"
qemu-img create -q -f qcow2 -o size=512M "$HOME_DISK" || { echo "FAIL: qemu-img create failed"; exit 1; }

# start_mirror NAME: the mirror on MIRROR_PORT, its requests logged to
# $LOGDIR/mirror-NAME.log. Returns once it listens.
start_mirror() {
    local log="$LOGDIR/mirror-$1.log"
    local err="$WORK/mirror-$1.err"
    : > "$log"
    exec 4< <(exec python3 -I "$SCRIPT_DIR/alpine_mirror.py" serve --port "$MIRROR_PORT" \
        --log "$log" --minirootfs "$ROOTFS" --tls "$CERTS/server" --lifetime "$((TIMEOUT + 60))" "$PACKAGE" $NET_PACKAGES $WEB_PACKAGE 2>"$err")
    MIRROR_PID=$!
    await_ready "$MIRROR_PID" 4 300
    local mrc=$?
    exec 4<&-
    [ "$mrc" -eq 0 ] && return 0
    MIRROR_PID=""
    cat "$err" >&2
    [ "$mrc" -eq "$EXIT_SETUP" ] && setup_error "the mirror's port $MIRROR_PORT is taken"
    echo "FAIL: the mirror did not start"
    exit 1
}

# start_fixture NAME: lx_net_fixture.py on FIXTURE_PORT, probing SERVE_PORT,
# its requests logged to $LOGDIR/fixture-NAME.log. Returns once it listens.
start_fixture() {
    local log="$LOGDIR/fixture-$1.log"
    local err="$WORK/fixture-$1.err"
    : > "$log"
    exec 5< <(exec python3 -I "$SCRIPT_DIR/lx_net_fixture.py" serve --certs "$CERTS" --port "$FIXTURE_PORT" \
        --untrusted-port "$UNTRUSTED_PORT" \
        --log "$log" --probe "$SERVE_PORT" --lifetime "$((TIMEOUT + 60))" 2>"$err")
    FIXTURE_PID=$!
    await_ready "$FIXTURE_PID" 5 120
    local frc=$?
    exec 5<&-
    [ "$frc" -eq 0 ] && return 0
    FIXTURE_PID=""
    cat "$err" >&2
    [ "$frc" -eq "$EXIT_SETUP" ] && setup_error "the fixture's port $FIXTURE_PORT or $UNTRUSTED_PORT is taken, or openssl is missing"
    echo "FAIL: the fixture did not start"
    exit 1
}

# start_fetch NAME: ask the guest's published port for a page until nginx's
# 404 comes back, kept as $LOGDIR/page-NAME.html. stop_mirror ends it.
start_fetch() {
    local page="$LOGDIR/page-$1.html"
    rm -f "$page"
    (
        while :; do
            if [ "$(curl -sS --max-time 10 "http://127.0.0.1:$SERVE_PORT/" -o "$WORK/page" -w '%{http_code}' 2>/dev/null)" = 404 ] \
                && grep -q "<center>nginx" "$WORK/page"; then
                mv "$WORK/page" "$page"
                exit 0
            fi
            sleep 1
        done
    ) &
    FETCH_PID=$!
}

# boot NAME STAGE [CPUS]: one boot of the ESP and the /home disk with
# linuxinit in STAGE, on CPUS CPUs (default 3); its serial log is
# $LOGDIR/lx_linux_NAME.log.
boot() {
    local name="$1" stage="$2" cpus="${3:-3}"
    local log="$LOGDIR/lx_linux_$name.log"
    : > "$log"
    # `log-vcpus` logs where each vCPU first enters, which the net and
    # storm checks read. The net stage homes every user spawn on the AP,
    # netd's CPU, so lx's guest runs where the NIC's vectors and the kicks
    # land.
    local place="log-vcpus "
    if [ "$stage" = net ]; then place="log-vcpus place-ap "; fi
    printf '%s-- stage=%s mirror=%s fixture=%s untrusted=%s\n' "$place" "$stage" "$MIRROR_PORT" "$FIXTURE_PORT" "$UNTRUSTED_PORT" > "$ESP/harland/cmdline"
    esp_disk "$ESP" || return 1
    start_mirror "$name"
    local netdev="user,id=net0"
    case "$stage" in
        net|serve) netdev="$netdev,hostfwd=tcp:127.0.0.1:$SERVE_PORT-:$GUEST_SERVE_PORT" ;;
    esac
    if [ "$stage" = net ]; then start_fixture "$name"; fi
    if [ "$stage" = serve ]; then start_fetch "$name"; fi
    echo "--- boot $name: linux from a terminal, stage=$stage, $cpus CPUs (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
    local started=$SECONDS
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
        "${ACCEL_ARGS[@]}" -smp "$cpus" -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none -serial "file:$log" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
        "${ESP_DISK[@]}" \
        -drive "file=$HOME_DISK,format=qcow2,if=none,id=home" \
        -device "virtio-blk-pci,drive=home,disable-legacy=on" \
        -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
        -netdev "$netdev"
    local rc=$?
    echo "TIMING stage=$name secs=$((SECONDS - started))"
    stop_mirror
    if [ "$rc" -eq 124 ]; then
        echo "FAIL: boot $name timed out after ${TIMEOUT}s"
        tail -n 80 "$log" 2>/dev/null || true
        return 1
    fi
    [ -f "$log" ] || { echo "FAIL: boot $name left no serial log"; return 1; }
}

# check NAME STAGE: boot NAME's serial log and mirror log, against STAGE.
check() {
    python3 -I - "$LOGDIR/lx_linux_$1.log" "$LOGDIR/mirror-$1.log" "$2" "$PACKAGE" "$LOGDIR/fixture-$1.log" "$BACKEND" "$LOGDIR/page-$1.html" <<'PY'
import os
import re
import sys
log = open(sys.argv[1], "rb").read()
served = open(sys.argv[2], "rb").read()
stage = sys.argv[3]
package = sys.argv[4].encode()
fixture = open(sys.argv[5], "rb").read() if os.path.exists(sys.argv[5]) else b""
backend = sys.argv[6]
fail = False


def bad(why):
    global fail
    print("FAIL (%s): %s" % (stage, why))
    fail = True


for word in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if word in log:
        bad("found " + word.decode())
if b"[netd] configured " not in log:
    bad("netd took no lease")
fetched = b"GET /alpine/main/x86_64/" + package + b"-"
if stage == "install":
    marks = [
        b"linuxinit: start",
        b"linux: making the Alpine root",
        b"Linux ",
        b"linuxinit: uname ok",
        b"linuxinit: note ok",
        b"alpine:~$ ",
        b"x86_64",
        b"status-130",
        b"linuxinit: shell ok",
        b"40 132",
        b"winch-50x160",
        b"linuxinit: window ok",
        b"linuxinit: long line ok",
        b"linuxinit: read-ahead ok",
        b"uid=1005(ada) gid=1005(ada)",
        b"linuxinit: accounts ok",
        b"repository-set",
        b"linuxinit: unknown CA refused",
        b"ca-trusted",
        b"Installing " + package,
        b"linuxinit: apk ok",
        b" directories, ",
        b"linuxinit: pkg ran",
        b"linuxinit: rzsh wc ok",
        b"status-7",
        b"linuxinit: rzsh exit code ok",
        b"status-130",
        b"linuxinit: rzsh ctrl-c ok",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    if b"GET /alpine/main/x86_64/APKINDEX.tar.gz 200" not in served:
        bad("the mirror served no index")
    if fetched not in served:
        bad("the mirror served no " + package.decode())
elif stage == "net":
    marks = [
        b"linuxinit: start",
        b"nettest: done 58/58",
        # lx's last write of a run: the whole of nettest's output came first.
        b"\x1b]5465;native\x07",
        b"/16 brd 10.88.255.255 scope global eth0",
        b"  Bcast:10.88.255.255  Mask:255.255.0.0",
        b"64 bytes from 10.88.0.1: seq=2",
        b"64 bytes from 10.0.2.2: seq=2",
        b"3 packets transmitted, 3 packets received, 0% packet loss",
        b"linuxinit: interfaces ok",
        b"loopback: ticket: listening after 2 s",
        b"loopback: ticket: exited 143",
        b"loopback: serve 1: got 'lo-1'",
        b"loopback: serve 2: got 'lo-2'",
        b"loopback: killed: listening after 2 s",
        b"loopback: killed: exited 143",
        b"loopback: serve 3: got 'lo-3'",
        b"loopback-lo-1lo-2lo-3",
        b"linuxinit: loopback served ok",
        b"linuxinit: net tools ok",
        b"linuxinit: untrusted refused",
        b"lx-https-ok",
        b"linuxinit: curl ok",
        b"linuxinit: wget ok",
        b"cloned-lx-https-ok",
        b"ar rcs libcount.a count.o",
        b"tcc -static -o count main.o libcount.a",
        b"./count hello.txt > result.json",
        b"python3 verify.py",
        b"lx-count verified 12 1",
        b"linuxinit: project ok",
        b"served-done",
        b"linuxinit: served ok",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    for want in (b"GET /alpine/main/x86_64/git-", b"GET /alpine/main/x86_64/libcurl-",
                 b"GET /alpine/main/x86_64/curl-", b"GET /alpine/community/x86_64/tcc-",
                 b"GET /alpine/main/x86_64/binutils-", b"GET /alpine/main/x86_64/make-",
                 b"GET /alpine/main/x86_64/musl-dev-", b"GET /alpine/main/x86_64/python3-"):
        if want not in served:
            bad("the mirror served no " + want.decode().rsplit("/", 1)[1].rstrip("-"))
    if b"error fetching interface information" in log:
        bad("ifconfig could not read an interface")
    if b"untrusted " in fixture:
        bad("a client asked the untrusted server for a file")
    if b"\nGET /hello.txt 200" not in b"\n" + fixture:
        bad("curl fetched nothing from the fixture")
    if b"GET /repo.git/info/refs" not in fixture:
        bad("git fetched no refs from the fixture")
    if b"probe lx-served" not in fixture:
        bad("the fixture never read the guest's server")
    on_ap = b"[vm] a vcpu first enters on cpu 1" in log or b"[vm] a vcpu first enters on cpu 2" in log
    if backend == "svm" and not on_ap:
        bad("runners: no lx guest ran on an AP")
elif stage == "serve":
    marks = [
        b"linuxinit: start",
        b"inet 10.88.",
        b"linuxinit: own address ok",
        b"Installing nginx",
        b"linuxinit: nginx started",
        b"linuxinit: nginx served ok",
        b"linuxinit: broken root ok",
        b"test is successful",
        b"linuxinit: nginx stays ok",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    if b"GET /alpine/main/x86_64/nginx-" not in served:
        bad("the mirror served no nginx")
    if not os.path.exists(sys.argv[7]):
        bad("the host never got nginx's answer")
elif stage == "storm":
    marks = [
        b"linuxinit: start",
        b"storm-200",
        b"linuxinit: vfork storm ok",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    entered = set(re.findall(rb"\[vm\] a vcpu first enters on cpu (\d+)", log))
    if backend == "svm":
        if b"0" in entered:
            bad("runners: a vCPU ran on the BSP")
        if len(entered - {b"0"}) < 2:
            bad("runners: the vCPUs did not run on two APs")
else:
    marks = [
        b"[OK] Persistent storage (goliath image: boot 2",
        b"linuxinit: start",
        b" directories, ",
        b"linuxinit: pkg persisted",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    if b"linux: making the Alpine root" in log:
        bad("the Alpine root was made again: /home did not persist")
    if fetched in served:
        bad(package.decode() + " was fetched again")
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        bad("missing " + mark.decode())
        break
    pos = at + len(mark)
sys.exit(1 if fail else 0)
PY
    local status=$?
    if [ "$status" -ne 0 ]; then
        echo "----- serial ($1) -----"
        tail -n 200 "$LOGDIR/lx_linux_$1.log" || true
        echo "----- mirror ($1) -----"
        cat "$LOGDIR/mirror-$1.log" || true
        if [ -f "$LOGDIR/fixture-$1.log" ]; then
            echo "----- fixture ($1) -----"
            cat "$LOGDIR/fixture-$1.log"
        fi
    fi
    return "$status"
}

if wants install; then
    boot install install || exit 1
    check install install || exit 1
    echo "PASS (install): linux uname, a note in ~ read natively, ash with a raw key left unread and Ctrl-C, apk add $PACKAGE from the mirror once its CA is trusted, $PACKAGE ran, rzsh ran Linux wc, sh and sleep by name"
fi
if wants reboot; then
    boot reboot persisted || exit 1
    check reboot persisted || exit 1
    echo "PASS (reboot): $PACKAGE ran from the persisted /home and was not fetched again"
fi
if wants net; then
    boot net net || exit 1
    check net net || exit 1
    echo "PASS (net): apk add $NET_PACKAGES over HTTPS, an untrusted server refused, HTTPS clone, make check, nc -l on 127.0.0.1 served its guest, nc -l served the host"
fi
if wants storm; then
    boot storm storm 4 || exit 1
    check storm storm || exit 1
    echo "PASS (storm): 200 vfork+execs with lx's vCPUs at once on two APs"
fi
if wants serve; then
    boot serve serve || exit 1
    check serve serve || exit 1
    echo "PASS (serve): linux --root -p $GUEST_SERVE_PORT:80, an address of its own, apk add nginx and nginx with its stock config on the default memory, the host got its page"
fi
if ! wants prism; then
    exit 0
fi

# Boot the desktop against the same /home that apk populated. A separate
# destination forces a fresh clone and build. Read the result from VGA.
prism_build() {
    local indium="$PROJECTS_DIR/indium"
    local cmdline
    cmdline=$(make -s --no-print-directory -C "$indium" print-prism-cmdline) || return 1
    # log-input: prism_session.py times the splash keys by the kernel's key lines.
    printf '%s\n' "log-input $cmdline" > "$ESP/harland/cmdline"
    python3 "$indium/tools/prism_art.py" xrgb "$indium/assets/indium.png" "$WORK/indium.xrgb" || return 1
    python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
        --file "$indium/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png" \
        --file "$ROOTFS:/share/linux/alpine-minirootfs.tar.gz" \
        --output "$ESP/harland/initramfs.tar" >/dev/null || return 1
    esp_disk "$ESP" || return 1
    start_fixture prism || return 1
    python3 -u "$indium/tools/prism_session.py" watch --lx-build "$FIXTURE_PORT" \
        --qmp "$WORK/prism.sock" --shots "$LOGDIR/prism-shots" --timeout "$TIMEOUT" \
        --serial "$LOGDIR/prism.log" -- \
        qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
        "${ACCEL_ARGS[@]}" -smp 4 -m 2G -device intel-iommu,intremap=on,eim=on \
        -device "VGA,edid=on,xres=1600,yres=900" -device "virtio-keyboard-pci,romfile=" \
        -display none -no-reboot -monitor none -serial "file:$LOGDIR/prism.log" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
        "${ESP_DISK[@]}" \
        -drive "file=$HOME_DISK,format=qcow2,if=none,id=home" \
        -device "virtio-blk-pci,drive=home,disable-legacy=on" \
        -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
        -netdev user,id=net0 || return 1
    grep -q '^GET /repo.git/objects/.* 200 ' "$LOGDIR/fixture-prism.log"
}
PRISM_STARTED=$SECONDS
prism_build || { echo "FAIL: Prism Linux build"; exit 1; }
echo "TIMING stage=prism secs=$((SECONDS - PRISM_STARTED))"
exit 0
