"""The resolver-profile test, typed at rzsh (session_suite.py).

`resolve_checks` runs /bin/resolve under two resolver profiles, and
/bin/grab by name:

  resolve example.test                             DEFAULT_ANSWER, exit 0
  confine --resolver corp -- resolve example.test  CORP_ANSWER, exit 0
  confine --no-resolver -- resolve example.test    no resolver capability, exit 2
  confine --no-resolver -- resolve 10.0.2.2        10.0.2.2, exit 0
  grab http://example.test:HTTP_PORT/hello         the host's file, exit 0
  confine --no-resolver -- grab http://example.test:HTTP_PORT/hello
                                                   no resolver capability, exit 6

The two answers come from the two host fixtures /etc/resolve.toml points the
default and `corp` profiles at, so each answer shows which profile resolvd
applied to the process that asked. The default answer is the host, which
serves HELLO_BODY on HTTP_PORT.
"""

from __future__ import annotations

from session_guest import Guest

# resolve's exit status without a resolver capability (dns/harland src/resolve_cli.ritz).
EXIT_NO_RESOLVER = "2"
# grab's exit status for a host that does not resolve (grab lib/exit.ritz).
GRAB_EXIT_RESOLVE = "6"
# The file the host serves for grab.
HELLO_BODY = "hello from the host"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def resolve_checks(guest: Guest, default_answer: str, corp_answer: str, http_port: int) -> None:
    hello_url = f"http://example.test:{http_port}/hello"

    # A guest service may log to the console while a command runs, so a
    # check looks for its lines rather than the whole listing.
    def run(command: str, what: str, check) -> None:
        guest.run(f"{command} ; echo $?", what, check)

    def answered(lines: list[str], want: str, other: str, status: str) -> bool:
        return want in lines and other not in lines and bool(lines) and lines[-1] == status

    run("resolve example.test",
        "default profile: example.test is the default fixture's answer",
        lambda ls: answered(ls, default_answer, corp_answer, "0"))
    run("confine --resolver corp -- resolve example.test",
        "corp profile: the same name is the corp fixture's answer",
        lambda ls: answered(ls, corp_answer, default_answer, "0"))

    run("confine --no-resolver -- resolve example.test",
        "no capability: resolve reports NoResolver and exits 2",
        lambda ls: (_has(ls, "no resolver capability")
                    and bool(ls) and ls[-1] == EXIT_NO_RESOLVER))
    run("confine --no-resolver -- resolve 10.0.2.2",
        "no capability: a literal address still resolves to itself",
        lambda ls: "10.0.2.2" in ls and bool(ls) and ls[-1] == "0")

    run(f"grab {hello_url}",
        "grab: a name resolvd resolves is fetched",
        lambda ls: HELLO_BODY in ls and bool(ls) and ls[-1] == "0")
    run(f"confine --no-resolver -- grab {hello_url}",
        "grab without the capability says so and exits 6",
        lambda ls: (_has(ls, "no resolver capability")
                    and not _has(ls, "not available yet")
                    and bool(ls) and ls[-1] == GRAB_EXIT_RESOLVE))
