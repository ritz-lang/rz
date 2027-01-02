#!/bin/bash
# Boot Harland with the indium userspace under OVMF and check init's Tier-1
# suite. Every Tier-1 test spawns a child that prints and exits, so
# this covers the blocking spawn -> child exit -> parent resume path.
#
# Two boots, both with the initramfs on a virtio-blk disk and a modern-only
# virtio-keyboard-pci (no I/O BAR):
#   native  OVMF -> Harland's own BOOTX64.EFI -> kernel.elf. The suite must
#           report ALL TESTS PASSED. Its virtio-blk is modern-only
#           (disable-legacy=on), so the initramfs is read over
#           the MMIO transport, and offers 1024-entry queues: the driver must
#           cap the queue at the 256 its rings hold ("queue 256").
#   grub    OVMF -> standalone GRUB-EFI -> multiboot2 harland.elf. The
#           kernel takes its framebuffer from the multiboot2 framebuffer tag.
#           The display driver must come up and the suite must also
#           report ALL TESTS PASSED. Its virtio-blk is QEMU's default
#           transitional device, so the legacy I/O-port path stays covered.
# Each boot's suite also runs two busy children side by side: their
# progress lines must interleave, which only timer preemption does.
# Each boot also injects `sendkey a` through the QEMU monitor once the kernel
# logs "[OK] VirtIO input device"; the key must reach the kernel's input queue
# ("[virtio-input] event type=1 code=30 value=1") and init's input check.
# init's exit powers the machine off: after the verdict QEMU must
# exit by itself, with status 0, instead of hanging until it is stopped.
#
# The native boot's second virtio-blk disk (the persistent store) is throttled
# to 10 requests a second, so a request waits about 100 ms behind the one
# before it. A spin-count poll gave up after ~40 ms of TCG time, and far less
# on a loaded host, so the store must still come up. The disk
# keeps what is written to it: a pool is read back as soon as it is formatted.
#
# The native ESP also carries \harland\klog-dump: the kernel
# then writes its crash ring buffer to serial just before it starts init. The
# dump must be exactly the kernel's serial output up to that point, starting
# at its first banner: every boot message, numbers included, reached the ring.
#
# Every boot's RTC is QEMU's host UTC (-rtc base=utc), and the CMOS read must
# log a Unix time within a few seconds of the host's (wall_clock):
# CLOCK_REALTIME is a real date, not time since boot.
#
# Every boot runs in the kernel's boot-test mode: the native
# ESP carries \harland\boot-test and the grub boots pass `boot-test` on the
# multiboot2 cmdline. The kernel then runs its self-tests before init, one
# "[boot-test] PASS|FAIL <name>" line each and a "[boot-test] N passed, M
# failed" summary. Each boot must report every name in BOOT_TESTS passed and
# none failed. Boots without the option (every other boot test, and real
# hardware) run no self-tests.
#
# The grub boot's second virtio-blk disk is a real, blank qcow2 that a third
# boot, grub-reboot, boots again: the kernel's namespace is
# goliath, restored from that disk's goliath image at boot, and each boot
# counts itself in /var/boots and saves the image. The first boot must log
# "boot 1" and the reboot "boot 2": what one boot saved, the next one loaded.
# Until the virtio-blk-burst boot test has its verdict, QEMU throttles that
# disk's writes to 8 KiB/s, as slow as a loaded host's: the burst must wait
# past the driver's slow mark (throttled_writes) and no request may time out
# (blk_no_timeout). Then the limit is lifted (throttle_lifted).
# indium's tmp_test writes, reads, lists and removes files in
# the kernel's RAM-only /tmp on every boot, and leaves one there; the reboot
# must find it gone ("empty after a reboot").
# tier1's persist_test writes /home/harland/a and /var/log/b on every boot
# with storage; the reboot must read both back: /var and /home are the
# storage pool's two top-level directories (kernel fs/layout.ritz). The
# grub-g1 boots pass the older `home-mount` word, which routes nothing now
# and must still boot.
#
# A boot fails as a hang when its serial log stops growing for BOOT_STALL
# seconds, not after a fixed time: on a host at load ~100 a TCG boot ran 10x
# slower and overran a fixed 60 s, though it was still making progress.
# A hung boot prints the vCPUs' state from the QEMU monitor,
# then tools/stall_dump.py's reading of the kernel's IRQ counts, each CPU's
# LAPIC and the process slots and per-CPU scheduler state.
#
# Each ESP is a QEMU vvfat directory, so the only tools needed are
# qemu-system-x86_64, OVMF, grub-mkstandalone (x86_64-efi) and python3.
# mtools, mkfs.vfat and xorriso are not needed.
#
# Usage: tools/test_tier1_boot.sh [native|grub|kvm|all]
#        (default: all)
#        native: the native ESP's boot. grub: the grub disk's four boots,
#             grub, grub-reboot, grub-g1 and grub-g1-reboot. all: both.
#             main.yml runs native and grub in a step each.
#        native, grub and all run under KVM where it works, else TCG
#        (tools/accel.sh).
#        kvm: only the native ESP, and only under KVM. The
#             host CPU usually has PCID and INVPCID, so this is the run that
#             exercises the tagged-TLB path: it also checks
#             the mailbox round trip and the owner-side unmap verdicts. It
#             requires the "sysret" self-test's non-canonical return RIP to
#             fault in ring 0 ("... CS 8"): only an IRETQ that checks the RIP
#             (KVM, hardware) takes the syscall_exit_iret fixup, and TCG
#             never does. Two boots of one blank qcow2 storage disk, kvm and
#             kvm-reboot: boot 1 and boot 2 of its image, and the second must
#             find /tmp empty of what the first left. Skipped (exit 0,
#             "SKIP (kvm): <why>")
#             where /dev/kvm is absent, can't be opened read-write, or QEMU's
#             KVM accelerator fails to start; never part of `all`.
#        ACCEL=kvm|tcg  the accelerator for native, grub and all (default:
#                       KVM where it works, else TCG)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#                       read-only (os_out_require refuses a stale MANIFEST)
#        BOOT_STALL=N   fail a boot whose serial log is idle N seconds (default 90;
#                       OVMF + GRUB print nothing for 20 s at a tenth of a core)
#        BOOT_TIMEOUT=N cap on each boot, however busy its log (default 600;
#                       TCG: x4)
#        KEEP_WORK=DIR  copy each boot's serial log (NAME.log) into DIR
#        OVMF_CODE=F    OVMF firmware to use (default: search the usual paths)
#        POWEROFF_WAIT=N seconds QEMU gets to power off after the verdict
#                       (default 15)
#        QEMU_MEM=SIZE  guest RAM (default 2G; 512M puts every pmm page under
#                       the low 1 GiB identity map; above 4G each boot must
#                       also pass high_memory). A guest past a memory limit
#                       of its cgroup is a SETUP ERROR (guest_fit.sh)
#        QEMU_SMP=SPEC  QEMU -smp (default 4). The kernel's per-CPU syscall
#                       stack self-test must see every CPU, so
#                       `QEMU_SMP=2` runs the acceptance boot at two CPUs.
#                       Every AP must also answer the mailbox ping round
#                       trip; at 1 CPU the kernel says it has no AP to ping.
#                       Every AP must also serve the owner-side unmap and the
#                       kernel-half one; at 1 CPU the kernel says it has no AP
#                       for it.
#        QEMU_CPU=SPEC  QEMU -cpu (default host under KVM, Haswell-v1 under
#                       TCG). `,+rdseed` and
#                       `,-rdrand,-rdseed` select the both-present and
#                       no-entropy paths.
#        ENTROPY_EXPECT=none|both  require that entropy verdict; unset, a CPU
#                       with both instructions disabled must report none and
#                       any other CPU a present source.
#        COMPILER=NAME  ritz0, ritz1_bootstrap or ritz1: boot
#                       out/NAME/<profile>/, built by build_os.sh unless
#                       SKIP_BUILD=1, and refuse an image any other compiler
#                       built (the OS MANIFEST names it).
#
# Exit: 0 = pass; 1 = a boot failed (panic, exception, failed suite, no
#       verdict before the timeout, or a failed build); 2 = bad usage;
#       3 = a required tool is missing, or the host has no room for the
#       guest: a SETUP ERROR, not a regression.
#       3 is rz's and ci_local.py's EXIT_SETUP: CI runs this
#       in main.yml's build-all job, and ci_local must read a host without
#       QEMU as "not verified here", never as a pass or a regression.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
STALL="${BOOT_STALL:-90}"
MEM="${QEMU_MEM:-2G}"
SMP="${QEMU_SMP:-4}"
# The leading number of QEMU's -smp spec: how many CPUs must reach the
# per-CPU syscall self-test.
SMP_NCPUS="$(printf '%s\n' "$SMP" | sed -nE 's/^([0-9]+).*/\1/p' | head -1)"
[ -n "$SMP_NCPUS" ] || SMP_NCPUS=4
# The isolated-core test (docs/NETWORK_FASTPATH.md F5) isolates the lowest
# AP, and compares it with the last, which smp-user also pins to: only with
# three CPUs or more. With fewer every AP is smp-user's, and the kernel
# skips the test.
ISOLATE_CPU=1
ISOLATE_WORD=""
[ "$SMP_NCPUS" -ge 3 ] && ISOLATE_WORD="isolate=$ISOLATE_CPU"
MODE="${1:-all}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

case "$MODE" in native|grub|kvm|all) ;; *) echo "usage: $0 [native|grub|kvm|all]" >&2; exit 2 ;; esac
# The modes that boot the native ESP and the grub disk. all is every boot
# but kvm's.
BOOT_NATIVE=0; BOOT_GRUB=0
case "$MODE" in
    native) BOOT_NATIVE=1 ;;
    grub) BOOT_GRUB=1 ;;
    all) BOOT_NATIVE=1; BOOT_GRUB=1 ;;
esac
COMPILER="${COMPILER:-}"
case "$COMPILER" in
    ""|ritz0|ritz1_bootstrap|ritz1) ;;
    *) echo "usage: COMPILER must be ritz0, ritz1_bootstrap or ritz1, not '$COMPILER'" >&2; exit 2 ;;
esac

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
# kvm mode runs only where KVM really works (accel.sh's probe, which KVM_DEV
# points elsewhere in tests), and SKIPs (exit 0, saying why) elsewhere. Past
# this point a boot that fails under working KVM is a FAIL like any other.
. "$SCRIPT_DIR/accel.sh"
skip_kvm() { echo "SKIP (kvm): $*; the KVM boot did not run"; exit 0; }
if [ "$MODE" = kvm ]; then
    detect_accel
    [ "$ACCEL" = kvm ] || skip_kvm "$ACCEL_WHY"
fi
accel_setup
# QEMU_CPU replaces the mode's CPU model, ACCEL_ARGS' last word.
[ -n "${QEMU_CPU:-}" ] && ACCEL_ARGS[-1]="$QEMU_CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")
# Each boot writes a qcow2 overlay; without qemu-img that read as a boot
# that never reported a verdict (a FAIL) rather than a missing tool.
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "$OVMF_CODE" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
. "$SCRIPT_DIR/guest_fit.sh"
NO_ROOM="$(guest_fit "$MEM")" || setup_error "a guest of $MEM does not fit here: $NO_ROOM"
if [ "$MODE" != native ]; then
    command -v grub-mkstandalone >/dev/null || setup_error "grub-mkstandalone not found"
    [ -d /usr/lib/grub/x86_64-efi ] || setup_error "GRUB x86_64-efi modules not found (grub-efi-amd64-bin)"
