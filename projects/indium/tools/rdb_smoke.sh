#!/usr/bin/env bash
# Boot the `make shell` image with COM2 on two FIFOs and debug a program on
# it from the host with rdb (projects/rdb/DESIGN.md).
# tools/shell_session.py drives RZSH over COM1; after the prompt this types
#   trace /test/hello
# which holds hello before its first instruction, and runs
#   rdb --pipe FIFOS --batch SESSION hello.elf
# over COM2: break at main, continue to it, step one instruction, the
# registers, the stack, where, a source-line step, where again, then
# continue to the exit. It checks rdb's transcript (the stop in main with its
# hello.ritz line, the source-line step, `exited with code 0`) and that hello
# printed on the console before rzsh's next prompt; then `exit` powers off.
# Before that it debugs hello by hand, with a pause between two requests longer
# than the kernel waits for a debugger's first one, and traces it with nothing
# but noise on the line, which buys it no time.
# The image's ritz1-built hello carries .debug_line, so rdb names where each
# stop is in the source.
#
# Usage: tools/rdb_smoke.sh
#        SKIP_BUILD=1      consume build/boot/shell, its storage disk and a
#                          built rdb
#        HELLO_ELF=F       the host's copy of the guest's /test/hello (default:
#                          build/initramfs-test/hello.elf)
#        BOOT_TIMEOUT=N    seconds to wait for each prompt (default 300;
#                          TCG: x4)
#        KEEP_WORK=DIR     copy the transcripts (rdb_smoke.log, rdb.out) into DIR
#        SHELL_BOOT=D      the boot volume: D.img is booted, packed from the
#                          directory D, with the root pool D.goliath
#                          (default build/boot/shell)
#        SHELL_STORAGE=F   the persistent disk (default build/shell-storage.qcow2)
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#
# Exit: 0 = every check passed; 1 = a check or a build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
WORKSPACE="$(dirname "$PROJECTS_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
TIMEOUT="${BOOT_TIMEOUT:-300}"
SHELL_BOOT="${SHELL_BOOT:-$INDIUM_DIR/build/boot/shell}"
SHELL_STORAGE="${SHELL_STORAGE:-$INDIUM_DIR/build/shell-storage.qcow2}"
RDB="$PROJECTS_DIR/rdb/build/debug/rdb"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
. "$PROJECTS_DIR/harland/tools/qemu_epoll.sh"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

if [ "${SKIP_BUILD:-0}" != "1" ]; then
    command -v make >/dev/null || setup_error "make not found"
    make -C "$INDIUM_DIR" shell-image OVMF_CODE="$OVMF_CODE" \
        SHELL_BOOT="$SHELL_BOOT" SHELL_STORAGE="$SHELL_STORAGE" \
        || { echo "FAIL: building the shell image failed"; exit 1; }
    (cd "$WORKSPACE" && ./rz build rdb) || { echo "FAIL: building rdb failed"; exit 1; }
fi
for f in "$SHELL_BOOT.img" "$SHELL_BOOT.goliath"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f (run make shell-image)"; exit 1; }
done
[ -f "$SHELL_STORAGE" ] || { echo "FAIL: not built: $SHELL_STORAGE (run make shell-image)"; exit 1; }
[ -x "$RDB" ] || { echo "FAIL: not built: $RDB (run ./rz build rdb)"; exit 1; }
# The image's /test/hello is the staged fixture, its .elf dropped.
HELLO_ELF="${HELLO_ELF:-$INDIUM_DIR/build/initramfs-test/hello.elf}"
[ -f "${HELLO_ELF:-}" ] || { echo "FAIL: no host copy of /test/hello (set HELLO_ELF)"; exit 1; }

