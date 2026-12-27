"""The /bin/tempest-dump test, typed at rzsh (harland/tools/session_suite.py).

`dump_checks` dumps pages from test/page_server.py, which listens on the
host's 127.0.0.1 and is the guest's 10.0.2.2 through slirp. The URLs name
example.test, which resolvd resolves through the DNS fixture. Each command ends
`; echo $?`, so every check reads the exit code as well as the output:

  /moved, a 302 to the gzipped /page      the page's dump, exactly, 0
  /missing, a 404                         the server answered HTTP 404, 1
  the same under confine --no-resolver    no resolver capability, 1
"""

from __future__ import annotations

import os
import sys

HARLAND_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "harland", "tools")
sys.path.insert(0, os.path.abspath(HARLAND_TOOLS))
from shell_session import (  # noqa: E402
    before_prompt, _lines, _listing, _ok,
)
from session_guest import Guest  # noqa: E402

# tempest-dump's exit status when a page cannot be loaded (DumpExit in lib/dump_cli.ritz).
EXIT_FAILED = "1"

# What tempest-dump prints for page_server.py's /page, fetched from BASE: the
# hosted binary's output for the same page, with the link resolved against
# the address the redirect ended at.
PAGE_DUMP = (
    "Served\n"
    "======\n"
    "\n"
    "Over HTTP[1], café.\n"
    "\n"
    "References\n"
    "\n"
    "   1. {base}/next\n"
)


def _output(out: bytes) -> str:
    """Everything a command printed, the echoed command line and the prompt
    dropped, blank lines and indentation kept."""
    text = before_prompt(out).decode(errors="replace").replace("\r", "")
    return text.split("\n", 1)[1] if "\n" in text else ""


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def dump_checks(guest: Guest, page_port: int) -> None:
    base = f"http://example.test:{page_port}"

    def run(command: str, what: str, check) -> None:
        out = guest.typed(f"{command} ; echo $?")
        guest.failed += _ok(check(out), what, out)

    # A guest service may log to the console before the first
    # command's output, so the dump is the output's tail.
    want = PAGE_DUMP.format(base=base) + "0\n"
    run(f"tempest-dump {base}/moved",
        "tempest-dump: the redirected, gzipped page's dump, exactly, exit 0",
        lambda out: _output(out).endswith(want))

    def failed(out: bytes, why: str) -> bool:
        lines = _listing(_lines(before_prompt(out)))
        return _has(lines, why) and bool(lines) and lines[-1] == EXIT_FAILED

    run(f"tempest-dump {base}/missing",
        "tempest-dump: a 404 is reported and exits 1",
        lambda out: failed(out, "the server answered HTTP 404"))
    run(f"confine --no-resolver -- tempest-dump {base}/page",
        "tempest-dump without the resolver capability says so and exits 1",
        lambda out: failed(out, "no resolver capability"))
