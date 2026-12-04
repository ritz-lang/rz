"""The resolvd boot's /sys/net/dns phase on a scripted console (AGAST #5134).

projects/harland/tools/dns_sys_phase.py runs inside the resolvd boot; these
tests drive it with a fake console that answers each command as rzsh would,
so its verdicts are checked without QEMU: a resolvd that serves the files
and counts the sequence passes, and each way of getting it wrong fails.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import dns_sys_phase  # noqa: E402
from shell_session import PROMPT  # noqa: E402

PORT = 5353


class FakeConsole:
    """rzsh over serial: echoes the command, prints its output, then the prompt."""

    def __init__(self, answers):
        self.answers = answers          # command -> output text, or a callable
        self.typed: list[str] = []
        self.pending = ""

    def type_line(self, command: str) -> None:
        self.typed.append(command)
        self.pending = command

    def expect(self, prompt: bytes, timeout: float):
        answer = self.answers(self.pending)
        if answer is None:
            return None
        return f"{self.pending}\r\n{answer}".encode() + prompt


def resolvd(*, counts=None, upstream=f"10.0.2.2:{PORT}", nested=True):
    """A console whose /sys/net/dns behaves as resolvd's should, unless told
    otherwise. `counts` gives the (hits, misses, cache_entries) each
    lookup probe adds."""
    state = {"hits": 4, "misses": 7, "cache_entries": 3}
    adds = counts or [(0, 1, 1), (1, 0, 0), (0, 1, 1)]
    probes = iter(adds)

    def answer(cmd: str):
        if cmd == "ls -1 /sys/net":
            return "eth0/\r\narp\r\nsockets\r\ntcp\r\n" + ("dns/\r\n" if nested else "")
        if cmd == "ls -1 /sys/net/dns":
            return "".join(n + "\r\n" for n in dns_sys_phase.ROOT_NAMES)
        if cmd == "cat /sys/net/dns/upstreams":
            return upstream + "\r\n"
        if cmd == "cat /sys/net/dns/lease_generation":
            return "1\r\n"
        for name in dns_sys_phase.COUNTERS:
            if cmd == f"cat /sys/net/dns/{name}":
                return f"{state[name]}\r\n"
        if cmd.startswith(dns_sys_phase.PROBE):
            h, m, e = next(probes)
            state["hits"] += h
            state["misses"] += m
            state["cache_entries"] += e
            return "example.test. 300 IN MX 10 mail.example.test.\r\n0\r\n"
        if cmd.endswith("; echo $?"):
            return "cat: no such file\r\n1\r\n"
        return None
    return answer


def run(console) -> int:
    return dns_sys_phase.dns_sys_phase(console, 1.0, PORT)


def test_a_serving_resolvd_passes_every_check(capsys):
    con = FakeConsole(resolvd())
    assert run(con) == 0, capsys.readouterr().out
    assert con.typed.count(f"{dns_sys_phase.PROBE} example.test MX ; echo $?") == 2
    assert f"{dns_sys_phase.PROBE} nxdomain.test MX ; echo $?" in con.typed


def test_the_counters_are_compared_as_deltas():
    assert dns_sys_phase.counter_deltas(
        {"hits": 4, "misses": 7, "cache_entries": 3},
        {"hits": 5, "misses": 9, "cache_entries": 4},
    ) == {"hits": 1, "misses": 2, "cache_entries": 1}
    assert dns_sys_phase.counter_deltas(
        {"hits": None, "misses": 7, "cache_entries": 3},
        {"hits": 5, "misses": 9, "cache_entries": 4},
    )["hits"] is None


def test_a_cache_that_misses_twice_fails(capsys):
    assert run(FakeConsole(resolvd(counts=[(0, 1, 1), (0, 1, 0), (0, 1, 0)]))) == 1
    assert "FAIL: MX twice" in capsys.readouterr().out


def test_an_nxdomain_left_uncached_fails(capsys):
    """The fixture's NXDOMAIN carries an SOA, so resolvd must cache it."""
    assert run(FakeConsole(resolvd(counts=[(0, 1, 1), (1, 0, 0), (0, 1, 0)]))) == 1
    assert "FAIL: MX twice" in capsys.readouterr().out


def test_a_dns_mount_missing_from_the_parent_listing_fails(capsys):
    assert run(FakeConsole(resolvd(nested=False))) == 1
    assert "FAIL: `ls -1 /sys/net`" in capsys.readouterr().out


def test_the_wrong_upstream_fails(capsys):
    assert run(FakeConsole(resolvd(upstream="10.0.2.3:53"))) == 1
    assert "FAIL: `cat /sys/net/dns/upstreams`" in capsys.readouterr().out


def test_a_hung_console_fails_without_raising():
    assert run(FakeConsole(lambda cmd: None)) > 0