mapfile -t QEMU_ARGV < <(make -s -C "$INDIUM_DIR" print-shell-qemu \
    OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$SHELL_BOOT" SHELL_STORAGE="$SHELL_STORAGE") \
    || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
# The machine chose its accelerator (tools/qemu_accel.sh): KVM where it
# works, else TCG.
MODE=TCG
for word in "${QEMU_ARGV[@]}"; do
    if [ "$word" = kvm ]; then MODE=KVM; fi
done
if [ "$MODE" = TCG ]; then
    TIMEOUT=$((TIMEOUT * 4))
fi
QEMU_ARGV+=("-display" "none")
echo "boot: $MODE"

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$WORK"/rdb.out "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
LOG="$WORK/rdb_smoke.log"
ARGV_FILE="$WORK/qemu.argv"
printf '%s\n' "${QEMU_ARGV[@]}" > "$ARGV_FILE"
BATCH="$WORK/session.rdb"
cat > "$BATCH" <<'RDB'
# hello is held at its entry: run it to main, one instruction on, look, then
# step by source line and look again.
break main
continue
stepi
regs
x $rsp 32
where
step
where
continue
RDB

echo "--- boot: shell, then rdb over COM2 (timeout ${TIMEOUT}s per prompt)"
RDB_PIPE="$WORK/com2" python3 - "$LOG" "$TIMEOUT" "$ARGV_FILE" "$HARLAND_TOOLS" \
    "$RDB" "$WORK/com2" "$BATCH" "$HELLO_ELF" "$WORK/rdb.out" <<'PY'
import os
import subprocess
import sys
import threading
import time

log, timeout, argv_file, tools_dir = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
rdb, pipe, batch, hello, rdb_out = sys.argv[5:10]
sys.path.insert(0, tools_dir)
import shell_session as ss

qemu = open(argv_file).read().splitlines()

# What rdb's transcript must hold, in order: the stop at main at its source
# line, a step of one instruction, the registers, the stack, the place, a
# source-line step that stays in hello.ritz, and the exit.
RDB_MARKERS = (
    ("breakpoint at 0x", "break main resolves main"),
    (" in main at ", "continue stops in main at a source line"),
    ("hello.ritz:", "the stop names hello.ritz"),
    ("stopped at 0x", "stepi stops again"),
    ("rsp 0x", "regs lists rsp"),
    ("rip 0x", "regs lists rip"),
    (" in main", "where names main"),
    ("hello.ritz:", "where names a hello.ritz line"),
    ("stopped at 0x", "step stops on another source line"),
    ("hello.ritz:", "the step stays in hello.ritz"),
    ("exited with code 0", "the last continue runs hello to its exit"),
)


# Longer than DEBUGGER_WAIT_US (harland kernel/src/debug/rdb.ritz).
THINKING_SECS = 8


def slow_debugger(con, t):
    """A debugger that has sent a request may take its time over the next."""
    con.type_line("trace /test/hello")
    with open(pipe + ".in", "wb", buffering=0) as to_stub, \
            open(pipe + ".out", "rb", buffering=0) as from_stub:
        to_stub.write(b"$?#3f")
        heard = b""
        while b"+$S05#b8" not in heard:
            heard += from_stub.read(1)
        time.sleep(THINKING_SECS)
        to_stub.write(b"$c#63")
        out = con.expect(ss.PROMPT, t)
        if out is None or b"Hello, Harland!" not in out:
            print(f"FAIL: a debugger silent for {THINKING_SECS}s after its first request keeps the program")
            return 1
        while b"$W00#b7" not in heard:
            heard += from_stub.read(1)
    print(f"PASS: a debugger silent for {THINKING_SECS}s after its first request keeps the program")
    return 0


def noisy_line(con, t):
    """Bytes without end, and the stub's own report echoed back, are no
    debugger: the program is killed on time."""
    quiet = threading.Event()

    def noise():
        fd = os.open(pipe + ".in", os.O_RDWR | os.O_NONBLOCK)
        while not quiet.is_set():
            try:
                os.write(fd, b"x\xff$S05#b8+-")
            except BlockingIOError:
                time.sleep(0.001)
        os.close(fd)

    def listen():
        fd = os.open(pipe + ".out", os.O_RDONLY | os.O_NONBLOCK)
        while not quiet.is_set():
            try:
                os.read(fd, 4096)
            except BlockingIOError:
                time.sleep(0.001)
        os.close(fd)

    ends = [threading.Thread(target=noise), threading.Thread(target=listen)]
    for end in ends:
        end.start()
    con.type_line("trace /test/hello; echo trace=$?")
    out = con.expect(ss.PROMPT, t)
    quiet.set()
    for end in ends:
        end.join()
    if out is None or b"trace=131" not in out:
        print(f"FAIL: a line with only noise on it: the program is killed (got {out!r})")
        return 1
    print("PASS: a line with only noise on it: the program is killed")
    return 0


def rdb_session(con, t):
    fails = slow_debugger(con, t)
    con.type_line("trace /test/hello")
    try:
        r = subprocess.run([rdb, "--pipe", pipe, "--batch", batch, hello],
                           capture_output=True, text=True, timeout=t)
    except subprocess.TimeoutExpired:
        print(f"FAIL: rdb did not finish within {t:.0f}s")
        return 1
    with open(rdb_out, "w") as f:
        f.write(r.stdout + r.stderr)
    print("----- rdb -----")
    print(r.stdout + r.stderr, end="")
    print("---------------")
    if r.returncode != 0:
        print(f"FAIL: rdb exited {r.returncode}")
        fails += 1
    at = 0
    for marker, what in RDB_MARKERS:
        i = r.stdout.find(marker, at)
        if i < 0:
            print(f"FAIL: rdb: {what} (no {marker!r} after the last check)")
            fails += 1
        else:
            print(f"PASS: rdb: {what}")
            at = i
    out = con.expect(ss.PROMPT, t)
    if out is None or b"Hello, Harland!" not in out:
        print("FAIL: `trace /test/hello`: hello prints and rzsh prompts again")
        fails += 1
    else:
        print("PASS: `trace /test/hello`: hello ran to its end under the debugger")
    return fails + noisy_line(con, t)


ss.SESSION = []
ss.tty_session = rdb_session
ss.paste_session = lambda con, t: 0
sys.exit(ss.main([log, str(timeout), "--", *qemu]))
PY
rc=$?

if [ "$rc" -eq "$EXIT_SETUP" ]; then
    echo "SETUP ERROR: QEMU could not be started" >&2
    exit "$EXIT_SETUP"
fi
if [ "$rc" -ne 0 ]; then
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" 2>/dev/null; then
        echo "FAIL: kernel exception or panic on the serial console"
    fi
    echo "----- serial tail -----"
    tail -c 2000 "$LOG" 2>/dev/null | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: rdb debugs /test/hello on Harland over COM2 ($MODE)"
exit 0
