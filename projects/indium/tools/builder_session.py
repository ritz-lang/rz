#!/usr/bin/env python3
"""Drive the builder image's console login: log in, build and test a package.

    builder_session.py LOG TIMEOUT -- QEMU_ARGV...

The builder image (docs/DISTRIBUTION.md section 5.5) boots to init's console
login. Over the guest's serial console, as harland/tools/login_session.py
drives it:

  1. `login: ` appears, and harland (password harland) reaches rzsh's prompt.
  2. `rz new PACKAGE` scaffolds a package in the home, with its test.
  3. `rz build PACKAGE` builds it with the image's ritz1, rllvm and rld, and
     exits 0; the program runs and exits 0.
  4. `rz test PACKAGE` builds the scaffold's test and runs it, and exits 0.
  5. `exit` logs out: `login: ` comes back.

Exit 0 when every step passed, 1 when one failed, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))
import login_session as login  # noqa: E402
from shell_session import PROMPT  # noqa: E402

PACKAGE = "demo"
PROGRAM = f"{PACKAGE}/build/debug/{PACKAGE}"
USER = "harland"
# The guest rz test's verdict on the scaffold's one test file
# (projects/rz/src/build_harland.ritz).
TESTS_PASSED = f"✓ {PACKAGE}: 1 of 1 test file(s) passed"


def exits_zero(printed: list[str]) -> bool:
    return printed == ["0"]


class BuilderSession(login.Session):
    def run(self) -> int:
        if not self.check(self.expect(login.LOGIN_PROMPT) is not None, "`login: `",
                          self.con.buf):
            return 1
        self.answer(USER, USER)
        if not self.check(self.expect(PROMPT) is not None, f"{USER} logs in", self.con.buf):
            return 1
        self.run_line(f"rz new {PACKAGE}",
                      lambda p: any(f"Created {PACKAGE} (bin)" in line for line in p),
                      "scaffolds a package")
        self.run_line(f"rz build {PACKAGE}",
                      lambda p: any("✓" in line and PROGRAM in line for line in p),
                      f"builds {PROGRAM}")
        self.run_line("echo $?", exits_zero, "rz build exits 0")
        self.run_line(PROGRAM, lambda p: True, "the program runs")
        self.run_line("echo $?", exits_zero, "the program exits 0")
        self.run_line(f"rz test {PACKAGE}",
                      lambda p: TESTS_PASSED in p,
                      "builds and runs the package's test")
        self.run_line("echo $?", exits_zero, "rz test exits 0")
        self.con.type_line("exit")
        self.check(self.expect(login.LOGIN_PROMPT) is not None, "`exit` logs out", self.con.buf)
        return 1 if self.failed else 0


def main(argv: list[str]) -> int:
    login.Session = BuilderSession
    # The disk is blank, so this is its first boot.
    split = argv.index("--") if "--" in argv else len(argv)
    return login.main([*argv[:split], "1", *argv[split:]])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
