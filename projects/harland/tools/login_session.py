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
     (`session: shell is pid P`), and `cat /sys/proc/P/job` is the session's
     job. `ps` lists the processes the login did not start too (OTHERS), and
     dash lists as many processes as `ps`. Listing and reading authd's
     account store, /etc/authd, below the view's read-only /etc, and making
     a file there are refused.
  5. The shell has the account's environment: `echo $HOME $USER $LOGNAME
     $SHELL` prints `/home/harland harland harland /bin/rzsh`.
  6. /dev/null: `ls /dev` lists it, `cat /dev/null` prints nothing,
     `echo discarded > /dev/null` is accepted and prints nothing, and a
     second `cat /dev/null` still prints nothing.
  7. The directories above the session's mounts: `ls /`, `ls /home` and
     `ls /sys` list only the names that lead to a mount; another user's
     home, a file of /sys outside the view and a new file in / are refused.
     /lib and /src, which a build reads, take no new file.
  8. /home/harland is a dataset on the storage disk. BOOT 1 (the disk was
     blank) makes it as the key arrives and writes ~/keepsake; BOOT 2 opens
     it with the key and reads ~/keepsake back, and the kernel counts the
     boot in /var/boots.
  9. BOOT 1: the login builds a package in its home with the image's own
     toolchain, as `rz new` scaffolds it but for a main that imports a
     library of the image's /src/rz it does not declare, and runs it.
 10. `exit`: the job's end wipes the home key (`[keys] job J ended: 1 home
     key(s) wiped of 1 held`) and locks the home, authd reports `authd: session job J ended`,
     and `login: ` comes back.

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
LOGIN_ENV = f"/home/{USER} {USER} {USER} /bin/rzsh"
# authd's account store (projects/authd/lib/store.ritz).
STORE = "/etc/authd"
# The names `ls` prints in the directories above the session's mounts
# (projects/authd/lib/view.ritz session_mounts).
PASSAGES = {
    "/": ["bin/", "dev/", "etc/", "home/", "lib/", "share/", "src/", "sys/", "tmp/", "usr/"],
    "/home": [f"{USER}/"],
    "/sys": ["boot/", "cpu/", "proc/"],
    "/sys/cpu": ["count"],
}
# Beside the way to a mount. Another user's home gets the same answer whether
# or not it is there.
REFUSED = {
    "ls /home/root": "ls: cannot access '/home/root'",
    "ls /var": "ls: cannot access '/var'",
    "cat /sys/klog": "cat: /sys/klog: Operation not permitted",
    "cat /sys/cpu/table": "cat: /sys/cpu/table: Operation not permitted",
    "echo x > /new": "rzsh: cannot create /new",
    "echo x > /lib/new": "rzsh: cannot create /lib/new",
    "echo x > /src/new": "rzsh: cannot create /src/new",
}
# The CPUs test_login_boot.sh gives the machine: how many compiles rz runs at
# once.
CPUS = "4"
# The package the login builds. squeeze is a library of /src/rz that its
# manifest does not declare; the checksum is RFC 1950's Adler-32 of the text.
PACKAGE = "checksum"
PACKAGE_MAIN = (
    "import ritzlib.fmt",
    "import ritzlib.io { println }",
    "import ritzlib.strview { StrView }",
    "import squeeze.adler32 { adler32 }",
    "pub fn main() -> i32",
    '    let text: StrView = "Wikipedia"',
    '    println("{adler32(text.ptr, text.len)}")',
    "    0",
)
PACKAGE_PRINTS = "300286872"
KEEPSAKE = f"/home/{USER}/keepsake"
KEEPSAKE_TEXT = "still-here-after-the-reboot"
HOME_OPENED = {
    1: b"kfs: /home/harland: its own dataset now",
    2: b"kfs: /home/harland: unlocked",
}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Processes of the machine, which the login did not start.
OTHERS = {"init", "resolvd", "authd", "login"}
PS_ROW = re.compile(r"\d+\t\d+\t[A-Z]+\t(\S+)")
# dash redraws every 800 ms (projects/dash/lib/app.ritz REFRESH_MS); it is
# left up for two of them.
DASH_UP_S = 2.0
CLEAR_SCREEN = "\x1b[2J"
CURSOR_TO = re.compile(r"\x1b\[\d+;\d+H")
CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DASH_ROW = re.compile(r" *\d+ ")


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


def dash_rows(out: bytes | None) -> list[str]:
    """The process rows of the last screen dash drew in `out`: those under
    the heading that names COMMAND."""
    screen = (out or b"").decode(errors="replace").split(CLEAR_SCREEN)[-1]
    lines = CONTROL.sub("", CURSOR_TO.sub("\n", screen)).replace("\r", "").split("\n")
    at = next((i for i, line in enumerate(lines) if "COMMAND" in line), len(lines))
    return [line for line in lines[at + 1:] if DASH_ROW.match(line)]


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

    def check_processes(self) -> None:
        """`ps` and dash both list every process, whoever started it."""
        self.con.type_line("ps")
        out = self.expect(PROMPT)
        names = [m.group(1) for line in _printed(out) or [] if (m := PS_ROW.fullmatch(line))]
        self.check(OTHERS <= set(names), f"`ps` lists {', '.join(sorted(OTHERS))}", out)
        self.con.type_line("dash")
        # Read what it draws: a console nobody reads fills up and stops dash.
        drawn = self.con.drain(DASH_UP_S)
        self.con.type_bytes(b"q")
        out = drawn + (self.expect(PROMPT) or b"")
        rows = dash_rows(out)
        self.check(len(rows) == len(names) > 0,
                   f"dash lists the {len(names)} processes `ps` does (it lists {len(rows)})", out)

    def build_package(self) -> None:
        """Scaffold PACKAGE in the home, build it with the image's toolchain
        and run it."""
        source = f"{PACKAGE}/src/main.ritz"
        program = f"{PACKAGE}/build/debug/{PACKAGE}"
        self.run_line(f"cd /home/{USER}", lambda p: p == [], "enters the home")
        self.run_line(f"rz new {PACKAGE}",
                      lambda p: any(f"Created {PACKAGE} (bin)" in line for line in p),
                      "scaffolds a package")
        for i, text in enumerate(PACKAGE_MAIN):
            self.run_line(f"echo '{text}' {'>>' if i else '>'} {source}",
                          lambda p: p == [], "writes the program")
        self.run_line(f"rz build {PACKAGE}",
                      lambda p: any("✓" in line and program in line for line in p),
                      f"builds {program}")
        self.run_line("echo $?", lambda p: p == ["0"], "rz build exits 0")
        self.run_line(program, lambda p: p == [PACKAGE_PRINTS],
                      f"the program runs and prints {PACKAGE_PRINTS}")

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

        opened = HOME_OPENED[self.boot]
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
            self.check(job is not None and _printed(out) == [job.decode()],
                       f"`{cat}`: the session's job", out)
        self.check_processes()

        self.run_line(f"ls {STORE}", lambda p: p == [f"ls: cannot access '{STORE}'"],
                      "refused, the account store is no session's to list")
        self.run_line(f"cat {STORE}/accounts",
                      lambda p: p == [f"cat: {STORE}/accounts: Operation not permitted"],
                      "refused, nor to read")
        self.run_line(f"echo forged > {STORE}/accounts.new",
                      lambda p: p == [f"rzsh: cannot create {STORE}/accounts.new"],
                      "refused, a session makes no file there")
        self.run_line("cat /etc/sshd/sshd.toml", lambda p: 'name = "sshd"' in p,
                      "the rest of /etc is readable")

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
        self.run_line("cat /sys/cpu/count", lambda p: p == [CPUS], "the machine's CPUs")
        if self.boot == 1:
            self.run_line(f"echo {KEEPSAKE_TEXT} > {KEEPSAKE}", lambda p: p == [],
                          "writes a file in the home")
            self.build_package()
        self.run_line(f"cat {KEEPSAKE}", lambda p: p == [KEEPSAKE_TEXT],
                      "reads the file the first boot wrote")

        self.con.type_line("exit")
        number = job.decode() if job else "?"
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
        return 1 if self.failed else 0


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[2] not in ("1", "2") or argv[3] != "--":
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
            return Session(Console(conn, log), timeout, boot).run()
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
