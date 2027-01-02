"""The resolvd test, typed at rzsh (session_suite.py).

`resolvd_checks` asks resolvd through the /test/resolvd_probe client;
/etc/resolve.toml points it at the DNS fixture on 10.0.2.2:DNS_PORT, which
answers DEFAULT for an A question, and a second fixture on
10.0.2.2:SPLIT_PORT answers SPLIT, so an answer names who was asked. First
the /sys/net/dns phase (dns_sys_phase.py: the status files, and the counters
across a miss, a hit and an NXDOMAIN), then:

  resolvd_probe example.test A      answer DEFAULT, twice
  resolvd_probe example.test MX     answer MX 10 mail.example.test
  resolvd_probe nxdomain.test A     status: the name does not exist, exit 1
  resolvd_probe truncated.test A    status: the answer was truncated, exit 1
  resolvd_probe example.test A      ten times in one line: resolvd frees each
                                    client's slot and exchange when it exits
  resolvd_probe big.example.test A  40 answers, TC over UDP and retried over TCP

then changes resolvd's live state with /bin/resolvctl:

  resolvctl rule add example.test 10.0.2.2:SPLIT_PORT, then status lists it
  resolvctl flush example.test; resolvd_probe example.test A
                                    answer SPLIT
  resolvctl rule del example.test; resolvctl flush
  resolvd_probe example.test A      answer DEFAULT again
  resolvctl cache                   lists example.test A
  resolvctl rule del example.test   no rule for 'example.test', exit 1
  resolvctl reload                  exit 0, and status shows no rule
  confine --resolver 0 -- resolvctl status
                                    a READ-only capability: permission
                                    denied, exit 1
  resolvd_probe --crowd example.test
                                    one process takes 8 channels, is refused
                                    more until it closes one, and another's
                                    lookup is answered; ten in a row that exit
                                    holding theirs

`stalled_checks` then adds a rule for stalled.test to a server that truncates
over UDP and never answers a SYN (stalled_dns.py):

  four probes of names under stalled.test in the background, and one of
  example.test MX beside them     the MX answer comes before any of theirs
  svc logs svcd                   resolvd answered svcd's Pings meanwhile
  resolvd_probe example.test MX   answered again after a flush, with their
                                  connects still unanswered

How often each fixture was asked is the caller's check, from their logs
(ASKED, A_QUESTION): the cache answers the rest.
"""

from __future__ import annotations

from dns_sys_phase import dns_sys_phase
from session_guest import Guest

PROBE = "/test/resolvd_probe"
# More clients than resolvd's eight wait slots and the kernel's sixteen
# shared objects: only a freed client makes room for the next.
MANY_CLIENTS = 10
CLIENTS_PER_LINE = 5
CTL = "/bin/resolvctl"
# driver_abi/src/exchange.ritz.
EXCHANGES_PER_CLIENT = 8
# Enough processes that take as many to fill resolvd's 70 places over.
CROWDS_PER_LINE, CROWD_LINES = 5, 2
STALLED_ASKED = "stalled: query answered TC"
STALLED_CLIENTS = 4
CONFINE = "/bin/confine"
# What the default fixture logs for the questions asked of it.
ASKED = (
    "example.test type 15 -> MX", "nxdomain.test type 1 -> NXDOMAIN",
    "truncated.test type 1 -> TC", "query big.example.test type 1 -> TC",
    "tcp query big.example.test type 1 -> BIG",
)
A_QUESTION = "fixture: query example.test type 1 -> A"
# How often the default fixture is asked A_QUESTION: once before the cache
# answers, once after the rule's delete and a flush. The split one: once.
DEFAULT_ASKED = 2
SPLIT_ASKED = 1


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _last(lines: list[str], want: str) -> bool:
    return bool(lines) and lines[-1] == want


def _answered(lines: list[str], address: str) -> bool:
    """One A answer for example.test, in either case it was asked in."""
    return [line.lower() for line in lines if line.startswith("answer: ")] == [
        f"answer: example.test a {address}"]


