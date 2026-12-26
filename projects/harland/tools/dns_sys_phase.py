"""The /sys/net/dns phase of the resolvd boot (AGAST #5134).

    from dns_sys_phase import dns_sys_phase
    fails += dns_sys_phase(con, timeout, dns_port)

resolvd serves /sys/net/dns through the kernel's /sys service mount, nested
inside netd's /sys/net. The phase runs in a booted rzsh after
`[resolvd] serving`, with resolvd's default server staged as the hermetic
fixture's 10.0.2.2:DNS_PORT (/etc/resolve.toml). It reads the counters,
asks resolvd a known sequence (a miss, a hit of the same question, and a
negative answer), reads them again and checks each moved by exactly what the
sequence makes it move: the fixture's NXDOMAIN carries test.'s SOA in
AUTHORITY, so it is cached for the SOA's negative TTL (RFC 2308 section 5)
beside the MX answer. Counts are compared as deltas, so lookups made before
the phase don't change the verdict.

Every check prints one PASS or FAIL line; the return value is the number of
failed checks.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import (  # noqa: E402
    PROMPT,
    _entries,
    _lines,
    _listing,
    _ok,
    _trailing_int,
    before_prompt,
)

SYS_DNS = "/sys/net/dns"
# What the mount's root lists, in order (projects/dns/lib/status.ritz).
ROOT_NAMES = ["upstreams", "lease_generation", "cache_entries", "hits",
              "misses", "rules/", "profiles/"]
COUNTERS = ("hits", "misses", "cache_entries")
PROBE = "/test/resolvd_probe"
# The fixture's MX answer: a question resolvd's own boot checks don't ask,
# so the first probe is a cache miss.
FRESH = ("example.test", "MX")
NEGATIVE = ("nxdomain.test", "MX")


def _command(con, timeout: float, command: str) -> tuple[bytes | None, list[str]]:
    """Type `command`; its output and its non-empty lines, or (None, [])."""
    con.type_line(command)
    out = con.expect(PROMPT, timeout)
    if out is None:
        return None, []
    return out, _listing(_lines(before_prompt(out)))


def _counters(con, timeout: float) -> dict[str, int | None]:
    return {name: _trailing_int(_command(con, timeout, f"cat {SYS_DNS}/{name}")[1])
            for name in COUNTERS}


def counter_deltas(before: dict[str, int | None],
                   after: dict[str, int | None]) -> dict[str, int | None]:
    """Each counter's change, or None when either read failed."""
    return {k: (None if before.get(k) is None or after.get(k) is None
                else after[k] - before[k]) for k in COUNTERS}


def dns_sys_phase(con, timeout: float, dns_port: int) -> int:
    fails = 0

    out, lines = _command(con, timeout, "ls -1 /sys/net")
    fails += _ok(out is not None and "dns" in _entries(lines),
                 "`ls -1 /sys/net` lists resolvd's nested dns/ beside netd's names", out)
    out, lines = _command(con, timeout, f"ls -1 {SYS_DNS}")
    fails += _ok(out is not None and _entries(lines) == _entries(ROOT_NAMES),
                 f"`ls -1 {SYS_DNS}` lists the status files and directories", out)
    out, lines = _command(con, timeout, f"cat {SYS_DNS}/upstreams")
    fails += _ok(out is not None and lines == [f"10.0.2.2:{dns_port}"],
                 f"`cat {SYS_DNS}/upstreams` is the configured fixture", out)
    out, lines = _command(con, timeout, f"cat {SYS_DNS}/lease_generation")
    fails += _ok(out is not None and _trailing_int(lines) is not None,
                 f"`cat {SYS_DNS}/lease_generation` is one number", out)

    before = _counters(con, timeout)
    for name, rtype in (FRESH, FRESH, NEGATIVE):
        out, lines = _command(con, timeout, f"{PROBE} {name} {rtype} ; echo $?")
        fails += _ok(out is not None and bool(lines),
                     f"`{PROBE} {name} {rtype}` returns to the prompt", out)
    after = _counters(con, timeout)
    deltas = counter_deltas(before, after)
    fails += _ok(deltas == {"hits": 1, "misses": 2, "cache_entries": 2},
                 f"MX twice and an NXDOMAIN: hits +1, misses +2, cache_entries +2 "
                 f"(before {before}, after {after})")

    out, lines = _command(con, timeout, f"cat {SYS_DNS}/answers ; echo $?")
    fails += _ok(out is not None and lines[-1:] != ["0"],
                 f"`cat {SYS_DNS}/answers` is an error: no query content is served", out)
    out, lines = _command(con, timeout, f"cat {SYS_DNS}/rules ; echo $?")
    fails += _ok(out is not None and lines[-1:] != ["0"],
                 f"`cat {SYS_DNS}/rules` is an error: it is a directory", out)
    return fails
