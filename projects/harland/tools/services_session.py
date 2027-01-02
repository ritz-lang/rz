"""Indium's own services under svcd, on a running system (session_suite.py;
docs/SUPERVISOR.md 15-20). The image's manifests are the ones that ship;
beside them are an ASKER, which asks `updated` what only an approved user may,
a TICKER, a one-shot with a timer, and a DESKTOP service of another boot mode.

  the start            resolvd is started once netd is ready
  svc stop, svc start  take the name service away and bring it back, and
                       `svc status` says so each time
  svc restart netd     leaves resolvd running, and it serves on the new netd
  a server that never  does not count against resolvd: it answers svcd's
  answers              Pings all through the lookup
  a client             starts `updated`, which was not running
  a timer              runs the TICKER
  another mode         leaves DESKTOP out, until it is asked for
  svc logs NAME        prints the lines of that service alone

sshd_checks is the same svcd's sshd, in a boot with it and in one without.
"""

from __future__ import annotations

import re
import socket
import time
from collections.abc import Callable

from session_guest import Guest

WAIT = 30.0
PROBE = "/test/resolvd_probe"
ASKER, TICKER, DESKTOP = "update_asker", "ticker", "desktop_only"
TICK = "the timer ran"
MANIFESTS = {
    ASKER: f'''# Asks the updater for a rollback nobody approved (services_session.py).
name = "{ASKER}"
exec = "/bin/update"
args = ["rollback"]
kind = "oneshot"
enabled = false

[[cap]]
kind = "namespace"
path = "/"
rights = ["read"]

[[cap]]
kind = "connect"
service = "updated"
''',
    TICKER: f'''# Says a line soon after the boot, and each hour (services_session.py).
name = "{TICKER}"
exec = "/bin/echo"
args = ["{TICK}"]
kind = "oneshot"
modes = ["shell"]

[timer]
after_boot = "2s"
every = "1h"
''',
    DESKTOP: f'''# Starts with the desktop, which this boot is not (services_session.py).
name = "{DESKTOP}"
exec = "/bin/echo"
args = ["a desktop"]
kind = "oneshot"
modes = ["prism"]
''',
}
# What svcd says as it ends a resolvd that answers no Ping, and how long it
# takes to (svc_health.ritz: three Pings, one a second).
HUNG = "resolvd hung"
STUCK_S = 4.0
OUT = "/tmp/ran"


# What each service's lines carry: no other service's log has one.
MARKS = {"netd": "[netd] ", "resolvd": "[resolvd] ", "svcd": "[svcd] ", TICKER: TICK}


def services_checks(guest: Guest, answer: str) -> None:
    """`answer`: the address the default DNS server gives example.test."""
    def resolves(what: str) -> None:
        said = _ran(guest, f"{PROBE} example.test A")
        guest.verdict(said[-1:] == ["0"] and any(answer in line for line in said), what, str(said))

    def done(command: str) -> None:
        said = _ran(guest, command)
        guest.verdict(said[-1:] == ["0"], command, str(said))

    def state(name: str, want: str, what: str) -> None:
        said = _status(guest, name)
        guest.verdict(said.get("state") == want, f"svc status: {what}", str(said))

    log = _log(guest, "svcd")
    guest.verdict(_follows(log, "[svcd] netd is ready", "[svcd] started resolvd "),
                  "resolvd is started once netd is ready", "\n".join(log))

    state("resolvd", "ready", "resolvd is ready")
    resolves("and a lookup is answered")
    done("svc stop resolvd")
    state("resolvd", "inactive", "it is inactive")
    said = _ran(guest, f"{PROBE} example.test A")
    guest.verdict("resolvd is not running" in " ".join(said),
                  "a lookup fails, with nobody to ask", str(said))
    done("svc start resolvd")
    state("resolvd", "ready", "it is ready again")
    resolves("and answers")

    pid = _status(guest, "resolvd").get("pid")
    done("svc restart netd")
    done("resolvctl flush")
    resolves("a lookup is answered on the new netd")
    _silent_server(guest)
    now = _status(guest, "resolvd").get("pid")
    guest.verdict(pid is not None and now == pid, "by the same resolvd throughout", f"{pid}, {now}")
    log = _log(guest, "svcd")
    guest.verdict(not any(HUNG in line for line in log), "which svcd never took for hung")

    state("updated", "listening", "updated waits for a client")
    _ran(guest, f"svc start {ASKER}")
    guest.verdict(_waits(guest, lambda: _status(guest, "updated").get("state") == "ready"),
                  "one connects, and that starts it", str(_status(guest, "updated")))
    guest.verdict(_waits(guest, lambda: any("no right to update" in line
                                            for line in _log(guest, ASKER))),
                  "and it answers that client", "\n".join(_log(guest, ASKER)))

    guest.verdict(_waits(guest, lambda: any(TICK in line for line in _log(guest, TICKER))),
                  "the timer runs its one-shot", "\n".join(_log(guest, TICKER)))
    said = _status(guest, TICKER)
    guest.verdict("next_run_in_ms" in said, "svc status says when it runs next", str(said))

    def ran() -> bool:
        return any("a desktop" in line for line in _log(guest, DESKTOP))

    guest.verdict(not ran(), "a service of another boot mode does not start",
                  "\n".join(_log(guest, DESKTOP)))
    done(f"svc start {DESKTOP}")
    guest.verdict(_waits(guest, ran), "until it is asked for", "\n".join(_log(guest, DESKTOP)))

    for name, mark in MARKS.items():
        lines = _log(guest, name)
        others = [line for line in lines
                  if any(other in line for other in MARKS.values() if other != mark)]
        guest.verdict(any(mark in line for line in lines) and not others,
                      f"svc logs {name} has no other service's lines", "\n".join(others or lines))