fi

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
# os_out.sh resolves KERNEL_ELF, LOADER_EFI and INITRAMFS_BIN (the staged
# initramfs packages, indium's init.elf among them), builds the image unless
# SKIP_BUILD=1, and refuses an out/ whose MANIFEST does not name this tree
# and this compiler.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

[ -f "$INITRAMFS_BIN/init.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/init.elf"; exit 1; }

# No kernel function may keep data below %rsp. An interrupt or
# exception on the current stack (IST 0) would clobber it.
python3 "$HARLAND_DIR/tools/check_no_red_zone.py" "$KERNEL_ELF" || exit 1

# The compiler identity is the OS MANIFEST's (os_out_require checked it): the
# out/<compiler>/<profile>/ directory name is the compiler, and a boot under
# COMPILER refuses an image any other compiler built.

WORK="$(mktemp -d)"
# sock_dir (tools/sock_dir.sh, shared with bench/run.sh, nexus's
# e2e_large_page.sh and smoke_stack): $TMPDIR if <dir>/<name> fits sun_path,
# else $XDG_RUNTIME_DIR, else /tmp; a full or unwritable one is skipped.
. "$ROOT_DIR/projects/ritz/tools/sock_dir.sh"
# The QEMU monitor sockets' dir (<name>-mon.sock): a socket path past
# sun_path's 107 bytes stops QEMU from starting at all.  Sized
# for a boot name of up to 15 bytes (native, grub).
SOCK_DIR="$(sock_dir rz_tier1_mon. 123456789012345-mon.sock)" || exit 1
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK" "$SOCK_DIR"' EXIT
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

# boot NAME ESP_DIR BLK_OPTS [QEMU_ARG...]: boot one ESP with the initramfs
# disk on virtio-blk-pci,drive=initramfs<BLK_OPTS> and any extra QEMU_ARGs,
# leaving the serial log in $WORK/NAME.log. A QEMU_ARG that throttles writes
# (throttling.bps-write) holds until the virtio-blk-burst boot test's verdict.
# Fails (returns 1) if the boot reached no verdict: its log went idle for
# $STALL s, or it ran $TIMEOUT s.
boot() {
    local name="$1" esp="$2" blk_opts="$3" serial="$WORK/$1.log"
    shift 3
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/$name-vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/$name-vars.fd")
    fi
    : > "$serial"
    # A fresh qcow2 overlay per boot keeps each boot from seeing what the
    # other one wrote.
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$WORK/$name-initramfs.qcow2"
    # The loop below enforces $TIMEOUT; this one only backs it up, late enough
    # that a hung guest's monitor is still there to report on.
    timeout "$((TIMEOUT + 30))" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp "$SMP" -m "$MEM" \
        -display none -no-reboot -monitor "unix:$SOCK_DIR/$name-mon.sock,server,nowait" \
        -rtc base=utc \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$esp" \
        -device "virtio-blk-pci,drive=initramfs$blk_opts" \
        -device virtio-keyboard-pci \
        -drive "file=$WORK/$name-initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        "$@" -serial "file:$serial" >/dev/null 2>&1 &
    local pid=$!
    local key_sent=0 throttled=0 verdict=0 stalled=0 size=0 last_size=-1
    case "$*" in *throttling.bps-write=*) throttled=1 ;; esac
    local start=$SECONDS last_change=$SECONDS
    # Stop polling once a verdict line appears (QEMU then powers off, below).
    # $SECONDS, not a count of iterations: each one takes longer than 1 s on
    # a loaded host.
    while [ $((SECONDS - start)) -lt "$TIMEOUT" ]; do
        sleep 1
        size=$(stat -c %s "$serial")
        if [ "$size" != "$last_size" ]; then
            last_size=$size
            last_change=$SECONDS
        elif [ $((SECONDS - last_change)) -ge "$STALL" ]; then
            stalled=1
            break
        fi
        if [ "$key_sent" = 0 ] && grep -aq "\[OK\] VirtIO input device" "$serial"; then
            # A failed send (monitor not up yet) retries next second; a key
            # that never lands is reported by key_received.
            send_key "$SOCK_DIR/$name-mon.sock" a 2>/dev/null && key_sent=1
        fi
        # A failed lift retries next second too; throttle_lifted reports one
        # that never took.
        if [ "$throttled" = 1 ] && grep -aqE "\[boot-test\] (PASS|FAIL) virtio-blk-burst" "$serial"; then
            lift_throttle "$SOCK_DIR/$name-mon.sock" storage 2>/dev/null \
                && { throttled=0; : > "$WORK/$name.throttle-lifted"; }
        fi
        # Stamp the host's clock the second the kernel logs the RTC's wall
        # clock: wall_clock compares the guest's epoch with it.
        if [ ! -e "$WORK/$name.rtc-host" ] && grep -aq "\[rtc\] CMOS wall clock" "$serial"; then
            date +%s > "$WORK/$name.rtc-host"
        fi
        grep -aqE "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC" "$serial" && { verdict=1; break; }
        # QEMU exited before a verdict: nothing to dump, the checks report it.
        kill -0 "$pid" 2>/dev/null || { verdict=1; break; }
    done
    local elapsed=$((SECONDS - start))
    # init's exit powers the machine off through ACPI, so after the
    # verdict QEMU should exit by itself; give it POWEROFF_WAIT seconds, then
    # stop it. Its exit status is 0 only for a guest power-off (124: timeout
    # stopped it, 143: we did); powered_off checks it.
    if [ "$verdict" = 1 ]; then
        for _ in $(seq 1 "${POWEROFF_WAIT:-15}"); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 1
        done
    else
        # Where each vCPU is and whether it is halted (HLT=1) or spinning.
        echo "----- $name boot: no verdict; vCPU state from the QEMU monitor -----"
        monitor "$SOCK_DIR/$name-mon.sock" "info registers -a" 2>&1 \
            | grep -aE '^CPU#|IP=' | paste -d' ' - - | sed 's/^/      /'
        # A hang: the kernel's interrupt counts and scheduler state, read
        # twice from guest memory, so one occurrence names its cause.
        if [ "$stalled" = 1 ]; then
            echo "----- $name boot: kernel state at the stall (tools/stall_dump.py) -----"
            python3 "$HARLAND_DIR/tools/stall_dump.py" --cpus "$SMP_NCPUS" \
                "$KERNEL_ELF" "$SOCK_DIR/$name-mon.sock" 2>&1 | sed 's/^/      /'
        fi
    fi
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    echo $? > "$WORK/$name.qemu-rc"
    echo "----- $name boot: Tier-1 suite output (tail) -----"
    sed -n '/Running Tier 1 Test Suite/,$p' "$serial" | grep -aE '^\[test\]|PASS|FAIL|Results|EXCEPTION|RIP|RSP' | tail -30
    [ "$verdict" = 1 ] && return 0
    echo "      serial tail: $(tail -c 200 "$serial" | tr -s '\r\n' '  ')"
    if [ "$stalled" = 1 ]; then
        echo "FAIL ($name): hung: serial output stopped for ${STALL}s (BOOT_STALL), ${elapsed}s into the boot"
    else
        echo "FAIL ($name): no verdict within ${TIMEOUT}s (BOOT_TIMEOUT), serial output still growing"
    fi
    return 1
}

# monitor SOCK CMD...: run each CMD on the QEMU monitor socket SOCK and print
# what it answers.
monitor() {
    python3 - "$@" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect(sys.argv[1])
for cmd in sys.argv[2:]:
    s.sendall((cmd + "\n").encode())
    time.sleep(1)
out = b""
try:
    while True:
        d = s.recv(65536)
        if not d:
            break
        out += d
except socket.timeout:
    pass
sys.stdout.write(out.decode(errors="replace"))
PY
}

# send_key SOCK KEY: type KEY on the guest's keyboard through the QEMU
# monitor socket SOCK (python3, so no socat is needed).
send_key() {
    python3 - "$1" "$2" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect(sys.argv[1])
s.recv(4096)  # monitor banner
s.sendall(("sendkey %s\n" % sys.argv[2]).encode())
time.sleep(0.5)
s.close()
PY
}

# lift_throttle SOCK DRIVE: remove every I/O limit from DRIVE through the QEMU
# monitor socket SOCK. Fails if QEMU refuses.
lift_throttle() {
    PYTHONPATH="$SCRIPT_DIR" python3 - "$1" "$2" <<'PY'
import sys
from stall_dump import Monitor
answer = Monitor(sys.argv[1]).run(f"block_set_io_throttle {sys.argv[2]} 0 0 0 0 0 0")
sys.exit(answer if "Error" in answer else 0)
PY
}

# key_received NAME: pass only if the injected key reached the kernel's input
# queue and init read it back.
key_received() {
    local log="$WORK/$1.log" ok=0
    grep -aq "\[OK\] VirtIO input device" "$log" || { echo "FAIL ($1): virtio-keyboard-pci did not come up"; ok=1; }
    grep -aq "\[virtio-input\] event type=1 code=30 value=1" "$log" || { echo "FAIL ($1): injected key A never reached the kernel input queue"; ok=1; }
    # Not anchored to "[test] input ...": the kernel's event lines land on the
    # same serial port between that prefix and init's verdict.
    grep -aq "key event code=30 value=1" "$log" || { echo "FAIL ($1): init did not read the injected key"; ok=1; }
    [ "$ok" = 0 ] && echo "PASS ($1): sendkey a reached the kernel input queue"
    return $ok
}

# The wall clock may be a few seconds off the host's: QEMU's RTC tracks host
# UTC (-rtc base=utc), but the host time is stamped by the boot loop's one-
# second poll after the kernel logs the line.
RTC_TOLERANCE_S=5

# wall_clock NAME: pass only if the kernel logged the CMOS RTC's Unix time and
# it matches the host's time (stamped when that line appeared) within
# RTC_TOLERANCE_S. This is the end-to-end proof that CLOCK_REALTIME is real
# date and time, not time since boot.
wall_clock() {
    local log="$WORK/$1.log" host guest skew
    guest="$(tr -d '\r' < "$log" | sed -nE 's/.*\[rtc\] CMOS wall clock ([0-9]+) s since the epoch.*/\1/p' | head -1)"
    if [ -z "$guest" ]; then
        grep -a '\[rtc\]' "$log" | head -3
        echo "FAIL ($1): the kernel read no CMOS RTC wall clock"
        return 1
    fi
    host="$(cat "$WORK/$1.rtc-host" 2>/dev/null)"
    if [ -z "$host" ]; then
        echo "FAIL ($1): the wall-clock line was not seen while the boot ran"
        return 1
    fi
    skew=$((guest - host))
    if [ "$skew" -lt $((-RTC_TOLERANCE_S)) ] || [ "$skew" -gt "$RTC_TOLERANCE_S" ]; then
        echo "FAIL ($1): the guest wall clock is ${skew}s from the host's (tolerance ${RTC_TOLERANCE_S}s)"
        return 1
    fi
    echo "PASS ($1): the CMOS wall clock, ${guest}s since the epoch, is ${skew}s from the host's"
}

