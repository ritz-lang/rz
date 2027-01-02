#!/usr/bin/env python3
"""Drive user services (docs/SUPERVISOR.md section 22) over the console login.

    user_services_session.py LOG TIMEOUT BOOT -- QEMU_ARGV...

BOOT 1, a blank storage disk:

  1. harland logs in and builds a program in his home. A manifest that asks
     for all of `/` is refused by a start and an enable, each naming the
     capability, and nothing starts.
  2. `svc --user enable --now ticker` starts the program as his service, and
     `svc --user enable --now nightly` a second copy of it from svcd's own
     copy, for `start = "boot"`.
  3. He logs out: the prompt is back and his home stays unlocked, for ticker.
  4. jimmy logs in. His list does not name ticker; he can neither stop it nor
     read its status, nor reach harland's home, unlocked as it is.
  5. harland logs in again: ticker has the pid it had, and its log has grown.
     He stops it and starts it again.
  6. He installs a system service: a changed copy of its binary and a file
     outside his view are refused, and he may not approve it himself. The
     signed one is pending with what it asks for, until install_approver
     approves it; then it runs. He logs out.

BOOT 2, the same disk: nightly starts with nobody logged in; ticker starts at
harland's login and not before; web, which was installed, runs. He disables both and logs out, which locks
his home.

Exit 0 when every step passed, 1 when one failed, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import re
import sys
import time

from login_session import LOGGED_IN, LOGIN_PROMPT, MADE, OPENED, PROMPT, Session, _printed, with_console

OWNER = "harland"
OTHER = "jimmy"
SERVICES = ".config/services"
LOG = f"/home/{OWNER}/.local/state/services/ticker.log"
PROGRAM = f"/home/{OWNER}/ticker/build/debug/ticker"
# ticker runs on only if it may write below ~/notes and nowhere beside it;
# nightly, only if it reads /etc and not the account store in it.
MAIN = (
    "import ritzlib.fs { read_file, write_file }",
    "import ritzlib.io { println }",
    "import ritzlib.span { Span }",
    "import ritzlib.strview { StrView }",
    "import ritzlib.time { sleep_ms }",
    "pub fn main(args: Span<StrView>) -> i32",
    '    if args[1].eq("notes")',
    '        if write_file("notes/mine", "kept").is_err()',
    "            return 3",
    '        if write_file("outside", "x").is_ok()',
    "            return 4",
    '    if args[1].eq("guard")',
    '        if read_file("/etc/services/authd.toml").is_err()',
    "            return 5",
    '        if read_file("/etc/authd/accounts").is_ok()',
    "            return 6",
    "    loop",
    '        println("tick")',
    "        sleep_ms(500)",
)
UPTIME = re.compile(r"uptime_ms = (\d+)")
# How long the second boot waits at the login prompt.
BEFORE_LOGIN_S = 3
# How long install_approver may take to approve web and svcd to start it.
APPROVED_WITHIN_S = 20
PID = re.compile(r"pid = (\d+)")
# The installed service, in what `ps` prints: svcd runs its own copy.
WEB = re.compile(r"\bweb$|/installed/web\b")
RUNS = re.compile(r"passed: .*started (\w+) pid (\d+) from (\S+)")


def manifest(name: str, *more: str) -> list[str]:
    return [f'name = "{name}"', f'exec = "{PROGRAM}"', *more]


MANIFESTS = {
    "ticker": manifest("ticker", 'args = ["notes"]', "[[cap]]", 'kind = "namespace"',
                       f'path = "/home/{OWNER}/notes"', 'rights = ["read", "write", "create"]'),
    "nightly": manifest("nightly", 'start = "boot"', 'args = ["guard"]', "[[cap]]",
                        'kind = "namespace"', 'path = "/etc"', 'rights = ["read", "list"]'),
    "wide": manifest("wide", "[[cap]]", 'kind = "namespace"', 'path = "/"',
                     'rights = ["read", "list"]'),
}


class UserServices(Session):
    def ask(self, line: str) -> list[str]:
        """What `line`, typed at the shell, printed."""
        self.con.type_line(line)
        return _printed(self.expect(PROMPT)) or []

    def expect_of(self, line: str, ok, what: str) -> list[str]:
        printed = self.ask(line)
        self.check(ok(printed), f"`{line}`: {what}", "\n".join(printed).encode())
        return printed

    def write(self, path: str, lines) -> None:
        for i, text in enumerate(lines):
            self.run_line(f"echo '{text}' {'>>' if i else '>'} {path}", lambda p: p == [],
                          f"writes {path}")

    def exits(self, status: int) -> None:
        self.run_line("echo $?", lambda p: p == [str(status)], f"it exited {status}")

    def status_pid(self, name: str) -> str | None:
        printed = self.ask(f"svc --user status {name}")
        found = PID.search("\n".join(printed))
        ready = 'state = "ready"' in printed
        self.check(found is not None and ready, f"`svc --user status {name}`: ready, with a pid",
                   "\n".join(printed).encode())
        return found.group(1) if found else None

    def uptime_ms(self, name: str) -> int | None:
        printed = "\n".join(self.ask(f"svc --user status {name}"))
        found = UPTIME.search(printed)
        self.check(found is not None and 'state = "ready"' in printed, f"{name} runs",
                   printed.encode())
        return int(found.group(1)) if found else None

    def build_ticker(self) -> None:
        self.run_line("rz new ticker", lambda p: any("Created ticker" in ln for ln in p),
                      "scaffolds a package")
        self.write("ticker/src/main.ritz", MAIN)
        self.run_line("rz build ticker", lambda p: any("✓" in ln and "ticker" in ln for ln in p),
                      "builds it")
        self.exits(0)

    def leave(self, job: str, locks: bool) -> bool:
        """`exit`: `login: ` is back, with the home locked or left open."""
        self.con.type_line("exit")
        wanted = [f"authd: session job {job} ended".encode(), LOGIN_PROMPT]
        if locks:
            wanted.append(b"kfs: 1 home(s) locked")
        out, came = self.con.expect_all(wanted, self.timeout)
        shown = out if out is not None else self.con.buf
        self.check(all(came), "the logout ends the session and `login: ` is back"
                   + (", the home locked" if locks else ""), shown)
        if not locks:
            self.check(b"home(s) locked" not in shown,
                       "the home stays unlocked for the service that runs", shown)
        return all(came)

    def first_boot(self) -> None:
        job = self.log_in(OWNER, MADE)
        if job is None:
            return
        self.expect_of("svc --user list", lambda p: p == ["passed: services listed"],
                       "an account with no manifests has no services")
        self.build_ticker()
        self.run_line(f"mkdir -p {SERVICES} notes", lambda p: p == [],
                      "makes the manifests' directory, and ticker's")
        for name, lines in MANIFESTS.items():
            self.write(f"{SERVICES}/{name}.toml", lines)
        for verb in ("start", "enable --now"):
            self.expect_of(f"svc --user {verb} wide",
                           lambda p: p[-1:] != [] and p[-1].startswith("refused: wide: ")
                           and "namespace /," in p[-1],
                           "refused, naming the capability its session does not have")
            self.exits(1)
        pids = {}
        for name in ("ticker", "nightly"):
            printed = self.expect_of(f"svc --user enable --now {name}",
                                     lambda p: RUNS.search("\n".join(p)) is not None,
                                     "enabled, and running")
            self.exits(0)
            pids[name] = self.status_pid(name)
            started = RUNS.search("\n".join(printed))
            self.check(started is not None and started.group(2) == pids[name],
                       f"{name} is the process that was started")
        self.expect_of(
            "svc --user list",
            lambda p: any(ln.startswith("ticker ready enabled") for ln in p)
            and any(ln.startswith("nightly ready enabled") for ln in p)
            and any(ln.startswith("wide refused: ") for ln in p),
            "names each service and what is wrong with the one refused")
        self.run_line("cat notes/mine; echo", lambda p: p == ["kept"],
                      "ticker writes in the one directory it was given, and nowhere else")
        ticks = len(self.ask(f"cat {LOG}"))
        if not self.leave(job, locks=False):
            return

        job = self.log_in(OTHER, MADE)
        if job is None:
            return
        self.expect_of("svc --user list", lambda p: p == ["passed: services listed"],
                       "another account's services are not listed")
        for verb in ("stop", "status", "disable --now"):
            self.expect_of(f"svc --user {verb} ticker",
                           lambda p: len(p) == 1 and p[0].startswith("refused: ticker: "),
                           "refused, it is no service of this account")
        self.expect_of("svc stop netd", lambda p: p[-1:] != [] and p[-1].startswith("refused: "),
                       "refused, a session may not stop the system's services")
        for path in (LOG, f"/home/{OWNER}/{SERVICES}/ticker.toml"):
            self.expect_of(f"cat {path}",
                           lambda p: len(p) == 1 and p[0].startswith(f"cat: {path}: "),
                           "refused, the unlocked home is another account's")
        if not self.leave(job, locks=True):
            return

        job = self.log_in_again()
        if job is None:
            return
        self.check(self.status_pid("ticker") == pids["ticker"],
                   "the service is the process it was before the logout")
        self.check(len(self.ask(f"cat {LOG}")) > ticks, "its log grew meanwhile")
        self.expect_of("svc --user stop ticker", lambda p: p == ["passed: stopped ticker"],
                       "stops it")
        self.expect_of("svc --user start ticker",
                       lambda p: RUNS.search("\n".join(p)) is not None, "starts it again")
        self.install_web()
        self.leave(job, locks=False)

    def install_web(self) -> None:
        self.run_line("cp /share/web /share/web.toml /share/web.sig .", lambda p: p == [], "copies web home")
        self.run_line("cp web bad; echo x >> bad; cp web.sig bad.sig", lambda p: p == [],
                      "makes a changed copy")
        for line, why in (
            ("svc install web.toml --binary bad", "the binary is not the one signed"),
            ("svc install /etc/authd/accounts --binary web", "not in the session's view"),
            ("svc install --approve web", "install"),
        ):
            self.expect_of(line, lambda p, why=why: p[-1:] != [] and p[-1].startswith("refused: ")
                           and why in p[-1], f"refused: {why}")
        self.expect_of(
            "svc install web.toml --binary web",
            lambda p: [ln.strip() for ln in p[:2]] == ["web asks for:", "namespace /: read list"]
            and p[-1].startswith("passed: web is pending: sudo --service web"),
            "pending, with what it asks for")
        for _ in range(APPROVED_WITHIN_S):
            if any(WEB.search(ln) for ln in self.ask("ps")):
                break
            time.sleep(1)
        self.web_runs()
        self.expect_of("svc install web.toml --binary web",
                       lambda p: p == ["refused: there is a service web already"], "once")

    def web_runs(self) -> None:
        self.expect_of("ps", lambda p: any(WEB.search(ln) for ln in p),
                       "the installed service runs")

    def log_in_again(self) -> str | None:
        """OWNER's login while his home is open: the session's job."""
        if self.answer(OWNER, OWNER) is None:
            self.check(False, "login asks for the password", self.con.buf)
            return None
        out = self.until_logged_in()
        found = LOGGED_IN.search(out or b"")
        self.check(found is not None, f"{OWNER} logs in again", out or self.con.buf)
        return found.group(1).decode() if found else None

    def second_boot(self) -> None:
        # svcd's own lines go to its log, so uptimes tell the two starts apart.
        time.sleep(BEFORE_LOGIN_S)
        job = self.log_in(OWNER, OPENED)
        if job is None:
            return
        up = {name: self.uptime_ms(name) for name in ("ticker", "nightly")}
        self.check(None not in up.values()
                   and up["nightly"] - up["ticker"] > BEFORE_LOGIN_S * 1000,
                   f"nightly started with nobody logged in, ticker at the login ({up})")
        self.web_runs()
        for name in ("ticker", "nightly"):
            self.expect_of(f"svc --user disable --now {name}",
                           lambda p: p[-1:] != [] and p[-1].startswith("passed: "),
                           "disables and stops it")
        self.leave(job, locks=True)

    def run(self) -> int:
        if not self.check(self.expect(LOGIN_PROMPT) is not None, "`login: ` on the console",
                          self.con.buf):
            return 1
        if self.boot == 1:
            self.first_boot()
        else:
            self.second_boot()
        return 1 if self.failed else 0


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: user_services_session.py LOG TIMEOUT BOOT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    timeout, boot = float(argv[1]), int(argv[2])

    def drive(con) -> int:
        return UserServices(con, timeout, boot, OWNER, OWNER, "new", None, None, None).run()

    return with_console(argv[0], argv[4:], drive)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
