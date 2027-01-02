#!/usr/bin/env python3
"""Drive the console login (init's mode=login) over a guest's serial console.

    login_session.py LOG TIMEOUT BOOT [--user NAME --password PASSWORD]
                     [--home new|kept] [--node NAME] [--second NAME]
                     [--homeless NAME] [--swap] -- QEMU_ARGV...
    login_session.py LOG TIMEOUT BOOT --locked NAME... -- QEMU_ARGV...
    login_session.py LOG TIMEOUT BOOT --stall DRIVE [--stall-at password|key]
                     -- QEMU_ARGV...
    login_session.py LOG TIMEOUT BOOT --starve -- QEMU_ARGV...

QEMU's first serial port is connected to a unix socket this listens on, as
shell_session.py does (its Console types a line at once). The session:

  1. `login: ` appears: init started svcd, which runs authd, and /bin/login.
  2. The user (harland, unless --user) with a wrong password: `Login incorrect`, no sooner than
     authd's refusal delay (REJECT_DELAY_MS, 1 s) after Enter, and the
     prompt comes back.
  3. The right password (harland): the kernel holds the account's home key for the
     session's job (`[keys] /home/USER: key held for job J`), login
     reports `login: session job J started`, the session `session: job J
     console`, and rzsh prompts, in the home: `pwd`, the first command,
     prints /home/USER.
  4. `pid`: the shell is the pid the session started
     (`session: shell is pid P`), and `cat /sys/proc/P/job` is the session's
     job. `strace -p P` attaches to the shell until Ctrl-C, and `strace -p 1` is
     refused: init is outside the session's job. `ps` lists the processes the
     login did not start too (OTHERS), and dash lists as many processes as
     `ps` and draws the machine's CPU, memory and network counters and each
     process's CPU and network use. Listing and reading authd's account
     store, /etc/authd, below the view's read-only /etc, and making a file
     there are refused.
  5. The shell has the account's environment: `echo $HOME $USER $LOGNAME
     $SHELL` prints `/home/USER USER USER /bin/rzsh`.
  6. /dev/null: `ls /dev` lists it, `cat /dev/null` prints nothing,
     `echo discarded > /dev/null` is accepted and prints nothing, and a
     second `cat /dev/null` still prints nothing. `phrase`, which reaches
     authd by a capability the session was lent and the shell inherits,
     refuses a wrong password and changes the account's phrase with the right
     one.
  7. The session reads the record of its owner, the one in OWNERS, and can
     write neither it nor another. The directories above the session's
     mounts: `ls` of `/`, /home, /sys, /sys/net, /run, /run/authd, OWNERS and
     /var lists only the names that lead to a mount;
     another user's home, a file of /sys outside the view, /var/lib, where
     the account store is saved, and a new file in / are refused. /lib and
     /src, which a build reads, take no new file, and the /sys files in the
     view no write. The network is the session's too: the gateway answers
     its ping.
  8. With --node, `uname -n` prints that name and the RAM override,
     /run/etc/hostname, is not there: what an earlier boot left in /var/etc
     is read through the session's view, and what it left in /run/etc is
     gone.
  9. The home is a dataset on the storage disk, which counts BOOT boots in
     /var/boots. With `--home new` (the default) it is made as the key
     arrives, and the session writes ~/keepsake; with `--home kept` the key
     opens it. Either way ~/keepsake then reads back.
 10. BOOT 1: the login builds a package in its home with the image's own
     toolchain, as `rz new` scaffolds it but for a main that imports a
     library of the image's /src/rz it does not declare, and runs it. Then
     it copies a workspace of /src/rz (WORKSPACE) into the home, adds
     WORKSPACE_PROGRAM's package from /src/rz to it and builds it there,
     through the object store the package's build filled.
 11. BOOT 1: `cp -r` of two big directories of /src/rz into the home, and one
     `rm -rf` removes them.
 12. $TMPDIR is /home/USER/.cache/tmp/J: empty at login, it takes a file,
     and the machine's /tmp is not in the session's view.
 13. `exit`, with a `sleep` left running in the background: the job's end
     gives up its home key, the end of the job svcd holds for the account's
     services, of which none runs, wipes it (`[keys] job S ended: 1 home
     key(s) wiped of 1 held`) and locks the home, authd reports `authd: session job J ended`,
     and `login: ` comes back. A job ends only once every process in it has
     exited, so the key going says the leftover went with the session.
 14. With --second, the account NAME (password NAME) logs in on the same
     disk: its own home key and dataset (made or kept as --home says), its
     ~/diary, its TMPDIR and its logout, while USER's home reads as locked
     (`Permission denied`). Then USER logs in again: ~/keepsake is there,
     NAME's home reads as locked, and the logout locks USER's own.
 15. With --homeless, the account NAME (password NAME), whose home its session
     cannot enter, logs in all the same: the session says why and that it
     starts in /, `pwd` prints `/`, and `exit` brings `login: ` back.

 16. With --swap, USER logs in and authd is swapped for a build signed as
     authd's: the same shell goes on, the home stays open, and the new authd
     says it took up the one session, and with --elevate asks its user for an
     elevation; the logout wipes the key and locks the
     home, and it serves the next login. A build that never says it is ready
     is aborted and authd runs on; a rollback brings the first build back,
     which ends that session and serves one more.

With --locked the boot is a `mode=shell` one: rzsh holds the whole tree and
no one has logged in, so what stops it reading a home is the missing key
alone. Each NAME's home is listed in /home, and its ~/keepsake or ~/diary
reads as locked and the home does not list.

With --stall, USER logs in twice, each time while the storage disk, QEMU's
DRIVE, answers nothing: the first login makes the home's dataset (with
--home kept, opens it) and the second opens it, so each waits on the disk.
The disk is let go STALL_HOLD_S after the kernel says a request has waited
DISK_WAITS's 2 s, which is past the 3 s of unanswered Pings svcd calls a hang.
Both logins get their shell, and svcd never says authd hung. With --stall-at
key the disk stalls later, once the kernel holds the home's key for the session
and before it holds it for the account's services. Something in the guest has
to be writing to the disk, or nothing waits. An authd that svcd ended fails the
login, whatever the console shows of svcd's log.

With --starve, a wrong password is timed at full speed, and then the machine
gets so little of the host's CPU that the same refusal's one Argon2id hash
takes STARVED_HASH_S, past the 3 s of unanswered Pings svcd calls a hang. So
starved, it refuses a wrong password and logs USER in, and svcd never says
authd hung. A hash that still takes under STARVED_HASH_MIN_S, as when the
host was busier at the timing, proves nothing: the refusal is asked for again
with half the CPU or less, STARVE_TRIES times in all.

Exit 0 when every step passed, 1 when one failed, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable

from fbcon_screen import Qmp
from shell_session import Console, LOGGED_IN, PROMPT, is_prompt_line

LOGIN_PROMPT = b"login: "
PASSWORD_PROMPT = b"password: "
PHRASE_PROMPT = b"new phrase: "
PHRASE_REFUSED = b"phrase: wrong password"
PHRASE_CHANGED = b"phrase: changed; trusted prompts show it from your next login"
# init waits for the lease of svcd's netd before it lets anyone log in, and
# says so when that runs out. netd's and resolvd's own lines go to their logs.
NO_NETWORK = re.compile(rb"\[init\] svcd's netd (?:has no lease|did not take the NIC)")
REFUSAL = b"Login incorrect"
# authd's REJECT_DELAY_MS (projects/authd/lib/authd.ritz), in seconds.
REJECT_DELAY = 1.0
SESSION = re.compile(rb"session: job (\d+) console")
SHELL = re.compile(rb"session: shell is pid (\d+)")
NO_HOME = re.compile(rb"session: cannot enter (\S+): [^;\r\n]+; starting in /\r?\n")
PID = re.compile(rb"PID: (\d+)")
# Where the image ships authd's accounts (projects/authd/lib/store.ritz).
STORE = "/etc/authd"
# Where a session finds the record of its owner, in a directory named by the
# account's id (projects/authd/lib/session_owner.ritz).
OWNERS = "/run/authd/owners"
OWNER_DIR = re.compile(r"(\d+)/")
# Beside the way to a mount. Another user's home gets the same answer whether
# or not it is there.
REFUSED = {
    "ls /home/root": "ls: cannot access '/home/root'",
    "ls /var/lib": "ls: cannot access '/var/lib'",
    "cat /sys/klog": "cat: /sys/klog: Operation not permitted",
    "cat /sys/net/arp": "cat: /sys/net/arp: Operation not permitted",
    "ls /sys/net/eth0": "ls: cannot access '/sys/net/eth0'",
    "echo x > /new": "rzsh: cannot create /new",
    f"echo x > {OWNERS}/new": f"rzsh: cannot create {OWNERS}/new",
    "echo x > /lib/new": "rzsh: cannot create /lib/new",
    "echo x > /src/new": "rzsh: cannot create /src/new",
    "echo x > /sys/cpu/table": "rzsh: cannot create /sys/cpu/table",
    "echo x > /sys/mem/free_bytes": "rzsh: cannot create /sys/mem/free_bytes",
    "echo x > /sys/net/links": "rzsh: cannot create /sys/net/links",
}
# The CPUs test_login_boot.sh gives the machine: how many compiles rz runs at
# once.
CPUS = "4"
# The host that answers a ping on QEMU's user network.
GATEWAY = "10.0.2.2"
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
# The workspace of /src/rz the login copies, five files, and the program it
# then builds in the copy. The program declares no dependency on
# /share/ritzlib, so its import search path is not the one `rz new` gives
# PACKAGE, though both link ritzlib.
WORKSPACE = "projects/rz/testdata/fixtures/harland-workspace"
WORKSPACE_PROGRAM = "rzsh"
# Directories of /src/rz with hundreds of files each, more than one getdents64
# call lists. The second is copied into the copy of the first.
BIG_TREES = ("projects/ritz/ritz0/tests", "projects/z8/test/js")
KEEPSAKE_TEXT = "still-here-after-the-reboot"
# What --second writes in its home, and every login in its TMPDIR.
DIARY_TEXT = "jimmys-own-words"
SCRATCH_TEXT = "scratch-under-the-users-key"
# A process the first user's session leaves running at its logout: far
# longer than the boot, so only the session's end can stop it.
LEFTOVER = "sleep 3600 &"
# What rzsh says as it puts a command in the background: its job and pid.
BACKGROUNDED = re.compile(r"\[\d+\] \d+")
# A path in a home whose key is not held, and one outside the session's view.
LOCKED = "Permission denied"
NOT_IN_VIEW = "Operation not permitted"
# authd_swap_check's steps: the sleep that asks for each, and what the console
# must and must not say of it. A swap or a rollback's authd takes up the one
# session that runs; an aborted one never starts to.
TOOK_UP = r"authd: took up the kept run state: 1 sessions, 0 dropped, 0 watched"
SWAPPED = r"passed: (swap|rollback) of authd .*pid \d+ has the names, pid \d+ "
SWAP_STEPS = {
    "swap": (7001, [SWAPPED, r"authd: drained", TOOK_UP], []),
    "unhealthy": (7002, [r"the unhealthy build stands by", r"aborted: the new build"],
                  [SWAPPED, r"authd: drained", TOOK_UP, r"FAIL"]),
    "rollback": (7003, [SWAPPED, r"authd: drained", TOOK_UP], []),
}
# What the console says as init starts a killed svcd again, in order, and the
# next authd finds the session.
CRASHED = re.compile(rb"\[init\] svcd exited .*\[init\] restarting svcd in \d+ ms"
                     rb".*\[init\] svcd started .*" + TOOK_UP.encode(), re.DOTALL)
SVCD_CRASH_S = 7004
# The last job that held a home's key has ended.
WIPED = re.compile(rb"\[keys\] job \d+ ended: 1 home key\(s\) wiped of 1 held")
# What authd shows while an elevation waits for its password, and what the
# user types besides: an answer to refuse it, and the end of `cat`'s input.
ELEVATE_PROMPT = b"password for %s (Ctrl-C refuses): "
CTRL_C = b"\x03"
CTRL_D = b"\x04"
# How long authd asks for nothing after a refused prompt (projects/authd/
# lib/elevate.ritz BACKOFF_MS), and a second over.
ELEVATE_REST_S = 6.0
# The service program elevate_probe runs, as `ps` names it.
PROBE_PROGRAM = "order_probe"
# What svc prints once svcd has stopped a service.
STOPPED = b"stopped %s"
# Typed at a `cat` once the prompt is gone: that it does read the console.
AFTER_PROMPT = "typed-after-the-prompt"
# What the kernel says as a home's key arrives: the home made, or opened.
MADE = "its own dataset now"
OPENED = "unlocked"
# What the kernel says of a disk request that waits, and how long --stall
# holds the disk after it.
DISK_WAITS = b"request still pending after 2 s"
# What it says once it holds a home's key for a job.
KEY_HELD = b": key held for job "
STALL_HOLD_S = 3.0
LOGIN_FAILED = b"login: authd could not complete the request"
# Bytes a second: one request, then nothing for minutes.
STALLED_BPS = 1
MOVED_MS = re.compile(rb"its own dataset now, \d+ files moved in, (\d+) ms")
# How long --starve makes one password hash take, and the least that proves
# anything: svcd calls 3 s of unanswered Pings a hang.
STARVED_HASH_S = 6.0
STARVED_HASH_MIN_S = 4.0
# With the refusal at full speed, fewer than the 5 in a row that lock a name
# out (projects/authd/lib/throttle.ritz MAX_FAILURES).
STARVE_TRIES = 3
# The starved machine runs for a part of each period and is stopped the rest.
STARVE_PERIOD_S = 0.1
# What svcd says as it ends a service that answers no Ping.
HUNG = b"[svcd] authd hung"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# The kernel's note that the disk under the guest is slow (virtio/blk.ritz).
# It goes on waiting; a request that never completes logs another line.
DISK_SLOW = re.compile(r"(?:\[ *\d+\.\d+\] )?\[virtio-blk\] device \d+: request still pending after \d+ s")
# Processes of the machine, which the login did not start.
OTHERS = {"init", "resolvd", "svcd", "authd", "login"}
PS_ROW = re.compile(r"\d+\t\d+\t[A-Z]+\t(\S+)")
# dash redraws every 800 ms (projects/dash/lib/app.ritz REFRESH_MS); it is
# read two of them at a time, until its figures are drawn or DASH_READS reads
# have not shown them. Its first screen has no rates.
DASH_UP_S = 2.0
DASH_READS = 5
CLEAR_SCREEN = "\x1b[2J"
CURSOR_TO = re.compile(r"\x1b\[\d+;\d+H")
CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DASH_ROW = re.compile(r" *\d+ ")
# The footer of a process table the screen cuts.
DASH_COUNT = re.compile(r"\d+ of (\d+) processes")
# What dash draws of each counter file once it reads it, anywhere on the
# screen, and in a process's cell under a heading.
DASH_FIGURES = {
    "the CPU gauges": re.compile(r"cpu\d+\S* +\[.*\] +\d+\.\d%"),
    "memory": re.compile(r"mem \d+/[1-9]\d* MB"),
    "the interface's traffic": re.compile(r"\brx \S+/s \d+pk/s total "),
}
DASH_CELLS = {
    "CPU": re.compile(r"\d+%"),
    "NET GB/s": re.compile(r"[\d.<]+/[\d.<]+"),
}


def passages(user: str, saved_config: bool) -> dict[str, list[str]]:
    """The names `ls` prints in the directories above the session's mounts
    (projects/authd/lib/view.ritz session_mounts). A mount that is not there
    is not listed: /run/etc, which no login boot makes, and /var/etc unless
    an earlier boot saved it."""
    return {
        "/": ["bin/", "dev/", "etc/", "home/", "lib/", "run/", "share/", "src/", "sys/",
              "var/"],
        "/home": [f"{user}/"],
        "/sys": ["boot/", "cpu/", "mem/", "net/", "pool/", "proc/", "vm/"],
        "/sys/net": ["links", "procs"],
        "/run": ["authd/"],
        "/run/authd": ["owners/"],
        "/var": ["etc/"] if saved_config else [],
    }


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
    if lines and is_prompt_line(lines[-1]):
        lines = lines[:-1]
    # The kernel shares the console, and notes a slow disk in the middle of a
    # command; so does svcd in a boot that has its log there.
    return [ln for ln in lines
            if ln and not ln.startswith("[svcd] ") and not DISK_SLOW.fullmatch(ln)]


def dash_screen(out: bytes | None) -> list[str]:
    """The lines of the last screen dash drew in `out`."""
    screen = (out or b"").decode(errors="replace").split(CLEAR_SCREEN)[-1]
    return CONTROL.sub("", CURSOR_TO.sub("\n", screen)).replace("\r", "").split("\n")


def dash_table(lines: list[str]) -> tuple[str, list[str]]:
    """The heading that names COMMAND and the process rows under it."""
    at = next((i for i, line in enumerate(lines) if "COMMAND" in line), None)
    if at is None:
        return "", []
    return lines[at], [line for line in lines[at + 1:] if DASH_ROW.match(line)]


def dash_count(lines: list[str]) -> int:
    """How many processes dash lists: the footer's count when the screen
    cuts the table, else its rows."""
    cut = next((m for line in lines if (m := DASH_COUNT.search(line))), None)
    return int(cut.group(1)) if cut else len(dash_table(lines)[1])


def dash_missing(lines: list[str]) -> list[str]:
    """What the screen does not show a figure for: anything it calls
    unavailable, each of DASH_FIGURES, and each of DASH_CELLS' columns with
    no figure in any row. A cell is right-aligned under its heading."""
    missing = [line.strip() for line in lines if "unavailable" in line]
    missing += [what for what, figure in DASH_FIGURES.items()
                if not any(figure.search(line) for line in lines)]
    heading, rows = dash_table(lines)
    for column, figure in DASH_CELLS.items():
        end = heading.find(column) + len(column)
        cells = [(row[:end].split() or [""])[-1] for row in rows]
        if column not in heading or not any(figure.fullmatch(cell) for cell in cells):
            missing.append(f"a process's {column}")
    return missing


class Session:
    def __init__(self, con: Console, timeout: float, boot: int, user: str, password: str,
                 home: str, node: str | None, second: str | None, homeless: str | None,
                 swap: bool = False, elevate: str | None = None):
        self.swap = swap
        self.boot = boot
        self.keepsake = f"/home/{user}/keepsake"
        self.new_home = home == "new"
        self.con = con
        self.user = user
        self.password = password
        self.node = node
        self.second = second
        self.homeless = homeless
        self.elevate = elevate
        self.home_key = re.compile(
            rb"\[keys\] /home/%s: key held for job (\d+)" % re.escape(user.encode()))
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

    def check_phrase(self, password: str, want: bytes, what: str) -> None:
        """`phrase` at the shell, answered with `password`, prints `want`."""
        self.con.type_line("phrase")
        out = self.expect(PASSWORD_PROMPT)
        if out is not None:
            self.con.type_bytes(password.encode() + b"\r")
            out = self.expect(PHRASE_PROMPT)
        if not self.check(out is not None, "`phrase` asks for the password, then the phrase", self.con.buf):
            return
        self.check(password.encode() not in out, "`phrase` does not echo the password", out)
        self.con.type_bytes(b"green door by the sea\r")
        out = self.expect(PROMPT)
        self.check(out is not None and want in out, what, out)

    def check_owner(self) -> None:
        """The session sees one owner record, its user's, and cannot write it."""
        self.con.type_line(f"ls {OWNERS}")
        out = self.expect(PROMPT)
        listed = _printed(out) or []
        own = OWNER_DIR.fullmatch(listed[0]) if len(listed) == 1 else None
        if not self.check(own is not None, f"`ls {OWNERS}`: one account's record", out):
            return
        record = f"{OWNERS}/{own.group(1)}/owner"
        self.run_line(f"cat {record}",
                      lambda p: len(p) == 1 and p[0].split()[:2] == [own.group(1), self.user]
                      and p[0].endswith(f"/home/{self.user}"), "names the session's account")
        self.run_line(f"echo forged > {record}",
                      lambda p: p == [f"rzsh: cannot create {record}"], "refused")

    def check_processes(self) -> None:
        """`ps` and dash both list every process, whoever started it, and
        dash has a figure for every counter it draws."""
        self.con.type_line("ps")
        out = self.expect(PROMPT)
        names = [m.group(1) for line in _printed(out) or [] if (m := PS_ROW.fullmatch(line))]
        self.check(OTHERS <= set(names), f"`ps` lists {', '.join(sorted(OTHERS))}", out)
        self.con.type_line("dash")
        # Read what it draws: a console nobody reads fills up and stops dash.
        drawn = b""
        for _ in range(DASH_READS):
            drawn += self.con.drain(DASH_UP_S)
            if not dash_missing(dash_screen(drawn)):
                break
        self.con.type_bytes(b"q")
        out = drawn + (self.expect(PROMPT) or b"")
        lines = dash_screen(out)
        listed = dash_count(lines)
        self.check(listed == len(names) > 0,
                   f"dash lists the {len(names)} processes `ps` does (it lists {listed})", out)
        missing = dash_missing(lines)
        self.check(not missing,
                   "dash shows CPU, memory, traffic, and processes' CPU and network use"
                   + (f" (missing: {', '.join(missing)})" if missing else ""), out)

    def build_package(self) -> None:
        """Scaffold PACKAGE in the home, build it with the image's toolchain
        and run it. The shell is still in the home it started in."""
        source = f"{PACKAGE}/src/main.ritz"
        program = f"{PACKAGE}/build/debug/{PACKAGE}"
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

    def remove_big_tree(self) -> None:
        """`rm -rf` removes files as it lists them; the first try empties
        BIG_TREES' copy."""
        for tree in BIG_TREES:
            self.run_line(f"cp -r /src/rz/{tree} many", lambda p: p == [],
                          "copies a big directory into the home")
        self.run_line("rm -rf many", lambda p: p == [], "removes it at the first try")
        self.run_line("echo $?", lambda p: p == ["0"], "rm exits 0")
        self.run_line("ls many", lambda p: p == ["ls: cannot access 'many'"], "it is gone")

    def check_homeless(self, name: str) -> None:
        """An account whose home can't be entered still gets a prompt, in /."""
        if not self.check(self.answer(name, name) is not None,
                          f"login asks for {name}'s password", self.con.buf):
            return
        out = self.until_logged_in()
        if not self.check(out is not None, f"{name}, whose home can't be entered, gets a prompt",
                          self.con.buf):
            return
        self.check(NO_HOME.search(out) is not None,
                   "the session says it cannot enter the home and starts in /", out)
        self.run_line("pwd", lambda p: p == ["/"], "the shell starts in /")
        self.con.type_line("exit")
        self.check(self.expect(LOGIN_PROMPT) is not None, f"`login: ` comes back after {name}",
                   self.con.buf)

    def build_in_a_workspace_copy(self) -> None:
        """Copy WORKSPACE into the home, add WORKSPACE_PROGRAM's package and
        build it there, on the object store build_package filled."""
        self.run_line(f"cp -r /src/rz/{WORKSPACE} ws", lambda p: p == [], "copies a workspace")
        self.run_line(f"cp -r /src/rz/projects/{WORKSPACE_PROGRAM} ws/projects",
                      lambda p: p == [], "adds a package to it")
        self.run_line(f"cd /home/{self.user}/ws", lambda p: p == [], "enters the copy")
        self.run_line(f"rz build {WORKSPACE_PROGRAM}",
                      lambda p: any("✓" in line and WORKSPACE_PROGRAM in line for line in p),
                      f"builds {WORKSPACE_PROGRAM} in the copy")
        self.run_line("echo $?", lambda p: p == ["0"], "rz build exits 0")
        self.run_line(f"cd /home/{self.user}", lambda p: p == [], "leaves the copy")

    def run(self) -> int:
        out = self.expect(LOGIN_PROMPT)
        if not self.check(out is not None, "`login: ` on the serial console", self.con.buf):
            return 1
        counted = f"Persistent storage (goliath image: boot {self.boot},".encode()
        self.check(counted in out, f"/var/boots on the storage disk counts boot {self.boot}", out)
        self.check(NO_NETWORK.search(self.con.seen) is None, "netd has a lease", self.con.seen)

        sent = self.answer(self.user, "wrong-password")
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

        if not self.check(self.answer(self.user, self.password) is not None,
                          "login asks for the password again", self.con.buf):
            return 1
        out = self.until_logged_in()
        if not self.check(out is not None, f"{self.user}/{self.password} logs in to an rzsh prompt",
                          self.con.buf):
            return 1
        self.check(NO_HOME.search(out) is None, "the session enters the home", out)
        self.run_line("pwd", lambda p: p == [f"/home/{self.user}"],
                      "the first command runs in the home")
        started = LOGGED_IN.search(out)
        session = SESSION.search(out)
        shell = SHELL.search(out)
        home_key = self.home_key.search(out)
        self.check(started is not None, "login reports `login: session job J started`", out)
        self.check(session is not None, "the session reports `session: job J console`", out)
        self.check(shell is not None, "the session names its shell (`session: shell is pid P`) "
                   "before the shell's first prompt", out)
        job = started.group(1) if started else None
        if session is not None and job is not None:
            self.check(session.group(1) == job,
                       f"the session runs in the job login reported ({job.decode()})", out)
        if self.check(home_key is not None,
                      f"the kernel holds /home/{self.user}'s key for the session's job", out):
            self.check(job is not None and home_key.group(1) == job,
                       "the key is held for the job login reported", out)

        state = "its own dataset now" if self.new_home else "unlocked"
        opened = f"kfs: /home/{self.user}: {state}".encode()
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
            own = pid.group(1).decode()
            self.con.type_line(f"strace -p {own}")
            time.sleep(1.0)               # strace is now asleep in its read
            self.con.type_bytes(b"\x03")
            out = self.expect(PROMPT)
            self.check(out is not None and b"^C" in out and b"strace:" not in out,
                       f"`strace -p {own}`: attaches to a process in the session's job, "
                       f"until Ctrl-C", out)
        self.run_line("strace -p 1",
                      lambda p: p == ["strace: Operation not permitted"],
                      "refused, init is outside the session's job")
        self.check_processes()

        self.run_line(f"ls {STORE}", lambda p: p == [f"ls: cannot access '{STORE}'"],
                      "refused, the account store is no session's to list")
        self.run_line(f"cat {STORE}/accounts",
                      lambda p: p == [f"cat: {STORE}/accounts: Operation not permitted"],
                      "refused, nor to read")
        self.run_line(f"echo forged > {STORE}/accounts.new",
                      lambda p: p == [f"rzsh: cannot create {STORE}/accounts.new"],
                      "refused, a session makes no file there")
        self.run_line("cat /etc/services/authd.toml", lambda p: 'name = "authd"' in p,
                      "the rest of /etc is readable")

        env = f"/home/{self.user} {self.user} {self.user} /bin/rzsh"
        self.run_line("echo $HOME $USER $LOGNAME $SHELL",
                      lambda p: p == [env],
                      f"the shell has the account's HOME, USER, LOGNAME and SHELL ({env})")
        self.run_line("ls /dev", lambda p: "null" in " ".join(p).split(),
                      "lists null")
        self.run_line("cat /dev/null", lambda p: p == [], "prints nothing")
        self.run_line("echo discarded > /dev/null", lambda p: p == [],
                      "accepted, and prints nothing")
        self.run_line("cat /dev/null", lambda p: p == [],
                      "/dev/null kept nothing of the write")
        self.check_phrase("wrong-password", PHRASE_REFUSED, "`phrase` refuses a wrong password")
        self.check_phrase(self.password, PHRASE_CHANGED, "`phrase` changes the phrase with the right one")
        if self.node is not None:
            self.run_line("uname -n", lambda p: p == [self.node],
                          f"the /var/etc/hostname override outlived the reboot ({self.node})")
            self.run_line("cat /run/etc/hostname",
                          lambda p: "No such file" in " ".join(p),
                          "the /run/etc override did not")

        self.check_owner()
        for path, names in passages(self.user, self.node is not None).items():
            self.run_line(f"ls {path}",
                          lambda p, names=names: sorted(" ".join(p).split()) == names,
                          f"lists exactly {' '.join(names) or 'nothing'}")
        for line, refusal in REFUSED.items():
            self.run_line(line, lambda p, refusal=refusal: p == [refusal], "refused")
        self.run_line("cat /sys/cpu/count", lambda p: p == [CPUS], "the machine's CPUs")
        self.run_line(f"ping -c 1 {GATEWAY}",
                      lambda p: any(f" bytes from {GATEWAY}:" in line for line in p),
                      "a session may use the network")
        if self.new_home:
            self.run_line(f"echo {KEEPSAKE_TEXT} > {self.keepsake}", lambda p: p == [],
                          "writes a file in the home")
        if self.boot == 1:
            self.build_package()
            self.build_in_a_workspace_copy()
            self.remove_big_tree()
        self.run_line(f"cat {self.keepsake}", lambda p: p == [KEEPSAKE_TEXT],
                      "reads the file the home's first login wrote")
        number = job.decode() if job else "?"
        self.scratch(self.user, number)
        if self.elevate is not None:
            self.check_elevation(self.elevate)
        self.run_line(LEFTOVER, lambda p: len(p) == 1 and BACKGROUNDED.fullmatch(p[0]) is not None,
                      "a process left running at the logout")
        back = self.log_out(number)
        if back and self.second is not None:
            back = self.second_user(self.second)
        if back and self.homeless is not None:
            self.check_homeless(self.homeless)
        if back and self.swap:
            self.swaps()
        return 1 if self.failed else 0

    def refused(self, path: str, why: str, what: str) -> None:
        self.run_line(f"cat {path}", lambda p: any(why in ln for ln in p), what)

    def running(self) -> set[str]:
        self.con.type_line("ps")
        out = self.expect(PROMPT)
        return {m.group(1) for line in _printed(out) or [] if (m := PS_ROW.fullmatch(line))}

    def asks(self, line: str) -> bool:
        """Type `line`, whose `sudo` has authd ask for the password."""
        self.con.type_line(line)
        out = self.expect(ELEVATE_PROMPT % self.user.encode())
        return self.check(out is not None, f"`{line}`: authd asks for the password", self.con.buf)

    def check_elevation(self, service: str) -> None:
        """`sudo` stops the system service `service`, once authd has the
        user's password, and nothing else of the session reads it."""
        stop = f"sudo --service {service} -- svc stop {service}"
        self.check(PROBE_PROGRAM in self.running(), f"{service} runs")
        self.run_line(f"svc stop {service}", lambda p: any("refused" in line for line in p),
                      "a session may not stop a system service")
        if not self.asks(stop):
            return
        self.con.type_bytes(b"not-the-password\r")
        out = self.expect(ELEVATE_PROMPT % self.user.encode())
        self.check(out is not None and b"wrong password" in out,
                   "a wrong password is refused, and authd asks again", out or self.con.buf)
        self.check(b"not-the-password" not in (out or b""), "the password is not echoed", out)
        # authd's log reaches the console by its collector, in its own time.
        logged = b"event=wrong-password" in (out or b"") or self.expect(b"event=wrong-password") is not None
        self.check(logged, "and is logged", self.con.buf)
        self.con.type_bytes(CTRL_C)
        out = self.expect(PROMPT)
        self.check(b"sudo: refused: cancelled" in (out or b""), "Ctrl-C refuses the request", out)
        self.check(PROBE_PROGRAM in self.running(), f"{service} still runs")
        time.sleep(ELEVATE_REST_S)

        if not self.asks(f"sudo --service {service} -- svc stop netd"):
            return
        self.con.type_bytes(self.password.encode() + b"\r")
        out = self.expect(PROMPT)
        self.check(b"no control right on netd" in (out or b""),
                   f"a grant for {service} does not stop netd", out)
        self.check(b"outcome=holder-exited" in (out or b"") or
                   self.expect(b"outcome=holder-exited") is not None,
                   "the grant is revoked once sudo exits", out)

        if not self.asks(f"{stop} & cat > stolen"):
            return
        self.con.type_bytes(self.password.encode() + b"\r")
        out = self.expect(b"outcome=holder-exited")
        self.check(out is not None and STOPPED % service.encode() in out,
                   f"the right password lets svc stop {service}", out or self.con.buf)
        self.check(self.password.encode() + b"\r" not in (out or b""), "it is not echoed", out)
        self.con.type_line(AFTER_PROMPT)
        self.con.type_bytes(CTRL_D)
        self.expect(PROMPT)
        self.run_line("cat stolen", lambda p: p == [AFTER_PROMPT],
                      "a program reading the console got only what followed the prompt")
        self.check(PROBE_PROGRAM not in self.running(), f"{service} is stopped")

    def elevates_after_swap(self, service: str) -> None:
        """The authd swapped in asks a session the last one started, and
        `sudo` starts `service`, which check_elevation stopped."""
        if not self.asks(f"sudo --service {service} -- svc start {service}"):
            return
        self.con.type_bytes(self.password.encode() + b"\r")
        self.expect(b"outcome=holder-exited")
        self.con.drain(0.5)
        self.check(PROBE_PROGRAM in self.running(), f"the authd swapped in has {service} started")

    def scratch(self, user: str, job: str) -> None:
        """The login's TMPDIR: its own, empty, writable; and no /tmp."""
        tmp = f"/home/{user}/.cache/tmp/{job}"
        self.run_line("echo $TMPDIR", lambda p: p == [tmp], "the login's own directory")
        self.run_line(f"ls {tmp}", lambda p: p == [], "empty at login")
        self.run_line(f"echo {SCRATCH_TEXT} > {tmp}/note", lambda p: p == [], "takes a file")
        self.run_line(f"cat {tmp}/note", lambda p: p == [SCRATCH_TEXT], "reads it back")
        self.refused("/tmp", NOT_IN_VIEW, "the shared /tmp is not in the session's view")

    def until_logged_in(self) -> bytes | None:
        return self.con.until_logged_in(self.timeout)

    def log_in(self, user: str, state: str) -> str | None:
        """Log `user` in at the waiting prompt (the password is the name):
        the session's job, or None when no shell came."""
        if not self.check(self.answer(user, user) is not None,
                          f"login asks for {user}'s password", self.con.buf):
            return None
        out = self.until_logged_in()
        started = LOGGED_IN.search(out or b"")
        if not self.check(started is not None, f"{user} logs in to an rzsh prompt",
                          out or self.con.buf):
            return None
        line = f"kfs: /home/{user}: {state}"
        self.check(line.encode() in out, f"the key opens {user}'s dataset: `{line}`", out)
        return started.group(1).decode()

    def second_user(self, name: str) -> bool:
        """`name` in and out, then USER again: each reads his own home and
        neither reaches the other's. True when `login: ` is back."""
        diary = f"/home/{name}/diary"
        job = self.log_in(name, MADE if self.new_home else OPENED)
        if job is None:
            return False
        if self.new_home:
            self.run_line(f"echo {DIARY_TEXT} > {diary}", lambda p: p == [],
                          "writes a file in his home")
        self.run_line(f"cat {diary}", lambda p: p == [DIARY_TEXT], "reads his file")
        self.refused(self.keepsake, LOCKED,
                     f"{self.user}'s home reads as locked while he is logged out")
        self.scratch(name, job)
        if not self.log_out(job):
            return False
        job = self.log_in(self.user, OPENED)
        if job is None:
            return False
        self.run_line(f"cat {self.keepsake}", lambda p: p == [KEEPSAKE_TEXT],
                      "reads his file after another user's login")
        self.refused(diary, LOCKED, f"{name}'s home reads as locked after his logout")
        return self.log_out(job)

    def swaps(self) -> None:
        """authd swapped, with USER logged in, to a build signed as authd;
        to one that never says it is ready; and rolled back (src/
        authd_swap_check.ritz, which each `sleep` typed here sets off). The
        session goes on through each, and a login, a logout and the home key
        work under every authd. Last, svcd itself is killed."""
        job = self.log_in(self.user, OPENED)
        if job is None or not self.swap_step("swap", job):
            return
        if self.elevate is not None:
            self.elevates_after_swap(self.elevate)
        if not self.log_out(job):
            return
        job = self.log_in(self.user, OPENED)
        if job is None or not self.swap_step("unhealthy", job):
            return
        if not self.swap_step("rollback", job) or not self.log_out(job):
            return
        job = self.log_in(self.user, OPENED)
        if job is not None:
            self.svcd_crashes(job)

    def svcd_crashes(self, job: str) -> None:
        """svcd killed with the session of job `job` at its prompt: every
        service ends with it and init starts the next, whose authd has the
        session still. Its logout locks the home, and the next login works."""
        shell = self.shell_pid()
        since = len(self.con.seen)
        self.con.type_line(f"sleep {SVCD_CRASH_S} &")
        out = self.expect(CRASHED)
        said = self.con.seen[since:]
        if not self.check(out is not None, "init starts a killed svcd again, and its authd takes "
                          "the session up", said):
            return
        self.con.drain(0.5)
        self.check(shell is not None and shell == self.shell_pid(),
                   f"the session of job {job} outlives svcd, the same shell", said)
        self.run_line(f"cat {self.keepsake}", lambda p: p == [KEEPSAKE_TEXT],
                      "its home is still open")
        self.con.type_line("exit")
        ended = f"authd: session job {job} ended".encode()
        out, came = self.con.expect_all([WIPED, b"kfs: 1 home(s) locked", ended], self.timeout)
        if self.check(out is not None, f"its logout wipes the key and locks the home: {came}",
                      self.con.buf) and self.expect(LOGIN_PROMPT) is not None:
            again = self.log_in(self.user, OPENED)
            if again is not None:
                self.log_out(again)

    def shell_pid(self) -> bytes | None:
        self.con.type_line("pid")
        found = PID.search(self.expect(PROMPT) or b"")
        return found.group(1) if found else None

    def swap_step(self, step: str, job: str) -> bool:
        """One step of authd_swap_check, with the session of job `job` at its
        prompt: what the console says of it, and that the session goes on."""
        seconds, wanted, unwanted = SWAP_STEPS[step]
        shell = self.shell_pid()
        since = len(self.con.seen)
        self.con.type_line(f"sleep {seconds} &")
        ended = f"[authd_swap_check] {step}: ".encode()
        self.expect(re.compile(re.escape(ended) + rb"(done|FAIL[^\r\n]*)"))
        # What was still on its way, and the shell's prompt among it.
        self.con.drain(0.5)
        said = self.con.seen[since:]
        ok = self.check(ended + b"done" in said, f"{step}: svcd did as it should", said)
        for pattern in wanted:
            found = re.search(pattern.encode(), said)
            ok &= self.check(found is not None, f"{step}: the console says `{pattern}`", said)
        for pattern in unwanted:
            ok &= self.check(re.search(pattern.encode(), said) is None,
                             f"{step}: it never says `{pattern}`", said)
        ok &= self.check(shell is not None and shell == self.shell_pid(),
                         f"{step}: the session of job {job} goes on, the same shell", said)
        self.run_line(f"cat {self.keepsake}", lambda p: p == [KEEPSAKE_TEXT],
                      f"{step}: its home is still open")
        return ok

    def run_locked(self, users: list[str]) -> int:
        """A mode=shell boot: the whole tree, and no key."""
        out = self.expect(PROMPT)
        if not self.check(out is not None, "mode=shell reaches an rzsh prompt", self.con.buf):
            return 1
        self.run_line("ls /home",
                      lambda p: set(users) <= set(" ".join(p).replace("/", "").split()),
                      "lists every home by name")
        for user in users:
            for name in ("keepsake", "diary"):
                self.refused(f"/home/{user}/{name}", LOCKED,
                             "reads as locked with no one logged in")
            self.run_line(f"ls /home/{user}",
                          lambda p, user=user: p == [f"ls: cannot open directory '/home/{user}'"],
                          "does not list while locked")
        return 1 if self.failed else 0

    def run_stalled(self, qmp: Qmp, drive: str, at: str) -> int:
        """USER in and out twice, the disk stalled under each login, from
        the password or, with `at` "key", from the session's home key."""
        out = self.expect(LOGIN_PROMPT)
        if not self.check(out is not None, "`login: ` on the serial console", self.con.buf):
            return 1
        for state in (MADE if self.new_home else OPENED, OPENED):
            if at == "key":
                job = self.log_in_stalled_at_key(qmp, drive)
            else:
                job = self.log_in_stalled(qmp, drive, state)
            if job is None or not self.log_out(job):
                return 1
        return 1 if self.failed else 0

    def log_in_stalled(self, qmp: Qmp, drive: str, state: str) -> str | None:
        """Log USER in while `drive` answers nothing: the session's job, or
        None when no shell came."""
        since = len(self.con.seen)
        self.con.type_line(self.user)
        if not self.check(self.expect(PASSWORD_PROMPT) is not None,
                          "login asks for the password", self.con.buf):
            return None
        set_disk_bps(qmp, drive, STALLED_BPS)
        try:
            self.con.type_bytes(self.password.encode() + b"\r")
            first = self.con.expect_first([DISK_WAITS, LOGIN_FAILED], self.timeout)
            waited = first[1] if first is not None and first[0] == 0 else None
            held = (waited or b"") + self.con.drain(STALL_HOLD_S)
        finally:
            set_disk_bps(qmp, drive, 0)
        line = f"kfs: /home/{self.user}: {state}"
        if not self.check(waited is not None and line.encode() not in held,
                          f"the stalled disk holds the login up before `{line}`", held):
            return None
        out = self.until_logged_in()
        said = self.con.seen[since:]
        self.check(HUNG not in said, "svcd never takes authd for hung", said)
        started = LOGGED_IN.search(said)
        if not self.check(out is not None and started is not None,
                          "the login outlasts the stall and reaches an rzsh prompt", said):
            return None
        self.check(line.encode() in said, f"the key opens the home: `{line}`", said)
        moved = MOVED_MS.search(said)
        if moved is not None:
            print(f"the home's dataset took {moved.group(1).decode()} ms")
        return started.group(1).decode()

    def log_in_stalled_at_key(self, qmp: Qmp, drive: str) -> str | None:
        """Log USER in, `drive` answering nothing from when the kernel holds
        the home's key for the session: the session's job, or None when no
        shell came or the key was held for the services' job all the same."""
        since = len(self.con.seen)
        if not self.check(self.answer(self.user, self.password) is not None,
                          "login asks for the password", self.con.buf):
            return None
        held = b"/home/" + self.user.encode() + KEY_HELD
        if not self.check(self.expect(held) is not None,
                          "the home's key is held for the session", self.con.buf):
            return None
        set_disk_bps(qmp, drive, STALLED_BPS)
        try:
            first = self.con.expect_first([DISK_WAITS, LOGIN_FAILED], self.timeout)
            waited = first[1] if first is not None and first[0] == 0 else None
            stalled = (waited or b"") + self.con.drain(STALL_HOLD_S)
        finally:
            set_disk_bps(qmp, drive, 0)
        if not self.check(waited is not None and held not in stalled,
                          "the stalled disk holds up the key of the services' job", stalled):
            return None
        out = self.until_logged_in()
        said = self.con.seen[since:]
        started = LOGGED_IN.search(said)
        if not self.check(out is not None and started is not None,
                          "the login outlasts the stall and reaches an rzsh prompt", said):
            return None
        self.check(said.count(held) == 2, "the key is held for the services too", said)
        return started.group(1).decode()

    def refusal(self) -> float | None:
        """How long one Argon2id hash took authd: a wrong password's refusal
        less the delay it ends with. None when no refusal came."""
        entered = self.answer(self.user, "wrong-password")
        out = self.con.expect_first([REFUSAL, LOGIN_FAILED, HUNG], self.timeout)
        took = time.monotonic() - (entered or 0.0) - REJECT_DELAY
        if not self.check(entered is not None and out is not None and out[0] == 0,
                          "a wrong password is refused, and nothing worse", self.con.buf):
            return None
        return took if self.expect(LOGIN_PROMPT) is not None else None

    def run_starved(self, qemu_pid: int) -> int:
        """USER in and out, the machine starved of CPU from a wrong password
        before the login until its prompt."""
        out = self.expect(LOGIN_PROMPT)
        if not self.check(out is not None, "`login: ` on the serial console", self.con.buf):
            return 1
        full_speed = self.refusal()
        if full_speed is None:
            return 1
        share = min(1.0, max(full_speed, 0.01) / STARVED_HASH_S)
        job = None
        for _ in range(STARVE_TRIES):
            with Starved(qemu_pid, share):
                starved = self.refusal()
                if starved is None:
                    return 1
                print(f"one hash took {starved:.1f} s on {share:.1%} of the CPU, "
                      f"{full_speed:.1f} s on all of it")
                if starved >= STARVED_HASH_MIN_S:
                    job = self.log_in(self.user, MADE)
                    break
            share *= min(0.5, starved / STARVED_HASH_S)
        self.check(starved >= STARVED_HASH_MIN_S,
                   f"the starved hash took at least {STARVED_HASH_MIN_S:.0f} s")
        self.check(HUNG not in self.con.seen, "svcd never takes authd for hung", self.con.seen)
        if job is None or not self.log_out(job):
            return 1
        return 1 if self.failed else 0

    def log_out(self, number: str) -> bool:
        """`exit`: the key is wiped, the home locks, and `login: ` is back
        (True)."""
        self.con.type_line("exit")
        given_up = f"[keys] job {number} ended: 0 home key(s) wiped of 1 held".encode()
        locked = b"kfs: 1 home(s) locked"
        ended = f"authd: session job {number} ended".encode()
        # The kernel and authd print these on their own, in any order; the
        # prompt comes only after them all.
        out, came = self.con.expect_all([given_up, WIPED, locked, ended], self.timeout)
        shown = out if out is not None else self.con.buf
        self.check(came[0], f"the logout gives up the session's key: `{given_up.decode()}`", shown)
        self.check(came[1], "the key is wiped with the job of the account's services", shown)
        self.check(came[2], "the home locks with it", shown)
        self.check(came[3], f"`exit` ends the session: `{ended.decode()}`", shown)
        if out is None:
            return False
        after = "`login: ` comes only after the key is wiped, the home locked and the session ended"
        if not self.check(LOGIN_PROMPT not in out, after, out):
            return False
        out = self.expect(LOGIN_PROMPT)
        return self.check(out is not None, "`login: ` comes back after the logout", self.con.buf)