# blk_transport NAME WANT: pass only if virtio-blk device 0 came up on the
# WANT transport (modern|legacy) with a 256-entry request queue.
blk_transport() {
    if grep -aqE "\[virtio-blk\] Device 0 initialized \([0-9]+ MB, $2, queue 256\)" "$WORK/$1.log"; then
        echo "PASS ($1): virtio-blk came up over the $2 transport with a 256-entry queue"
    else
        grep -a "\[virtio-blk\]" "$WORK/$1.log" | head -5
        echo "FAIL ($1): virtio-blk did not come up over the $2 transport with a 256-entry queue"
        return 1
    fi
}

# slow_disk NAME: pass only if the persistent store came up on the second
# virtio-blk disk, throttled to one request per 100 ms.
slow_disk() {
    if grep -aq "\[OK\] Persistent storage" "$WORK/$1.log"; then
        echo "PASS ($1): persistent storage came up on a disk with 100 ms request latency"
    else
        grep -aE "\[virtio-blk\] (Read|Write) timeout|persist:|Persistent storage" "$WORK/$1.log" | head -5
        echo "FAIL ($1): persistent storage did not come up on a disk with 100 ms request latency"
        return 1
    fi
}

# blk_no_timeout NAME: pass only if no virtio-blk request timed out: the
# driver waits out a slow disk, and gives up only on one that has stopped.
blk_no_timeout() {
    if grep -aqE "\[virtio-blk\] [A-Za-z]+ timeout" "$WORK/$1.log"; then
        grep -aE "\[virtio-blk\] [A-Za-z]+ timeout|Persistent storage|kfs:" "$WORK/$1.log" | head -5
        echo "FAIL ($1): a virtio-blk request timed out on a slow disk"
        return 1
    fi
    echo "PASS ($1): no virtio-blk request timed out"
}

# throttled_writes NAME: pass only if a write of the virtio-blk-burst
# boot test waited past the driver's slow mark, so blk_no_timeout saw a
# slow disk and not just a fast one. The burst writes one 63.5 KiB window
# twice, back to back: at 8 KiB/s the second waits ~7.8 s for the first to
# drain, however slowly the guest runs. The pool's own writes cross the mark
# only when they come close together, which a loaded host can spread out.
throttled_writes() {
    if sed -n '/\[virtio-blk\] burst:/,/\[boot-test\] [A-Z]* virtio-blk-burst/p' "$WORK/$1.log" \
            | grep -aqE "\[virtio-blk\] device [0-9]+: request still pending"; then
        echo "PASS ($1): a throttled storage write waited past the driver's slow mark"
    else
        echo "FAIL ($1): no burst write waited past the driver's slow mark: the write throttle did not hold"
        return 1
    fi
}

# throttle_lifted NAME: pass only if QEMU dropped the boot's write limit once
# the burst had its verdict: every later write of the boot at 8 KiB/s takes
# minutes and tests nothing more.
throttle_lifted() {
    if [ -e "$WORK/$1.throttle-lifted" ]; then
        echo "PASS ($1): the write throttle was lifted after the burst"
    else
        echo "FAIL ($1): the write throttle was never lifted"
        return 1
    fi
}

# ring_holds_boot NAME: pass only if the kernel's ring dump (the
# \harland\klog-dump boot option) holds its whole serial log up to the dump,
# byte for byte, from the first banner on.
ring_holds_boot() {
    python3 - "$WORK/$1.log" "$1" <<'PY'
import sys
log = open(sys.argv[1], "rb").read()
name = sys.argv[2]
start = b"\n=== RING BUFFER DUMP (kernel log) ===\n"
end = b"\n=== END RING BUFFER ===\n"
first = b"========================================\n    Harland "
s = log.find(start)
if s < 0:
    sys.exit(f"FAIL ({name}): no ring buffer dump (\\harland\\klog-dump set)")
e = log.find(end, s)
if e < 0:
    sys.exit(f"FAIL ({name}): ring buffer dump never ended")
dump = log[s + len(start):e]
if first not in dump[:200]:
    sys.exit(f"FAIL ({name}): ring dump does not start at the kernel banner: {dump[:120]!r}")
if not log[:s].endswith(dump):
    k = 0
    pre = log[:s]
    while k < len(dump) and dump[-1 - k] == pre[-1 - k]:
        k += 1
    sys.exit(f"FAIL ({name}): serial and ring disagree {k} bytes before the dump: "
             f"serial {pre[-k - 60:-k]!r} vs ring {dump[-k - 60:len(dump) - k]!r}")
print(f"PASS ({name}): the crash ring holds all {len(dump)} bytes of the kernel's boot log")
PY
}

# The kernel self-tests every boot-test boot must pass (postinit.ritz's
# boot_self_tests and boot_process_tests).
BOOT_TESTS="boot-stack cmdline vmm random crypto fde-layout fde-xts aes-ni higher-half heap ipc channel-close ipc-cap channel-wipe channel-debug-print munmap mmap-failure pmm-above-4g mmap-overlap mmap-cursor mmap-driver-window mmap-demand elf-loader clock-realtime sysret cpu-state user-guard nmi-gs ist-nest nmi-nest cap-device cap-revoke shm-map shm-create block-key virtio-blk-read virtio-blk-burst proc-create-init channel-charge proc-pty-stress kfs-reopen driver-enter driver-fault umip event-user driver-preempt prof-sample simd-preempt simd-trap driver-reap drv-irq-wait drv-mmio-map drv-dma-alloc drv-dma-free console-poll sleep-wake shm-wait net-attach net-info shm-retire net-addr frame-ring spawn-pages spawn-share drv-quiesce disk-move smp-user isolated-core"
# boot_tests_passed NAME: pass only if the kernel's boot-test summary is in
# the log (before any ring dump, which repeats it) with 0 failed, no test
# logged FAIL, and every BOOT_TESTS name logged PASS.
boot_tests_passed() {
    python3 - "$WORK/$1.log" "$1" $BOOT_TESTS <<'PY'
import re, sys
text = open(sys.argv[1], "rb").read().decode(errors="replace")
name, required = sys.argv[2], sys.argv[3:]
# The ring dump (\\harland\\klog-dump) repeats the log: read up to it only
text = text.split("\n=== RING BUFFER DUMP (kernel log) ===\n", 1)[0]
def fail(msg):
    print(msg)
    sys.exit(1)
results = re.findall(r"\[boot-test\] (PASS|FAIL) (\S+)", text)
passed = [t for v, t in results if v == "PASS"]
failed = [t for v, t in results if v == "FAIL"]
summary = re.search(r"\[boot-test\] (\d+) passed, (\d+) failed", text)
if failed:
    fail(f"FAIL ({name}): boot self-tests failed: {' '.join(failed)}")
if not summary:
    fail(f"FAIL ({name}): no boot-test summary (kernel ran no self-tests: \\harland\\boot-test / cmdline boot-test)")
missing = [t for t in required if t not in passed]
if missing:
    fail(f"FAIL ({name}): boot self-tests missing: {' '.join(missing)}")
n_pass, n_fail = map(int, summary.groups())
if n_fail != 0 or n_pass != len(passed):
    fail(f"FAIL ({name}): boot-test summary {n_pass} passed, {n_fail} failed disagrees with {len(passed)} PASS lines")
print(f"PASS ({name}): {n_pass} kernel boot self-tests passed")
PY
}

# entropy_source_ok NAME: the kernel logged exactly one entropy verdict and
# it agrees with the CPU QEMU exposed. ENTROPY_EXPECT names the expected
# verdict; unset, a CPU with RDRAND and RDSEED hidden must report none and
# any other CPU a present source. When absent, boot_tests_passed has already
# required the `random` self-test to pass through the error path.
entropy_source_ok() {
    local log="$WORK/$1.log" cpu="${ACCEL_ARGS[-1]}" expect="${ENTROPY_EXPECT:-}"
    local ok none mixed pre
    # The crash ring dump repeats the kernel's boot log: count to the marker only.
    pre=$(awk '/=== RING BUFFER DUMP \(kernel log\) ===/{exit} {print}' "$log")
    ok=$(printf '%s\n' "$pre" | grep -ac "Entropy source: RDSEED\|Entropy source: RDRAND")
    none=$(printf '%s\n' "$pre" | grep -ac "Entropy source: none (GetRandom fails)")
    mixed=$(printf '%s\n' "$pre" | grep -ac "Entropy source: RDSEED+RDRAND (mixed)")
    if [ "$none" -gt 0 ]; then
        if [ "$ok" -gt 0 ]; then
            echo "FAIL ($1): both a present and an absent entropy verdict in the log"
            return 1
        fi
        # A CPU QEMU gives RDRAND/RDSEED must report a source; saying none
        # there means the CPUID detection broke, not that the CPU is bare.
        if ! printf '%s' "$cpu" | grep -q -- "-rdrand" ||
           ! printf '%s' "$cpu" | grep -q -- "-rdseed"; then
            echo "FAIL ($1): kernel reports no entropy but QEMU exposes RDRAND/RDSEED"
            return 1
        fi
        if [ "$expect" = "both" ]; then
            echo "FAIL ($1): expected RDRAND+RDSEED mixed (none=$none)"
            return 1
        fi
        if [ "$none" -ne 1 ]; then
            echo "FAIL ($1): no single no-entropy verdict in the log (got $none)"
            return 1
        fi
        echo "PASS ($1): no RDRAND/RDSEED; GetRandom refuses and the random self-test passed"
        return 0
    fi
    if [ "$expect" = "none" ]; then
        echo "FAIL ($1): expected no entropy but the kernel reported a source"
        return 1
    fi
    if [ "$expect" = "both" ]; then
        if [ "$mixed" -ne 1 ] || [ "$ok" -ne 1 ]; then
            echo "FAIL ($1): expected RDRAND+RDSEED mixed (none=$none mixed=$mixed present=$ok)"
            return 1
        fi
        echo "PASS ($1): RDSEED and RDRAND both present and mixed"
        return 0
    fi
    if [ "$ok" -ne 1 ]; then
        echo "FAIL ($1): no single entropy-source verdict in the log (got $ok)"
        return 1
    fi
    echo "PASS ($1): entropy source present: $(grep -ao 'Entropy source: [A-Z+]*' "$log" | head -1)"
}