def resolvd_checks(guest: Guest, dns_port: int, split_port: int,
                   default: str, split_answer: str) -> None:
    run = guest.run
    split = f"10.0.2.2:{split_port}"
    guest.failed += dns_sys_phase(guest.con, guest.timeout, dns_port)

    run(f"{PROBE} example.test A ; echo $?",
        f"probe A: resolvd answers example.test with {default}",
        lambda ls: (_answered(ls, default)
                    and _last(ls, "0")))
    run(f"{PROBE} EXAMPLE.test A ; echo $?",
        "probe A again: the same answer (from resolvd's cache)",
        lambda ls: (_answered(ls, default) and _last(ls, "0")))
    run(f"{PROBE} example.test MX ; echo $?",
        "probe MX: resolvd answers 10 mail.example.test",
        lambda ls: (_has(ls, "MX")
                    and _has(ls, "mail.example.test")
                    and _last(ls, "0")))
    run(f"{PROBE} nxdomain.test A ; echo $?",
        "probe NXDOMAIN: status: the name does not exist, exit 1",
        lambda ls: (_has(ls, "status: the name does not exist") and _last(ls, "1")))
    run(f"{PROBE} truncated.test A ; echo $?",
        "probe TC: status: the answer was truncated, exit 1",
        lambda ls: (_has(ls, "status: the answer was truncated") and _last(ls, "1")))
    # A typed line holds TYPE_BURST_MAX bytes, so the clients go in lines of
    # CLIENTS_PER_LINE; resolvd outlives them, so a client it never freed
    # still leaves the later ones no room.
    for first in range(0, MANY_CLIENTS, CLIENTS_PER_LINE):
        count = min(CLIENTS_PER_LINE, MANY_CLIENTS - first)
        many = " ; ".join([f"{PROBE} example.test A"] * count)
        run(f"{many} ; echo $?",
            f"clients {first + 1}-{first + count} of {MANY_CLIENTS} in a row: each answered "
            f"(closed clients are freed)",
            lambda ls, count=count: (
                sum(1 for line in ls if line == f"answer: example.test A {default}") == count
                and not _has(ls, "resolvd:")
                and _last(ls, "0")))
    run(f"{PROBE} big.example.test A ; echo $?",
        "probe big: 40 answers, the truncated UDP answer retried over TCP",
        lambda ls: (sum(1 for line in ls if line.startswith("answer: big.example.test")) == 40
                    and _has(ls, "10.0.0.40")
                    and _last(ls, "0")))

    run(f"{CTL} rule add example.test {split} ; echo $?",
        "resolvctl rule add: a split rule for example.test, exit 0",
        lambda ls: _last(ls, "0"))
    run(f"{CTL} status ; echo $?",
        "resolvctl status: lists the split rule and the cache",
        lambda ls: (_has(ls, f"example.test  {split}")
                    and _has(ls, "cache: ")
                    and _last(ls, "0")))
    run(f"{CTL} flush example.test ; echo $?",
        "resolvctl flush NAME: drops example.test's cached answers",
        lambda ls: (_has(ls, "flushed ") and _last(ls, "0")))
    run(f"{PROBE} example.test A ; echo $?",
        "probe under the split rule: the second fixture's answer",
        lambda ls: (_answered(ls, split_answer) and _last(ls, "0")))
    run(f"{CTL} rule del example.test ; echo $?",
        "resolvctl rule del: removes the split rule, exit 0",
        lambda ls: _last(ls, "0"))
    run(f"{CTL} flush ; echo $?",
        "resolvctl flush: drops every cached answer",
        lambda ls: (_has(ls, "flushed ") and _last(ls, "0")))
    run(f"{PROBE} example.test A ; echo $?",
        "probe after the delete: the default fixture's answer again",
        lambda ls: (_answered(ls, default) and _last(ls, "0")))
    run(f"{CTL} cache ; echo $?",
        "resolvctl cache: lists example.test A",
        lambda ls: (_has(ls, "example.test A IN answer ") and _last(ls, "0")))
    run(f"{CTL} rule del example.test ; echo $?",
        "resolvctl rule del of no rule: refused, exit 1",
        lambda ls: (_has(ls, "resolvctl: no rule for 'example.test'") and _last(ls, "1")))
    run(f"{CTL} reload ; echo $?",
        "resolvctl reload: re-reads /etc/resolve.toml, exit 0",
        lambda ls: _last(ls, "0"))
    run(f"{CTL} status ; echo $?",
        "resolvctl status after reload: the file's state, no rules",
        lambda ls: (_has(ls, "rules: none") and _last(ls, "0")))
    run(f"{CONFINE} --resolver 0 -- {CTL} status ; echo $?",
        "resolvctl without the admin right: permission denied, exit 1",
        lambda ls: (_has(ls, "resolvctl: permission denied") and _last(ls, "1")))
    run(f"{PROBE} --crowd example.test ; echo $?",
        f"one process is refused more than {EXCHANGES_PER_CLIENT} channels, until it closes one, "
        f"and another still resolves",
        lambda ls: (ls.count(f"held: {EXCHANGES_PER_CLIENT}") == 2
                    and ls.count("refused: Too many open files") == 2
                    and _answered(ls, default) and _last(ls, "0")))
    for turn in range(CROWD_LINES):
        crowds = " ; ".join([f"{PROBE} --crowd example.test"] * CROWDS_PER_LINE)
        run(f"{crowds} ; echo $?",
            f"{CROWDS_PER_LINE} more that exit holding theirs ({turn + 1} of {CROWD_LINES}): "
            f"an exit gives the places back",
            lambda ls: (ls.count(f"held: {EXCHANGES_PER_CLIENT}") == 2 * CROWDS_PER_LINE
                        and ls.count(f"answer: example.test A {default}") == CROWDS_PER_LINE
                        and _last(ls, "0")))


def _mx_before_failures(lines: list[str]) -> bool:
    """The MX answer, then STALLED_CLIENTS probes that got none."""
    answers = [i for i, line in enumerate(lines) if "mail.example.test" in line]
    failures = [i for i, line in enumerate(lines)
                if line.startswith(("status: ", "resolvd: "))]
    return (len(answers) == 1 and len(failures) == STALLED_CLIENTS
            and answers[0] < failures[0])


def stalled_checks(guest: Guest, port: int) -> None:
    """A server that hangs holds up its own askers and nobody else."""
    run = guest.run
    run(f"{CTL} rule add stalled.test 10.0.2.2:{port} ; {CTL} flush ; echo $?",
        "resolvctl rule add: stalled.test goes to the server that hangs",
        lambda ls: _last(ls, "0"))
    slow = " ".join(f"{PROBE} {c}.stalled.test A &" for c in "abcd"[:STALLED_CLIENTS])
    run(f"{slow} sleep 1 ; {PROBE} example.test MX ; wait",
        f"example.test is answered while {STALLED_CLIENTS} lookups hang",
        _mx_before_failures)
    run("svc logs svcd",
        "and svcd had an answer to its Pings: they hang longer than its health_ms",
        lambda ls: _has(ls, "started resolvd") and not _has(ls, "resolvd hung"))
    run(f"{CTL} flush ; {PROBE} example.test MX ; echo $?",
        "example.test is answered after they gave up, their connects unanswered",
        lambda ls: (_has(ls, "mail.example.test") and _last(ls, "0")))
    run(f"{CTL} rule del stalled.test ; echo $?",
        "resolvctl rule del: removes the rule, exit 0", lambda ls: _last(ls, "0"))
