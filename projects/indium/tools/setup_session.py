#!/usr/bin/env python3
"""Drive one boot of a machine that first-boot setup makes (docs/FIRST_BOOT.md).

test_setup_boot.sh runs this once per boot, on fde_session.py's machine: COM1
is a unix socket this listens on, and the guest's keyboard is QMP's send-key.
Every answer comes from ANSWERS, a file in the boot volume's own answer-file
format, so no secret is ever in an argv.

  setup_session.py answers|reopen|refuse|interrupt|ask --log LOG --serial SOCK
                   --qmp SOCK --timeout S --answers F -- QEMU ARGV...

  answers    a blank disk and an answer file on the boot volume: setup asks
             nothing, prints no recovery code, and the account logs in to a
             home of its own on a machine with the name it was given
  reopen     the same disk again: no setup; the unlock prompt takes the
             passphrase, the account logs in, and its file reads back
  refuse     the same disk and three wrong passphrases: the named failure, no
             login, a power-off
  interrupt  a blank disk and no answer file: the questions answered on the
             keyboard, one confirmation wrong the first time. The machine is
             killed with the recovery codes on the screen and unconfirmed;
             none of what was typed or shown is on the serial console
  ask        the interrupted disk: setup starts over, and is answered on the
             serial console. It echoes no secret, waits for `saved`, and the
             account logs in

Exit: 0 pass; 1 a check failed; 2 usage; 3 QEMU could not be started.
"""

from __future__ import annotations

import argparse
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import fde_session as fde
from fde_session import Boot, Failure

import shell_session as ss  # fde_session.py puts harland's tools on the path
from fbcon_screen import Qmp

HELD = b"held for first-boot setup"
RAN = b"[init] first boot: /bin/indium-setup disk"
FROM_FILE = b"indium-setup: using the boot volume's answer file"
MAKING_ACCOUNT = b"indium-setup: making the account"
DONE = b"indium-setup: done"
CODE = b"recovery code"
# A code as cryptosec's fde_recovery prints it: eight groups of eight symbols.
CODE_TEXT = re.compile(rb"recovery code:\r?\n  ([0-9A-HJKMNP-TV-Z]{8}(?:-[0-9A-HJKMNP-TV-Z]{8}){7})\r?\n")
ASKS_NAME = b"Name this machine: "
ASKS_SAVED = b"then type `saved`: "
LOGIN = b"login: "
PASSWORD = b"password: "
LOCKED = b"home(s) locked"
KEEPSAKE = "made-before-the-reboot"


