#!/usr/bin/env python3
"""Drive one run of dist/indium-run --serial (test_indium_run_boot.sh).

indium-run's serial console is QEMU's stdio. This hands it one end of a
socket pair as stdin and stdout, and reads and types on the other, so the
launcher runs exactly as a person runs it in a terminal.

  indium_run_session.py setup|again --log LOG --timeout S --answers F
                        --state STATE -- INDIUM-RUN ARGV...

  setup  a blank data disk and an answer file: setup asks nothing, the
         account logs in and writes a file to its home; then the guest
         reboots, in the same QEMU, and setup does not run again
  again  the same data disk, a new run of indium-run with no answer file:
         no setup

After a reboot and in the second run the file in /home is there, and so is
what /var holds: the machine's name, which setup wrote to /var/etc/hostname,
and sshd's host key, which it made in /var/lib/sshd on the first boot and
must load, not make, from then on. STATE keeps the key's fingerprint from
one run to the next.

Every run ends with Ctrl-A x, QEMU's own quit, and checks indium-run exits 0.

Exit: 0 pass; 1 a check failed; 2 usage; 3 indium-run could not be started.
"""

from __future__ import annotations

import argparse
import re
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))

import shell_session as ss  # noqa: E402

EXIT_FAIL = 1
EXIT_SETUP = 3

RAN = b"[init] first boot: /bin/indium-setup"
FROM_FILE = b"indium-setup: using the boot volume's answer file"
DONE = b"indium-setup: done"
SSHD = b"sshd: listening on port 22"
MADE_KEY = b"sshd: made a host key"
HOST_KEY = re.compile(rb"sshd: host key (\d+ SHA256:[A-Za-z0-9+/=]+)")
LOGIN = b"login: "
PASSWORD = b"password: "
LOCKED = b"home(s) locked"
REBOOTING = b"[reboot] resetting"
QUIT = b"\x01x"
HOME_FILE = "made-before-the-reboot"


class Failure(Exception):
    pass


class Run:
    def __init__(self, con: ss.Console, timeout: float, state: Path):
        self.con = con
        self.timeout = timeout
        self.state = state

    def expect(self, marker: bytes | re.Pattern[bytes], what: str) -> bytes:
        out = self.con.expect(marker, self.timeout)
        if out is None:
            raise Failure(f"{what}: {ss.marker_name(marker)} never reached the serial console")
        return out

    def prints(self, command: str, want: list[str]) -> None:
        self.con.type_line(command)
        out = self.expect(ss.PROMPT, f"after `{command}`")
        problem = ss.wrong_answer(out, command, want)
        if problem:
            raise Failure(problem)
        print(f"PASS: `{command}` prints {want!r}")

    def log_in(self, answers: dict[str, str]) -> None:
        self.expect(LOGIN, "the login prompt")
        # sshd starts beside the login prompt: let it finish its lines before
        # anything typed is echoed into them.
        if SSHD not in self.con.seen:
            self.expect(SSHD, "sshd on the serial boot line")
        self.con.type_line(answers["user"])
        self.expect(PASSWORD, "the password prompt")
        self.con.type_line(answers["password"])
        if self.con.until_logged_in(self.timeout) is None:
            raise Failure(f"{answers['user']} logs in: login's line and rzsh's prompt never both came")
        print(f"PASS: {answers['user']} logs in")

    def host_key(self) -> bytes:
        """sshd's host key fingerprint on this boot (log_in waits for it)."""
        found = HOST_KEY.findall(self.con.seen)
        if len(found) != 1:
            raise Failure(f"sshd named {len(found)} host keys on this boot, not one")
        return found[0]

    def kept(self, answers: dict[str, str]) -> None:
        """What the boot before this one left on the data disk: the file in
        the home, and in /var the machine's name and sshd's host key."""
        if MADE_KEY in self.con.seen:
            raise Failure("sshd made a new host key: /var/lib/sshd was not kept")
        if self.host_key() != self.state.read_bytes():
            raise Failure("sshd's host key is not the one it made on the first boot")
        print("PASS: sshd loads the host key it made in /var/lib/sshd on the first boot")
        self.prints("uname -n", [answers["hostname"]])
        self.prints(f"cat /home/{answers['user']}/keepsake", [HOME_FILE])

    def no_setup(self) -> None:
        if RAN in self.con.seen:
            raise Failure("setup ran on a machine that has an account")
        print("PASS: setup does not run again")


def parse_answers(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def setup_run(run: Run, answers: dict[str, str]) -> None:
    run.expect(FROM_FILE, "setup with an answer file")
    run.expect(DONE, "setup")
    print("PASS: setup takes the answer file from indium-run's boot volume")
    run.log_in(answers)
    run.state.write_bytes(run.host_key())
    if MADE_KEY not in run.con.seen:
        raise Failure("sshd did not make its host key on the first boot")
    print("PASS: sshd listens, and made its host key: the serial boot line is indium-run's")
    run.prints(f"echo {HOME_FILE} > /home/{answers['user']}/keepsake", [])
    run.con.seen = b""
    run.con.type_line("reboot")
    run.expect(REBOOTING, "the guest's reboot")
    run.log_in(answers)
    run.no_setup()
    run.kept(answers)
    print("PASS: /home and /var survive a reboot")


def again_run(run: Run, answers: dict[str, str]) -> None:
    run.log_in(answers)
    run.no_setup()
    run.kept(answers)
    print("PASS: /home and /var survive into the next run of indium-run")


SESSIONS = {"setup": setup_run, "again": again_run}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", choices=sorted(SESSIONS))
    ap.add_argument("--log", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    ap.add_argument("--answers", type=Path, required=True)
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("run", nargs="+")
    args = ap.parse_args(argv)
    answers = parse_answers(args.answers.read_text())

    ours, theirs = socket.socketpair()
    try:
        # A session of its own: QEMU is indium-run's child, and goes with it.
        proc = subprocess.Popen(args.run, stdin=theirs, stdout=theirs, start_new_session=True)
    except OSError as e:
        print(f"SETUP ERROR: indium-run could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP
    theirs.close()
    try:
        with open(args.log, "wb") as log:
            run = Run(ss.Console(ours, log), args.timeout, args.state)
            try:
                SESSIONS[args.session](run, answers)
                run.con.type_line("exit")
                run.expect(LOCKED, "the logout")
                run.con.type_bytes(QUIT)
                status = proc.wait(timeout=60)
                if status != 0:
                    raise Failure(f"indium-run exited {status} after Ctrl-A x")
                print("PASS: Ctrl-A x quits, and indium-run exits 0")
                if answers["password"].encode() in Path(args.log).read_bytes():
                    raise Failure("the password is on the serial console")
            except (Failure, OSError, subprocess.TimeoutExpired) as e:
                print(f"FAIL: {e}")
                return EXIT_FAIL
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)   # anything of the run's still up
        except ProcessLookupError:
            pass
        proc.wait()
        ours.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
