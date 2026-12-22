"""The /bin/dig tests, typed at rzsh (session_suite.py).

`fixture_checks` runs on the user network and names a hermetic DNS fixture
(projects/dns's `fixture`) as its @server; ADDRESS is what the fixture
answers for A:

  dig @10.0.2.2 -p PORT example.test A         A ADDRESS
  dig @10.0.2.2 -p PORT example.test MX        MX 10 mail.example.test.
  dig @10.0.2.2 -p PORT -x 10.0.2.2            PTR host.example.test.
  dig @10.0.2.2 -p PORT +short example.test A  ADDRESS only
  dig @10.0.2.2 -p PORT nxdomain.test A        status: NXDOMAIN, exit 0
  dig @10.0.2.2 -p PORT truncated.test A       TC on UDP and TCP: the tc flag, exit 0
  dig @10.0.2.2 -p PORT big.example.test A     TC on UDP, retried over
                                               TCP: 40 A records, (TCP), exit 0
  dig @10.0.2.2 -p PORT +ignore big.example.test A  the tc flag, no retry, exit 0
  dig @10.0.2.2 -p PORT +tcp example.test A    ADDRESS, (TCP)

When the fixture also answers on the host's [::1], the guest asks over IPv6
too; slirp maps its fec0::2 to the host's loopback, as it maps 10.0.2.2:

  dig @fec0::2 -p PORT example.test AAAA       AAAA 2001:db8::5eed, exit 0

A truncated answer exits 0 and shows only in its `tc` flag, as with BIND's
dig. slirp's own forwarders 10.0.2.3 and fec0::3 are asked for `localhost`;
their answers are logged but not required, because they depend on the host's
resolver.

`lease_checks` runs on fakelan (projects/fakelan), whose DHCP lease names
DNS server 10.0.2.3, and names no server, so dig asks the lease's:

  dig example.test          A 10.0.2.103 from SERVER 10.0.2.3#53, exit 0
  dig +short example.test   10.0.2.103 only
"""

from __future__ import annotations

from session_guest import Guest

# What the DNS fixture logs for each question `fixture_checks` asks.
ASKED = (
    "example.test type 1 -> A", "example.test type 15 -> MX",
    "in-addr.arpa type 12 -> PTR", "nxdomain.test type 1 -> NXDOMAIN",
    "truncated.test type 1 -> TC", "query big.example.test type 1 -> TC",
    "tcp query big.example.test type 1 -> BIG", "tcp query example.test type 1 -> A",
)
ASKED_V6 = "example.test type 28 -> AAAA"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _last(lines: list[str], want: str) -> bool:
    return bool(lines) and lines[-1] == want


def fixture_checks(guest: Guest, dns_port: int, address: str, on_v6: bool) -> None:
    """The lookups that name the fixture as @server."""
    run = guest.run
    base = f"@10.0.2.2 -p {dns_port}"
    run(f"dig {base} example.test A ; echo $?",
        f"dig A: example.test answers {address} through slirp",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "ANSWER SECTION")
                    and _has(ls, address)
                    and _last(ls, "0")))
    run(f"dig {base} example.test MX ; echo $?",
        "dig MX: example.test answers 10 mail.example.test., NS and A beside it",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "MX") and _has(ls, "10 mail.example.test.")
                    and _has(ls, "AUTHORITY SECTION")
                    and _has(ls, "ADDITIONAL SECTION")
                    and _last(ls, "0")))
    run(f"dig {base} -x 10.0.2.2 ; echo $?",
        "dig -x: 10.0.2.2 reverses to a PTR for host.example.test",
        lambda ls: (_has(ls, "2.2.0.10.in-addr.arpa.")
                    and _has(ls, "PTR")
                    and _has(ls, "PTR") and _has(ls, "host.example.test.")
                    and _last(ls, "0")))
    run(f"dig {base} +short example.test A ; echo $?",
        f"dig +short: one rdata line, {address}",
        lambda ls: ls == [address, "0"])
    run(f"dig {base} nxdomain.test A ; echo $?",
        "dig NXDOMAIN: status: NXDOMAIN, exit 0",
        lambda ls: (_has(ls, "status: NXDOMAIN") and _last(ls, "0")))
    run(f"dig {base} truncated.test A ; echo $?",
        "dig TC: still truncated over TCP, the tc flag says so, exit 0",
        lambda ls: (_has(ls, ";; flags: qr tc rd ra;")
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))
    run(f"dig {base} big.example.test A ; echo $?",
        "dig TC retry: the truncated UDP answer is asked again over TCP",
        lambda ls: (_has(ls, ";; Truncated, retrying in TCP mode.")
                    and _has(ls, "10.0.0.1")
                    and _has(ls, "10.0.0.40")
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))
    run(f"dig {base} +ignore big.example.test A ; echo $?",
        "dig +ignore: the truncated UDP answer is kept, exit 0",
        lambda ls: (_has(ls, ";; flags: qr tc rd ra;")
                    and not _has(ls, "retrying in TCP mode")
                    and not _has(ls, "10.0.0.40")
                    and _has(ls, "(UDP)")
                    and _last(ls, "0")))
    run(f"dig {base} +tcp example.test A ; echo $?",
        f"dig +tcp: example.test answers {address} over TCP",
        lambda ls: (_has(ls, address)
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))

    if on_v6:
        run(f"dig @fec0::2 -p {dns_port} example.test AAAA ; echo $?",
            "dig AAAA over IPv6: fec0::2 (the host's ::1) answers 2001:db8::5eed",
            lambda ls: (_has(ls, "status: NOERROR")
                        and _has(ls, "ANSWER SECTION")
                        and _has(ls, "AAAA")
                        and _has(ls, "2001:db8::5eed")
                        and _last(ls, "0")))
    else:
        print("INFO: the fixture has no [::1] carrier; dig over IPv6 not asked")

    # Optional: slirp's own forwarders. They need the host's resolver,
    # so their answers are logged, never required.
    _info(guest, "dig @10.0.2.3 +timeout=2 +tries=1 localhost A",
          "slirp 10.0.2.3 localhost A")
    _info(guest, "dig @fec0::3 +timeout=2 +tries=1 localhost AAAA",
          "slirp fec0::3 localhost AAAA")


def _info(guest: Guest, command: str, what: str) -> None:
    """Run `command` and log its last lines; nothing is required of it."""
    lines = guest.capture(f"{command} ; echo $?")
    print(f"INFO: {what} -> {lines[-6:]!r}")


def lease_checks(guest: Guest) -> None:
    """The lookups that name no server: the lease's answers."""
    run = guest.run
    run("dig example.test ; echo $?",
        "dig with no @server: the lease's 10.0.2.3 answers 10.0.2.103",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "ANSWER SECTION")
                    and _has(ls, "10.0.2.103")
                    and _has(ls, ";; SERVER: 10.0.2.3#53(10.0.2.3) (UDP)")
                    and _last(ls, "0")))
    run("dig +short example.test ; echo $?",
        "dig +short with no @server: one rdata line, 10.0.2.103",
        lambda ls: ls == ["10.0.2.103", "0"])
