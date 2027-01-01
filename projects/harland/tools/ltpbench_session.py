#!/usr/bin/env python3
"""Drive ltpbench, or lxk's syscall-counter timing, at an Indium shell prompt.

    ltpbench_session.py LOG TIMEOUT RESULTS CASE [WORD...] -- QEMU_ARGV...

Waits for rzsh's prompt and netd's lease, then by CASE:

  counter N REPEATS   `export LX_EXITS=1`, then REPEATS rounds of
                      `linux $HOME/sysloop N` (copied from /share/lx) under
                      the image's lxk and, by LX_KERNEL, under
                      /bin/lxk-nocount.elf (an lxk built without the
                      syscall counter), alternating. Each run's ns per
                      call goes to RESULTS, with the counted syscalls.
                      Then `sysloop N clock` under the image's lxk, whose
                      calls, answered without the kernel lock, must be
                      counted too.
  bench WORD...       `ltpbench WORD...` with TIMEOUT for the whole run,
                      then `cat` of its runs.tsv, whose rows go to RESULTS.

Every check prints one PASS or FAIL line. Exit 0 when every check passed,
1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
from shell_session import Console, NETD_CONFIGURED, PROMPT, _ok  # noqa: E402

# sysloop's summary and lx's count of the guest's syscalls.
SYSLOOP = re.compile(rb"sysloop (\d+) calls (\d+) ns (\d+) tenth-ns/call")
SYSCALLS = re.compile(rb"lx: guest syscalls (\d+)")
# ltpbench's exit status, echoed after it, and the runs.tsv it keeps.
BENCH_EXIT = re.compile(rb"ltpbench-exit (\d+)")
# The log ltpbench names when a phase fails, and how much of it to print.
PHASE_LOG = re.compile(rb"ended with status \d+: see (\S+)")
LOG_TAIL = 40
RUNS = "~/ltpbench/runs.tsv"
SYSLOOP_PATH = "/share/lx/sysloop"
NOCOUNT_LXK = "/bin/lxk-nocount.elf"
DEFAULT_LXK = "/bin/lxk.elf"
# How long one prompt round trip may take outside the benchmark itself.
STEP_TIMEOUT = 600.0


def command(con: Console, line: str, timeout: float) -> bytes | None:
    """Type `line` and return what came back up to the next prompt."""
    con.type_line(line)
    return con.expect(PROMPT, timeout)


def counter_case(con: Console, words: list[str], timeout: float) -> tuple[int, list[dict]]:
    calls, repeats = int(words[0]), int(words[1])
    rc = 0
    rows = []
    command(con, "export LX_EXITS=1", STEP_TIMEOUT)
    copied = command(con, f"cp {SYSLOOP_PATH} $HOME/sysloop; echo copied $?", STEP_TIMEOUT) or b""
    rc |= _ok(b"copied 0" in copied, "sysloop is copied into the home", copied)
    # The first `linux` makes the Alpine root: keep that out of the timings.
    command(con, "linux true", timeout)
    for k in range(repeats):
        for kernel in (DEFAULT_LXK, NOCOUNT_LXK):
            command(con, f"export LX_KERNEL={kernel}", STEP_TIMEOUT)
            out = command(con, f"linux $HOME/sysloop {calls}", timeout) or b""
            got = SYSLOOP.search(out)
            counted = SYSCALLS.search(out)
            rc |= _ok(got is not None, f"round {k + 1}, {kernel}: sysloop {calls} reports its time", out)
            if got is None:
                continue
            row = {"kernel": kernel, "round": k + 1, "calls": int(got.group(1)),
                   "ns": int(got.group(2)), "tenth_ns_per_call": int(got.group(3)),
                   "syscalls": int(counted.group(1)) if counted else None}
            rows.append(row)
            print(f"  {kernel}: {row['tenth_ns_per_call'] / 10:.1f} ns/call, syscalls {row['syscalls']}")
    command(con, f"export LX_KERNEL={DEFAULT_LXK}", STEP_TIMEOUT)
    counted = [r["syscalls"] for r in rows if r["kernel"] == DEFAULT_LXK]
    rc |= _ok(bool(counted) and all(n is not None and n >= calls for n in counted),
              f"the counting lxk counts at least the {calls} calls of each run")
    out = command(con, f"linux $HOME/sysloop {calls} clock", timeout) or b""
    clocks = SYSCALLS.search(out)
    rc |= _ok(clocks is not None and int(clocks.group(1)) >= calls,
              f"the counting lxk counts at least {calls} clock reads", out)
    return rc, rows


def bench_case(con: Console, words: list[str], timeout: float) -> tuple[int, list[dict]]:
    line = " ".join(["ltpbench", *words])
    start = time.monotonic()
    out = command(con, f"{line}; echo ltpbench-exit $?", timeout)
    took = time.monotonic() - start
    rc = _ok(out is not None, f"`{line}` returns to the prompt ({took:.0f} s)", out)
    if out is not None:
        status = BENCH_EXIT.search(out)
        rc |= _ok(status is not None and status.group(1) == b"0", f"`{line}` exits 0", out)
        sys.stdout.write(out.decode(errors="replace"))
        failed = PHASE_LOG.search(out)
        if failed is not None:
            log = command(con, f"cat {failed.group(1).decode()}", STEP_TIMEOUT) or b""
            print("\n".join(log.decode(errors="replace").splitlines()[-LOG_TAIL:]))
    runs = command(con, f"cat {RUNS}", STEP_TIMEOUT) or b""
    rows = [{"row": line} for line in runs.decode(errors="replace").splitlines()
            if line.count("\t") >= 4]
    rc |= _ok(bool(rows), f"{RUNS} has phase rows")
    return rc, rows


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") < 4:
        print("usage: ltpbench_session.py LOG TIMEOUT RESULTS CASE [WORD...] -- QEMU_ARGV...", file=sys.stderr)
        return 2
    sep = argv.index("--")
    log_path, timeout, results, case, words = argv[0], float(argv[1]), argv[2], argv[3], argv[4:sep]
    qemu = argv[sep + 1:]
    cases = {"counter": counter_case, "bench": bench_case}
    if case not in cases or (case == "counter" and len(words) != 2):
        print("usage: CASE is `counter N REPEATS` or `bench [LTPBENCH_WORD...]`", file=sys.stderr)
        return 2

    # Under /tmp, not TMPDIR: a deep TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="r7565-ltpbench-", dir=os.environ.get("SOCK_DIR", "/tmp"))
    con_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(con_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={con_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600",
             "-monitor", "none"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3
    print(f"qemu pid {proc.pid}", flush=True)
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            print("FAIL: QEMU never connected its serial port")
            return 1
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if con.expect(PROMPT, STEP_TIMEOUT) is None:
                print("FAIL: no rzsh prompt")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, STEP_TIMEOUT) is None:
                print("FAIL: netd logged no DHCP lease")
                return 1
            time.sleep(1.0)          # let the lease line and its prompt redraw land
            rc, rows = cases[case](con, words, timeout)
            with open(results, "w") as f:
                json.dump({"case": case, "words": words, "rows": rows}, f, indent=1)
            con.type_line("exit")
            con.drain(15)
            return rc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(con_path)
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