# no_exception NAME: fail if the kernel took an exception or panicked, and
# print the first one: the 20 boot lines before it and up to 40 after, the
# register dump or panic message included. A panic before init has no suite
# output for boot's tail to show, and its message is no EXCEPTION line:
# printing only an EXCEPTION..CR2 range would leave a panic as a bare FAIL
# line. Boot-test mode panics only once every self-test has run, so a failed
# self-test's lines are printed too, wherever they are.
no_exception() {
    local log="$WORK/$1.log" first
    first="$(grep -anE "EXCEPTION|KERNEL PANIC" "$log" | head -1)"
    [ -n "$first" ] || return 0
    local n="${first%%:*}"
    if grep -aq "\[boot-test\] FAIL" "$log"; then
        echo "----- $1 boot: failed self-tests, each with the 12 lines before it -----"
        grep -a -B 12 "\[boot-test\] FAIL" "$log" | tr -d '\r' | sed 's/^/      /'
    fi
    local from=$((n > 20 ? n - 20 : 1))
    echo "----- $1 boot: serial lines $from-$((n + 40)), around the first EXCEPTION or KERNEL PANIC -----"
    sed -n "${from},$((n + 40))p" "$log" | tr -d '\r' | sed 's/^/      /'
    case "$first" in
        *EXCEPTION*) echo "FAIL ($1): kernel exception during boot" ;;
        *) echo "FAIL ($1): kernel panic during boot" ;;
    esac
    return 1
}

# powered_off NAME: pass only if init exited and QEMU then exited by itself
# (ACPI S5 power-off) instead of hanging until it was stopped.
powered_off() {
    local log="$WORK/$1.log" qrc
    qrc="$(cat "$WORK/$1.qemu-rc" 2>/dev/null)"
    if ! grep -aq "\[exit\] init exited with code" "$log"; then
        echo "FAIL ($1): init did not exit"
        return 1
    fi
    if [ "$qrc" != 0 ]; then
        echo "FAIL ($1): QEMU did not power off after init exited (exit status ${qrc:-none})"
        return 1
    fi
    echo "PASS ($1): init exited and QEMU powered off"
}

# preempted NAME: pass only if the kernel calibrated its LAPIC tick and init's
# two /test/busy children (Tier-1 `preempt`) both ran side by side with
# their progress lines interleaved. Neither child makes a syscall between
# lines, so without timer preemption the first runs to its end before the
# second starts: A..A..B..B, exactly two runs.
#
# The bar is 6 runs, not 10. The run count is a relative-speed
# measure: 16 lines alternating gives 16 runs, but a loaded host may give each
# child two steps per timeslice, pairing the lines ABBAABBA... for 9 runs
# (seen in CI: 9 runs, preemption healthy). The genuine failure shapes are
# 2 runs (no preemption) and 4 (a starved child, caught by the ratio
# below). 6 sits between them: two clear of 4, three below the measured
# CI tail of 9, seven below the 13..16 healthy pair (39 boots, load 2..23).
# The ratio check is the primary invariant: it measures preemption directly
# and is scale-invariant under host load.
preempted() {
    local log="$WORK/$1.log"
    if ! grep -aqE '\[timer\] LAPIC timer [0-9]+ Hz .*periodic [0-9]+ Hz tick' "$log"; then
        grep -a '\[timer\]' "$log" | head -3
        echo "FAIL ($1): no calibrated LAPIC timer tick"
        return 1
    fi
    python3 - "$log" "$1" <<'PY'
import re, sys
log, name = sys.argv[1], sys.argv[2]
text = open(log, "rb").read().decode(errors="replace")
lines = re.findall(r"\[busy ([AB])\] (\d+)/(\d+)", text)
seq = [tag for tag, _, _ in lines]
done = {tag for tag, n, total in lines if n == total}
runs = sum(1 for i, t in enumerate(seq) if i == 0 or seq[i - 1] != t)
order = "".join(seq)
if done != {"A", "B"}:
    print(f"FAIL ({name}): busy children did not both finish (progress: {order or 'none'})")
    sys.exit(1)
if runs < 6:
    print(f"FAIL ({name}): busy children barely interleaved, not preempted each step ({order}, {runs} runs)")
    sys.exit(1)
# The interleave count is timing-sensitive, so also read the scheduler's own
# counters. A healthy pair preempts on almost every timer tick
# that interrupts ring 3, so the tick:preemption ratio is ~1.1..1.5 whichever
# compiler built kernel and userland. A starved child runs alone for
# hundreds of ticks (911 ticks, 195 preemptions, ratio 4.7) where a healthy
# pair gives 356/233 (1.5). Measured over 39 boots at load 2..23:
# 1.10..1.23. The ratio is scale-invariant: a loaded host slows the
# guest and inflates ticks and preemptions together. 3 leaves margin on both
# sides, and the run count above must pass as well, so neither a lone green
# boot nor a lucky preemption can wave the regression through.
# The ticks are the contended ones, those that found two or more processes
# runnable (proc/sched.ritz): the boot's total also counts every tick a
# Tier-1 program spends alone, waiting on the 100 ms disk say, which no
# scheduler can preempt on. Counted against all ticks, the ratio grows with
# the suite (2.96 with the /var write test in it), and a test that changes
# nothing in the scheduler would fail it.
sched = re.search(r"\[sched\] (\d+) ticks, (\d+) switches, (\d+) preemptions, (\d+) contended ticks", text)
if not sched:
    print(f"FAIL ({name}): no [sched] tick/preemption counters to check the preempt path")
    sys.exit(1)
ticks, switches, preemptions, contended = map(int, sched.groups())
if preemptions == 0 or contended > preemptions * 3:
    print(f"FAIL ({name}): one child ran alone: {contended} contended ticks but only {preemptions} preemptions (ratio {contended / max(preemptions, 1):.1f}; AGAST #4332)")
    sys.exit(1)
print(f"PASS ({name}): two busy children preempted each other: {order} ({runs} runs, {contended} contended of {ticks} ticks / {preemptions} preemptions)")
PY
}

# high_memory NAME: with more than 4 GiB of guest RAM, pmm must count more
# than 4 GiB free and the kernel's above-4G self-test must pass: it takes
# pages from the top of RAM and touches them through the physmap.
high_memory() {
    local log="$WORK/$1.log" free_mb
    free_mb="$(grep -aoE 'Free pages: +[0-9]+ \([0-9]+ MB\)' "$log" | head -1 | sed -E 's/.*\(([0-9]+) MB\)/\1/')"
    if [ -z "$free_mb" ] || [ "$free_mb" -le 4096 ]; then
        echo "FAIL ($1): pmm reports ${free_mb:-no} MB free with $MEM of RAM (want > 4096)"
        return 1
    fi
    if ! grep -aqE '\[pmm\] above-4G self-test: [0-9]+ pages from 0x[0-9A-Fa-f]+ PASSED' "$log"; then
        grep -a '\[pmm\]' "$log" | head -5
        echo "FAIL ($1): above-4G self-test did not pass"
        return 1
    fi
    echo "PASS ($1): $free_mb MB free; pages above 4 GiB allocated and touched through the physmap"
}

# persisted NAME N: pass only if boot NAME restored the goliath image the
# boot before saved, so this is boot N of the storage disk.
persisted() {
    local got
    got="$(grep -aoE '\[OK\] Persistent storage \(goliath image: boot [0-9]+' "$WORK/$1.log" | head -1 | grep -oE '[0-9]+$')"
    if [ "$got" = "$2" ]; then
        echo "PASS ($1): goliath image on the storage disk: boot $2"
    else
        grep -aE "Persistent storage|kfs:" "$WORK/$1.log" | head -5
        echo "FAIL ($1): want boot $2 of the storage disk, got ${got:-no count}"
        return 1
    fi
}

# The host tool that reads the storage disk's Goliath 2 pool, built with the
# OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"

