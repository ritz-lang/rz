#!/usr/bin/env python3
"""A boot that waits on svcd's netd's console line keeps it on the console.

In mode=shell, mode=prism and mode=prism-v2, init starts svcd
(netd among them), and its services write to their logs alone unless the
command line says `services-log=console` (indium's boot_mode.ritz). When
the kernel's netd has no lease at boot (e1000e, link down), svcd's netd
prints the only `[netd] configured` line. A session waiting for it on the
serial console then times out: train 3 went red that way on
test_dig_boot's e1000e run.

BOOTS lists every boot tool whose session waits on `[netd] configured`
(NETD_CONFIGURED in shell_session.py, which the sessions import). Each one
must write the word into the command line it boots. A new boot that waits
on the line joins the table.

The session suites are the other way round: a host types at that console
and reads each command's answer there, so a service's line would be read as
part of it, whole or cut into it. Their services write to their logs alone,
as in a shipped boot, and the suites read those with `svc logs`. ENDING has
the exceptions: what their tests check is said while the machine ends, when
no command is answered any more.

A mode=login session waits for no such line: init lets nobody log in before
svcd's netd has its lease (NO_NETWORK in login_session.py).

Run with:
    python3 -m pytest projects/ritz/tools/test_services_log_boots.py -q
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]

CONSOLE_WORD = "services-log=console"

# A command line the tool writes, not one its comments mention: a printf or
# write_text of `-- ... mode=shell|prism|prism-v2 ...`.
WRITTEN_CMDLINE = re.compile(
    r"""(?:printf\s+'%s\\n'\s+"|write_text\(")(-- [^"\\]*\bmode=(?:shell|prism|prism-v2)\b[^"\\]*)""")

# A boot tool that runs login_session.py's Session itself.
LOGIN_SESSION = re.compile(r"^import login_session\b", re.M)

# boot tool -> the session (or the tool itself) whose wait reads the line.
BOOTS = {
    "projects/harland/tools/test_lx_net2g_boot.sh": "lx_net2g_session.py",
    "projects/harland/tools/test_deckard_monorepo_boot.sh": "deckard_monorepo_session.py",
    "projects/harland/tools/test_msix_boot.sh": "shell_session.py --net",
    "projects/indium/tools/test_adele_boot.sh": "adele_session.py",
    "projects/rperf/tools/matrix.py": "matrix.py",
}


# The session suites whose every test ends the machine.
ENDING = {"shutdown", "shutdown-busy"}


def test_boots_keep_services_on_the_console():
    """One table: every BOOTS row writes the word into each command line,
    and of the session suites ENDING alone does."""
    bad = []
    for boot, session in sorted(BOOTS.items()):
        lines = WRITTEN_CMDLINE.findall((ROOT / boot).read_text())
        if not lines:
            bad.append(f"{boot}: no `-- mode=...` command line found to check")
        missing = [line for line in lines if CONSOLE_WORD not in line]
        if missing:
            bad.append(f"{boot}'s session ({session}) waits on `[netd] configured`, "
                       f"but these command lines leave svcd's netd writing to "
                       f"its log alone; add `{CONSOLE_WORD}`: {missing}")
    sys.path.insert(0, str(ROOT / "projects/harland/tools"))
    import session_suite
    bad += [f"session suite {name} types at the console: drop `{CONSOLE_WORD}`"
            for name, suite in session_suite.SUITES.items()
            if CONSOLE_WORD in suite.words and name not in ENDING]
    bad += [f"session suite {name} reads what svcd says as the machine ends: add `{CONSOLE_WORD}`"
            for name in sorted(ENDING) if CONSOLE_WORD not in session_suite.SUITES[name].words]
    bad += [f"{tool.relative_to(ROOT)} boots mode=login: look for login_session.NO_NETWORK, "
            f"not `[netd] configured`"
            for tool in sorted(ROOT.glob("projects/*/tools/*.sh"))
            if LOGIN_SESSION.search(tool.read_text()) and "NETD_CONFIGURED" in tool.read_text()]
    assert not bad, "\n".join(bad)


def test_table_sessions_wait_on_netd():
    """The table is about netd's line: each session still waits on it,
    directly or through deckard_session (deckard_ssh_session)."""
    stale = []
    for session in sorted({s for s in BOOTS.values() if s.endswith("_session.py")}):
        text = next(ROOT.glob(f"projects/*/tools/{session}")).read_text()
        if "NETD_CONFIGURED" not in text and "deckard_session" not in text:
            stale.append(session)
    assert not stale, f"no longer wait on `[netd] configured`, drop from BOOTS: {stale}"
