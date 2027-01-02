#!/usr/bin/env python3
"""Drive one run of dist/indium-builder on its serial console
(test_gold_boot.sh), as indium_run_session.py drives indium-run.

  gold_session.py first|keep|reset --log LOG --timeout S --answers F
                  --state STATE --manifest M -- INDIUM-BUILDER ARGV...

  first  nothing fetched and no storage disk: the image is fetched and
         booted, setup makes the account from the answer file, sshd makes its
         host key, and the account builds and tests a package
  keep   the same storage disk again: no setup, and the host key it had
  reset  a new storage disk: another machine, so another account and host key

Every run logs in and reads the image's version and commit on the guest, from
/etc/os-release and /sys/boot/version, which must be manifest.json's. It
prints `TIME <run> <seconds> ...`, from the command's start to `login: `.
STATE keeps the host key's fingerprint from one run to the next.

Exit: 0 pass; 1 a check failed; 2 usage; 3 the command could not be started.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import builder_session as builder
import indium_run_session as irs
import indium_version
from indium_run_session import Failure, ss

# What the script says once the release is on this host, in its cache.
FETCHED = b"toolchain key"


class Run(irs.Run):
    """indium-builder's run: when it asks for a login, and what it then says."""

    login_at: float | None = None       # time.monotonic() at the first `login: `

    def expect(self, marker, what: str) -> bytes:
        out = super().expect(marker, what)
        if marker == irs.LOGIN and self.login_at is None:
            self.login_at = time.monotonic()
        return out

    def does(self, command: str, ok, what: str) -> None:
        """Type `command`; `ok` judges the lines it printed."""
        self.con.type_line(command)
        lines = ss.command_lines(self.expect(ss.PROMPT, f"after `{command}`"), command)
        if not ok(lines):
            raise Failure(f"`{command}` printed {lines!r}: {what}")
        print(f"PASS: `{command}`: {what}")

    def names_its_build(self, manifest: dict) -> None:
        v = indium_version.Version(manifest["version"], manifest["version_id"], manifest["build_id"],
                                   manifest["build_time"])
        self.prints("cat /etc/os-release", indium_version.os_release(v).splitlines())
        self.prints("cat /sys/boot/version", [indium_version.kernel_line(v)])

    def builds_a_package(self) -> None:
        self.does(f"rz new {builder.PACKAGE}",
                  lambda p: any(f"Created {builder.PACKAGE} (bin)" in line for line in p),
                  "scaffolds a package")
        for command, ok, what in (
                (f"rz build {builder.PACKAGE}",
                 lambda p: any("✓" in line and builder.PROGRAM in line for line in p),
                 f"builds {builder.PROGRAM}"),
                (f"rz test {builder.PACKAGE}", lambda p: builder.TESTS_PASSED in p,
                 "builds and runs the package's test")):
            self.does(command, ok, what)
            self.does("echo $?", builder.exits_zero, "it exits 0")


def session(name: str, run: Run, answers: dict[str, str], manifest: dict, started: float) -> None:
    run.expect(FETCHED, "the fetched image's line")
    fetched = time.monotonic() - started
    if name != "keep":
        run.expect(irs.DONE, "setup from the answer file")
        print("PASS: setup makes this machine's account")
    run.log_in(answers)
    print(f"TIME {name} {run.login_at - started:.1f}s from the command to `login: `, "
          f"{fetched:.1f}s of it to fetch and check the image")
    made, key = irs.MADE_KEY in run.con.seen, run.host_key()
    if name == "keep":
        run.no_setup()
        run.kept(answers)
    else:
        if not made:
            raise Failure("sshd did not make its host key on a new storage disk")
        if name == "reset" and key == run.state.read_bytes():
            raise Failure("two machines have one host key")
        run.state.write_bytes(key)
        print(f"PASS: sshd made this machine's host key: {key.decode()}")
        run.prints(f"echo {irs.HOME_FILE} > /home/{answers['user']}/keepsake", [])
    run.names_its_build(manifest)
    if name == "first":
        run.builds_a_package()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", choices=("first", "keep", "reset"))
    ap.add_argument("--log", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    for path in ("--answers", "--state", "--manifest"):
        ap.add_argument(path, type=Path, required=True)
    ap.add_argument("run", nargs="+")
    args = ap.parse_args(argv)
    answers = irs.parse_answers(args.answers.read_text())
    manifest = json.loads(args.manifest.read_text())

    ours, theirs = socket.socketpair()
    started = time.monotonic()
    try:
        proc = subprocess.Popen(args.run, stdin=theirs, stdout=theirs, stderr=theirs,
                                start_new_session=True)
    except OSError as e:
        print(f"SETUP ERROR: indium-builder could not be started: {e}", file=sys.stderr)
        return irs.EXIT_SETUP
    theirs.close()
    try:
        with open(args.log, "wb") as log:
            run = Run(ss.Console(ours, log), args.timeout, args.state)
            session(args.session, run, answers, manifest, started)
            run.con.type_line("exit")
            run.expect(irs.LOCKED, "the logout")
            run.con.type_bytes(irs.QUIT)
            status = proc.wait(timeout=60)
            if status != 0:
                raise Failure(f"indium-builder exited {status} after Ctrl-A x")
        if answers["password"].encode() in Path(args.log).read_bytes():
            raise Failure("the password is on the serial console")
    except (Failure, OSError, subprocess.TimeoutExpired) as e:
        print(f"FAIL: {e}")
        return irs.EXIT_FAIL
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)     # anything of the run's still up
        except ProcessLookupError:
            pass
        proc.wait()
        ours.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
