#!/usr/bin/env python3
"""Boot one machine to rzsh, run /bin/diskperf on its storage pool and print
the result lines.

disk_layers.sh runs this once per layer. The boot is indium's
tools/fde_session.py's: COM1 is a unix socket this listens on, and an
encrypted volume's passphrase is typed on the guest's keyboard through QMP.

  disk_session.py LABEL --log LOG --serial SOCK --timeout S [--qmp SOCK]
                  [--passphrase-file F | --login USER:PASSWORD [--build]]
                  [--bench ARGS] [--profile] -- QEMU ARGV...

  LABEL              the layer's name: diskperf's --label
  --timeout S        seconds the boot and each short step may take
  --bench-timeout S  seconds diskperf, and the build, may take (default 1800)
  --qmp SOCK         the machine's QMP socket: a mode=shell boot, which ends
                     in the guest's own power-off
  --passphrase-file  the volume is encrypted: unlock it first
  --login            a mode=login boot: log in on the console and measure the
                     account's home, a dataset sealed under the account's key
  --build            then build a package there with the image's toolchain
                     (login_session.py's PACKAGE) and print how long it took
  --bench ARGS       diskperf's other arguments, one string
  --profile          run it under /bin/prof: LOG then holds the samples for
                     rdb's rprof (harland docs/PROFILING.md)

Every `diskperf:` line the guest prints goes to stdout. Exit: 0 the run
finished; 1 a step failed; 2 usage; 3 QEMU could not be started.
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJECTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECTS / "harland" / "tools"))
sys.path.insert(0, str(PROJECTS / "indium" / "tools"))

import fde_session as fde  # noqa: E402
import login_session as login  # noqa: E402
import shell_session as ss  # noqa: E402
from fbcon_screen import Qmp  # noqa: E402

RESULT = "diskperf: "
POOL_DIR = "/var"


def failed_lines(lines: list[str], label: str) -> list[str]:
    """The lines that are not a result of `label`: diskperf's errors."""
    return [line for line in lines if not line.startswith(f"{RESULT}{label} ")]


def typed(con: ss.Console, command: str, timeout: float) -> list[str]:
    """What `command` printed, typed at the prompt."""
    con.type_line(command)
    out = con.expect(ss.PROMPT, timeout)
    if out is None:
        raise fde.Failure(f"`{command}` did not come back to the prompt in {timeout:.0f} s")
    return ss.command_lines(out, command)


def succeeded(con: ss.Console, what: str, timeout: float) -> None:
    status = [ln for ln in typed(con, "echo $?", timeout) if not ss.SERVICE_LINE.match(ln)]
    if status != ["0"]:
        raise fde.Failure(f"{what} did not exit 0")


def bench(con: ss.Console, where: str, args: argparse.Namespace) -> None:
    tool = "prof /bin/diskperf" if args.profile else "diskperf"
    command = f"{tool} {where} --label {args.label} {args.bench}".rstrip()
    lines = [line for line in typed(con, command, args.bench_timeout) if line.startswith(RESULT)]
    for line in lines:
        print(line)
    if not lines:
        raise fde.Failure("diskperf printed no result")
    errors = failed_lines(lines, args.label)
    if errors:
        raise fde.Failure(f"diskperf failed: {errors[0]}")
    succeeded(con, "diskperf", args.timeout)


def build(con: ss.Console, home: str, args: argparse.Namespace) -> None:
    """Scaffold login_session's package in `home`, build it and print the
    seconds the build took, from its Enter to the prompt."""
    source = f"{login.PACKAGE}/src/main.ritz"
    for command in (f"cd {home}", f"rz new {login.PACKAGE}"):
        typed(con, command, args.timeout)
    for i, text in enumerate(login.PACKAGE_MAIN):
        typed(con, f"echo '{text}' {'>>' if i else '>'} {source}", args.timeout)
    con.type_line(f"rz build {login.PACKAGE}")
    started = time.monotonic()
    if con.expect(ss.PROMPT, args.bench_timeout) is None:
        raise fde.Failure("rz build did not finish")
    took = time.monotonic() - started
    succeeded(con, "rz build", args.timeout)
    print(f"{RESULT}{args.label} build of {login.PACKAGE} {took:.3f} s")


def shell_session(boot: fde.Boot, args: argparse.Namespace, passphrase: str) -> None:
    if passphrase:
        fde.unlock(boot, passphrase)
    else:
        boot.expect(ss.PROMPT, "rzsh on a plain disk")
        boot.run("cat /sys/storage/state", ["mounted"])
    bench(boot.con, POOL_DIR, args)
    boot.exit_shell(b"one" if passphrase else b"none")


def login_session(con: ss.Console, args: argparse.Namespace) -> None:
    user, _, password = args.login.partition(":")
    for prompt, answer in ((login.LOGIN_PROMPT, user), (login.PASSWORD_PROMPT, password)):
        if con.expect(prompt, args.timeout) is None:
            raise fde.Failure(f"{prompt.decode()!r} never reached the serial console")
        con.type_line(answer)
    if con.expect(ss.PROMPT, args.timeout) is None:
        raise fde.Failure(f"{user} did not reach rzsh")
    home = f"/home/{user}"
    bench(con, home, args)
    if args.build:
        build(con, home, args)
    con.type_line("exit")
    if con.expect(login.LOGIN_PROMPT, args.timeout) is None:
        raise fde.Failure("the logout did not bring `login: ` back")


def drive(args: argparse.Namespace, passphrase: str, srv: socket.socket,
          proc: subprocess.Popen, shot: Path) -> None:
    try:
        conn, _ = srv.accept()
    except TimeoutError:
        raise fde.Failure("QEMU never connected its serial port") from None
    with open(args.log, "wb") as log:
        con = ss.Console(conn, log)
        if args.login:
            login_session(con, args)
            return
        qmp = Qmp(args.qmp, time.monotonic() + 30)
        keyboard = fde.Keyboard(qmp, con, shot, args.timeout)
        shell_session(fde.Boot(con, qmp, proc, keyboard, args.timeout), args, passphrase)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("label")
    ap.add_argument("--log", required=True)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--qmp")
    ap.add_argument("--login", metavar="USER:PASSWORD")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--timeout", type=float, required=True)
    ap.add_argument("--bench-timeout", type=float, default=1800)
    ap.add_argument("--passphrase-file", type=Path)
    ap.add_argument("--bench", default="")
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("qemu", nargs="+")
    args = ap.parse_args(argv)
    if (args.login is None) == (args.qmp is None):
        ap.error("a boot is a shell's (--qmp) or a login's (--login)")
    passphrase = args.passphrase_file.read_text().strip() if args.passphrase_file else ""

    for path in filter(None, (args.serial, args.qmp)):
        Path(path).unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(args.serial)
    srv.listen(1)
    srv.settimeout(30)
    qemu = args.qemu + ["-chardev", f"socket,id=con,path={args.serial}",
                        "-serial", "none",
                        "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    with srv, tempfile.TemporaryDirectory() as work:
        try:
            proc = subprocess.Popen(qemu, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except OSError as e:
            print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
            return fde.EXIT_SETUP
        try:
            drive(args, passphrase, srv, proc, Path(work) / "shot.ppm")
        except (fde.Failure, OSError) as e:
            print(f"FAIL: {e}")
            return fde.EXIT_FAIL
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
