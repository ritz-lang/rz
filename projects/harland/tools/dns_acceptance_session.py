"""The DNS acceptance test, typed at rzsh on fakelan (session_suite.py).

`dns_acceptance_checks` needs the DHCP lease from fakelan and an
/etc/resolve.toml with a split rule for split.test and a profile `corp` for
corp.test. fakelan's DNS server 10.0.2.N answers every A query with
10.0.2.(N+100), so each answer names the server resolvd chose for it:

  resolvctl status           the default servers are the lease's
  resolve host.test          the lease's server
  resolve www.split.test     the split rule's server
  resolve under `corp`       corp's own server; a name outside its suffixes
                             is refused
  ping -c 1 NAME             the reply comes from the address DNS gave; a
                             missing or refused name is Linux ping's message
  a renewed lease            resolving RENEW_TRIGGER makes fakelan's next
                             lease name another server, which resolvd follows
"""

from __future__ import annotations

import re
import time

from session_guest import Guest

# fakelan's addresses (projects/fakelan/lib/lan.ritz).
LEASE_DNS = "10.0.2.3"          # the first lease's DNS server
RENEWED_DNS = "10.0.2.4"        # the lease's after RENEW_TRIGGER
PROFILE_DNS = "10.0.2.5"        # corp's server in the staged resolve.toml
SPLIT_DNS = "10.0.2.6"          # split.test's server in the staged resolve.toml
RENEW_TRIGGER = "renew.lease.test"


def answer_of(server: str) -> str:
    """The A answer fakelan's DNS server `server` gives: its last octet + 100."""
    head, last = server.rsplit(".", 1)
    return f"{head}.{int(last) + 100}"


# The lease lasts 20 s and the guest renews at half of it, so the renewed
# lease lands within one lease of the trigger.
RENEWAL_WAIT = 40.0
RENEWAL_POLL = 3.0

PING_REPLY_RE = re.compile(r"^\d+ bytes from (\S+): icmp_seq=1 time=\d+\.\d{3} ms$")
GENERATION_RE = re.compile(r"^lease generation: (\d+)$")

# Exit statuses (harland nettools' ping_cli.ritz, dns/harland's src/resolve_cli.ritz).
EXIT_OK = "0"
EXIT_PING_NO_HOST = "2"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _status(lines: list[str]) -> str | None:
    return lines[-1] if lines else None


def _default_servers(lines: list[str]) -> str | None:
    for line in lines:
        if line.startswith("default servers: "):
            return line[len("default servers: "):]
    return None


def _generation(lines: list[str]) -> int | None:
    for line in lines:
        m = GENERATION_RE.match(line)
        if m:
            return int(m.group(1))
    return None


def dns_acceptance_checks(guest: Guest) -> None:
    def capture(command: str) -> list[str]:
        """`command`'s output lines, its exit status last."""
        return guest.capture(f"{command} ; echo $?")

    # A guest service may log to the console while a command runs, so a
    # check looks for its lines rather than the whole listing.
    def run(command: str, what: str, check) -> list[str]:
        return guest.run(f"{command} ; echo $?", what, check)

    def answered(lines: list[str], want: str) -> bool:
        return want in lines and _status(lines) == EXIT_OK

    status = run("resolvctl status",
                 "status: the default servers are the DHCP lease's, profile corp is id 1",
                 lambda ls: ((_default_servers(ls) or "").startswith(LEASE_DNS)
                             and _has(ls, "corp (id 1)")
                             and _has(ls, "split.test")
                             and _status(ls) == EXIT_OK))
    first_generation = _generation(status)

    run("resolve host.test",
        "DHCP default: host.test is the lease server's answer",
        lambda ls: answered(ls, answer_of(LEASE_DNS)))
    run("resolve www.split.test",
        "split rule: www.split.test is the rule's server's answer",
        lambda ls: answered(ls, answer_of(SPLIT_DNS)))
    run("confine --resolver corp -- resolve www.corp.test",
        "profile: corp's name is corp's own server's answer",
        lambda ls: answered(ls, answer_of(PROFILE_DNS)))
    run("confine --resolver corp -- resolve host.test",
        "profile: a name outside corp's suffixes is refused",
        lambda ls: (_has(ls, "refused") and not _has(ls, answer_of(LEASE_DNS))
                    and _status(ls) not in (None, EXIT_OK)))

    def pinged(lines: list[str], want: str) -> bool:
        replies = [m.group(1) for m in map(PING_REPLY_RE.match, lines) if m]
        return replies == [want] and _status(lines) == EXIT_OK

    run("ping -c 1 host.test",
        "ping by name: the reply comes from the address DNS gave",
        lambda ls: pinged(ls, answer_of(LEASE_DNS)))
    run("ping -c 1 nxdomain.test",
        "ping by name: a name that does not exist is Linux ping's message, exit 2",
        lambda ls: (_has(ls, "ping: nxdomain.test: Name or service not known")
                    and _status(ls) == EXIT_PING_NO_HOST))
    run("confine --resolver corp -- ping -c 1 host.test",
        "ping by name: a confined ping is refused names outside its profile",
        lambda ls: (_has(ls, "ping: host.test: Non-recoverable failure in name resolution")
                    and _status(ls) == EXIT_PING_NO_HOST))

    # The trigger's own answer still comes from the first lease's server.
    run(f"resolve {RENEW_TRIGGER}",
        "lease change: the trigger is asked of the first lease's server",
        lambda ls: answered(ls, answer_of(LEASE_DNS)))
    deadline = time.monotonic() + RENEWAL_WAIT
    renewed: list[str] = []
    while time.monotonic() < deadline:
        renewed = capture("resolvctl status")
        if (_default_servers(renewed) or "").startswith(RENEWED_DNS):
            break
        time.sleep(RENEWAL_POLL)
    new_generation = _generation(renewed)
    guest.verdict((_default_servers(renewed) or "").startswith(RENEWED_DNS)
              and first_generation is not None and new_generation is not None
              and new_generation > first_generation,
              "lease change: status shows the renewed lease's server and a new generation",
              "\n".join(renewed))
    run("resolve after.test",
        "lease change: the default follows the lease to its new server",
        lambda ls: answered(ls, answer_of(RENEWED_DNS)))