# image_entries [DISK]: print the paths of the pool the storage disk (default
# the grub boots' $WORK/storage.qcow2) holds. The kernel keeps only /var
# and /home there, as the pool's two top-level directories: no /bin, /etc
# or any other initramfs file. goliath2 is
# the one host-side reader of the pool; its exit status is this function's.
image_entries() {
    local raw rc disk="${1:-$WORK/storage.qcow2}"
    [ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"
    raw="$(mktemp)" || return 1
    qemu-img convert -f qcow2 -O raw "$disk" "$raw" || { rm -f "$raw"; return 1; }
    "$GOLIATH2" ls "$raw"
    rc=$?
    rm -f "$raw"
    return $rc
}

# pool_clean NAME [DISK]: pass only if goliath2 check finds nothing wrong on
# the storage disk: every state the boot committed verifies.
pool_clean() {
    local raw out rc disk="${2:-$WORK/storage.qcow2}"
    raw="$(mktemp)" || return 1
    qemu-img convert -f qcow2 -O raw "$disk" "$raw" || { rm -f "$raw"; return 1; }
    out="$("$GOLIATH2" check "$raw" 2>&1)"
    rc=$?
    rm -f "$raw"
    if [ "$rc" -eq 0 ]; then
        echo "PASS ($1): the storage disk is a Goliath 2 pool that checks clean"
    else
        echo "$out" | sed "s/^/  ($1) /"
        echo "FAIL ($1): goliath2 check of the storage disk exited $rc"
        return 1
    fi
}

# home_mount_logged NAME: pass only if boot NAME's kernel read the older
# home-mount word and said what it does now.
home_mount_logged() {
    if grep -aq "kfs: home-mount: /var and /home both persist" "$WORK/$1.log"; then
        echo "PASS ($1): the home-mount word boots, and routes nothing"
    else
        echo "FAIL ($1): no 'kfs: home-mount:' line from a home-mount boot"
        return 1
    fi
}

# converted NAME WANT: pass only if boot NAME did (WANT=yes) or did not
# (WANT=no) convert a Goliath 1 image on the storage disk into a pool.
converted() {
    local did=no
    grep -aq "converted it to a goliath 2 pool" "$WORK/$1.log" && did=yes
    if [ "$did" = "$2" ]; then
        echo "PASS ($1): Goliath 1 conversion at mount: $did"
    else
        grep -aE "Persistent storage|kfs:" "$WORK/$1.log" | head -5
        echo "FAIL ($1): want conversion=$2, got $did"
        return 1
    fi
}

# saved_subtree NAME [DISK]: pass only if the image the boot saved holds
# /var and /home at its root and nothing else but the kernel's own
# .kfs-shadow (docs/PERSISTENT_TREE.md), empty: no initramfs content. The
# boot counted itself in /var/boots and persist_test wrote
# /home/harland/a.
saved_subtree() {
    local out
    if ! out="$(image_entries "${2:-}")"; then
        echo "$out" | sed "s/^/  ($1) /"
        echo "FAIL ($1): no readable goliath image on the storage disk"
        return 1
    fi
    echo "$out" | sed "s/^/  ($1) /"
    local top
    top="$(echo "$out" | sed -n 's/^  \/\([^\/]*\)\/\{0,1\}$/\1/p' | LC_ALL=C sort | tr '\n' ' ')"
    if echo "$out" | grep -qE '^  /(bin|etc|initramfs)(/|$)'; then
        echo "FAIL ($1): initramfs content is in the saved image: $top"
        return 1
    fi
    if [ "$top" != ".kfs-shadow home var " ]; then
        echo "FAIL ($1): the saved image's root holds '$top', want '.kfs-shadow home var'"
        return 1
    fi
    if echo "$out" | grep -qE '^  /\.kfs-shadow/.'; then
        echo "FAIL ($1): a shadow file outlived its close: $(echo "$out" | grep -E '^  /\.kfs-shadow/.' | head -1)"
        return 1
    fi
    if ! echo "$out" | grep -qx '  /var/boots' || ! echo "$out" | grep -qx '  /home/harland/a'; then
        echo "FAIL ($1): the saved image lacks /var/boots or /home/harland/a"
        return 1
    fi
    echo "PASS ($1): saved image holds only /var and /home: $top"
}

# no_complaints NAME: fail on a kernel line a passing boot never prints
# (kernel_complaints.sh), each named with its count.
no_complaints() {
    bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$WORK/$1.log" && return 0
    echo "FAIL ($1): the kernel complained on the serial console"
    return 1
}

# failed_checks NAME: the Tier-1 checks init failed in NAME's serial log, in
# order, space-separated. init prints "[test] CHECK ... ", then the child's
# output, then its verdict; every failing verdict starts "FAIL (", and may be
# lines after the "[test]" line, so each verdict goes to the last check named.
failed_checks() {
    python3 - "$WORK/$1.log" <<'PY'
import re, sys
text = open(sys.argv[1], "rb").read().decode(errors="replace")
failed = []
for seg in text.split("[test] ")[1:]:
    check = seg.split(" ", 1)[0]
    if re.search(r"(?:^|\s)FAIL \(", seg) and check not in failed:
        failed.append(check)
print(" ".join(failed))
PY
}

# all_passed NAME: pass only if the kernel took no exception, complained of
# nothing, and the suite reported ALL TESTS PASSED. A failed suite's FAIL
# line names its failed checks: the suite tail above can be too short to.
all_passed() {
    if no_exception "$1" && no_complaints "$1" && grep -aq "ALL TESTS PASSED" "$WORK/$1.log"; then
        echo "PASS ($1): init Tier-1 suite: ALL TESTS PASSED"
    else
        if ! grep -aq "ALL TESTS PASSED" "$WORK/$1.log"; then
            local failed
            failed=$(failed_checks "$1")
            echo "FAIL ($1): suite did not report ALL TESTS PASSED${failed:+; failed checks: $failed}"
        fi
        return 1
    fi
}

# stack_ok NAME: tier1's deep_stack_child used 6 MiB of stack and was charged
# for it, and stack_overflow_child's fault was named a stack overflow
# (docs/USER_STACK.md). Their exit codes already fail the suite; this checks
# the kernel's line.
stack_ok() {
    local log="$WORK/$1.log"
    if ! grep -aq "\[deep_stack_child\] PASS" "$log"; then
        grep -a "\[deep_stack_child\]" "$log" | head -3
        echo "FAIL ($1): deep_stack_child did not report PASS"
        return 1
    fi
    if ! grep -aqE "\[fault\] PID [0-9]+: stack overflow" "$log"; then
        grep -a "\[fault\]" "$log" | head -5
        echo "FAIL ($1): no '[fault] PID n: stack overflow' line"
        return 1
    fi
    echo "PASS ($1): 6 MiB of stack, and an overflow reported as one"
}

# write_empty NAME: pass only if indium's write_empty_test checked /var as
# well as /tmp. Its exit code already fails the suite; this
# stops a boot whose storage disk came up from passing on the /tmp leg alone.
write_empty() {
    if grep -aq "\[write_empty_test\] PASS: /tmp and /var" "$WORK/$1.log"; then
        echo "PASS ($1): an empty write_file emptied the file on /tmp and /var"
        return 0
    fi
    grep -a "\[write_empty_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): write_empty_test did not pass on both /tmp and /var"
    return 1
}

# stat_ok NAME: pass only if indium's stat_test checked /var as well as
# /tmp: stat/fstat's size, mtime and mode, and open(O_CREAT)'s
# mode. Its exit code already fails the suite; this stops a boot whose
# storage disk came up from passing on the /tmp leg alone.
stat_ok() {
    if grep -aq "\[stat_test\] PASS: /tmp and /var" "$WORK/$1.log"; then
        echo "PASS ($1): stat and fstat reported size, mtime and mode on /tmp and /var"
        return 0
    fi
    grep -a "\[stat_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): stat_test did not pass on both /tmp and /var"
    return 1
}

# mtime_kept NAME FIRST: pass only if boot NAME (a reboot of FIRST's storage
# disk) read the same mtime for FIRST's /var stat_test file as FIRST wrote
# it with: the file clock's time is persisted, not recomputed. stat_ok has
# already held FIRST's mtime to within a minute of its wall clock.
mtime_kept() {
    local wrote kept
    wrote="$(tr -d '\r' < "$WORK/$2.log" | sed -nE 's/.*\[stat_test\] mtime (\/var\/stat_[0-9]+ [0-9]+).*/\1/p' | head -1)"
    kept="$(tr -d '\r' < "$WORK/$1.log" | sed -nE 's/.*\[stat_test\] kept (\/var\/stat_[0-9]+ [0-9]+).*/\1/p' | head -1)"
    if [ -z "$wrote" ] || [ -z "$kept" ]; then
        grep -a "\[stat_test\]" "$WORK/$2.log" "$WORK/$1.log" | head -6
        echo "FAIL ($1): no /var stat_test mtime written by $2 and read back after the reboot"
        return 1
    fi
    if [ "$wrote" != "$kept" ]; then
        echo "FAIL ($1): $2 wrote '$wrote', the reboot read '$kept'"
        return 1
    fi
    echo "PASS ($1): $2's /var mtime survived the reboot ($kept ns)"
}

# fsync_ok NAME: pass only if indium's fsync_test checked /var as well as
# /tmp: fsync commits a write fd's bytes with it open, and under /var saves
# them. As stat_ok: the /tmp leg alone doesn't pass a boot with storage.
fsync_ok() {
    if grep -aq "\[fsync_test\] PASS: /tmp and /var" "$WORK/$1.log"; then
        echo "PASS ($1): fsync committed an open fd's writes on /tmp and /var"
        return 0
    fi
    grep -a "\[fsync_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): fsync_test did not pass on both /tmp and /var"
    return 1
}

# dir_ok NAME: pass only if indium's dir_test listed /var as well as
# /tmp: ritzlib.fs dir_open / DirIter over O_DIRECTORY and
# getdents64. As stat_ok: the /tmp leg alone doesn't pass a boot with storage.
dir_ok() {
    if grep -aq "\[dir_test\] PASS: /tmp and /var" "$WORK/$1.log"; then
        echo "PASS ($1): dir_open and DirIter listed directories on /tmp and /var"
        return 0
    fi
    grep -a "\[dir_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): dir_test did not pass on both /tmp and /var"
    return 1
}

# seek_ok NAME: pass only if indium's seek_test checked /var as well as
# /tmp: offsets that overflow a position are refused, and calls at the
# largest one answer. As stat_ok: the /tmp leg alone doesn't pass a boot with
# storage.
seek_ok() {
    if grep -aq "\[seek_test\] PASS: /tmp and /var" "$WORK/$1.log"; then
        echo "PASS ($1): lseek refused overflowing offsets on /tmp and /var"
        return 0
    fi
    grep -a "\[seek_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): seek_test did not pass on both /tmp and /var"
    return 1
}

# sys_ok NAME: pass only if indium's /test/sys_test reported PASS: /sys's
# proc, klog, cpu, mem and pci (with each device's bound
# driver) read through open/stat/getdents64, and the read-only rule refused
# a write, create, unlink and rename. Its exit code already fails the suite;
# this names the tree in the boot's own checks, as stat_ok does.
sys_ok() {
    if grep -aq "\[sys_test\] PASS:" "$WORK/$1.log"; then
        echo "PASS ($1): /sys served proc, klog, cpu, mem, pci and refused writes"
        return 0
    fi
    grep -a "\[sys_test\]" "$WORK/$1.log" | head -5
    echo "FAIL ($1): sys_test did not report /sys PASS"
    return 1
}

# spread_ok NAME: pass only if indium's /test/spread_test reported PASS
# (harland docs/SMP_USER.md §5): six busy loops spawned at once
# were homed over every started CPU, and each was killed where it ran.
spread_ok() {
    local line
    line="$(grep -aoE '\[spread_test\] PASS: [0-9]+ loops on [0-9]+ CPUs' "$WORK/$1.log" | head -1)"
    if [ -n "$line" ]; then
        echo "PASS ($1): $line"
        return 0
    fi
    grep -a "\[spread_test\]" "$WORK/$1.log" | head -5
    echo "FAIL ($1): spread_test did not report PASS"
    return 1
}

# batch_spread_ok NAME: pass only if indium's /test/batch_spread_test reported
# PASS (harland docs/SMP_SCALE.md 4.6): batch loops homed together ended up on
# every AP, and the interactive ones beside them kept their homes.
batch_spread_ok() {
    local line
    line="$(grep -aoE '\[batch_spread_test\] PASS: [0-9]+ loops from [0-9]+ to [0-9]+ CPUs in [0-9]+ ms' "$WORK/$1.log" | head -1)"
    if [ -n "$line" ]; then
        echo "PASS ($1): $line"
        return 0
    fi
    grep -a "\[batch_spread_test\]" "$WORK/$1.log" | head -5
    echo "FAIL ($1): batch_spread_test did not report PASS"
    return 1
}

# spawn_storm_ok NAME: pass only if indium's /test/spawn_storm_test reported
# PASS (harland docs/SMP_USER.md §2): a spawner on every CPU at once started
# and collected its children with no more than a fixed few of those calls
# forwarded, and left no process behind.
spawn_storm_ok() {
    local line
    line="$(grep -aoE '\[spawn_storm_test\] PASS: [0-9]+ spawners, [0-9]+ children each in [0-9]+ ms, [0-9]+ forwards' "$WORK/$1.log" | head -1)"
    if [ -n "$line" ]; then
        echo "PASS ($1): $line"
        return 0
    fi
    grep -a "\[spawn_storm_test\]" "$WORK/$1.log" | head -5
    echo "FAIL ($1): spawn_storm_test did not report PASS"
    return 1
}

# pty_poll_ok NAME: pass only if indium's /test/pty_poll_test reported
# PASS with an AP to home its poller on (syscall/runtime/poll.ritz): the
# poller of pty B stayed parked on its home CPU, unwoken, through a flood
# of writes on pty A, and pty B's line woke it there.
pty_poll_ok() {
    local want="the pty B poller slept on its home"
    [ "$SMP_NCPUS" -ge 2 ] || want="one CPU, no AP to home a poller on"
    if grep -aq "\[pty_poll_test\] PASS: .*$want" "$WORK/$1.log"; then
        echo "PASS ($1): pty_poll_test: $want"
        return 0
    fi
    grep -a "\[pty_poll_test\]" "$WORK/$1.log" | head -5
    echo "FAIL ($1): pty_poll_test did not report PASS ($want)"
    return 1
}

# tmp_ok NAME [rebooted]: pass only if indium's tmp_test passed:
# TMPDIR=/tmp, /tmp a 01777 directory, and a file written, read, listed,
# removed and renamed there. With `rebooted` (a second boot of the same
# storage disk), it must also have found the file the boot before left in
# /tmp gone: /tmp is RAM, and no save carries it. Its exit code already
# fails the suite.
tmp_ok() {
    local want="[tmp_test] PASS: /tmp write, read, list, remove, rename"
    [ "${2:-}" = rebooted ] && want="$want; empty after a reboot"
    if grep -aqF "$want" "$WORK/$1.log"; then
        echo "PASS ($1): $want"
        return 0
    fi
    grep -a "\[tmp_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): no '$want'"
    return 1
}

# persist_home_ok NAME [rebooted]: pass only if tier1's persist_test wrote
# /home/harland/a and /var/log/b on the storage disk, moved a file from
# /var into /home and was refused removing either root; with `rebooted`,
# also that it read both files back from the boot before.
persist_home_ok() {
    local want="[persist_test] PASS: /var and /home write, read, rename"
    [ "${2:-}" = rebooted ] && want="$want; both read back after a reboot"
    if grep -aqF "$want" "$WORK/$1.log"; then
        echo "PASS ($1): $want"
        return 0
    fi
    grep -a "\[persist_test\]" "$WORK/$1.log" | head -3
    echo "FAIL ($1): no '$want'"
    return 1
}

# net_nodev NAME: pass only if init ran nettools' ping, udp-send and
# udp-recv and each exited 19 (-Errno.NoDev): a Tier-1 boot runs no ring-2
# service, so NetAttach answers NoDev and each tool ends before it publishes
# a request (docs/RING2_NET.md "Ring-3 tools"). The kernel must
# also have declared all three net calls: an undeclared number logs
# "[syscall] unknown" and answers NoSys, which is not the spec's answer.
net_nodev() {
    local tool rc=0
    for tool in ping udp-send udp-recv; do
        # The tool's own stderr line lands between init's "[test] ... " and
        # its verdict on the one serial console.
        if ! grep -aPzq "\\[test\\] $tool nodev \\.\\.\\. $tool: NetAttach: Errno\\.NoDev [^\\n]*\\(-19\\)\\r?\\nPASS \\(exit=19\\)" "$WORK/$1.log"; then
            grep -a "\[test\] $tool nodev" "$WORK/$1.log" | head -1
            echo "FAIL ($1): $tool did not exit 19 (Errno.NoDev) without the net service"
            rc=1
        fi
    done
    if grep -aqE '\[syscall\] unknown: (224|225|227|228)\b' "$WORK/$1.log"; then
        echo "FAIL ($1): a net call reached the kernel undeclared (NoSys, not NoDev)"
        rc=1
    fi
    [ $rc = 0 ] && echo "PASS ($1): ping, udp-send and udp-recv exit 19 (Errno.NoDev) with no net service"
    return $rc
}

# smp_stacks NAME: pass only if the kernel proved that every
# CPU -smp starts was inside a ring-3 SYSCALL at once, each on its own per-CPU
# stack and with its own saved user frame. The self-test runs after
# ap_boot_all and before init, so it is in every boot's log.
smp_stacks() {
    local line
    # One CPU: main.ritz init_smp runs the self-test only with an AP to run
    # it against, so there is no verdict to want, and any [smp] line is news.
    if [ "$SMP_NCPUS" -le 1 ]; then
        if grep -aq '\[smp\]' "$WORK/$1.log"; then
            grep -a '\[smp\]' "$WORK/$1.log" | head -5
            echo "FAIL ($1): one CPU, but the SMP self-test said something"
            return 1
        fi
        echo "PASS ($1): one CPU, no SMP syscall-stack self-test to run"
        return 0
    fi
    line="$(grep -aoE '\[smp\] syscall stacks OK: [0-9]+ CPUs' "$WORK/$1.log" | head -1)"
    if [ "$line" = "[smp] syscall stacks OK: $SMP_NCPUS CPUs" ]; then
        echo "PASS ($1): $SMP_NCPUS CPUs in ring-3 SYSCALL at once on per-CPU stacks"
    else
        grep -a '\[smp\]' "$WORK/$1.log" | head -5
        echo "FAIL ($1): no per-CPU syscall stack verdict for $SMP_NCPUS CPUs (got: ${line:-none})"
        return 1
    fi
}

# user_guards_on NAME: pass only if every CPU -smp starts holds the CR4 guards
# (SMEP, SMAP, UMIP) its CPU model has, by the kernel's own line. Under
# `-cpu host` those are the host's; for a named model the line must be there
# with the CPU count, whatever guards it names.
user_guards_on() {
    local line flag
    line="$(grep -aoE '\[cpu-state\] guards on:[A-Za-z ]+; [0-9]+ CPUs' "$WORK/$1.log" | head -1)"
    if [ "${line##*; }" != "$SMP_NCPUS CPUs" ]; then
        echo "FAIL ($1): no guards line for $SMP_NCPUS CPUs (got: ${line:-none})"
        return 1
    fi
    if [ "${ACCEL_ARGS[-1]}" = host ]; then
        for flag in smep smap umip; do
            grep -m1 '^flags' /proc/cpuinfo | grep -qw "$flag" || continue
            if ! grep -qw "${flag^^}" <<<"$line"; then
                echo "FAIL ($1): the host has ${flag^^}, but not every CPU turned it on (got: $line)"
                return 1
            fi
        done
    fi
    echo "PASS ($1): ${line#*] }"
}

# mbox_round_trip NAME: pass only if every AP -smp starts answered the BSP's
# pings over its mailbox from its idle loop (docs/SMP_USER.md
# §6): one "[mbox] round trip OK: cpu K answered 64 pings" line per AP, K
# distinct (the crash-ring dump repeats each line). At one CPU there is no
# AP, and the kernel must say "[mbox] no APs to ping" instead.
mbox_round_trip() {
    local want=$((SMP_NCPUS - 1)) got
    if grep -aq '\[mbox\] round trip FAIL' "$WORK/$1.log"; then
        grep -a '\[mbox\]' "$WORK/$1.log" | head -5
        echo "FAIL ($1): an AP did not answer the BSP's pings over its mailbox"
        return 1
    fi
    if [ "$want" -le 0 ]; then
        if grep -aq '\[mbox\] no APs to ping' "$WORK/$1.log"; then
            echo "PASS ($1): one CPU, no AP to ping over the mailbox"
            return 0
        fi
        echo "FAIL ($1): one CPU, but no \"[mbox] no APs to ping\" line"
        return 1
    fi
    got="$(grep -aoE '\[mbox\] round trip OK: cpu [0-9]+ answered 64 pings' "$WORK/$1.log" | sort -u | wc -l)"
    if [ "$got" = "$want" ]; then
        echo "PASS ($1): all $want APs answered 64 pings each over their mailboxes"
        return 0
    fi
    grep -a '\[mbox\]' "$WORK/$1.log" | head -5
    echo "FAIL ($1): $got of $want APs answered the mailbox round trip"
    return 1
}

# tlb_owner_unmap NAME: pass only if every AP -smp starts unmapped a page
# from a space it had loaded, on the BSP's UNMAP request, and saw a
# kernel-half unmap (docs/SMP_USER.md §3, §6): per AP one
# "[tlb] owner unmap OK: cpu K saw the unmap" and one "[tlb] kernel invlpg
# OK: cpu K saw the unmap" line, K distinct, and no FAIL. With PCID
# each AP must also pass "[tlb] lazy reload OK: cpu K saw the
# unmap": it keeps tagged entries after it drops the space, and the
# load-time generation check must drop them before it reads the remapped
# page (without PCID the drop's CR3 load flushes and it passes too). At one
# CPU the kernel must say "[tlb] no APs for the owner unmap" instead. At any
# count, vmm_free_pml4's lazy-CR3 assert ("[vmm] vmm_free_pml4: ... still
# loaded") must never fire: a CPU kept a space loaded that was being freed.
tlb_owner_unmap() {
    local want=$((SMP_NCPUS - 1)) owner kernel lazy
    if grep -aq '\[vmm\] vmm_free_pml4: .* still loaded' "$WORK/$1.log"; then
        grep -a '\[vmm\] vmm_free_pml4' "$WORK/$1.log" | head -5
        echo "FAIL ($1): a PML4 was freed while a CPU still had it loaded"
        return 1
    fi
    if grep -aq '\[tlb\] .* FAIL' "$WORK/$1.log"; then
        grep -a '\[tlb\]' "$WORK/$1.log" | head -5
        echo "FAIL ($1): an AP missed an unmap (owner-side UNMAP or KERNEL_INVLPG)"
        return 1
    fi
    if [ "$want" -le 0 ]; then
        if grep -aq '\[tlb\] no APs for the owner unmap' "$WORK/$1.log"; then
            echo "PASS ($1): one CPU, no AP for the owner unmap"
            return 0
        fi
        echo "FAIL ($1): one CPU, but no \"[tlb] no APs for the owner unmap\" line"
        return 1
    fi
    owner="$(grep -aoE '\[tlb\] owner unmap OK: cpu [0-9]+ saw the unmap' "$WORK/$1.log" | sort -u | wc -l)"
    kernel="$(grep -aoE '\[tlb\] kernel invlpg OK: cpu [0-9]+ saw the unmap' "$WORK/$1.log" | sort -u | wc -l)"
    lazy="$(grep -aoE '\[tlb\] lazy reload OK: cpu [0-9]+ saw the unmap' "$WORK/$1.log" | sort -u | wc -l)"
    if [ "$owner" = "$want" ] && [ "$kernel" = "$want" ] && [ "$lazy" = "$want" ]; then
        echo "PASS ($1): all $want APs saw the owner-side unmap, the kernel-half one and the lazy reload"
        return 0
    fi
    grep -a '\[tlb\]' "$WORK/$1.log" | head -8
    echo "FAIL ($1): $owner (owner), $kernel (kernel) and $lazy (lazy) of $want APs passed"
    return 1
}

# smp_user NAME: pass only if user processes ran pinned to an AP
# (docs/SMP_USER.md §6; the boot carries \harland\smp-user or the
# `smp-user` word). With APs, one on the BSP and one on the last AP (index
# NCPUS - 1) each made 100000 forwarded and 100000 local test syscalls at
# once, every count exact: "[smp-user] concurrent syscalls OK: cpu0 100000
# cpuK 100000, forwarded F". The same run read back through the forwarding
# counters (/sys/cpu/K/forwards, /sys/syscall/<nr>/forwarded, the process's
# row) counts the AP process's 100001 forwards and none of the local calls:
# "[smp-user] forwarding counters OK: pid P forwards 100001, cpuK forwards
# 100001, SmpUser forwarded 100001, SmpUserLocal forwarded 0 of L". At one CPU the pinned spawn must have fallen
# back to the BSP: "[smp-user] single CPU: pinned spawn ran on the BSP".
# With APs, a process parked on cpu K must also have been woken from the BSP
# and resumed on cpu K, and one parked on the BSP woken from cpu K (test
# (b)): "[smp-user] cross-CPU wake OK: woken on cpu K by cpu 0, on cpu 0 by
# cpu K". Test (d): a spinner on cpu K kept it over 90% busy for a second
# (/sys/cpu/K/busy_ns), and with a third CPU an AP with nothing on it stayed
# under 10%: "[smp-user] cpu time OK: cpu K busy B%, idle cpu J busy I%".
# ClockGettime on cpu K forwards nothing, CLOCK_MONOTONIC or
# CLOCK_REALTIME: "[smp-user] clock OK: cpu K monotonic forwarded 0,
# realtime forwarded 0". Nor do the display session's pointer-path calls:
# "[smp-user] display OK: cpu K FbEpoch, FbPresent, InputPoll and InputRead
# forwarded 0". With two APs that take ordinary work (four CPUs, one of them
# isolated), a pair of processes on them echoes bytes over pipes and a pty,
# streams a checked megabyte through a pipe, answers messages over a channel
# and takes turns on an shm page, none of it forwarded: "[smp-user] queues
# OK: cpu K and cpu J pipe, pty, channel and shm forwarded 0". An AP's four cache-hit Lstats and four
# Reads of an open file and its Close forward nothing, and the close's
# hold is released by the next forwarded call: "[smp-user] fs OK: cpu K
# lstat forwarded 0, read forwarded 0, close forwarded 0". Of a file in the
# storage pool only the first Lstat of each path forwards, and the one Read,
# one Fstat and one Open after another process wrote to it: "[smp-user] pool
# fs OK: cpu K lstat forwarded 2 of 8, read forwarded 1 of 5, fstat forwarded
# 1 of 5, close forwarded 0, first_link forwarded 4 of 10, open forwarded 2
# of 7". The other Open is the file's first; the FirstLinks are each missing
# name's first, and the one after another CPU made a link there. Locking a
# home zeroes the copy an open fd shares of a file in it: "[smp-user] home
# lock OK: an open file's copy wiped". A
# homes lock owed where nothing may sleep (a tied group's end on the exit
# path) locks nothing at once and is made at the pool's thread's turn:
# "[smp-user] owed home lock OK: made at the pool's thread's turn".
# With three CPUs or more the boot isolates cpu ISOLATE_CPU, and a thread
# pinned there must have taken no timer tick and no interrupt in 10 s, while
# two sharing the last AP preempted each other: "[isolated-core] OK: cpu 1 max gap
# A us, N long; shared cpu K max gap B us, M long; cpu 1 ticks 0". With
# fewer the kernel isolates nothing and says it skipped the test.
# The concurrent test's "[smp-user] progress:" lines only keep the log from
# going idle for BOOT_STALL; a failure shows the other lines.
smp_user_lines() {
    grep -a '\[smp-user\]' "$WORK/$1.log" | grep -av '\[smp-user\] progress:'
}

smp_user() {
    local last=$((SMP_NCPUS - 1)) line counters wake cputime clock fs iso
    if grep -aq '\[smp-user\] FAIL' "$WORK/$1.log"; then
        smp_user_lines "$1" | head -5
        echo "FAIL ($1): the smp-user boot test failed"
        return 1
    fi
    if [ "$last" -le 0 ]; then
        if grep -aq '\[smp-user\] single CPU: pinned spawn ran on the BSP' "$WORK/$1.log"; then
            echo "PASS ($1): one CPU, the pinned spawn ran on the BSP"
            return 0
        fi
        echo "FAIL ($1): one CPU, but no \"[smp-user] single CPU\" line"
        return 1
    fi
    line="$(grep -aoE '\[smp-user\] concurrent syscalls OK: cpu0 100000 cpu[0-9]+ 100000, forwarded [0-9]+' "$WORK/$1.log" | head -1)"
    if ! printf '%s\n' "$line" | grep -q " cpu$last 100000,"; then
        smp_user_lines "$1" | head -5
        echo "FAIL ($1): no concurrent-syscalls verdict for a process on cpu $last (got: ${line:-none})"
        return 1
    fi
    counters="$(grep -aoE '\[smp-user\] forwarding counters OK: pid [0-9]+ forwards 100001, cpu[0-9]+ forwards 100001, SmpUser forwarded 100001, SmpUserLocal forwarded 0 of [0-9]+' "$WORK/$1.log" | head -1)"
    if ! printf '%s\n' "$counters" | grep -q " cpu$last forwards 100001,"; then
        smp_user_lines "$1" | head -6
        echo "FAIL ($1): no forwarding-counters verdict for a process on cpu $last (got: ${counters:-none})"
        return 1
    fi
    wake="$(grep -aoE '\[smp-user\] cross-CPU wake OK: woken on cpu [0-9]+ by cpu [0-9]+, on cpu [0-9]+ by cpu [0-9]+' "$WORK/$1.log" | head -1)"
    if [ "$wake" != "[smp-user] cross-CPU wake OK: woken on cpu $last by cpu 0, on cpu 0 by cpu $last" ]; then
        smp_user_lines "$1" | head -5
        echo "FAIL ($1): no cross-CPU wake verdict for a process on cpu $last (got: ${wake:-none})"
        return 1
    fi
    cputime="$(grep -aoE '\[smp-user\] cpu time OK: cpu [0-9]+ busy [0-9]+%(, idle cpu [0-9]+ busy [0-9]+%)?' "$WORK/$1.log" | head -1)"
    if ! printf '%s\n' "$cputime" | grep -q "cpu time OK: cpu $last busy " ||
       { [ "$last" -ge 2 ] && ! printf '%s\n' "$cputime" | grep -q ", idle cpu "; }; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no busy/idle verdict for cpu $last (got: ${cputime:-none})"
        return 1
    fi
    clock="$(grep -aoE '\[smp-user\] clock OK: cpu [0-9]+ monotonic forwarded 0, realtime forwarded 0' "$WORK/$1.log" | head -1 | tr -d '\r')"
    if [ "$clock" != "[smp-user] clock OK: cpu $last monotonic forwarded 0, realtime forwarded 0" ]; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no clock verdict for cpu $last (got: ${clock:-none})"
        return 1
    fi
    display="$(grep -aoE '\[smp-user\] display OK: cpu [0-9]+ FbEpoch, FbPresent, InputPoll and InputRead forwarded 0' "$WORK/$1.log" | head -1 | tr -d '\r')"
    if [ "$display" != "[smp-user] display OK: cpu $last FbEpoch, FbPresent, InputPoll and InputRead forwarded 0" ]; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no display-call verdict for cpu $last (got: ${display:-none})"
        return 1
    fi
    if [ "$last" -ge 3 ] && ! grep -aqE "\[smp-user\] queues OK: cpu $last and cpu [0-9]+ pipe, pty, channel and shm forwarded 0" "$WORK/$1.log"; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no two-AP pipe, pty, channel and shm verdict for cpu $last"
        return 1
    fi
    fs="$(grep -aoE '\[smp-user\] fs OK: cpu [0-9]+ lstat forwarded 0, read forwarded 0, close forwarded 0' "$WORK/$1.log" | head -1 | tr -d '\r')"
    if [ "$fs" != "[smp-user] fs OK: cpu $last lstat forwarded 0, read forwarded 0, close forwarded 0" ]; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no fs verdict for cpu $last (got: ${fs:-none})"
        return 1
    fi
    if ! grep -aqF "[smp-user] pool fs OK: cpu $last lstat forwarded 2 of 8, read forwarded 1 of 5, fstat forwarded 1 of 5, close forwarded 0, first_link forwarded 4 of 10, open forwarded 2 of 7" "$WORK/$1.log"; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no pool fs verdict for cpu $last"
        return 1
    fi
    if ! grep -aqF "[smp-user] home lock OK: an open file's copy wiped" "$WORK/$1.log"; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no home lock verdict"
        return 1
    fi
    if ! grep -aqE "\[smp-user\] owed home lock OK: made at the pool's thread's turn" "$WORK/$1.log"; then
        smp_user_lines "$1" | head -8
        echo "FAIL ($1): no owed home lock verdict"
        return 1
    fi
    if [ -n "$ISOLATE_WORD" ]; then
        iso="$(grep -aoE '\[isolated-core\] OK: cpu [0-9]+ max gap [0-9]+ us, [0-9]+ long; shared cpu [0-9]+ max gap [0-9]+ us, [0-9]+ long; cpu [0-9]+ ticks 0' "$WORK/$1.log" | head -1)"
        if ! printf '%s\n' "$iso" | grep -qE "^\[isolated-core\] OK: cpu $ISOLATE_CPU .*; shared cpu $last .*; cpu $ISOLATE_CPU ticks 0\$"; then
            grep -a '\[isolated-core\]' "$WORK/$1.log" | head -5
            echo "FAIL ($1): no isolated-core verdict for cpu $ISOLATE_CPU against cpu $last (got: ${iso:-none})"
            return 1
        fi
    else
        iso="$(grep -aoE '\[isolated-core\] skipped: .*' "$WORK/$1.log" | head -1 | tr -d '\r')"
        if [ -z "$iso" ]; then
            echo "FAIL ($1): $SMP_NCPUS CPUs isolate nothing, but no \"[isolated-core] skipped\" line"
            return 1
        fi
    fi
    echo "PASS ($1): $line"
    echo "PASS ($1): $counters"
    echo "PASS ($1): $wake"
    echo "PASS ($1): $cputime"
    echo "PASS ($1): $clock"
    echo "PASS ($1): $fs"
    grep -aoE '\[smp-user\] queues (OK: .* forwarded 0|skipped: no second AP)' "$WORK/$1.log" | head -1 | sed "s/^/PASS ($1): /"
    echo "PASS ($1): $iso"
    return 0
}

# sysret_ring0 NAME: pass only if the "sysret" self-test's non-canonical
# return RIP faulted in ring 0 at syscall_exit_iret (CS 8), the path its
# fixup covers and TCG never takes.
sysret_ring0() {
    local line
    line="$(grep -a '\[sysret\] SYSRETQ fast path OK' "$WORK/$1.log" | head -1 | tr -d '\r')"
    if printf '%s\n' "$line" | grep -qE ' CS 8$'; then
        echo "PASS ($1): the non-canonical syscall return faulted in ring 0 and was the user's: $line"
    else
        echo "FAIL ($1): no ring-0 (CS 8) verdict from the sysret self-test (got: ${line:-none})"
        return 1
    fi
}

rc=0
HIGH_MEM=0
[ "$(mem_mib "$MEM")" -gt 4096 ] 2>/dev/null && HIGH_MEM=1

if [ "$BOOT_NATIVE" = 1 ] || [ "$MODE" = kvm ]; then
    mkdir -p "$WORK/esp-native/EFI/BOOT" "$WORK/esp-native/harland"
    cp "$LOADER_EFI" "$WORK/esp-native/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$WORK/esp-native/harland/kernel.elf"
    : > "$WORK/esp-native/harland/klog-dump"
    : > "$WORK/esp-native/harland/boot-test"
    : > "$WORK/esp-native/harland/smp-user"
    # log-input: key_received reads the injected key off the kernel's log.
    printf '%s\n' "log-input $ISOLATE_WORD" > "$WORK/esp-native/harland/cmdline"
fi

if [ "$MODE" = kvm ]; then
    # The native ESP under KVM: the boot self-tests, with the
    # non-canonical return RIP's fault taken in ring 0 at syscall_exit_iret.
    # A real storage disk booted twice: what boot 1 left in
    # /tmp must be gone in boot 2, while its /var survives.
    # -o size=, so the image is the last argument, as the boot tests' qemu-img
    # stubs (projects/ritz/tools/test_ci_*_boot.py) expect: a trailing 64M
    # made a file named 64M in their working directory.
    qemu-img create -q -f qcow2 -o size=64M "$WORK/kvm-storage.qcow2" \
        || { echo "FAIL: qemu-img create failed"; exit 1; }
    KVM_STORAGE=(-drive "file=$WORK/kvm-storage.qcow2,format=qcow2,if=none,id=persist"
                 -device "virtio-blk-pci,drive=persist,disable-legacy=on")
    boot kvm "$WORK/esp-native" ",disable-legacy=on,queue-size=1024" \
        "${KVM_STORAGE[@]}" || rc=1
    boot_tests_passed kvm || rc=1
    wall_clock kvm || rc=1
    # The host CPU is where PCID/INVPCID can actually be enabled: the
    # owner-side unmap and the kernel-half flush are the proof,
    # and the mailbox round trip is what serves them. They run on every
    # boot; check their verdicts here, where the tagged path is live.
    user_guards_on kvm || rc=1
    mbox_round_trip kvm || rc=1
    tlb_owner_unmap kvm || rc=1
    smp_user kvm || rc=1
    sysret_ring0 kvm || rc=1
    no_exception kvm || rc=1
    all_passed kvm || rc=1
    stack_ok kvm || rc=1
    persisted kvm 1 || rc=1
    tmp_ok kvm || rc=1
    persist_home_ok kvm || rc=1
    sys_ok kvm || rc=1
    spread_ok kvm || rc=1
    batch_spread_ok kvm || rc=1
    spawn_storm_ok kvm || rc=1
    pty_poll_ok kvm || rc=1
    stat_ok kvm || rc=1
    seek_ok kvm || rc=1
    boot kvm-reboot "$WORK/esp-native" ",disable-legacy=on,queue-size=1024" \
        "${KVM_STORAGE[@]}" || rc=1
    all_passed kvm-reboot || rc=1
    no_exception kvm-reboot || rc=1
    persisted kvm-reboot 2 || rc=1
    tmp_ok kvm-reboot rebooted || rc=1
    persist_home_ok kvm-reboot rebooted || rc=1
    sys_ok kvm-reboot || rc=1
    spread_ok kvm-reboot || rc=1
    batch_spread_ok kvm-reboot || rc=1
    spawn_storm_ok kvm-reboot || rc=1
    wall_clock kvm-reboot || rc=1
    stat_ok kvm-reboot || rc=1
    mtime_kept kvm-reboot kvm || rc=1
    exit $rc
fi

if [ "$BOOT_NATIVE" = 1 ]; then
    qemu-img create -q -f qcow2 -o size=64M "$WORK/native-storage.qcow2" \
        || { echo "FAIL: qemu-img create failed"; exit 1; }
    boot native "$WORK/esp-native" ",disable-legacy=on,queue-size=1024" \
        -drive "file=$WORK/native-storage.qcow2,format=qcow2,throttling.iops-total=10,if=none,id=persist" \
        -device "virtio-blk-pci,drive=persist,disable-legacy=on" || rc=1
    all_passed native || rc=1
    stack_ok native || rc=1
    net_nodev native || rc=1
    write_empty native || rc=1
    stat_ok native || rc=1
    fsync_ok native || rc=1
    dir_ok native || rc=1
    seek_ok native || rc=1
    tmp_ok native || rc=1
    persist_home_ok native || rc=1
    sys_ok native || rc=1
    spread_ok native || rc=1
    batch_spread_ok native || rc=1
    spawn_storm_ok native || rc=1
    pty_poll_ok native || rc=1
    boot_tests_passed native || rc=1
    entropy_source_ok native || rc=1
    wall_clock native || rc=1
    smp_stacks native || rc=1
    user_guards_on native || rc=1
    mbox_round_trip native || rc=1
    tlb_owner_unmap native || rc=1
    smp_user native || rc=1
    ring_holds_boot native || rc=1
    blk_transport native modern || rc=1
    slow_disk native || rc=1
    blk_no_timeout native || rc=1
    key_received native || rc=1
    preempted native || rc=1
    powered_off native || rc=1
    [ "$HIGH_MEM" = 1 ] && { high_memory native || rc=1; }
fi

if [ "$MODE" != native ]; then
    mkdir -p "$WORK/esp-grub/EFI/BOOT"
    # A standalone GRUB image loads no video driver by itself; without one
    # it can't honour the kernel's multiboot2 framebuffer request.
    cat > "$WORK/grub.cfg" <<EOF
set timeout=0
insmod all_video
menuentry "Harland" { multiboot2 /boot/harland.elf boot-test smp-user log-input $ISOLATE_WORD; boot; }
EOF
    grub-mkstandalone -O x86_64-efi -o "$WORK/esp-grub/EFI/BOOT/BOOTX64.EFI" \
        "boot/grub/grub.cfg=$WORK/grub.cfg" "boot/harland.elf=$KERNEL_ELF" \
        || setup_error "grub-mkstandalone failed"
    qemu-img create -q -f qcow2 -o size=64M "$WORK/storage.qcow2" \
        || { echo "FAIL: qemu-img create failed"; exit 1; }
    # Writes throttled to 8 KiB/s until boot() lifts it: QEMU holds a write
    # until the bytes before it have drained, so the virtio-blk-burst boot
    # test's second 63.5 KiB write waits ~7.8 s, past the driver's 2 s slow
    # mark, which throttled_writes needs.
    STORAGE=(-drive "file=$WORK/storage.qcow2,format=qcow2,if=none,id=storage,throttling.bps-write=8192"
             -device "virtio-blk-pci,drive=storage")
fi

if [ "$BOOT_GRUB" = 1 ]; then
    boot grub "$WORK/esp-grub" "" "${STORAGE[@]}" || rc=1
    # The framebuffer must come from the multiboot2 tag, not just be absent
    # and tolerated.
    if grep -aq "\[OK\] Display driver" "$WORK/grub.log"; then
        grep -aA1 "\[OK\] Display driver" "$WORK/grub.log" | grep -a "Resolution" | sed 's/^ */      grub framebuffer: /'
    else
        echo "FAIL (grub): display driver did not come up from the multiboot2 framebuffer tag"
        rc=1
    fi
    all_passed grub || rc=1
    stack_ok grub || rc=1
    net_nodev grub || rc=1
    write_empty grub || rc=1
    stat_ok grub || rc=1
    fsync_ok grub || rc=1
    dir_ok grub || rc=1
    seek_ok grub || rc=1
    tmp_ok grub || rc=1
    persist_home_ok grub || rc=1
    sys_ok grub || rc=1
    spread_ok grub || rc=1
    batch_spread_ok grub || rc=1
    spawn_storm_ok grub || rc=1
    boot_tests_passed grub || rc=1
    entropy_source_ok grub || rc=1
    wall_clock grub || rc=1
    smp_stacks grub || rc=1
    user_guards_on grub || rc=1
    mbox_round_trip grub || rc=1
    tlb_owner_unmap grub || rc=1
    smp_user grub || rc=1
    blk_transport grub legacy || rc=1
    key_received grub || rc=1
    preempted grub || rc=1
    powered_off grub || rc=1
    persisted grub 1 || rc=1
    blk_no_timeout grub || rc=1
    throttled_writes grub || rc=1
    throttle_lifted grub || rc=1
    converted grub no || rc=1
    saved_subtree grub || rc=1
    pool_clean grub || rc=1
    [ "$HIGH_MEM" = 1 ] && { high_memory grub || rc=1; }

    # The same storage disk, booted again: the image survives the reboot
    boot grub-reboot "$WORK/esp-grub" "" "${STORAGE[@]}" || rc=1
    all_passed grub-reboot || rc=1
    boot_tests_passed grub-reboot || rc=1
    smp_stacks grub-reboot || rc=1
    user_guards_on grub-reboot || rc=1
    mbox_round_trip grub-reboot || rc=1
    tlb_owner_unmap grub-reboot || rc=1
    smp_user grub-reboot || rc=1
    persisted grub-reboot 2 || rc=1
    blk_no_timeout grub-reboot || rc=1
    throttled_writes grub-reboot || rc=1
    throttle_lifted grub-reboot || rc=1
    tmp_ok grub-reboot rebooted || rc=1
    persist_home_ok grub-reboot rebooted || rc=1
    sys_ok grub-reboot || rc=1
    spread_ok grub-reboot || rc=1
    batch_spread_ok grub-reboot || rc=1
    spawn_storm_ok grub-reboot || rc=1
    saved_subtree grub-reboot || rc=1
    pool_clean grub-reboot || rc=1
    wall_clock grub-reboot || rc=1
    stat_ok grub-reboot || rc=1
    mtime_kept grub-reboot grub || rc=1
    # A machine whose storage is still a Goliath 1 image: the pool above
    # taken back to one (goliath2 export-g1) boots once through the
    # conversion, and the boot after finds a pool. Both boot an older
    # command line, `home-mount` included.
    mkdir -p "$WORK/esp-grub-home/EFI/BOOT"
    sed 's|boot-test smp-user|home-mount boot-test smp-user|' "$WORK/grub.cfg" > "$WORK/grub-home.cfg"
    grub-mkstandalone -O x86_64-efi -o "$WORK/esp-grub-home/EFI/BOOT/BOOTX64.EFI" \
        "boot/grub/grub.cfg=$WORK/grub-home.cfg" "boot/harland.elf=$KERNEL_ELF" \
        || setup_error "grub-mkstandalone failed"
    g1raw="$WORK/storage-g1.raw"
    qemu-img convert -f qcow2 -O raw "$WORK/storage.qcow2" "$WORK/storage-pool.raw" \
        || { echo "FAIL: qemu-img convert failed"; exit 1; }
    "$GOLIATH2" export-g1 "$WORK/storage-pool.raw" "$g1raw" --size 64M \
        || { echo "FAIL (grub-g1): goliath2 export-g1 failed"; rc=1; }
    qemu-img convert -f raw -O qcow2 "$g1raw" "$WORK/storage-g1.qcow2" \
        || { echo "FAIL: qemu-img convert failed"; exit 1; }
    STORAGE_G1=(-drive "file=$WORK/storage-g1.qcow2,format=qcow2,if=none,id=storage"
                -device "virtio-blk-pci,drive=storage")
    boot grub-g1 "$WORK/esp-grub-home" "" "${STORAGE_G1[@]}" || rc=1
    all_passed grub-g1 || rc=1
    home_mount_logged grub-g1 || rc=1
    converted grub-g1 yes || rc=1
    persisted grub-g1 3 || rc=1
    persist_home_ok grub-g1 rebooted || rc=1
    saved_subtree grub-g1 "$WORK/storage-g1.qcow2" || rc=1
    pool_clean grub-g1 "$WORK/storage-g1.qcow2" || rc=1
    boot grub-g1-reboot "$WORK/esp-grub-home" "" "${STORAGE_G1[@]}" || rc=1
    all_passed grub-g1-reboot || rc=1
    home_mount_logged grub-g1-reboot || rc=1
    persist_home_ok grub-g1-reboot rebooted || rc=1
    converted grub-g1-reboot no || rc=1
    persisted grub-g1-reboot 4 || rc=1
    saved_subtree grub-g1-reboot "$WORK/storage-g1.qcow2" || rc=1
fi

exit $rc
