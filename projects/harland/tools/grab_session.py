"""The /bin/grab test, typed at rzsh (session_suite.py).

`grab_checks` fetches from projects/grab's hermetic fixture
(test/tls_fixture_server.py), which listens on the host's 127.0.0.1 and is
the guest's 10.0.2.2 through slirp. Each command runs with -s (the serial
console is a terminal, where the progress meter would draw) and ends
`; echo $?`, so every check reads grab's exit code as well as what it
printed:

  plain 200, a redirect chain, a gzip body          the body, 0
  --fail on a 404                                   22
  a refused port, a slow server past --max-time     7, 28
  --retry over a 500 then a 200                     the body, 0
  -o, then --range 0-9 and -C - resuming it         the files, 0
  /ca.pem fetched with -o, then https --cacert it   the body, 0
  http -> https redirect with --cacert              the body, 0
  https with only the system roots                  60
  http://[fec0::2]:HTTP_PORT/body, when the host     the body, 0
    serves [::1] (slirp maps fec0::2 to it)

The https checks verify the fixture's leaf (issued to 10.0.2.2 by a
throwaway CA) against the guest's wall clock, so they also prove the clock
is set.

Then /test/net_wait_test (harland tier1), which waits on netd's exchange the
way a program with tasks does. It asks for a line twice, and each is typed
a second later:

  a park beside an empty pipe lasts its deadline; one beside a readable
    pipe, or the terminal once a line is typed, ends there
  a task reads the typed line while another waits for the fixture's /slow
  two tasks wait for a /slow each, and each has its reply when it comes
"""

from __future__ import annotations

import socket
import time

from session_guest import Guest, NoPrompt
from shell_session import PROMPT, _lines, _listing, before_prompt

BODY = "hello grab"
RANGE_CONTENT = "0123456789abcdefghijklmnopqrstuvwxyz"
# A host port nothing listens on: slirp's connect is refused.
CLOSED_PORT = 1


def _ends(lines: list[str], want: list[str]) -> bool:
    """True when a command's output ends with exactly `want`. Only the tail
    is the command's own: a service's first log lines (resolvd's, after the
    lease) can land on the console before the first command's output."""
    return lines[-len(want):] == want


def grab_checks(guest: Guest, http_port: int, tls_port: int) -> None:
    """Every fetch the guest makes, in the order they depend on each other."""
    run = guest.run
    http = f"http://10.0.2.2:{http_port}"
    https = f"https://10.0.2.2:{tls_port}"

    run(f"grab -s {http}/body ; echo $?",
        "grab http: a 200 body on stdout, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {http}/redirect1 ; echo $?",
        "grab redirects: a 302 -> 301 chain ends at the body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {http}/gzip ; echo $?",
        "grab Content-Encoding: a gzip body is decoded, exit 0",
        lambda ls: _ends(ls, ["gzipped body", "0"]))
    run(f"grab -s --fail {http}/notfound ; echo $?",
        "grab --fail: a 404 exits 22",
        lambda ls: _ends(ls, ["22"]))
    run(f"grab -s http://10.0.2.2:{CLOSED_PORT}/body ; echo $?",
        "grab connect: a refused port exits 7",
        lambda ls: _ends(ls, ["7"]))
    run(f"grab -s --max-time 1 {http}/slow ; echo $?",
        "grab --max-time: a slow server exits 28",
        lambda ls: _ends(ls, ["28"]))
    run(f"grab -s --retry 2 --retry-delay 1 {http}/flaky500 ; echo $?",
        "grab --retry: a 500 is retried into the 200 body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))

    run(f"grab -s -o /tmp/grab-body {http}/body ; echo $?",
        "grab -o: the body is written to a file, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run("cat /tmp/grab-body",
        "grab -o: the file holds the body",
        lambda ls: _ends(ls, [BODY]))
    run(f"grab -s --range 0-9 -o /tmp/grab-part {http}/range ; echo $?",
        "grab --range: the first ten bytes are written, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run(f"grab -s -C - -o /tmp/grab-part {http}/range ; echo $?",
        "grab -C -: the rest of the file is fetched and appended, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run("cat /tmp/grab-part ; echo",
        "grab -C -: the resumed file holds the whole body once",
        lambda ls: _ends(ls, [RANGE_CONTENT]))

    run(f"grab -s -o /tmp/grab-ca.pem {http}/ca.pem ; echo $?",
        "grab: the fixture's CA bundle is fetched over http, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {https}/body ; echo $?",
        "grab https: the leaf verifies against --cacert, the body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {https}/gzip ; echo $?",
        "grab https: a gzip body over TLS is decoded, exit 0",
        lambda ls: _ends(ls, ["gzipped body", "0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {http}/to-tls ; echo $?",
        "grab https: an http -> https redirect is followed and verified, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {https}/body ; echo $?",
        "grab https: a CA outside the trusted roots is refused, exit 60",
        lambda ls: _ends(ls, ["60"]))

    if _serves_v6(http_port):
        run(f"grab -s http://[fec0::2]:{http_port}/body ; echo $?",
            "grab http over IPv6: [fec0::2] (the host's ::1) gives the body, exit 0",
            lambda ls: _ends(ls, [BODY, "0"]))
    else:
        print("INFO: the fixture has no [::1] listener; grab over IPv6 not asked")


# What /test/net_wait_test prints when it wants a line, how many times it
# asks, and how long after each the line is typed: a wait that hears the
# terminal ends then, far from its 20 s deadline and the 5 s reply.
WAIT_ASK = b"[net_wait_test] type a line"
WAIT_ASKS = 2
WAIT_TYPE_AFTER_S = 1.0
WAIT_CHECKS = ("idle pipe", "ready pipe", "typed", "tasks", "reads")


def wait_check(guest: Guest, http_port: int) -> None:
    """Run /test/net_wait_test against the fixture's /slow, typing each line
    it asks for, and check each of its checks passed and it exited 0."""
    con = guest.con
    con.type_line(f"/test/net_wait_test {http_port} ; echo $?")
    out = b""
    for _ in range(WAIT_ASKS + 1):
        got = con.expect_first((WAIT_ASK, PROMPT), guest.timeout)
        if got is None:
            raise NoPrompt(f"net_wait_test: no prompt afterwards within {guest.timeout:.0f}s")
        which, chunk = got
        out += chunk
        if which == 1:
            break
        time.sleep(WAIT_TYPE_AFTER_S)
        con.type_line("typed")
    else:
        guest.verdict(False, f"net_wait_test asks for {WAIT_ASKS} lines",
                      out.decode(errors="replace"))
        return
    lines = _listing(_lines(before_prompt(out)))
    shown = out.decode(errors="replace")
    for check in WAIT_CHECKS:
        guest.verdict(any(line.startswith(f"[net_wait_test] {check} PASS") for line in lines),
                      f"net_wait_test: {check}", shown)
    guest.verdict(_ends(lines, ["[net_wait_test] ALL PASSED", "0"]),
                  "net_wait_test: every check passed, exit 0", shown)


def _serves_v6(port: int) -> bool:
    """Whether the fixture's plain HTTP answers on the host's [::1]."""
    try:
        with socket.create_connection(("::1", port), timeout=2):
            return True
    except OSError:
        return False