class Starved:
    """While entered, the process `pid` runs for `share` of the time."""

    def __init__(self, pid: int, share: float):
        self.pid = pid
        self.run_s = STARVE_PERIOD_S * share
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._starve, daemon=True)

    def _starve(self) -> None:
        try:
            while not self.over.is_set():
                os.kill(self.pid, signal.SIGSTOP)
                self.over.wait(STARVE_PERIOD_S - self.run_s)
                os.kill(self.pid, signal.SIGCONT)
                time.sleep(self.run_s)
        except ProcessLookupError:
            pass        # QEMU is gone, and the console says so

    def __enter__(self) -> "Starved":
        self.thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.over.set()
        self.thread.join()


def set_disk_bps(qmp: Qmp, drive: str, bps: int) -> None:
    """Hold `drive` to `bps` bytes a second; 0 lifts the limit, and what
    waited under it goes on at once."""
    reply = qmp.call("block_set_io_throttle", device=drive, bps=bps, bps_rd=0, bps_wr=0,
                     iops=0, iops_rd=0, iops_wr=0)
    if "error" in reply:
        raise RuntimeError(f"QEMU would not limit {drive}: {reply['error']}")


def main(argv: list[str]) -> int:
    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(prog="login_session.py")
    parser.add_argument("log")
    parser.add_argument("timeout", type=float)
    parser.add_argument("boot", type=int, help="how many boots the storage disk has had, this one included")
    parser.add_argument("--user", default="harland")
    parser.add_argument("--password", default="harland")
    parser.add_argument("--home", choices=("new", "kept"), default="new",
                        help="whether an earlier login made the user's home dataset")
    parser.add_argument("--node", help="the machine name `uname -n` must print")
    parser.add_argument("--second", metavar="NAME",
                        help="an account (password NAME) that logs in after USER, on the same disk")
    parser.add_argument("--locked", metavar="NAME", action="append",
                        help="a mode=shell boot, in which NAME's home reads as locked")
    parser.add_argument("--homeless", metavar="NAME",
                        help="an account (password NAME) whose home its session cannot enter")
    parser.add_argument("--swap", action="store_true",
                        help="swap authd while USER is logged in (tools/authd_swap_files.sh)")
    parser.add_argument("--stall", metavar="DRIVE",
                        help="stall the QEMU drive DRIVE, the storage disk, under each login")
    parser.add_argument("--stall-at", choices=("password", "key"), default="password",
                        help="stall it as the password goes in, or once the session has its home's key")
    parser.add_argument("--starve", action="store_true",
                        help="starve the machine of CPU under a refusal and a login")
    parser.add_argument("--elevate", metavar="SERVICE",
                        help="a running system service USER stops with sudo before logging out")
    opts = parser.parse_args(argv[:split])
    qemu = argv[split + 1:]
    if not qemu:
        parser.error("no QEMU command after --")

    def session(con: Console) -> Session:
        return Session(con, opts.timeout, opts.boot, opts.user, opts.password, opts.home,
                       opts.node, opts.second, opts.homeless, opts.swap, opts.elevate)

    def drive(con: Console) -> int:
        return session(con).run_locked(opts.locked) if opts.locked else session(con).run()

    if opts.starve:
        with tempfile.TemporaryDirectory(prefix="rz_login_pid_") as pid_dir:
            pid_path = os.path.join(pid_dir, "qemu.pid")

            def drive_starved(con: Console) -> int:
                # Written before the machine starts, so before its first byte.
                out = con.expect(b"\n", opts.timeout)
                if out is None:
                    print("FAIL: the machine never said anything")
                    return 1
                with open(pid_path, encoding="ascii") as pid_file:
                    return session(con).run_starved(int(pid_file.read()))

            return with_console(opts.log, [*qemu, "-pidfile", pid_path], drive_starved)
    if not opts.stall:
        return with_console(opts.log, qemu, drive)
    # Under /tmp, as the console's socket is.
    with tempfile.TemporaryDirectory(prefix="rz_qmp_", dir=os.environ.get("SOCK_DIR", "/tmp")) as qmp_dir:
        qmp_path = os.path.join(qmp_dir, "qmp.sock")

        def drive_stalled(con: Console) -> int:
            qmp = Qmp(qmp_path, time.monotonic() + opts.timeout)
            return session(con).run_stalled(qmp, opts.stall, opts.stall_at)

        return with_console(opts.log, [*qemu, "-qmp", f"unix:{qmp_path},server=on,wait=off"],
                            drive_stalled)


def with_console(log_path: str, qemu: list[str], drive: Callable[[Console], int]) -> int:
    """Boot `qemu` with its serial port on a unix socket and have `drive` play
    it, what it says going to `log_path` too: drive's exit status, or 3 when
    QEMU could not be started."""
    # Under /tmp, as shell_session.py: sun_path holds 107 bytes.
    sock_dir = tempfile.mkdtemp(prefix="rz_login_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu = [*qemu, "-chardev", f"socket,id=con,path={sock_path}",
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
            return drive(Console(conn, log))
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