def sshd_checks(guest: Guest, on: bool) -> None:
    """The services' svcd is the one svcd, and runs sshd in a boot with
    `sshd=on` alone; with `off` it knows sshd and leaves it."""
    def count(program: str) -> int:
        rows = [line.split() for line in guest.capture("ps")]
        return sum(1 for row in rows if row and row[-1] == program)

    want = "ready" if on else "inactive"
    guest.verdict(_waits(guest, lambda: _status(guest, "sshd").get("state") == want),
                  f"svc status: sshd is {want}", str(_status(guest, "sshd")))
    log = _log(guest, "svcd")
    then = "[svcd] started sshd " if on else "[svcd] sshd is disabled"
    guest.verdict(_follows(log, "[svcd] sshd waits for storage to settle", then),
                  "svcd looks at it once storage has settled", "\n".join(log))
    svcds, sshds = count("svcd"), count("sshd")
    guest.verdict(svcds == 1, "one svcd runs", str(svcds))
    guest.verdict(sshds == int(on), f"{int(on)} sshd runs", str(sshds))


def _silent_server(guest: Guest) -> None:
    """A lookup whose server takes every question and answers none."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as silent:
        silent.bind(("127.0.0.1", 0))
        rule = f"resolvctl rule add silent.test 10.0.2.2:{silent.getsockname()[1]}"
        said = _ran(guest, rule)
        guest.verdict(said[-1:] == ["0"], "a rule for a server that never answers", str(said))
        start = time.monotonic()
        said = _ran(guest, f"{PROBE} www.silent.test A")
        took = time.monotonic() - start
        guest.verdict(said[-1:] == ["1"] and took > STUCK_S,
                      "a lookup there fails, later than svcd gives up on a stuck service",
                      f"{took:.1f} s, {said}")
        said = _ran(guest, "resolvctl rule del silent.test")
        guest.verdict(said[-1:] == ["0"], "the rule goes", str(said))


def _ran(guest: Guest, command: str) -> list[str]:
    """What `command` prints, and then its status. The services' own lines go
    to this console as they come, so it is kept in a file and read once they
    are over."""
    guest.typed(f"{command} > {OUT} 2>&1 ; echo $? >> {OUT}")
    guest.settle()
    return [line for line in guest.capture(f"cat {OUT}") if line]


def _log(guest: Guest, name: str) -> list[str]:
    return _ran(guest, f"svc logs {name}")


def _follows(lines: list[str], first: str, then: str) -> bool:
    """True when the earliest line with `then` comes after one with `first`."""
    at = [next((i for i, line in enumerate(lines) if what in line), None) for what in (first, then)]
    return None not in at and at[0] < at[1]


def _status(guest: Guest, name: str) -> dict[str, str]:
    """The keys of `svc status NAME`."""
    pairs = (re.match(r'(\w+) = "?([^"]*)"?$', line) for line in _ran(guest, f"svc status {name}"))
    return {m[1]: m[2] for m in pairs if m}


def _waits(guest: Guest, what: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if what():
            return True
        guest.con.drain(0.2)
    return False
