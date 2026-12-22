#!/usr/bin/env python3
"""Drive the console login (init's mode=login) over a guest's serial console.

    login_session.py LOG TIMEOUT BOOT -- QEMU_ARGV...

QEMU's first serial port is connected to a unix socket this listens on, as
shell_session.py does (its Console types a byte at a time). The session:

  1. `login: ` appears: init started authd and /bin/login.
  2. harland with a wrong password: `Login incorrect`, no sooner than
     authd's refusal delay (REJECT_DELAY_MS, 1 s) after Enter, and the
     prompt comes back.
  3. harland / harland: the kernel holds the account's home key for the
     session's job (`[keys] /home/harland: key held for job J`), login
     reports `login: session job J started`, the session `session: job J
     console`, and rzsh prompts.
  4. `pid`: the shell is the pid the session started
     (`session: shell is pid P`); `cat /sys/proc/P/job` is refused, as the
     session's filesystem view has only /sys/boot of /sys.
  5. The shell has the account's environment: `echo $HOME $USER $LOGNAME
     $SHELL` prints `/home/harland harland harland /bin/rzsh`.
  6. /dev/null: `ls /dev` lists it, `cat /dev/null` prints nothing,
     `echo discarded > /dev/null` is accepted and prints nothing, and a
     second `cat /dev/null` still prints nothing.
  7. The directories above the session's mounts: `ls /`, `ls /home` and
     `ls /sys` list only the names that lead to a mount; another user's
     home, a file of /sys outside /sys/boot and a new file in / are refused.
  8. /home/harland is a dataset on the storage disk. BOOT 1 (the disk was
     blank) makes it as the key arrives and writes ~/keepsake; BOOT 2 opens
     it with the key and reads ~/keepsake back, and the kernel counts the
     boot in /var/boots.
  9. $TMPDIR is /home/harland/.cache/tmp/J, empty in both boots; a file goes
     in it, and /tmp is refused.
 10. `exit`: the job's end wipes the home key (`[keys] job J ended: 1 home
     key(s) wiped of 1 held`) and locks the home, authd reports `authd: session job J ended`,
     and `login: ` comes back.
 11. jimmy / jimmy: the same home key, dataset, file and logout for a second
     account on the same disk. Harland's home reads as locked meanwhile
     (`Permission denied`).
 12. harland again, in the same boot: his file is there, jimmy's home
     reads as locked, and the logout locks his own.

BOOT 3 is a `mode=shell` boot of the same disk: rzsh holds the whole tree
and no one has logged in, so what stops it reading a home is the missing
key alone. Both homes are listed in /home, and both read as locked
(`Permission denied`).

Exit 0 when every step passed, 1 when one failed, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time

from shell_session import Console, PROMPT

LOGIN_PROMPT = b"login: "
PASSWORD_PROMPT = b"password: "
REFUSAL = b"Login incorrect"
# authd's REJECT_DELAY_MS (projects/authd/lib/authd.ritz), in seconds.
REJECT_DELAY = 1.0
STARTED = re.compile(rb"login: session job (\d+) started")
SESSION = re.compile(rb"session: job (\d+) console")
SHELL = re.compile(rb"session: shell is pid (\d+)")
HOME_KEY = re.compile(rb"\[keys\] /home/harland: key held for job (\d+)")
PID = re.compile(rb"PID: (\d+)")
USER = "harland"
PASSWORD = "harland"
SECOND = "jimmy"
LOGIN_ENV = f"/home/{USER} {USER} {USER} /bin/rzsh"
# The names `ls` prints in the directories above the session's mounts
# (projects/authd/lib/view.ritz session_mounts). /share is a mount too, but
# it is not in this image, so it is not listed.
PASSAGES = {
    "/": ["bin/", "dev/", "etc/", "home/", "sys/", "usr/"],
    "/home": [f"{USER}/"],
    "/sys": ["boot/"],
}
# Beside the way to a mount. Another user's home gets the same answer whether
# or not it is there.
REFUSED = {
    "ls /home/root": "ls: cannot access '/home/root'",
    "ls /sys/proc": "ls: cannot access '/sys/proc'",
    "ls /var": "ls: cannot access '/var'",
    "cat /sys/klog": "cat: /sys/klog: Operation not permitted",
    "echo x > /new": "rzsh: cannot create /new",
}
KEEPSAKE = f"/home/{USER}/keepsake"
KEEPSAKE_TEXT = "still-here-after-the-reboot"
DIARY = f"/home/{SECOND}/diary"
DIARY_TEXT = "jimmys-own-words"
SCRATCH_TEXT = "scratch-under-the-users-key"
LOCKED = "Permission denied"
NOT_IN_VIEW = "Operation not permitted"
# What the kernel says when a home's key arrives, by boot.
HOME_OPENED = {1: "its own dataset now", 2: "unlocked"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _tail(out: bytes | None) -> str:
    return (out or b"")[-300:].decode(errors="replace")


def _printed(out: bytes | None) -> list[str] | None:
    """The non-empty lines a command printed, without its echoed command
    line, the prompt that followed or colour escapes; None when the prompt
    never came."""
    if out is None:
        return None
    text = ANSI.sub("", out.decode(errors="replace").replace("\r", ""))
    lines = [ln.strip() for ln in text.split("\n")[1:]]
    if lines and lines[-1].endswith(PROMPT.decode().strip()):
        lines = lines[:-1]
    return [ln for ln in lines if ln]


class Session:
    def __init__(self, con: Console, timeout: float, boot: int):
        self.boot = boot
        self.con = con
        self.timeout = timeout
        self.failed = 0

    def check(self, cond: bool, what: str, got: bytes | None = None) -> bool:
        if cond:
            print(f"PASS: {what}")
        else:
            print(f"FAIL: {what}; got {_tail(got)!r}")
            self.failed += 1
        return cond

    def expect(self, marker: bytes) -> bytes | None:
        return self.con.expect(marker, self.timeout)

    def run_line(self, line: str, ok, what: str) -> None:
        """Type `line` at the shell and check what it printed with `ok`."""
        self.con.type_line(line)
        out = self.expect(PROMPT)
        printed = _printed(out)
        self.check(printed is not None and ok(printed), f"`{line}`: {what}", out)

    def answer(self, name: str, password: str) -> float | None:
        """Type name and password at the prompts; the time the password's
        Enter went out, or None when a prompt did not come."""
        self.con.type_line(name)
        if self.expect(PASSWORD_PROMPT) is None:
            return None
        self.con.type_bytes(password.encode())
        self.con.type_bytes(b"\r")
        return time.monotonic()

    def run(self) -> int:
        out = self.expect(LOGIN_PROMPT)
        if not self.check(out is not None, "`login: ` on the serial console", self.con.buf):
            return 1
        counted = f"Persistent storage (goliath image: boot {self.boot},".encode()
        self.check(counted in out, f"/var/boots on the storage disk counts boot {self.boot}", out)

        sent = self.answer(USER, "wrong-password")
        if not self.check(sent is not None, "login asks for the password", self.con.buf):
            return 1
        out = self.expect(REFUSAL)
        took = time.monotonic() - sent
        if not self.check(out is not None, "a wrong password: `Login incorrect`", self.con.buf):
            return 1
        self.check(took >= REJECT_DELAY,
                   f"the refusal came {took:.2f} s after Enter, no sooner than authd's "
                   f"{REJECT_DELAY:.0f} s delay")
        self.check(b"wrong-password" not in out, "the password is not echoed", out)
        out = self.expect(LOGIN_PROMPT)
        if not self.check(out is not None, "the prompt comes back after a refusal", self.con.buf):
            return 1

        if not self.check(self.answer(USER, PASSWORD) is not None,
                          "login asks for the password again", self.con.buf):
            return 1
        out = self.expect(PROMPT)
        if not self.check(out is not None, f"{USER}/{PASSWORD} logs in to an rzsh prompt",
                          self.con.buf):
            return 1
        started = STARTED.search(out)
        session = SESSION.search(out)
        shell = SHELL.search(out)
        home_key = HOME_KEY.search(out)
        self.check(started is not None, "login reports `login: session job J started`", out)
        self.check(session is not None, "the session reports `session: job J console`", out)
        job = started.group(1) if started else None
        if session is not None and job is not None:
            self.check(session.group(1) == job,
                       f"the session runs in the job login reported ({job.decode()})", out)
        if self.check(home_key is not None,
                      f"the kernel holds /home/{USER}'s key for the session's job", out):
            self.check(job is not None and home_key.group(1) == job,
                       "the key is held for the job login reported", out)

        opened = f"kfs: /home/{USER}: {HOME_OPENED[self.boot]}".encode()
        self.check(opened in out, f"the key opens the home's dataset: `{opened.decode()}`", out)

        self.con.type_line("pid")
        out = self.expect(PROMPT)
        pid = PID.search(out or b"")
        if self.check(pid is not None, "`pid` names the shell's pid", out):
            self.check(shell is not None and shell.group(1) == pid.group(1),
                       "the shell is the session's child (`session: shell is pid P`)", out)
            cat = f"cat /sys/proc/{pid.group(1).decode()}/job"
            self.con.type_line(cat)
            out = self.expect(PROMPT)
            self.check(out is not None and b"Operation not permitted" in out,
                       f"`{cat}`: refused, the session's view has no /sys/proc", out)

        self.run_line("echo $HOME $USER $LOGNAME $SHELL",
                      lambda p: p == [LOGIN_ENV],
                      f"the shell has the account's HOME, USER, LOGNAME and SHELL ({LOGIN_ENV})")
        self.run_line("ls /dev", lambda p: "null" in " ".join(p).split(),
                      "lists null")
        self.run_line("cat /dev/null", lambda p: p == [], "prints nothing")
        self.run_line("echo discarded > /dev/null", lambda p: p == [],
                      "accepted, and prints nothing")
        self.run_line("cat /dev/null", lambda p: p == [],
                      "/dev/null kept nothing of the write")

        for path, names in PASSAGES.items():
            self.run_line(f"ls {path}",
                          lambda p, names=names: sorted(" ".join(p).split()) == names,
                          f"lists exactly {' '.join(names)}")
        for line, refusal in REFUSED.items():
            self.run_line(line, lambda p, refusal=refusal: p == [refusal], "refused")
        if self.boot == 1:
            self.run_line(f"echo {KEEPSAKE_TEXT} > {KEEPSAKE}", lambda p: p == [],
                          "writes a file in the home")
        self.run_line(f"cat {KEEPSAKE}", lambda p: p == [KEEPSAKE_TEXT],
                      "reads the file the first boot wrote")

        self.scratch(USER, job.decode() if job else "?")
        self.log_out(job.decode() if job else "?")
        self.second_user()
        return 1 if self.failed else 0

    def refused(self, path: str, why: str, what: str) -> None:
        self.run_line(f"cat {path}", lambda p: any(why in ln for ln in p), what)

    def scratch(self, user: str, job: str) -> None:
        """The login's TMPDIR: its own, empty, writable; and no /tmp."""
        tmp = f"/home/{user}/.cache/tmp/{job}"
        self.run_line("echo $TMPDIR", lambda p: p == [tmp], "the login's own directory")
        self.run_line(f"ls {tmp}", lambda p: p == [], "empty at login")
        self.run_line(f"echo {SCRATCH_TEXT} > {tmp}/note", lambda p: p == [], "takes a file")
        self.run_line(f"cat {tmp}/note", lambda p: p == [SCRATCH_TEXT], "reads it back")
        self.refused("/tmp", NOT_IN_VIEW, "the shared /tmp is not in the session's view")

    def log_in(self, user: str, opened: str) -> str | None:
        """Log `user` in at the waiting prompt (the password is the name):
        the session's job, or None when no shell came."""
        if not self.check(self.answer(user, user) is not None,
                          f"login asks for {user}'s password", self.con.buf):
            return None
        out = self.expect(PROMPT)
        started = STARTED.search(out or b"")
        if not self.check(started is not None, f"{user} logs in to an rzsh prompt",
                          out or self.con.buf):
            return None
        line = f"kfs: /home/{user}: {opened}"
        self.check(line.encode() in out, f"the key opens {user}'s dataset: `{line}`", out)
        return started.group(1).decode()

    def second_user(self) -> None:
        """Jimmy in and out, then harland again: each reads his own home
        and neither reaches the other's."""
        job = self.log_in(SECOND, HOME_OPENED[self.boot])
        if job is None:
            return
        if self.boot == 1:
            self.run_line(f"echo {DIARY_TEXT} > {DIARY}", lambda p: p == [],
                          "writes a file in his home")
        self.run_line(f"cat {DIARY}", lambda p: p == [DIARY_TEXT], "reads his file")
        self.refused(KEEPSAKE, LOCKED, f"{USER}'s home reads as locked while he is logged out")
        self.scratch(SECOND, job)
        self.log_out(job)
        job = self.log_in(USER, "unlocked")
        if job is None:
            return
        self.run_line(f"cat {KEEPSAKE}", lambda p: p == [KEEPSAKE_TEXT],
                      "reads his file after another user's login")
        self.refused(DIARY, LOCKED, f"{SECOND}'s home reads as locked after his logout")
        self.log_out(job)

    def run_locked(self) -> int:
        """Boot 3: the whole tree, and no key."""
        out = self.expect(PROMPT)
        if not self.check(out is not None, "mode=shell reaches an rzsh prompt", self.con.buf):
            return 1
        self.run_line("ls /home", lambda p: {USER, SECOND} <= set(" ".join(p).replace("/", "").split()),
                      "lists both homes by name")
        for path in (KEEPSAKE, DIARY):
            self.refused(path, LOCKED, "reads as locked with no one logged in")
        for user in (USER, SECOND):
            self.run_line(f"ls /home/{user}", lambda p: p == [f"ls: cannot open directory '/home/{user}'"],
                          "does not list while locked")
        return 1 if self.failed else 0

    def log_out(self, number: str) -> None:
        """`exit`: the key is wiped, the home locks, and the prompt is back."""
        self.con.type_line("exit")
        wiped = f"[keys] job {number} ended: 1 home key(s) wiped of 1 held".encode()
        out = self.expect(wiped)
        self.check(out is not None, f"the logout wipes the home key: `{wiped.decode()}`",
                   self.con.buf)
        out = self.expect(b"kfs: 1 home(s) locked")
        self.check(out is not None, "the home locks with the last session's key", self.con.buf)
        ended = f"authd: session job {number} ended".encode()
        out = self.expect(ended)
        self.check(out is not None, f"`exit` ends the session: `{ended.decode()}`", self.con.buf)
        out = self.expect(LOGIN_PROMPT)
        self.check(out is not None, "`login: ` comes back after the logout", self.con.buf)


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[2] not in ("1", "2", "3") or argv[3] != "--":
        print("usage: login_session.py LOG TIMEOUT BOOT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout, boot, qemu = argv[0], float(argv[1]), int(argv[2]), argv[4:]
    # Under /tmp, as shell_session.py: sun_path holds 107 bytes.
    sock_dir = tempfile.mkdtemp(prefix="rz_login_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={sock_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
            print(f"FAIL: QEMU never connected its serial port {err.strip()}")
            return 1
        with open(log_path, "wb") as log:
            session = Session(Console(conn, log), timeout, boot)
            return session.run_locked() if boot == 3 else session.run()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(sock_path)
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
