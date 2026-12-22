"""The tests that are one guest program with checks of its own
(session_suite.py).

Each program prints `[NAME] PASS <check>` lines and a closing line, and
exits 0 when all passed. The host asks for every check by name, so one that
silently stopped running fails.

  /test/ritz_check      ritz1 compiles a good file and reports a bad one's
                        error; ritz-lsp publishes it as a diagnostic
                        (harland/tier1/src/ritz_check.ritz)
  /bin/toolchain_check  ritz1, rllvm and rld build a program that runs, and
                        razm's object is the host's byte for byte
                        (harland/tier1/src/toolchain_check.ritz)
  /test/src_check       every file of /src/rz has its manifest's sha256
                        (harland/tier1/src/src_check.ritz)
"""

from __future__ import annotations

import re

from session_guest import Guest

RITZ_CHECKS = ("ritz1 good", "ritz1 bad", "lsp initialize", "lsp diagnostics", "lsp clean",
               "lsp exit")
TOOLCHAIN_CHECKS = ("ritz1", "rllvm", "rld", "run", "razm", "ritzlib")
SRC_OK = re.compile(r"^\[src_check\] OK \d+ files, \d+ bytes")


def _exits_zero(guest: Guest, path: str) -> list[str]:
    return guest.run(f"{path} ; echo $?", f"{path} exits 0", lambda ls: ls[-1:] == ["0"])


def _named_checks(guest: Guest, path: str, checks: tuple[str, ...]) -> None:
    tag = f"[{path.rsplit('/', 1)[1]}]"
    lines = _exits_zero(guest, path)
    for check in checks:
        guest.verdict(any(line.startswith(f"{tag} PASS {check}") for line in lines),
                      f"{tag} {check}")
    guest.verdict(f"{tag} ALL PASSED" in lines, f"{tag} reports ALL PASSED")


def ritz1_checks(guest: Guest) -> None:
    _named_checks(guest, "/test/ritz_check", RITZ_CHECKS)


def toolchain_checks(guest: Guest) -> None:
    _named_checks(guest, "/bin/toolchain_check", TOOLCHAIN_CHECKS)


def selfhost_checks(guest: Guest) -> None:
    lines = _exits_zero(guest, "/test/src_check")
    guest.verdict(any(SRC_OK.match(line) for line in lines), "/src/rz matches its manifest")
    guest.verdict(not any(line.startswith("[src_check] FAIL") for line in lines),
                  "no file differs")
    for figure in ("mem free_bytes=", "tmp free_bytes="):
        guest.verdict(any(line.startswith(f"[src_check] {figure}") for line in lines),
                      f"it reports {figure.rstrip('=')}")
