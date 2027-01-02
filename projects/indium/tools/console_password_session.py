#!/usr/bin/env python3
"""Give the EC2 image's account its console password over ssh, and use it
(docs/FIRST_BOOT.md, "EC2").

test_setup_boot.sh runs this once per boot, both on one data disk that setup
made an account on for the launch key. COM1 is a unix socket, as
login_session.py has it.

  console_password_session.py set|again --log LOG --port P --key KEY
                              --timeout S -- QEMU ARGV...

  set     nobody logs in on the console yet. Over ssh, with the launch key in
          the forwarded agent, `sudo --password -- first-password` refuses
          another account's name and a login with no agent, and then sets
          the password, typed unseen at a terminal. A second one is refused,
          and the agent is asked nothing for it. On the console the password
          logs in, elevates with `sudo`, and logs out; the key still logs in.
          The power is then cut, once a commit is due
  again   the next boot, before anybody has logged in on the console, the
          key logs in and reads what the console's login wrote: the home is a
          plain directory. The password logs in there too, and no first
          password can be set

The kernel names each home it holds a key for, and never names this one. The
password is on no console and in no argv.

Exit: 0 pass; 1 a check failed; 2 usage; 3 QEMU could not be started.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import select
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

HARLAND_TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"
sys.path.insert(0, str(HARLAND_TOOLS))

from login_session import ELEVATE_PROMPT, LOGIN_PROMPT, PASSWORD_PROMPT, REFUSAL, with_console  # noqa: E402
from shell_session import PROMPT, Console  # noqa: E402

USER = "indium"
PASSWORD = "set-over-ssh-7"
LISTENING = b"sshd: listening on port 22"
SET_IT = "sudo --password -- first-password"
KEEPSAKE = "written-on-the-console"
# At the start of a line: sshd logs "first-password: <key>" on the console too,
# and what is typed before login asks is echoed.
CONSOLE_ASKS = b"\n" + PASSWORD_PROMPT
HOME_KEY = f"[keys] /home/{USER}".encode()
SSH_WAIT = 120.0
# A write nobody asked to sync reaches the disk within 5 s (goliath.txg
# GROUP_INTERVAL_NS): twice that, for a slow host.
COMMIT_WAIT = 10.0
SSH = ["ssh", "-F", "/dev/null", "-o", "StrictHostKeyChecking=no",
       "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
       "-o", "ConnectTimeout=60", "-o", "LogLevel=ERROR"]


class Failed(Exception):
    pass


def check(cond: bool, what: str, got: object = "") -> None:
    if not cond:
        raise Failed(f"{what}; got {got!r}")
    print(f"PASS: {what}", flush=True)


@contextlib.contextmanager
def agent_with(key: Path) -> Iterator[dict[str, str]]:
    """The environment of an ssh-agent that holds `key`. Its socket is in a
    directory of its own: a socket's path has to be short."""
    with tempfile.TemporaryDirectory(prefix="rz-agent-", dir="/tmp") as where:
        sock = str(Path(where) / "agent")
        env = {**os.environ, "SSH_AUTH_SOCK": sock}
        agent = subprocess.Popen(["ssh-agent", "-D", "-a", sock],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 10
            while not os.path.exists(sock) and time.monotonic() < deadline:
                time.sleep(0.05)
            subprocess.run(["ssh-add", "-q", str(key)], check=True, capture_output=True, env=env)
            yield env
        finally:
            agent.terminate()
            agent.wait()


class Login:
    """Commands over ssh, as USER with the launch key."""

    def __init__(self, port: int, key: Path, env: dict[str, str]):
        self.env = env
        self.base = [*SSH, "-p", str(port), "-i", str(key)]
        self.at = f"{USER}@127.0.0.1"

    def run(self, command: str, typed: str = "", forward: bool = True) -> tuple[int, str]:
        """What `command` exits with and says; `typed` is its input."""
        words = [*self.base, *(["-A"] if forward else ["-a"]), self.at, command]
        done = subprocess.run(words, input=typed, text=True, env=self.env, timeout=SSH_WAIT,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout

    def at_a_terminal(self, command: str, answers: list[bytes]) -> tuple[int, bytes]:
        """The same on a terminal, each answer typed at a password prompt of
        its own."""
        words = [*self.base, "-A", "-tt", self.at, command]
        said = b""
        with subprocess.Popen(words, env=self.env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as ssh:
            deadline = time.monotonic() + SSH_WAIT
            asked = 0
            while time.monotonic() < deadline:
                if not select.select([ssh.stdout], [], [], 1)[0]:
                    continue
                part = os.read(ssh.stdout.fileno(), 4096)
                if not part:
                    return ssh.wait(), said
                said += part
                while asked < min(said.count(PASSWORD_PROMPT), len(answers)):
                    ssh.stdin.write(answers[asked] + b"\r")
                    ssh.stdin.flush()
                    asked += 1
            ssh.kill()
        raise Failed(f"`{command}` did not end; it said {said!r}")


class Boot:
    def __init__(self, con: Console, timeout: float, login: Login):
        self.con = con
        self.timeout = timeout
        self.login = login

    def expect(self, marker, what: str) -> bytes:
        out = self.con.expect(marker, self.timeout)
        check(out is not None, what, self.con.buf[-300:])
        return out

    def up(self) -> None:
        """Wait for sshd and the console's first prompt, in either order."""
        out, _ = self.con.expect_all([LISTENING, LOGIN_PROMPT], self.timeout)
        check(out is not None, "sshd listens and the console asks for a login", self.con.buf[-300:])

    def type_login(self, password: str) -> None:
        self.con.type_line(USER)
        self.expect(CONSOLE_ASKS, "the console asks for a password")
        self.con.type_bytes(password.encode() + b"\r")

    def console_login(self) -> None:
        self.type_login(PASSWORD)
        out = self.con.until_logged_in(self.timeout)
        check(out is not None, f"{USER} logs in on the console with the password", self.con.buf[-300:])

    def console_run(self, command: str) -> bytes:
        self.con.type_line(command)
        return self.expect(PROMPT, f"`{command}` ends")

    def console_logout(self) -> None:
        self.con.type_line("exit")
        self.expect(LOGIN_PROMPT, "the console asks for a login again after the logout")

    def key_logs_in(self, when: str) -> None:
        status, said = self.login.run("pwd")
        check(status == 0 and said.strip() == f"/home/{USER}", f"the launch key logs in {when}", said)

    def key_reads_the_keepsake(self, what: str) -> None:
        status, said = self.login.run("cat keepsake")
        check(status == 0 and said.strip() == KEEPSAKE, what, said)

    def never_keyed(self) -> None:
        check(HOME_KEY not in self.con.seen, "the kernel holds no key for the home")
        check(PASSWORD.encode() not in self.con.seen, "the password is not on the console")


def set_boot(boot: Boot) -> None:
    login = boot.login
    boot.up()
    boot.type_login("indium")
    boot.expect(REFUSAL, "nobody can log in on the console yet")
    boot.expect(LOGIN_PROMPT, "and it asks again")

    twice = f"{PASSWORD}\n{PASSWORD}\n"
    status, said = login.run("first-password", twice)
    check(status == 1 and SET_IT in said, "first-password without sudo sets nothing", said)
    status, said = login.run(SET_IT, twice, forward=False)
    check(status == 1 and "refused: no-agent" in said, "nor does a login with no agent", said)
    status, said = login.run(f"{SET_IT} harland", twice)
    check(status == 1 and "only your own account" in said, "another account is refused", said)

    status, out = login.at_a_terminal(SET_IT, [PASSWORD.encode()] * 2)
    check(status == 0 and b"recovery code: " in out, "the launch key gives the account a password", out)
    check(f"the first password of {USER}".encode() in out, "which says whose it is")
    check(PASSWORD.encode() not in out, "and the terminal does not show it")

    status, said = login.run(SET_IT, twice)
    check(status == 1 and "refused: password-known" in said, "a second first password is refused", said)

    boot.console_login()
    boot.con.type_line("sudo --service netd -- svc status netd")
    boot.expect(ELEVATE_PROMPT % USER.encode(), "sudo on the console asks for the password")
    boot.con.type_bytes(PASSWORD.encode() + b"\r")
    out = boot.expect(PROMPT, "and runs the command")
    check(b"netd" in out and b"refused" not in out, "once it is right", out)
    boot.console_run(f"echo {KEEPSAKE} > keepsake")
    boot.console_logout()
    boot.key_logs_in("after the console's logout")
    boot.key_reads_the_keepsake("and reads what the console's login wrote")
    time.sleep(COMMIT_WAIT)
    boot.never_keyed()


def again_boot(boot: Boot) -> None:
    boot.up()
    boot.key_logs_in("after the reboot, with nobody on the console")
    boot.key_reads_the_keepsake("and the file the console's login wrote is there")
    status, said = boot.login.run(SET_IT, "other\nother\n")
    check(status == 1 and "refused: password-known" in said, "the password is still known", said)
    boot.console_login()
    boot.console_logout()
    boot.never_keyed()


BOOTS = {"set": set_boot, "again": again_boot}


def main(argv: list[str]) -> int:
    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(prog="console_password_session.py")
    parser.add_argument("boot", choices=sorted(BOOTS))
    parser.add_argument("--log", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    opts = parser.parse_args(argv[:split])
    qemu = argv[split + 1:]
    if not qemu:
        parser.error("no QEMU command after --")

    def drive(con: Console) -> int:
        try:
            with agent_with(opts.key) as env:
                BOOTS[opts.boot](Boot(con, opts.timeout, Login(opts.port, opts.key, env)))
        except (Failed, subprocess.SubprocessError, OSError) as e:
            print(f"FAIL: {e}")
            return 1
        return 0

    return with_console(opts.log, qemu, drive)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