def parse_answers(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def absent(boot: Boot, marker: bytes, what: str) -> None:
    if marker in boot.con.seen:
        raise Failure(f"{what}: {marker.decode()!r} is on the serial console")


def prints(boot: Boot, command: str, want: list[str]) -> None:
    """Check what `command` prints, colours aside."""
    boot.con.type_line(command)
    out = boot.expect(ss.PROMPT, f"after `{command}`")
    got = [ss.ANSI.sub("", line) for line in ss._lines(out[: -len(ss.PROMPT)]) if line]
    if got != want:
        raise Failure(f"`{command}` printed {got!r}, not {want!r}")
    print(f"PASS: `{command}` prints {want!r}")


def log_in(boot: Boot, answers: dict[str, str]) -> None:
    """Log the account in on the serial console, and check its home and the
    machine's name."""
    user = answers["user"]
    if LOGIN not in boot.con.buf:
        boot.expect(LOGIN, "the login prompt")
    boot.con.type_line(user)
    boot.expect(PASSWORD, "the password prompt")
    boot.con.type_line(answers["password"])
    boot.expect(ss.PROMPT, f"rzsh after {user} logs in")
    print(f"PASS: {user} logs in with the password setup was given")
    prints(boot, "uname -n", [answers["hostname"]])
    prints(boot, "ls /home", [f"{user}/"])
    prints(boot, "ls /sys/boot/setup", ["ls: cannot access '/sys/boot/setup'"])


def log_out(boot: Boot) -> None:
    boot.con.type_line("exit")
    boot.expect(LOCKED, "the logout")


def answers_boot(boot: Boot, answers: dict[str, str]) -> None:
    boot.expect(HELD, "the kernel on a blank disk")
    boot.expect(RAN, "init on a held disk")
    boot.expect(FROM_FILE, "setup with an answer file")
    boot.expect(DONE, "setup")
    absent(boot, CODE, "nobody asked for the recovery codes")
    absent(boot, ASKS_NAME, "the answer file has every answer")
    print("PASS: setup takes the answer file and asks nothing")
    log_in(boot, answers)
    prints(boot, f"echo {KEEPSAKE} > /home/{answers['user']}/keepsake", [])
    log_out(boot)


def unlock(boot: Boot, passphrase: str) -> None:
    boot.wait_for_prompt()
    absent(boot, RAN, "a machine set up is never set up again")
    boot.keyboard.type_text(passphrase)
    boot.keyboard.submit()


def reopen_boot(boot: Boot, answers: dict[str, str]) -> None:
    unlock(boot, answers["passphrase"])
    boot.expect(LOGIN, "the login prompt after the right passphrase")
    boot.con.buf = LOGIN + boot.con.buf
    print("PASS: the next boot skips setup and unlocks with the passphrase")
    log_in(boot, answers)
    prints(boot, f"cat /home/{answers['user']}/keepsake", [KEEPSAKE])
    log_out(boot)


def refuse_boot(boot: Boot, answers: dict[str, str]) -> None:
    fde.refuse_boot(boot, answers["passphrase"])
    absent(boot, LOGIN, "a locked machine")


def next_question(boot: Boot) -> None:
    """Submit the line and wait for the question after it."""
    typed = boot.keyboard.settled(lambda _: True, "a still question")
    boot.keyboard.submit()
    boot.keyboard.settled(lambda ppm: ppm != typed, "the next question")


def interrupt_boot(boot: Boot, answers: dict[str, str]) -> None:
    boot.expect(ASKS_NAME, "setup with no answer file")
    boot.keyboard.wait_for_prompt()
    lines = [answers["hostname"], answers["user"], answers["password"], answers["password"],
             answers["passphrase"], "notthesame1", answers["passphrase"], answers["passphrase"]]
    for line in lines[:-1]:
        boot.keyboard.type_text(line)
        next_question(boot)
    boot.keyboard.type_text(lines[-1])
    boot.keyboard.submit()
    boot.expect(ASKS_SAVED, "the recovery codes")
    boot.keyboard.wait_for_prompt()
    absent(boot, CODE, "the person sits at the screen")
    print("PASS: the questions are answered on the keyboard, the codes only on the screen")
    absent(boot, DONE, "nobody confirmed the codes")


def ask_boot(boot: Boot, answers: dict[str, str]) -> None:
    boot.expect(HELD, "the kernel on an interrupted disk")
    boot.expect(ASKS_NAME, "setup starts over")
    print("PASS: an interrupted setup starts over at the next boot")
    lines = [(answers["hostname"], b"Your user name: "), (answers["user"], b"Your password: "),
             (answers["password"], b"Your password, again: "),
             (answers["password"], b"every start): "),
             (answers["passphrase"], b"Disk passphrase, again: "),
             (answers["passphrase"], ASKS_SAVED)]
    for line, then in lines:
        boot.con.type_line(line)
        boot.expect(then, "the next question")
    if len(set(CODE_TEXT.findall(boot.con.seen))) != 2 or boot.con.seen.count(CODE) != 2:
        raise Failure("the serial console does not show both recovery codes, whole, once")
    print("PASS: the recovery codes are shown where the person types")
    boot.con.type_line("later")
    boot.expect(ASKS_SAVED, "setup waits for the codes to be saved")
    absent(boot, DONE, "the codes are not saved yet")
    boot.con.type_line("saved")
    boot.expect(DONE, "setup")
    log_in(boot, answers)
    log_out(boot)


SESSIONS = {"answers": answers_boot, "reopen": reopen_boot, "refuse": refuse_boot,
            "interrupt": interrupt_boot, "ask": ask_boot}


def drive(args: argparse.Namespace, answers: dict[str, str], srv: socket.socket,
          proc: subprocess.Popen, shot: Path) -> None:
    try:
        conn, _ = srv.accept()
    except TimeoutError:
        raise Failure("QEMU never connected its serial port") from None
    qmp = Qmp(args.qmp, time.monotonic() + 30)
    with open(args.log, "wb") as log:
        con = ss.Console(conn, log)
        keyboard = fde.Keyboard(qmp, con, shot, args.timeout)
        SESSIONS[args.session](Boot(con, qmp, proc, keyboard, args.timeout), answers)
        problems = [f"the {key} is on the serial console" for key in ("password", "passphrase")
                    if answers[key].encode() in con.seen]
        if problems:
            raise Failure("; ".join(problems))
        print("PASS: neither secret is on the serial console")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", choices=sorted(SESSIONS))
    ap.add_argument("--log", required=True)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--qmp", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    ap.add_argument("--answers", type=Path, required=True)
    ap.add_argument("qemu", nargs="+")
    args = ap.parse_args(argv)
    answers = parse_answers(args.answers.read_text())

    for path in (args.serial, args.qmp):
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
            drive(args, answers, srv, proc, Path(work) / "shot.ppm")
        except (Failure, OSError) as e:
            print(f"FAIL: {e}")
            return fde.EXIT_FAIL
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
