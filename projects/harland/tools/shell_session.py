#!/usr/bin/env python3
"""Drive a scripted rzsh session over a guest's serial console (AGAST #4252, #4254).

    shell_session.py [--net auto | --reboot] LOG TIMEOUT -- QEMU_ARGV...

Listens on a unix socket, starts QEMU with its first serial port connected to
it (`-chardev socket,id=con,path=SOCK -serial none -device
isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600`, appended to
QEMU_ARGV), and then plays the session below: wait for rzsh's prompt (PROMPT),
type a command as one burst (TYPE_BURST_MAX: QEMU's UART paces it to its
FIFO, and the guest's line discipline holds a whole line), wait for the next
prompt and check what the command printed.

RDB_PIPE=BASE also gives the guest a COM2 for rdb's debug stub
(projects/rdb/DESIGN.md, "The transport"): `-chardev
pipe,id=rdb,path=BASE -device isa-serial,chardev=rdb,iobase=0x2f8,irq=3`,
so the guest reads BASE.in and writes BASE.out, and `rdb --pipe BASE`
opens them the other way round. The two FIFOs are made when missing.
Unset, QEMU_ARGV is exactly as above.

After SESSION, cmdline_session() checks that a background `sleep 60`'s
/sys/proc/<pid>/cmdline reads `sleep`, NUL, `60`, strace_session() that
`strace -p <pid>` follows a running process to its exit and lets go of one on
Ctrl-C, strace_program_session() that `strace -- CMD` traces a program from
its first call and exits with its status, and tty_session() checks that the console is a terminal (#4254):
rubout in rzsh's editor and in the kernel's cooked mode, Ctrl-C on a program
blocked in read(0) and on one computing in a loop (`spin`), `$?` = 130 after
each, and Ctrl-C at the prompt leaving rzsh alive. paste_session() pastes
into a busy reader (#4831): 8 KiB arrives whole, and past the console's
16 KiB queue the reader is told how much was dropped. progress_session()
runs the PROGRESS steps, if a boot fills them in (#5631): each waits for a
long run's first result on the wire, kills it with Ctrl-C while the shell
has not prompted, and checks the run exits 130.

Every byte the guest sends is written to LOG. Each check prints one
`PASS: ...` or `FAIL: ...` line. Exit status: 0 = every check passed;
1 = a check failed or the guest stopped answering (no prompt within
TIMEOUT seconds of the last command); 3 = QEMU could not be started.

`exit` returns to init's shell mode (#1882's per-process table: a child's
exit wakes its parent's sys_wait). rzsh prints "Goodbye!", init's shell mode
prints "[init] Shell exited" and returns, and the kernel reports init's exit
("[exit] init exited with code 0, powering off": an ACPI power-off, #2755).
The last check asserts those three in that order, then that QEMU exits by
itself with status 0. Before #1882 the kernel took rzsh's exit as init's and
"[init] Shell exited" never appeared; that now fails.

--net auto plays net_session() instead of SESSION and the tty checks: the
ring-3 networking acceptance of a translating boot (AGAST #4752, M2.10;
harland docs/RING2_NET.md "Ring-3 tools"), whose QEMU_ARGV forwards host
UDP 127.0.0.1:PORT to the guest's PORT (hostfwd=udp:127.0.0.1:@PORT@-:@PORT@)
and runs /bin/netd. This script claims PORT and puts it in place of each
@PORT@, held until the session ends (claim_fwd_port, AGAST #5013). Slirp's
gateway 10.0.2.2 is the host:

  ping -c 3 10.0.2.2          prints three replies, the 3-sent/3-received/
                              0%-loss line and the rtt min/avg/max line,
                              and exits 0;
  udp-send 10.0.2.2 L hello   exits 0 and a host listener on L gets `hello`;
  udp-recv PORT               prints a datagram the host sends through
                              the hostfwd, with its peer port, and exits 0;
  udp-recv PORT & udp-recv PORT
                              one bind of a live port: whichever process
                              binds second exits 17 with Errno.Exist, the
                              other gets the host's datagram, and `wait`
                              reaps the job;
  udp-recv PORT, 6 times      each from a new process (more than netd's 5
                              attachments and the free process slots), each
                              gets its datagram and none sees Errno.Exist.

This is the supported inbound path (RING2_NET.md "Reaching the guest from
the host"): slirp's hostfwd carries TCP, UDP and unix sockets, not ICMP, so
the host cannot ping the guest. udp-recv checks that the forward is
installed and reaches the guest.

Then `exit` as above.

--reboot plays only `reboot` at the first prompt: rzsh holds init's POWER
capability, so the kernel takes the request ("[syscall] reboot requested"),
wipes the home keys and the cipher keys ("[keys] home keys wiped before
reboot", "[fde] block keys wiped before reboot") and then
resets the machine ("[reboot] resetting ..."), in that order, without
powering off; under -no-reboot QEMU then exits by itself with status 0.
"""

from __future__ import annotations

import fcntl
import os
import random
import re
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time

# rzsh's prompt: the working directory ("~" under HOME, "?" when it can't be
# read) then "> ", e.g. `/> `, `~> `, `~/src> `. The directory changes with
# `cd` and differs by boot, so PROMPT matches any of them, and only where a
# prompt can be: after a line break or an ANSI control sequence (`clear` and
# Ctrl-L draw it after a cursor-home), or as the last bytes the guest sent,
# since rzsh then waits for a line (output with no final newline puts it
# mid-line). `> ` in command output (`echo a > b`) is none of these.
_PROMPT_DIR = rb"(?:~|/|\?)[^\s>\x1b]*> "
PROMPT = re.compile(rb"(?:[\r\n]|\x1b\[[0-9;?]*[A-Za-z])" + _PROMPT_DIR + rb"|" + _PROMPT_DIR + rb"\Z")
_PROMPT_TAIL = re.compile(_PROMPT_DIR + rb"\Z")
# The most one Console.type_bytes call sends. QEMU's UART takes a byte from
# the socket only when its FIFO has room, so typing at full speed overruns
# nothing in COM1. Past it, the guest's line discipline holds a 16 KiB input
# queue, a 256-byte edit line and a 256-byte echo queue
# (projects/harland/kernel/src/tty/ldisc.ritz), so a burst that fits all three
# is never cut, as long as the guest has answered the last one first:
# callers wait for a prompt or a marker between lines.
TYPE_BURST_MAX = 256
# Seconds _feed_until waits after udp-recv's prompt for the datagrams still
# in flight to be dropped (a guest's netd needs them; a stub guest doesn't).
NET_SETTLE = float(os.environ.get("SHELL_NET_SETTLE", "1.0"))
FATAL = re.compile(rb"KERNEL PANIC|!!! EXCEPTION !!!|EXCEPTION:")
# netd's lease line (system/src/netd.ritz log_address). It goes to the
# console like every kernel and service line, so the net session waits for
# it before typing: the tools need the lease, and the line must not land in
# a command's output.
NETD_CONFIGURED = b"[netd] configured "
# What the ring-3 net tools print (harland/nettools: ping.ritz,
# udp_recv.ritz, net_tool.ritz fail()).
PING_REPLY_RE = re.compile(r"^9 bytes from 10\.0\.2\.2: icmp_seq=[1-3] time=\d+\.\d{3} ms$")
# ping -6: the request carries an 8-byte timestamp, and slirp's gateway is
# fec0::2 on its fec0::/64 user-mode network.
PING6_REPLY_RE = re.compile(r"^8 bytes from fec0::2: icmp_seq=[1-3] time=\d+\.\d{3} ms$")
PING_LOSS = "3 packets transmitted, 3 received, 0% packet loss"
# How many times the net session reads /sys/net/eth0/addr6, a second apart,
# waiting for SLAAC's global address.
ADDR6_POLLS = 15
# `ip -6 addr`'s address lines (nettools/src/net_show.ritz, iproute2's
# shape): SLAAC's fec0::/64 address and the link-local one.
IP6_GLOBAL_RE = re.compile(r"^inet6 fec0::[0-9a-f:]+/64 scope global$")
IP6_LINK_RE = re.compile(r"^inet6 fe80::[0-9a-f:]+/64 scope link$")
# `ip -6 route`: the advertised prefix, the link-local prefix, and slirp's
# router, fe80::2: its advertisement's link-local source.
IP6_ROUTES = ["fec0::/64 dev eth0", "fe80::/64 dev eth0", "default via fe80::2 dev eth0"]
# `ip -4 neigh`: the gateway, learned by ARP for the pings above.
IP_NEIGH_RE = re.compile(r"^10\.0\.2\.2 dev eth0 lladdr ([0-9a-f]{2}:){5}[0-9a-f]{2} REACHABLE$")
PING_RTT_RE = re.compile(r"^rtt min/avg/max = \d+\.\d{3}/\d+\.\d{3}/\d+\.\d{3} ms$")
# A MAC as /sys/net/eth0/mac prints it.
MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
EXIST_LINE = b"udp-recv: net_bind: Errno.Exist (port in use) (-17)"
# Udp-recv's report, from the host sender's port with `payload`.
def _from_line(port: int, payload: bytes) -> bytes:
    return b"from 10.0.2.2:%d: %d bytes: %s" % (port, len(payload), payload)


def _lines(out: bytes) -> list[str]:
    """The lines a command printed, without the echoed command line."""
    text = out.decode(errors="replace").replace("\r", "")
    return [ln.strip() for ln in text.split("\n")[1:]]


def _after_echo(lines: list[str], out: bytes, cmd: str) -> list[str]:
    """_lines(out) for a typed `cmd`. A daemon can log between the prompt and
    the typed line; the echo is then a line of its own, still in `lines`, and
    what the command printed starts after it."""
    first = out.decode(errors="replace").split("\n", 1)[0]
    if cmd not in first and cmd in lines:
        return lines[lines.index(cmd) + 1:]
    return lines


# A line the kernel or a service logs on the console, `[resolvd] lease ...`
# or `[   13.240259] kfs: ...`. It goes to the console beside rzsh, so it can
# land anywhere in a command's answer.
SERVICE_LINE = re.compile(r"\[[^\]\r\n]+\] ")


# Whole kernel lines that landed inside another line, and what that line had
# said before them. klog goes out between two bursts of a service's write
# (kernel/src/klog.ritz).
_KERNEL_LINE = rb"\[ *\d+\.\d{6}\] "
CUT_BY_KERNEL = re.compile(rb"^(?!%s)([^\n]+?)((?:%s[^\n]*\n)+)" % (_KERNEL_LINE, _KERNEL_LINE), re.M)


def kernel_lines_apart(seen: bytes) -> bytes:
    """`seen` with each kernel line that cut another line put before it, so
    both read whole."""
    return CUT_BY_KERNEL.sub(rb"\2\1", seen)


def command_lines(out: bytes, cmd: str, prompt=PROMPT) -> list[str]:
    """What a typed `cmd` printed, from what expect(prompt) returned: the
    non-empty lines after its echo, colours removed."""
    out = before_prompt(out, prompt)
    return _listing(_after_echo(_lines(out), out, cmd))


def wrong_answer(out: bytes, cmd: str, want: list[str]) -> str | None:
    """None when a typed `cmd` printed exactly `want`, setting aside the
    service lines `want` does not hold; else the FAIL line's text, with
    every line it printed."""
    lines = command_lines(out, cmd)
    answer = [ln for ln in lines if ln in want or not SERVICE_LINE.match(ln)]
    if answer == want:
        return None
    return f"`{cmd}` printed {lines!r}, not {want!r}"


def has_prompt(data: bytes) -> bool:
    """Whether rzsh has prompted somewhere in data (a whole stream: its
    first byte starts a line)."""
    return PROMPT.search(b"\n" + data) is not None


def is_prompt_line(line: str) -> bool:
    """Whether a decoded, stripped line is a bare rzsh prompt (`~>`, `/>`)."""
    return _PROMPT_TAIL.fullmatch(line.encode(errors="replace") + b" ") is not None


def before_prompt(out: bytes, prompt=PROMPT) -> bytes:
    """What expect(prompt) returned, without the prompt it ended at."""
    if isinstance(prompt, bytes):
        return out[: -len(prompt)]
    tail = _PROMPT_TAIL.search(out)
    return out[: tail.start()] if tail else out


def marker_name(marker) -> str:
    """A marker (bytes or a compiled pattern) as a FAIL line shows it."""
    if isinstance(marker, bytes):
        return repr(marker.decode(errors="replace"))
    return "rzsh" if marker is PROMPT else repr(marker.pattern)


ANSI = re.compile(r"\x1b\[[0-9;]*m")


# rzsh's bad_interpreter_message for /tmp/nested.sh, whose `#!` names the
# script /tmp/args.sh.
NESTED_REFUSAL = ("rzsh: /tmp/nested.sh: no interpreter /tmp/args.sh on this system"
                  " (a script with no #! line, or #!/bin/rzsh, runs in rzsh)")


# rzsh's TraceError.NoLine.
TRACE_REFUSAL = "rzsh: trace: this machine has no COM2 port for a debugger"


def _listing(lines: list[str]) -> list[str]:
    # Non-empty lines only, with the console's colour escapes removed: ls
    # colours when its stdout is a terminal, and the serial console is one.
    # No kernel line is filtered: a command's output must be its own.
    return [ANSI.sub("", line) for line in lines if line]


def _entries(lines: list[str]) -> set[str]:
    """A listing's names as a set, without ls's dot entries or a trailing /."""
    return {ln.rstrip("/") for ln in lines if ln not in ("./", "../")}


def _trailing_int(lines: list[str]) -> int | None:
    """The last whole-line decimal a listing ends with, or None."""
    for line in reversed(_listing(lines)):
        if re.fullmatch(r"-?\d+", line):
            return int(line)
    return None


def _no_error(prefix: str):
    """A check that the command printed no `<prefix>...` error line."""
    return lambda ls: not any(prefix in line for line in ls)


def _only(want: str):
    """A check that the command printed exactly the one line `want`."""
    return lambda ls: _listing(ls) == [want]


# The image's version, three ways: the kernel's stamped line, uname built
# on it, and the initramfs's /etc/os-release, which must all name one
# version and commit (projects/indium/tools/indium_version.py). The first
# check records what the kernel says for the other two.
KERNEL_VERSION_RE = re.compile(r"^Harland (\d+\.\d+\.\d+[-+.0-9A-Za-z]*) \(([0-9a-f]{12})\)$")
_VERSION_SEEN: dict[str, str] = {}


def _kernel_version(ls: list[str]) -> bool:
    m = KERNEL_VERSION_RE.match(" ".join(_listing(ls)))
    if m is None or "unstamped" in m[1]:
        return False
    _VERSION_SEEN.update(version=m[1], build_id=m[2])
    return True


def _uname_names_the_kernel(ls: list[str]) -> bool:
    v, b = _VERSION_SEEN.get("version"), _VERSION_SEEN.get("build_id")
    return v is not None and _listing(ls) == [f"Harland harland {v} {b} x86_64"]


def _os_release_names_the_kernel(ls: list[str]) -> bool:
    v, b = _VERSION_SEEN.get("version"), _VERSION_SEEN.get("build_id")
    got = _listing(ls)
    return (v is not None and "ID=indium" in got and f'VERSION="{v}"' in got
            and f"BUILD_ID={b}" in got)


# /sys/proc/table's columns up to the name, which follows `forwards`. The
# cmdline after it may be empty, and the console's lines lose a trailing tab.
PROC_TABLE_NAMED = 11
PROC_TABLE_FORWARDS = 9
_INIT_FORWARDS: list[int] = []


def _init_forwards(ls: list[str]) -> bool:
    got = _listing(ls)
    if len(got) != 1 or not got[0].isdecimal():
        return False
    _INIT_FORWARDS[:] = [int(got[0])]
    return True


def _table_has_forwards(ls: list[str]) -> bool:
    """Each row reaches its name, init's `forwards` is what its own file
    read (it is parked in wait), and some process has forwarded a call."""
    rows = [line.split("\t") for line in ls if re.match(r"\d+\t", line)]
    if not rows or any(len(row) < PROC_TABLE_NAMED for row in rows):
        return False
    counts = {row[0]: row[PROC_TABLE_FORWARDS] for row in rows}
    return (all(n.isdecimal() for n in counts.values())
            and [counts.get("1")] == [str(n) for n in _INIT_FORWARDS]
            and any(int(n) > 0 for n in counts.values()))


VERSION_SESSION = [
    ("cat /sys/boot/version", "the kernel is stamped with the image's version and commit",
     _kernel_version),
    ("uname -a", "uname names Harland, the host, that version and commit, and the machine",
     _uname_names_the_kernel),
    ("cat /etc/os-release", "the image's os-release names the kernel's version and commit",
     _os_release_names_the_kernel),
]


# Relative paths, `.` and `..`. The kernel takes absolute paths
# only; ritzlib.path resolves them in userspace, in rzsh (cd, ls, a command
# run by path) and in the programs it spawns (cat, mkdir).
# Runs from / and ends there.
PATH_SESSION = [
    ("ls etc", "lists a directory named relative to /",
     lambda ls: all(name in " ".join(_listing(ls)).split() for name in ("hostname", "motd"))),
    ("cat etc/hostname", "cat opens a path relative to /", _only("harland")),
    ("cd etc", "cd enters a directory relative to /", _no_error("cd:")),
    ("pwd", "the cwd is /etc", _only("/etc")),
    ("cat hostname", "cat opens a name relative to /etc", _only("harland")),
    ("cat ./motd", "`./` names the cwd", lambda ls: "Welcome to Harland!" in ls),
    ("cd ..", "`..` is the parent", _no_error("cd:")),
    ("pwd", "`cd ..` from /etc is /", _only("/")),
    ("cd ..", "`..` at the root stays at the root", _no_error("cd:")),
    ("pwd", "the cwd is still /", _only("/")),
    ("cd bin/", "a trailing / is the same directory", _no_error("cd:")),
    ("pwd", "the cwd is /bin, without the trailing /", _only("/bin")),
    ("cat ../etc/hostname", "cat opens a path through `..` from /bin", _only("harland")),
    ("./cat ./../etc//hostname", "rzsh runs ./cat, which opens a path with `.`, `..` and `//`",
     _only("harland")),
    ("ls ..", "lists the parent directory",
     lambda ls: all(name in _entries(" ".join(_listing(ls)).split())
                    for name in ("bin", "etc"))),
    ("cd ../etc", "cd follows `..` then a name", _no_error("cd:")),
    ("pwd", "the cwd is /etc", _only("/etc")),
    ("cd nowhere", "cd to a missing relative directory fails",
     lambda ls: any("cannot change directory" in line for line in ls)),
    ("pwd", "a failed cd leaves the cwd alone", _only("/etc")),
    ("cd /", "returns to the root directory", _no_error("cd:")),
    ("mkdir x", "mkdir creates a directory relative to /", _no_error("mkdir:")),
    ("cd x", "cd enters it", _no_error("cd:")),
    ("pwd", "the cwd is /x", _only("/x")),
    ("cd ./../x/./", "`.` and `..` fold away in cd", _no_error("cd:")),
    ("pwd", "the cwd is still /x", _only("/x")),
    ("cd /", "returns to the root directory", _no_error("cd:")),
]

# The default account's environment, which init gives rzsh with no login, and
# the programs that find ~ through it with no export.
HOME_SESSION = [
    ("echo $HOME $USER $LOGNAME $SHELL", "the shell has the default account's environment",
     _only("/home/harland harland harland /bin/rzsh")),
    ("cd", "cd with no directory enters the home, which exists", _no_error("cd:")),
    ("pwd", "the cwd is the account's home", _only("/home/harland")),
    ("cd /", "returns to the root directory", _no_error("cd:")),
    ("ssh-keygen -l", "ssh-keygen looks for the default key in ~/.ssh",
     lambda ls: any("/home/harland/.ssh/id_ed25519" in line for line in _listing(ls))),
    ("mkdir -p /home/harland/.config/git", "mkdir makes git's config directory in the home",
     _no_error("mkdir:")),
    ("echo skipped > /home/harland/.config/git/ignore", "echo writes the global ignore file",
     _no_error("rzsh:")),
    ("deckard init -q /tmp/home-repo; echo $?", "deckard makes a repository", _only("0")),
    ("echo x > /tmp/home-repo/skipped; echo x > /tmp/home-repo/seen", "echo writes two files in it",
     _no_error("rzsh:")),
    ("deckard -C /tmp/home-repo status --short", "deckard status reads ~/.config/git/ignore",
     _only("?? seen")),
]

SVCD_LOG = "svc logs svcd"


def services_step(count: int) -> tuple:
    """The SESSION step for an image with `count` services: the svcd beside
    mode=shell writes to its log, which svc reads, and not over the shell.
    Each line of it starts with its time."""
    return (SVCD_LOG, "svc logs reads what the services' svcd wrote",
            lambda ls: any(line.endswith(f" [svcd] supervising {count} service(s)")
                           for line in _listing(ls)))


# (command, description, check(lines) -> bool[, prompt[, wait]]). Each
# command's output is what the guest sent between the typed line and the next
# prompt: PROMPT (prompt None or absent), or the step's own when a command
# opens another shell (`linux`). wait, in seconds, replaces TIMEOUT for that
# one step (play_steps); its PASS line then shows the seconds it took.
SESSION = [
    ("echo hi", "builtin echo prints its argument",
     lambda ls: "hi" in ls),
    ("pwd", "pwd prints the root directory",
     lambda ls: "/" in ls),
    ("cd /bin", "changes the shell's working directory to /bin",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    ("ls", "lists /bin in columns after cd",
     lambda ls: all(name in " ".join(_listing(ls)).split() for name in ("cat", "init", "rzsh"))
     and any(len(line.split()) > 1 for line in _listing(ls))),
    ("ls -1", "lists /bin one name per line in sorted order",
     lambda ls: all(name in _listing(ls) for name in ("cat", "init", "rzsh"))
     and [ln for ln in _listing(ls) if ln not in ("./", "../")]
     == sorted(ln for ln in _listing(ls) if ln not in ("./", "../"))),
    # The standalone /bin/ls, a spawned program, not the
    # builtin: its -l long format and -a dot entries on a real image.
    ("/bin/ls -l /bin", "the standalone /bin/ls -l lists /bin in long format",
     lambda ls: any("rzsh" in line and (line.startswith("-") or line.startswith("d"))
                    and len(line.split()) >= 6 for line in _listing(ls))),
    ("/bin/ls -a /tmp", "the standalone /bin/ls -a lists . but never ..",
     lambda ls: (toks := {tok.rstrip("/") for tok in " ".join(_listing(ls)).split()})
     and "." in toks and ".." not in toks),
    ("cd /", "returns to the root directory",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    ("cat /etc/motd", "/bin/cat (a spawned program) prints /etc/motd",
     lambda ls: "Welcome to Harland!" in ls
     and not any(line.startswith(("[spawn]", "[spawn_args]")) for line in ls)),
] + VERSION_SESSION + [
    # /sys, the kernel's read-only view: the name is one
    # value, ls lists the live PCI devices, ps lists the live processes.
    ("cat /sys/proc/1/name", "cat reads init's name from /sys",
     lambda ls: _listing(ls) == ["init"]),
    ("cat /sys/proc/1/forwards", "init's count of forwarded syscalls", _init_forwards),
    ("cat /sys/proc/table", "the process table has each process's forwarded syscalls",
     _table_has_forwards),
    ("ps", "ps lists the processes from /sys/proc",
     lambda ls: any("rzsh" in line for line in ls)),
    services_step(5),
    ("ls -1 /sys/pci", "ls lists the guest's PCI devices under /sys/pci",
     lambda ls: any(line.startswith("0000:") for line in _listing(ls))),
    ("ping --help", "prints usage",
     lambda ls: [line for line in ls if line]
     == ["Usage: ping [-6] [-c N] [-i secs] [-W secs] <addr|host>"]),
    # No network service runs in this boot, so ping's first call (NetAttach)
    # answers NoDev.
    ("ping 1.1.1.1", "reports NetAttach NoDev with no network service",
     lambda ls: [line for line in ls if line]
     == ["ping: NetAttach: Errno.NoDev (no network service) (-19)"]),
    ("mkdir /shell-fs-test", "creates a directory",
     lambda ls: not any(line.startswith("mkdir:") for line in ls)),
    ("cd /shell-fs-test", "enters the created directory",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    ("mkdir child", "creates a directory relative to the inherited cwd",
     lambda ls: not any(line.startswith("mkdir:") for line in ls)),
    ("ls -1 /shell-fs-test", "lists the new child directory",
     lambda ls: any(tok.rstrip("/") == "child" for tok in _listing(ls))),
    ("cd /", "returns to the root directory",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    # `>>` appends: the append open keeps the file's old bytes
    # and close writes old then new, rather than replacing the file with the
    # appended run alone.
    ("echo b > /tmp/append-check", "`>` writes a fresh file",
     lambda ls: all(line.startswith(("[spawn]", "[spawn_args]")) for line in _listing(ls))),
    ("echo a >> /tmp/append-check", "`>>` appends to it",
     lambda ls: all(line.startswith(("[spawn]", "[spawn_args]")) for line in _listing(ls))),
    ("cat /tmp/append-check", "cat reads the written line and the appended one",
     lambda ls: [ln for ln in _listing(ls)
                 if not ln.startswith(("[spawn]", "[spawn_args]"))] == ["b", "a"]),
] + PATH_SESSION + HOME_SESSION + [
    # An exported variable reaches a spawned program's environment, alone
    # and in a pipeline, and an unexported one stays in the shell.
    ("export RZSH_SEEN=exported", "export sets a variable", _no_error("rzsh:")),
    ("RZSH_LOCAL=kept", "an assignment sets a shell-only variable", _no_error("rzsh:")),
    ("env", "/bin/env sees the exported variable and not the shell-only one",
     lambda ls: "RZSH_SEEN=exported" in _listing(ls)
     and not any(line.startswith("RZSH_LOCAL=") for line in ls)),
    ("env | cat", "a pipeline stage sees the exported variable",
     lambda ls: "RZSH_SEEN=exported" in _listing(ls)
     and not any(line.startswith("RZSH_LOCAL=") for line in ls)),
    # An env file sourced with `.` sets variables in this shell, and a
    # script gets its arguments, one of them holding a space, run by rzsh
    # and by its own name.
    ("echo 'SRC_SEEN=sourced' > /tmp/src.env", "echo writes a plain env file",
     _no_error("rzsh:")),
    ("set -a ; . /tmp/src.env ; set +a", "`.` runs the env file in this shell, exporting",
     _no_error("rzsh:")),
    ("env", "a spawned program sees the variable the sourced file set",
     lambda ls: "SRC_SEEN=sourced" in _listing(ls)),
    ("echo '#!/bin/rzsh' > /tmp/args.sh ; echo 'echo $# $1' >> /tmp/args.sh ;"
     " echo 'echo \"$2\"' >> /tmp/args.sh",
     "echo writes a script that prints its arguments", _no_error("rzsh:")),
    ("rzsh /tmp/args.sh room-1 'two words'", "the script gets both arguments, the second one word",
     lambda ls: _listing(ls) == ["2 room-1", "two words"]),
    ("/tmp/args.sh room-1 'two words'", "the script runs by its name, with both arguments",
     lambda ls: _listing(ls) == ["2 room-1", "two words"]),
    # A `#!` program that is itself a script is refused by name, 126, before
    # the kernel is asked to load it (and would log the failed ELF load).
    ("echo '#!/tmp/args.sh' > /tmp/nested.sh ; /tmp/nested.sh ; echo nested=$?",
     "a script whose #! program is a script is refused by name",
     lambda ls: _listing(ls) == [NESTED_REFUSAL, "nested=126"]),
    # Compound commands: in the shell itself, then where it has no fork and a
    # child rzsh runs them (a pipeline's stage, a redirection, `$(...)`), with
    # the shell's arguments.
    ("set -- a b; until false; do echo $#; shift || break; done",
     "a loop runs in the shell and `break` ends it",
     lambda ls: _listing(ls) == ["2", "1", "0", "rzsh: shift: shift count out of range"]),
    ("if cat /no/such-rzsh; then echo yes; else echo no; fi 2> /dev/null", "`if` takes its else",
     _only("no")),
    ("set -- a b; until false; do echo x$#; shift || break; done 2> /dev/null | tr x X",
     "a loop is a pipeline's first stage, with the arguments",
     lambda ls: _listing(ls) == ["X2", "X1", "X0"]),
    ("echo in | while true; do cat; break; done", "and its last", _only("in")),
    ("while true; do echo looped; break; done > /tmp/loop-check; cat /tmp/loop-check",
     "a redirection takes a loop's output", _only("looped")),
    ("set -- a b; echo $(until false; do echo $2$1; break; done)", "a loop in `$(...)`",
     _only("ba")),
    ("rm /tmp/loop-check", "rm removes the loop's file", _no_error("rm:")),
    ("rm /tmp/src.env /tmp/args.sh /tmp/nested.sh", "rm removes the env file and the scripts",
     _no_error("rm:")),
    # The staged coreutils do real work on the guest, not just appear in
    # /bin: sort ranks redirected input, cp copies it, and rm
    # removes the copy.
    ("echo b > /tmp/sortb", "echo writes a line through a `>` redirect",
     _no_error("rzsh:")),
    ("cat /tmp/sortb", "the redirected write landed", _only("b")),
    ("echo a > /tmp/sorta", "echo writes the second file",
     _no_error("rzsh:")),
    ("sort /tmp/sorta /tmp/sortb", "sort ranks both files' lines",
     lambda ls: _listing(ls) == ["a", "b"]),
    ("cp /tmp/sorta /tmp/sorted", "cp copies the file",
     _no_error("cp:")),
    ("cat /tmp/sorted", "the copy holds the same line", _only("a")),
    ("rm /tmp/sorted /tmp/sorta /tmp/sortb", "rm removes the files",
     _no_error("rm:")),
    ("ls -1 /tmp", "the removed files are gone",
     lambda ls: not ({"sorted", "sorta", "sortb"} & _entries(ls))),
    # Descriptor redirections, as an agent's Bash calls write them: `2>`
    # gives spawn_io a stderr of its own, `>f 2>&1` shares one file, a `;`
    # list runs on after them, and head takes the historical -N.
    ("cat /no/such-rzsh 2> /tmp/err-check", "`2>` sends a program's stderr to a file",
     lambda ls: not any("such-rzsh" in line for line in _listing(ls))),
    ("cat /tmp/err-check", "the error landed in the file",
     lambda ls: any(line.startswith("cat: /no/such-rzsh") for line in _listing(ls))),
    ("cat /no/such-rzsh > /tmp/both-check 2>&1; echo after", "`>f 2>&1` and a `;` list",
     _only("after")),
    ("printf 'x\\ny\\n' >> /tmp/both-check; cat /tmp/both-check 2>&1 | head -1",
     "the file holds the error first, through a `2>&1` pipeline into head -1",
     lambda ls: len(_listing(ls)) == 1 and _listing(ls)[0].startswith("cat: /no/such-rzsh")),
    ("rm /tmp/err-check /tmp/both-check", "rm removes the redirect files", _no_error("rm:")),
    # The file-metadata syscalls behind coreutils: ftruncate,
    # utimensat, link and statfs, exercised by truncate, touch, ln and df.
    ("echo abc > /tmp/trunc-check", "echo writes the file truncate reads",
     _no_error("rzsh:")),
    ("/bin/truncate -s 2 /tmp/trunc-check", "truncate shrinks a file",
     _no_error("truncate:")),
    ("cat /tmp/trunc-check", "the truncated file keeps its first bytes",
     _only("ab")),
    ("/bin/truncate -s 5 /tmp/trunc-check", "truncate extends a file",
     _no_error("truncate:")),
    ("wc /tmp/trunc-check", "the extended file is five bytes",
     lambda ls: any(line.split()[:3] == ["0", "1", "5"] for line in _listing(ls))),
    ("/bin/touch /tmp/trunc-check", "touch sets an existing file's times",
     _no_error("touch:")),
    ("echo linked > /tmp/link-src", "echo writes the hard link's target",
     _no_error("rzsh:")),
    ("/bin/ln /tmp/link-src /tmp/link-dst", "ln gives the file a second name",
     _no_error("ln:")),
    ("cat /tmp/link-dst", "the hard link reads the same bytes", _only("linked")),
    ("/bin/ln -s /tmp/link-src /tmp/link-sym", "ln -s makes a symbolic link",
     _no_error("ln:")),
    ("cat /tmp/link-sym", "the symbolic link reads its target's bytes", _only("linked")),
    ("/bin/df", "df reports the namespace's space",
     lambda ls: any("Mounted on" in line for line in _listing(ls))
     and any(line.rstrip().endswith(" /") for line in _listing(ls))),
    ("echo $?", "df exits 0", _only("0")),
    # `rz` on Harland: list, --help and --version run
    # natively, and so do build, run and clean, through the guest's own
    # ritz1_bootstrap -> rllvm -> rld. The fixture workspace is staged at
    # /test/rz-workspace by test_shell_boot.sh; its `hello` package is a
    # one-file Harland program.
    ("rz --version", "the Harland rz prints its version",
     lambda ls: _only("rz 0.1.0")(ls)),
    ("rz --help", "the Harland rz prints usage",
     lambda ls: any("Usage:" in line for line in ls)),
    ("cd /test/rz-workspace", "enters the staged rz fixture workspace",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    ("rz list", "the Harland rz lists the fixture's three projects",
     lambda ls: "Projects (3):" in ls
     and any(line.startswith("alpha") for line in ls)
     and any(line.startswith("beta") for line in ls)
     and any(line.startswith("hello") for line in ls)),
    # The build prints the host CLI's progress stream: a stamped
    # `✓ <program>` line per program built, `✗` for a failed step. rld is
    # silent unless something is wrong, even when it exits 0.
    ("rz build hello", "the guest builds the hello package",
     lambda ls: any(line.endswith(")") and "✓ projects/hello/build/debug/hello (" in line
                    for line in ls)
     and not any("Error:" in line or "✗" in line or "rld:" in line for line in ls)),
    ("echo $?", "the guest build exits 0",
     lambda ls: "0" in ls),
    ("rz run hello", "the guest runs the program it built",
     lambda ls: "Hello, world!" in ls),
    ("echo $?", "the guest run exits 0",
     lambda ls: "0" in ls),
    ("cd /", "returns to the root directory",
     lambda ls: not any(line.startswith("cd:") for line in ls)),
    # This machine has no COM2, where the kernel's debug stub would wait for a
    # debugger with interrupts off: tracing is refused, and nothing stops.
    ("trace /test/hello; echo trace=$?", "trace is refused on a machine with no COM2",
     lambda ls: _listing(ls) == [TRACE_REFUSAL, "trace=126"]),
    ("echo after-cat", "the shell runs a second command after cat exits",
     lambda ls: "after-cat" in ls),
]

# (command, needle, description): a progress step types the command, waits
# for the first output line that contains `needle`, and proves that line
# reached the serial while the run was still going. A live tool writes each
# line as it produces it, so the line is on the wire with no prompt behind
# it, and Ctrl-C then reports 130: the signal killed the process that
# printed it. A tool that collected its output until the end prints nothing
# here, and the step times out. Empty in the shell boot; the dev-box image,
# which ships find, du and ls, fills it in.
PROGRESS = []


# What rzsh writes where a line it echoes reaches the console's last column
# (rzsh/src/lineview.ritz, LineView.settle): the rest goes on the next row.
WRAP = b"\r\n"


# A whole service line (SERVICE_LINE's shape, through its line end), as it lands
# between two bytes of an echo: the service wrote it while rzsh was echoing.
# Services and the kernel end a line with a bare `\n`, which COM1 carries as it
# is: unlike WRAP, it has no `\r`. One that did send a `\r` is taken too.
# Its first byte, `[`, is never WRAP's, so a gap of wraps and service lines
# reads one way only and the pattern does not backtrack across a long line.
_SERVICE_LINE_BYTES = rb"\[[^\]\r\n]+\] [^\r\n]*\r?\n"


def _echo_pattern(line: bytes) -> re.Pattern | None:
    """The echo of a typed `line`, with a gap of WRAPs and whole service lines
    allowed after any byte but the last, each gap a group of its own; None
    for an empty line, which has no echo to join."""
    if not line:
        return None
    gap = b"((?:" + re.escape(WRAP) + b"|" + _SERVICE_LINE_BYTES + b")*)"
    return re.compile(gap.join(re.escape(line[i:i + 1]) for i in range(len(line))))


# login's whole line, its line end too: when it comes after the shell's
# prompt, a match that stopped short would leave the line end to open the
# next command's output, and that command's echo would read as output.
LOGGED_IN = re.compile(rb"login: session job (\d+) started\r?\n")


# How long a QEMU that closed its serial port may take to be gone.
QEMU_EXIT_S = 2


def end_qemu(proc: subprocess.Popen) -> None:
    """Stop QEMU at a session's end. One that had failed by itself gets a FAIL
    line with its stderr: on the console its death looks like a guest that
    hung up. SIGKILL is the sessions' own way to cut the power."""
    try:
        status = proc.wait(timeout=QEMU_EXIT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        return
    if status in (0, -signal.SIGKILL):
        return
    how = signal.Signals(-status).name if status < 0 else f"exit status {status}"
    err = proc.stderr.read().decode(errors="replace").strip()
    print(f"FAIL: QEMU itself stopped ({how}): {err or 'nothing on its stderr'}")


class Console:
    def __init__(self, conn: socket.socket, log):
        self.conn = conn
        self.log = log
        self.buf = b""
        self.seen = b""                   # every byte received, for markers
        self.prev = b"\n"                 # the byte before buf: a line starts it
        self.echo: re.Pattern | None = None   # the typed line's echo, still to join
        self.conn.settimeout(0.5)

    def _recv(self) -> bool:
        """Read what is waiting. False once the guest has hung up."""
        try:
            data = self.conn.recv(65536)
        except TimeoutError:
            return True
        if not data:
            return False
        self.log.write(data)
        self.log.flush()
        self.buf += data
        self.seen += data
        return True

    def _join_echo(self) -> None:
        """Once the echo of the line last typed is in buf, undo the wraps
        rzsh put in it, so the echo is one line however wide the console
        is: the first `\\r\\n` after a command is where its output starts.
        A service line that landed inside the echo goes before it, a line of
        its own, as if logged before the command was typed (_after_echo).
        Only that echo is joined, and only once."""
        if self.echo is None:
            return
        found = self.echo.search(self.buf)
        if found is None:
            return
        self.echo = None
        echo, logged, at = b"", b"", found.start()
        for n in range(1, len(found.groups()) + 1):
            start, end = found.span(n)
            echo += self.buf[at:start]
            logged += b"".join(re.findall(_SERVICE_LINE_BYTES, self.buf[start:end]))
            at = end
        echo += self.buf[at:found.end()]
        self.buf = self.buf[:found.start()] + logged + echo + self.buf[found.end():]

    def _find(self, marker) -> tuple[int, int] | None:
        """Where marker (bytes, or a compiled pattern such as PROMPT) is in
        buf, as (start, end); a pattern sees the byte before buf too, so a
        line-start anchor holds across the last cut."""
        self._join_echo()
        if isinstance(marker, bytes):
            i = self.buf.find(marker)
            return (i, i + len(marker)) if i >= 0 else None
        found = marker.search(self.prev + self.buf)
        if found is None:
            return None
        n = len(self.prev)
        return max(found.start() - n, 0), found.end() - n

    def _take(self, end: int) -> bytes:
        out, self.buf = self.buf[:end], self.buf[end:]
        if out:
            self.prev = out[-1:]
        return out

    def expect(self, marker, timeout: float) -> bytes | None:
        """Everything up to and including marker (bytes or a compiled
        pattern), or None on a timeout, a hang-up or a kernel
        panic/exception."""
        deadline = time.monotonic() + timeout
        while True:
            at = self._find(marker)
            if at is not None:
                return self._take(at[1])
            if FATAL.search(self.buf) or time.monotonic() > deadline:
                return None
            if not self._recv():
                return None

    def expect_all(self, markers, timeout: float) -> tuple[bytes | None, list[bool]]:
        """Everything up to and including the last of `markers` (bytes or
        compiled patterns) to show up, in whatever order they come, and
        True for each; on a timeout, a hang-up or a kernel panic/exception,
        None and which of them had come by then. One deadline holds for
        the set, and nothing is taken unless all came."""
        deadline = time.monotonic() + timeout
        while True:
            spans = [self._find(marker) for marker in markers]
            if all(span is not None for span in spans):
                return self._take(max(span[1] for span in spans)), [True] * len(markers)
            if FATAL.search(self.buf) or time.monotonic() > deadline or not self._recv():
                return None, [span is not None for span in spans]

    def until_logged_in(self, timeout: float) -> bytes | None:
        """Everything up to login's line (LOGGED_IN) and the first prompt of
        the session's shell, whichever comes last; None when either did not
        come. login says its line once authd has answered, and the shell of
        the session authd started may prompt first: a command typed at that
        prompt could get login's line inside its echo."""
        out, _ = self.expect_all([LOGGED_IN, PROMPT], timeout)
        return out

    def expect_first(self, markers, timeout: float):
        """Everything up to and including whichever of `markers` shows up
        first, and that marker's index; None on a timeout, a hang-up or a
        kernel panic/exception."""
        deadline = time.monotonic() + timeout
        while True:
            best, at, end = -1, -1, -1
            for i, marker in enumerate(markers):
                span = self._find(marker)
                if span is not None and (best < 0 or span[0] < at):
                    best, (at, end) = i, span
            if best >= 0:
                return best, self._take(end)
            if FATAL.search(self.buf) or time.monotonic() > deadline:
                return None
            if not self._recv():
                return None

    def drain(self, timeout: float) -> bytes:
        """Everything the guest sends until it hangs up or timeout passes."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and self._recv():
            pass
        self._join_echo()
        return self._take(len(self.buf))

    def fresh_prompt(self, timeout: float) -> bool:
        """Drop what the guest has said so far and wait for the prompt that
        an empty line brings: what the next command reads is its own echo
        and output, not a daemon's line that landed after the last prompt.
        False on a timeout, a hang-up or a kernel panic/exception."""
        self._recv()
        self._take(len(self.buf))
        self.type_line("")
        return self.expect(PROMPT, timeout) is not None

    def type_line(self, line: str) -> None:
        """Type `line` and Enter; its echo will be joined (_join_echo)."""
        self.echo = _echo_pattern(line.encode())
        self.type_bytes((line + "\r").encode())

    def type_bytes(self, data: bytes) -> None:
        """Type data, at once. More than TYPE_BURST_MAX bytes is refused
        (ValueError): the guest could drop some. A guest that hung up (rzsh
        killed, init powered off) takes nothing; the next expect() reports
        it."""
        if len(data) > TYPE_BURST_MAX:
            raise ValueError(f"{len(data)} bytes typed at once, more than the guest's "
                             f"{TYPE_BURST_MAX}-byte line: {data[:40]!r}...")
        try:
            self.conn.sendall(data)
        except (BrokenPipeError, ConnectionResetError):
            return


# What `reboot` prints, in order: the kernel takes the request, wipes the
# home keys and the cipher keys and only then resets the machine
# (power/reboot.ritz).
REBOOT_MARKERS = (b"[syscall] reboot requested",
                  b"[keys] home keys wiped before reboot",
                  b"[fde] block keys wiped before reboot",
                  b"[reboot] resetting")


def reboot_session(con: Console, proc: subprocess.Popen, timeout: float) -> int:
    """`reboot` at the prompt: the markers in order, no power-off, and QEMU
    (-no-reboot) exits by itself with status 0. 0 = pass, 1 = fail."""
    con.type_line("reboot")
    tail = con.drain(timeout)
    try:
        qrc = proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        qrc = None
    if _in_order(tail, REBOOT_MARKERS) and b"powering off" not in tail and qrc == 0:
        print("PASS: `reboot`: the kernel wipes the keys, then resets the machine and QEMU exits")
        return 0
    print(f"FAIL: `reboot`: want {[m.decode() for m in REBOOT_MARKERS]} in that order, no "
          f"power-off, and QEMU status 0; got QEMU status {qrc}, "
          f"tail {tail[-300:].decode(errors='replace')!r}")
    return 1


# What `exit` prints, in order: rzsh, then init's shell mode back from its
# sys_wait, then the kernel as init itself exits, wiping the home keys
# and the cipher keys on its way to ACPI poweroff (fs/key_end.ritz).
EXIT_MARKERS = (b"Goodbye!", b"[init] Shell exited",
                b"[exit] init exited with code 0, powering off",
                b"[keys] home keys wiped before poweroff",
                b"[fde] block keys wiped before poweroff")


def _in_order(data: bytes, markers) -> bool:
    """True when every marker appears in data, each after the one before."""
    pos = 0
    for m in markers:
        i = data.find(m, pos)
        if i < 0:
            return False
        pos = i + len(m)
    return True


def _ok(cond: bool, what: str, got: bytes | None = None) -> int:
    if cond:
        print(f"PASS: {what}")
        return 0
    tail = (got or b"")[-200:].decode(errors="replace")
    print(f"FAIL: {what}; got {tail!r}")
    return 1


def tty_session(con: "Console", timeout: float) -> int:
    """The console is a terminal (AGAST #4254): rubout, Ctrl-C, $? = 130.

    Each step ends at a prompt, so a failed step does not derail the next.
    Returns the number of failed checks."""
    fails = 0
    # rzsh's own line editor (raw mode): DEL rubs out the X.
    con.type_bytes(b"echo abX\x7fc\r")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and "abc" in _lines(before_prompt(out)),
                 "rzsh's line editor: `echo abX<DEL>c` prints abc", out)

    # A cooked read: cat with no file reads stdin. The kernel's line
    # discipline echoes, rubs the X out (BS SP BS) and hands cat "hello".
    con.type_line("cat")
    time.sleep(1.0)                       # cat is now blocked in read(0)
    con.type_bytes(b"hellX\x7fo\r")
    out = con.expect(b"\x08 \x08o\r\nhello\n", timeout)
    fails += _ok(out is not None,
                 "cooked read(0): the kernel echoes, rubs out DEL and cat reads `hello`", out)
    # Ctrl-C while cat sleeps in read(0): ^C, cat killed, the prompt again.
    con.type_bytes(b"\x03")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and b"^C" in out,
                 "Ctrl-C kills cat blocked in read(0) and rzsh prompts", out)
    con.type_line("echo $?")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and "130" in _lines(before_prompt(out)),
                 "a command killed by Ctrl-C exits 130", out)

    # A redirected command and a pipeline get the terminal as a plain
    # command does: cooked, so the Ctrl-C is theirs and not a byte on stdin.
    for cmd, what in (("cat 2> /tmp/ctrlc-err", "a redirected command"),
                      ("cat | cat", "a pipeline")):
        con.type_line(cmd)
        time.sleep(1.0)                   # cat is now blocked in read(0)
        con.type_bytes(b"\x03")
        out = con.expect(PROMPT, timeout)
        fails += _ok(out is not None and b"^C" in out,
                     f"Ctrl-C kills {what} and rzsh prompts", out)
        con.type_line("echo $?")
        out = con.expect(PROMPT, timeout)
        fails += _ok(out is not None and "130" in _lines(before_prompt(out)),
                     f"{what} killed by Ctrl-C exits 130", out)

    # Ctrl-C ends a loop, whether it stops the command the loop runs or,
    # with builtins alone, is a key the shell reads between turns.
    for cmd, what in (("while true; do sleep 1; done", "a loop of commands"),
                      ("while pwd; do pwd; done > /dev/null", "a redirected loop"),
                      ("while echo; do echo turn; done", "a loop of builtins")):
        con.type_line(cmd)
        time.sleep(2.0)
        con.type_bytes(b"\x03")
        out = con.expect(PROMPT, timeout)
        fails += _ok(out is not None, f"Ctrl-C ends {what} and rzsh prompts", None)
        con.type_line("echo $?")
        out = con.expect(PROMPT, timeout)
        fails += _ok(out is not None and "130" in _lines(before_prompt(out)),
                     f"{what} ended by Ctrl-C exits 130", out)

    # Ctrl-C during a long-running program: spin computes in ring 3 and
    # never enters the kernel, so COM1's interrupt must kill it.
    con.type_line("/test/spin")
    out = con.expect(b"spin: running", timeout)
    fails += _ok(out is not None, "spin (a program that never ends) starts", out)
    time.sleep(1.0)
    con.type_bytes(b"\x03")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and b"^C" in out,
                 "Ctrl-C during a long-running program returns to rzsh", out)
    con.type_line("echo $?")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and "130" in _lines(before_prompt(out)),
                 "spin killed by Ctrl-C exits 130", out)

    # Ctrl-C at rzsh's prompt goes to its editor (raw mode: no ISIG), not
    # to the kernel: the shell survives it and runs the next command.
    con.type_bytes(b"junk\x03")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None, "Ctrl-C at the prompt: rzsh drops the line", out)
    con.type_line("echo still-here")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and "still-here" in _lines(before_prompt(out)),
                 "rzsh survives Ctrl-C at its prompt", out)

    # Ctrl-C between rzsh's tty_setattr (ISIG back on) and its spawn.
    # RZSH_DEBUG_TTY_WINDOW holds rzsh there, in a cooked read(0), so the
    # Ctrl-C lands in rzsh's own syscall every time. rzsh has handed the
    # console to its children, so the kernel drops it: rzsh is not killed
    # (init's shell mode would print "[init] Shell exited"), and the Enter
    # that ends the read lets it spawn cat. Last, as a failure ends the
    # session.
    con.type_line("RZSH_DEBUG_TTY_WINDOW=1")
    con.expect(PROMPT, timeout)
    con.type_line("cat /etc/motd")
    out = con.expect(b"rzsh: tty window", timeout)
    fails += _ok(out is not None, "rzsh stops between tty_setattr and spawn (debug hook)", out)
    time.sleep(1.0)                       # rzsh is now blocked in read(0)
    con.type_bytes(b"\x03")
    time.sleep(1.0)
    con.type_bytes(b"\r")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and b"Welcome to Harland!" in out,
                 "Ctrl-C between tty_setattr and spawn does not kill rzsh; cat runs", out)
    con.type_line("unset RZSH_DEBUG_TTY_WINDOW")
    con.expect(PROMPT, timeout)
    return fails


def progress_session(con: "Console", timeout: float) -> int:
    """Prove on the serial console that a long run prints before it ends.

    Each PROGRESS step waits for the run's first result line, confirms the
    shell has not prompted behind it (so the process that printed it is
    still alive), kills it with Ctrl-C, and checks the status is 130.
    Returns the number of failed checks."""
    fails = 0
    for cmd, needle, what in PROGRESS:
        started = time.monotonic()
        con.type_line(cmd)
        hit = con.expect_first([needle, PROMPT], timeout)
        if hit is None:
            fails += _ok(False, f"`{cmd}`: {what}; no first line within {timeout:.0f}s", None)
            con.type_bytes(b"\x03")
            con.expect(PROMPT, timeout)
            continue
        which, out = hit
        if which == 1:
            fails += _ok(False, f"`{cmd}`: {what}; the run finished before it printed", out)
            continue
        if con._find(PROMPT) is not None:
            fails += _ok(False, f"`{cmd}`: {what}; the prompt was already behind it", out)
            con.expect(PROMPT, timeout)
            continue
        printed = time.monotonic()
        con.type_bytes(b"\x03")
        killed = con.expect(PROMPT, timeout)
        fails += _ok(killed is not None,
                     f"`{cmd}`: {what}; first line {printed - started:.3f}s in, "
                     f"Ctrl-C {time.monotonic() - printed:.3f}s later", killed)
        con.type_line("echo $?")
        status = con.expect(PROMPT, timeout)
        fails += _ok(status is not None and "130" in _lines(before_prompt(status)),
                     f"`{cmd}`: the interrupted run exits 130", status)
    return fails


class HostUdp:
    """The host's end of the guest's UDP: a listener udp-send sends to
    (10.0.2.2:listen_port in the guest), and a sender into the hostfwd'd
    guest port, from one fixed source port udp-recv must print."""

    def __init__(self, fwd_port: int):
        self.fwd_port = fwd_port
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listen_port = self.listener.getsockname()[1]
        self.sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sender.bind(("127.0.0.1", 0))
        self.send_port = self.sender.getsockname()[1]

    def send(self, payload: bytes) -> None:
        self.sender.sendto(payload, ("127.0.0.1", self.fwd_port))

    def received(self, timeout: float) -> list[bytes]:
        """Every datagram the listener got within timeout of the first."""
        got = []
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.listener], [], [], left)[0]:
                return got
            got.append(self.listener.recv(4096))
            deadline = time.monotonic() + 0.5

    def close(self) -> None:
        self.listener.close()
        self.sender.close()


# The hostfwd's port. A port probed with bind(0) comes from the kernel's
# ephemeral range: until slirp bound it, any bind(0) could be handed it,
# another session's HostUdp listener included, which would then get this
# session's datagram-N feed. A claimed port is below that
# range, so no bind(0) is ever handed it, and is held under a per-port lock
# until the session ends, so two sessions sharing the lock dir never claim
# one. HOSTFWD_LOCK_DIR overrides /tmp, like SOCK_DIR.
FWD_PORT_FLOOR = 10000
PORT_PLACEHOLDER = "@PORT@"


class FwdPort:
    """A claimed hostfwd port: its number and the lock that holds it."""

    def __init__(self, port: int, lock: int):
        self.port = port
        self._lock = lock

    def release(self) -> None:
        if self._lock >= 0:
            os.close(self._lock)  # closing the fd drops its flock
            self._lock = -1


def _non_ephemeral_ports() -> list[int]:
    try:
        with open("/proc/sys/net/ipv4/ip_local_port_range") as f:
            low, high = (int(n) for n in f.read().split())
    except (OSError, ValueError):
        low, high = 32768, 60999  # Linux's default range
    ports = list(range(FWD_PORT_FLOOR, low)) or list(range(high + 1, 65536))
    random.shuffle(ports)
    return ports


def claim_fwd_port(lock_dir: str | None = None, candidates=None) -> FwdPort:
    """A UDP port for the hostfwd, outside the ephemeral range, free now,
    and locked until release(). Raises RuntimeError if none is."""
    lock_dir = os.path.join(lock_dir or os.environ.get("HOSTFWD_LOCK_DIR", "/tmp"), "rz_hostfwd")
    os.makedirs(lock_dir, exist_ok=True)
    for port in candidates if candidates is not None else _non_ephemeral_ports():
        lock = os.open(os.path.join(lock_dir, f"{port}.lock"), os.O_RDWR | os.O_CREAT, 0o666)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(("127.0.0.1", port))  # bound by something outside the lock?
        except OSError:
            os.close(lock)
            continue
        return FwdPort(port, lock)
    raise RuntimeError("no free UDP port below the ephemeral range for the hostfwd")


def _feed_until(con: "Console", host: HostUdp, payload: bytes, timeout: float) -> bytes | None:
    """Wait for the next prompt, sending `payload` into the hostfwd every
    half second meanwhile: a datagram before the guest's bind is dropped
    (no endpoint holds the port), so the first one that lands after it is
    the one udp-recv reports. None on a timeout, hang-up or panic."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        host.send(payload)
        out = con.expect(PROMPT, 0.5)
        if out is not None:
            # The copies still in flight land while no endpoint holds the
            # port (netd drops them), not on the next step's fresh bind.
            time.sleep(NET_SETTLE)
            return out
        if FATAL.search(con.buf):
            return None
    return None


def net_session(con: "Console", host: HostUdp, timeout: float) -> int:
    """The M2.10 checks (AGAST #4752); the number that failed. Each step
    ends at a prompt, so a failed step does not derail the next."""
    fails = 0
    if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
        print(f"FAIL: netd logged no lease ({NETD_CONFIGURED.decode().strip()} A) "
              f"within {timeout:.0f}s of the prompt")
        return 1
    # The rest of netd's line, and any prompt redraw, before the first command.
    con.drain(1.0)

    con.type_line("ping -c 3 10.0.2.2 ; echo $?")
    out = con.expect(PROMPT, timeout)
    pinged = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(out is not None
                 and sum(1 for line in pinged if PING_REPLY_RE.match(line)) == 3
                 and PING_LOSS in pinged
                 and any(PING_RTT_RE.match(line) for line in pinged)
                 and pinged[-1:] == ["0"],
                 "`ping -c 3 10.0.2.2`: three echoes through netd, the "
                 "3/3/0%-loss and rtt lines, and exit 0", out)

    # IPv6 address configuration: netd forms its link-local address, solicits
    # slirp's router and forms a fec0::/64 address from the advertisement
    # (SLAAC with DAD). The RS delay and two DAD timers take a few seconds
    # after link up, so the listing is polled. slirp's advertisement carries
    # no RDNSS option, so /sys/net/eth0/dns6 is host-tested only
    # (test_netsvc.ritz).
    addr6: list[str] = []
    for _ in range(ADDR6_POLLS):
        con.type_line("cat /sys/net/eth0/addr6")
        out = con.expect(PROMPT, timeout)
        addr6 = _listing(_lines(before_prompt(out))) if out is not None else []
        if any(line.startswith("fec0::") for line in addr6):
            break
        con.type_line("sleep 1")
        con.expect(PROMPT, timeout)
    fails += _ok(any(line.startswith("fe80::") for line in addr6)
                 and any(line.startswith("fec0::") for line in addr6),
                 "`cat /sys/net/eth0/addr6`: a link-local address and a fec0::/64 "
                 "address SLAAC formed from slirp's router advertisement", out)

    # IPv6: the same path over ICMPv6 to slirp's gateway fec0::2, from the
    # SLAAC address.
    con.type_line("ping -6 -c 3 fec0::2 ; echo $?")
    out = con.expect(PROMPT, timeout)
    pinged6 = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(out is not None
                 and sum(1 for line in pinged6 if PING6_REPLY_RE.match(line)) == 3
                 and PING_LOSS in pinged6
                 and any(PING_RTT_RE.match(line) for line in pinged6)
                 and pinged6[-1:] == ["0"],
                 "`ping -6 -c 3 fec0::2`: three ICMPv6 echoes through netd, "
                 "the 3/3/0%-loss and rtt lines, and exit 0", out)

    # `ip` prints the address record netd publishes, IPv6 half included:
    # -6 keeps only that family.
    con.type_line("ip -6 addr ; echo $?")
    out = con.expect(PROMPT, timeout)
    ip6 = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(any(IP6_GLOBAL_RE.match(line) for line in ip6)
                 and any(IP6_LINK_RE.match(line) for line in ip6)
                 and not any(line.startswith("inet ") for line in ip6)
                 and ip6[-1:] == ["0"],
                 "`ip -6 addr`: the fec0::/64 address with scope global and the "
                 "fe80:: one with scope link, no IPv4, and exit 0", out)
    con.type_line("ip -6 route ; echo $?")
    out = con.expect(PROMPT, timeout)
    route6 = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(route6 == IP6_ROUTES + ["0"],
                 "`ip -6 route`: fec0::/64, fe80::/64 and `default via fe80::2`, "
                 "and exit 0", out)
    con.type_line("ip -4 neigh ; echo $?")
    out = con.expect(PROMPT, timeout)
    neigh = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(any(IP_NEIGH_RE.match(line) for line in neigh) and neigh[-1:] == ["0"],
                 "`ip -4 neigh`: the gateway 10.0.2.2 with its MAC, REACHABLE, "
                 "and exit 0", out)

    # /sys/net is netd's prefix, served through the kernel's service mount:
    # each cat is one forwarded read, and a ping moves the
    # counter. Read before, ping once, read again.
    con.type_line("cat /sys/net/eth0/rx_packets")
    out = con.expect(PROMPT, timeout)
    before = _trailing_int(_lines(before_prompt(out))) if out is not None else None
    con.type_line("ping -c 1 10.0.2.2 ; echo $?")
    out = con.expect(PROMPT, timeout)
    one = _listing(_lines(before_prompt(out))) if out is not None else []
    fails += _ok(out is not None
                 and sum(1 for line in one if PING_REPLY_RE.match(line)) == 1
                 and one[-1:] == ["0"],
                 "`ping -c 1 10.0.2.2` through netd: one echo and exit 0", out)
    con.type_line("cat /sys/net/eth0/rx_packets")
    out = con.expect(PROMPT, timeout)
    after = _trailing_int(_lines(before_prompt(out))) if out is not None else None
    fails += _ok(before is not None and after is not None and after > before,
                 f"`cat /sys/net/eth0/rx_packets` grew after a ping ({before} -> {after})",
                 out)
    con.type_line("cat /sys/net/eth0/mac")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None
                 and any(MAC_RE.match(line) for line in _listing(_lines(before_prompt(out)))),
                 "`cat /sys/net/eth0/mac` reads a MAC address", out)
    con.type_line("cat /sys/net/arp")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and b"10.0.2.2" in out,
                 "`cat /sys/net/arp` lists the gateway's neighbour", out)
    # /sys/net/tcp is netd's one TCP counter block, generated on read
    # No TCP traffic has been wired into the loop yet, so
    # every value is zero; the file and its keys are what this checks.
    con.type_line("cat /sys/net/tcp")
    out = con.expect(PROMPT, timeout)
    tcp = _listing(_lines(before_prompt(out))) if out is not None else []
    tcp_keys = {line.split(" ")[0] for line in tcp if " " in line}
    want_tcp = {"active_opens", "passive_opens", "established", "closed",
                "retransmits", "rto_expiries", "keepalive_probes",
                "zero_window_probes", "resets_sent", "resets_received",
                "drops_checksum", "drops_no_listener", "drops_backlog_full",
                "drops_half_open_full", "drops_malformed", "connections",
                "time_wait", "bytes_in", "bytes_out"}
    fails += _ok(out is not None and tcp_keys == want_tcp,
                 "`cat /sys/net/tcp` lists the TCP counters", out)
    # A service directory lists through the same getdents64/readdir path:
    # the kernel forwards one LIST request and parses its children.
    con.type_line("ls -1 /sys/net")
    out = con.expect(PROMPT, timeout)
    entries = _entries(_listing(_lines(before_prompt(out)))) if out is not None else set()
    # resolvd's /sys/net/dns is a mount nested in netd's: it is
    # listed once resolvd is up, and the resolvd boot checks it.
    fails += _ok(entries - {"dns"} == {"eth0", "arp", "ndp", "sockets", "tcp", "procs", "links", "version"},
                 "`ls -1 /sys/net` lists eth0, arp, ndp, sockets, tcp, procs, links and version", out)
    # links is every interface's counters in one read: "name rx_bytes
    # rx_packets tx_bytes tx_packets drops", one line per interface.
    con.type_line("cat /sys/net/links")
    out = con.expect(PROMPT, timeout)
    links = _listing(_lines(before_prompt(out))) if out is not None else []
    eth0 = [line.split() for line in links if line.startswith("eth0 ")]
    fails += _ok(len(eth0) == 1 and len(eth0[0]) == 6 and all(f.isdigit() for f in eth0[0][1:]),
                 "`cat /sys/net/links` holds eth0's five counters", out)
    con.type_line("ls -1 /sys/net/eth0")
    out = con.expect(PROMPT, timeout)
    entries = _entries(_listing(_lines(before_prompt(out)))) if out is not None else set()
    fails += _ok(entries == {"addr", "addr6", "dns6", "mac", "rx_packets", "tx_packets", "rx_bytes", "tx_bytes", "rx_otherhost", "drops"},
                 "`ls -1 /sys/net/eth0` lists the interface's files", out)
    # The parent lists the service's prefix: /sys/net is a
    # child of /sys that opens, so a listing of /sys must name it, and only
    # children that open. The listing and the lookup read one mount registry.
    con.type_line("ls -1 /sys")
    out = con.expect(PROMPT, timeout)
    entries = _entries(_listing(_lines(before_prompt(out)))) if out is not None else set()
    fails += _ok(entries == {"klog", "proc", "cpu", "mem", "pci", "irq", "net", "boot", "storage", "vm", "syscall", "job", "pool"},
                 "`ls -1 /sys` lists every child, net included", out)

    con.type_line(f"udp-send 10.0.2.2 {host.listen_port} hello ; echo $?")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and _listing(_lines(before_prompt(out))) == ["0"],
                 f"`udp-send 10.0.2.2 {host.listen_port} hello` exits 0", out)
    got = host.received(10.0)
    fails += _ok(got == [b"hello"],
                 f"the host listener on {host.listen_port} got one datagram `hello` (got {got!r})")

    port = host.fwd_port
    want = _from_line(host.send_port, b"datagram-1")
    con.type_line(f"udp-recv {port} ; echo $?")
    out = _feed_until(con, host, b"datagram-1", timeout)
    # The supported inbound path: slirp binds the hostfwd's host port and
    # re-originates the datagram in the guest. ICMP has no hostfwd, so the
    # host pinged nothing in (RING2_NET.md "Reaching the guest from the
    # host"); this UDP delivery is the check.
    fails += _ok(out is not None and _listing(_lines(before_prompt(out))) == [want.decode(), "0"],
                 f"`udp-recv {port}` prints the host's datagram through hostfwd=udp "
                 f"(`{want.decode()}`) and exits 0: the supported inbound path", out)

    # Two live binds of one port. The job and the next command race to bind
    # it, so neither is assumed first: the second one exits 17 with
    # Errno.Exist and the other gets the datagram, whichever it is. Nothing
    # is sent until that Errno.Exist is on the console: a datagram before
    # it would let the first holder take it, close the port and leave the
    # second bind nothing to collide with.
    start = len(con.seen)
    con.type_line(f"udp-recv {port} &")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and re.search(rb"\[1\] [0-9]+", out) is not None,
                 f"`udp-recv {port} &` starts a background job", out)
    want = _from_line(host.send_port, b"datagram-2")
    con.type_line(f"udp-recv {port} ; echo fg=$?")
    if EXIST_LINE not in con.seen[start:] and con.expect(EXIST_LINE, timeout) is None:
        print(f"FAIL: neither bind of live port {port} answered Errno.Exist within {timeout:.0f}s")
        return fails + 1
    fg = _feed_until(con, host, b"datagram-2", timeout)
    con.type_line("wait ; echo job=$?")
    job = _feed_until(con, host, b"datagram-2", timeout)
    phase = con.seen[start:]
    statuses = sorted(re.findall(rb"(?:fg|job)=([0-9]+)", phase))
    fails += _ok(fg is not None and job is not None and phase.count(EXIST_LINE) == 1
                 and phase.count(want) == 1 and statuses == [b"0", b"17"],
                 f"a second bind of live port {port} exits 17 with Errno.Exist while the "
                 f"first holds it and gets the datagram", phase)

    # A new process each time: its attachment and process slot are the ones
    # the last run freed, and the port its net_close freed binds again.
    for i in range(3, 9):
        payload = b"datagram-%d" % i
        want = _from_line(host.send_port, payload)
        con.type_line(f"udp-recv {port} ; echo $?")
        out = _feed_until(con, host, payload, timeout)
        fails += _ok(out is not None and _listing(_lines(before_prompt(out))) == [want.decode(), "0"],
                     f"`udp-recv {port}` run {i - 2} of 6 from a new process rebinds the port "
                     f"and prints `{want.decode()}` (no Errno.Exist)", out)
    return fails


# A paste into a busy reader. The console's input queue holds
# 16 KiB; bytes past it are dropped and counted, and the reader sees the
# count (TtyAttrs.overruns, termsession's KeyReader.take_overruns).
# /test/paste_check reads nothing for 3 s after `ready`, then reports what it
# read; `paste_check overrun` reads nothing until the queue has overrun and
# the input has stopped, however long the paste takes to land. The paste
# goes to the socket at once: QEMU's COM1 takes bytes from it only as its
# FIFO has room, so none is lost before the kernel's queue.
PASTE_QUEUE = 16384
# The overrun paste stops this long partway, past paste_check's 3 s: a fixed
# busy window would end inside it and read the whole paste.
PASTE_STALL = 4.0
PASTE_RESULT = re.compile(rb"paste_check: (\d+) bytes sum (\d+) overrun (\d+)")


def _paste_bytes(n: int) -> bytes:
    """n printable bytes, a..z repeating: no control byte for the console."""
    return bytes(97 + i % 26 for i in range(n))


def _paste(con: "Console", n: int, timeout: float, cmd: str = "/test/paste_check",
           stall_at: int = 0):
    """Paste n bytes into paste_check: (bytes read, their sum, overrun), or
    None if it never got ready or never reported. With stall_at, the first
    stall_at bytes go, then PASTE_STALL seconds of nothing, then the rest:
    a paste that outlasts paste_check's PASTE_BUSY_MS, as one does when the
    host is loaded."""
    con.type_line(cmd)
    if con.expect(b"paste_check: ready", timeout) is None:
        return None
    data = _paste_bytes(n)
    try:
        if stall_at:
            con.conn.sendall(data[:stall_at])
            time.sleep(PASTE_STALL)
            data = data[stall_at:]
        con.conn.sendall(data)
    except (BrokenPipeError, ConnectionResetError):
        return None
    out = con.expect(PROMPT, timeout)
    m = PASTE_RESULT.search(out or b"")
    return tuple(int(g) for g in m.groups()) if m else None


def paste_session(con: "Console", timeout: float) -> int:
    """A paste that fits the queue arrives whole; a larger one is dropped
    past the queue, and the reader is told how much. Returns the failures."""
    fails = 0
    fit = 8192                              # half the 16 KiB queue
    got = _paste(con, fit, timeout)
    fails += _ok(got == (fit, sum(_paste_bytes(fit)), 0),
                 f"an {fit}-byte paste into a busy reader arrives whole, no overrun",
                 repr(got).encode())
    big = PASTE_QUEUE + 3616
    got = _paste(con, big, timeout, cmd="/test/paste_check overrun", stall_at=fit)
    fails += _ok(got is not None and got[2] > 0 and got[0] + got[2] == big
                 and got[0] >= PASTE_QUEUE,
                 f"a {big}-byte paste: the queue keeps {PASTE_QUEUE} and the reader "
                 f"sees the rest as an overrun", repr(got).encode())
    return fails


SHELL_PID = re.compile(rb"PID: (\d+)")
JOB_NOTICE = re.compile(rb"\[\d+\] (\d+)")


# A line strace prints: when and where a call was made, its arguments, and its
# result (a number or an errno's name) with how long it took, or `?` for one
# that never returns; or how many events the trace overwrote.
STRACE_LINE = re.compile(
    r"\d+\.\d{6} cpu\d+(>bsp)? [A-Z][A-Za-z0-9]*\([-0-9a-fx, ]*\) = "
    r"((-?\d+|E[A-Z0-9]+) \d+\.\dus|\?)|lost \d+")
# A shell that sleeps, long enough for strace to attach, and then moves: the
# calls strace shows are the ones after the attach.
TRACED = "rzsh -c 'sleep 6; cd /tmp' &"
STRACE_EXIT = re.compile(r".* Exit\(0\) = \?")


# A program traced from its first instruction: its file's Open comes before
# the first Read of that file's fd, its Exit last, its output where it went
# untraced, and `$?` is its own.
STRACE_CAT = "strace -- cat /etc/motd; echo strace=$?"
STRACE_STATUS = "strace -- cat /no/such; echo strace=$?"
STRACE_OPEN = re.compile(r".* Open\(.*\) = (\d+) \d+\.\dus")


def cmdline_session(con: "Console", timeout: float) -> int:
    """A process keeps its argv, and the shell may trace it: `sleep 60 &`
    runs in the background, its job notice names its pid, and
    /sys/proc/<pid>/cmdline reads `sleep`, NUL, `60`. Then
    strace_session(). Returns the failures."""
    con.type_line("sleep 60 &")
    out = con.expect(PROMPT, timeout)
    job = JOB_NOTICE.search(out or b"")
    if _ok(job is not None, "`sleep 60 &`: prints its job notice", out):
        return 1
    pid = job.group(1).decode()
    cat = f"cat /sys/proc/{pid}/cmdline"
    con.type_line(cat)
    out = con.expect(PROMPT, timeout)
    fails = _ok(out is not None and b"sleep\x0060\n" in out.replace(b"\r", b""),
                f"`{cat}`: the cmdline is `sleep`, NUL, `60`", out)
    con.type_line(f"kill {pid}")
    if con.expect(PROMPT, timeout) is None:
        fails += _ok(False, "`kill`: ends the background sleep")
    con.type_line("wait")
    if con.expect(PROMPT, timeout) is None:
        fails += _ok(False, "`wait`: reaps the background sleep")
    return fails + strace_session(con, timeout) + strace_program_session(con, timeout)


def strace_session(con: "Console", timeout: float) -> int:
    """`strace -p` follows a running process: TRACED's calls after its sleep,
    its Exit last, and strace exits 0 with it. On the shell itself, asleep
    until strace is done, Ctrl-C ends strace with 130 and lets the shell go,
    so the next strace attaches too. (Ctrl-C ends every process under the
    shell, so no background job could be attached to again.) Returns the
    failures."""
    con.type_line(TRACED)
    out = con.expect(PROMPT, timeout)
    job = JOB_NOTICE.search(out or b"")
    if _ok(job is not None, f"`{TRACED}`: prints its job notice", out):
        return 1
    strace = f"strace -p {job.group(1).decode()}; echo strace=$?"
    con.type_line(strace)
    out = con.expect(PROMPT, timeout)
    printed = _listing(_lines(before_prompt(out))) if out is not None else []
    calls = printed[:-2]
    fails = _ok(len(printed) > 2 and printed[-1] == "strace=0"
                and STRACE_EXIT.fullmatch(printed[-2])
                and all(STRACE_LINE.fullmatch(ln) for ln in printed[:-1])
                and any(" Chdir(" in ln for ln in calls),
                f"`{strace}`: prints the calls made after it attached, to the exit, and exits 0",
                out)
    con.type_line("pid")
    out = con.expect(PROMPT, timeout)
    shell = SHELL_PID.search(out or b"")
    if _ok(shell is not None, "`pid`: names the shell's pid", out):
        return fails + 1
    strace = f"strace -p {shell.group(1).decode()}"
    for again in ("", " again"):
        con.type_line(strace)
        time.sleep(1.0)                   # strace is now asleep in its read
        con.type_bytes(b"\x03")
        out = con.expect(PROMPT, timeout)
        fails += _ok(out is not None and b"^C" in out and b"strace:" not in out,
                     f"`{strace}`{again}: attaches, and Ctrl-C ends it", out)
    con.type_line("echo $?")
    out = con.expect(PROMPT, timeout)
    fails += _ok(out is not None and "130" in _lines(before_prompt(out)),
                 "strace ended by Ctrl-C exits 130", out)
    return fails


def _traces_a_whole_cat(printed: list[str]) -> bool:
    """`printed` is STRACE_CAT's: the motd and the trace of all cat did."""
    calls = [ln for ln in printed if STRACE_LINE.fullmatch(ln)]
    opened = [(i, m.group(1)) for i, ln in enumerate(calls) if (m := STRACE_OPEN.fullmatch(ln))]
    if not opened or not STRACE_EXIT.fullmatch(calls[-1]):
        return False
    at, fd = opened[-1]
    reads = [i for i, ln in enumerate(calls) if f" Read({fd}, " in ln]
    return (bool(reads) and at < reads[0] and printed[-1] == "strace=0"
            and "Welcome to Harland!" in printed)


def strace_program_session(con: "Console", timeout: float) -> int:
    """`strace -- CMD` runs CMD, prints its calls from the first to its Exit,
    and exits with its status; a CMD there is none of is 127. Returns the
    failures."""
    fails = 0
    for line, holds, what in (
            (STRACE_CAT, _traces_a_whole_cat,
             "cat's output, its Open before its first Read, its Exit last, and its status"),
            (STRACE_STATUS,
             lambda p: p[-1:] == ["strace=1"] and any(" Exit(1) = ?" in ln for ln in p),
             "exits with the program's own failure"),
            ("strace -- no-such-program; echo strace=$?",
             lambda p: p == ["strace: no-such-program: command not found", "strace=127"],
             "a program there is none of is 127, as the shell has it"),
            ("strace; echo strace=$?",
             lambda p: "strace -- CMD" in " ".join(p) and p[-1:] == ["strace=2"],
             "prints its usage")):
        con.type_line(line)
        out = con.expect(PROMPT, timeout)
        printed = _listing(_lines(before_prompt(out))) if out is not None else []
        fails += _ok(holds(printed), f"`{line}`: {what}", out)
    return fails


def scripted_session(con: "Console", timeout: float, services: int = 5) -> int | None:
    """The whole session but `exit`: SESSION on an image with `services`
    services, then the process, terminal, paste and progress checks. The
    number of failed checks; None when a SESSION command never came back to
    its prompt."""
    steps = [services_step(services) if step[0] == SVCD_LOG else step for step in SESSION]
    fails, answered = play_steps(con, steps, timeout)
    if not answered:
        return None
    fails += cmdline_session(con, timeout)
    fails += tty_session(con, timeout)
    fails += paste_session(con, timeout)
    if PROGRESS:
        fails += progress_session(con, timeout)
    return fails


def rdb_serial(base: str | None) -> list[str]:
    """COM2 on the FIFOs BASE.in (to the guest) and BASE.out (from it), made
    here when missing; nothing when base is unset or empty (RDB_PIPE)."""
    if not base:
        return []
    for end in (base + ".in", base + ".out"):
        if not os.path.exists(end):
            os.mkfifo(end)
    return ["-chardev", f"pipe,id=rdb,path={base}",
            "-device", "isa-serial,chardev=rdb,iobase=0x2f8,irq=3"]


def play_steps(con, steps, timeout: float) -> tuple[int, bool]:
    """Type each step's command and check its output (SESSION's step shape).

    Returns (status, answered): status 1 if any check failed; answered is
    False once a prompt never came, and no later step is typed. A step's
    fifth field is its own wait in seconds, in place of `timeout`; such a
    step prints its elapsed seconds on PASS, so a log shows the margin.
    """
    rc = 0
    for step in steps:
        cmd, what, check = step[:3]
        prompt = step[3] if len(step) > 3 and step[3] is not None else PROMPT
        own = step[4] if len(step) > 4 else None
        wait = timeout if own is None else own
        con.type_line(cmd)
        start = time.monotonic()
        out = con.expect(prompt, wait)
        took = time.monotonic() - start
        if out is None:
            print(f"FAIL: `{cmd}`: no {marker_name(prompt)} prompt afterwards within {wait:.0f}s")
            return 1, False
        out = before_prompt(out, prompt)
        lines = _after_echo(_lines(out), out, cmd)
        if check(lines):
            margin = "" if own is None else f" ({took:.1f}s of {own:.0f}s)"
            print(f"PASS: `{cmd}`: {what}{margin}")
        else:
            print(f"FAIL: `{cmd}`: {what}; got {lines!r}")
            rc = 1
    return rc, True


def main(argv: list[str]) -> int:
    net = argv[:2] == ["--net", "auto"]
    if net:
        argv = argv[2:]
    reboot = argv[:1] == ["--reboot"]
    if reboot:
        argv = argv[1:]
    if len(argv) < 4 or argv[2] != "--":
        print("usage: shell_session.py [--net auto | --reboot] LOG TIMEOUT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout, qemu = argv[0], float(argv[1]), argv[3:]
    try:
        com2 = rdb_serial(os.environ.get("RDB_PIPE"))
    except OSError as e:
        print(f"SETUP ERROR: RDB_PIPE FIFOs: {e}", file=sys.stderr)
        return 3
    fwd = host = None
    if net:
        if not any(PORT_PLACEHOLDER in a for a in qemu):
            print(f"usage: --net auto needs {PORT_PLACEHOLDER} in QEMU_ARGV's hostfwd", file=sys.stderr)
            return 2
        try:
            fwd = claim_fwd_port()
        except (OSError, RuntimeError) as e:
            print(f"SETUP ERROR: hostfwd port: {e}", file=sys.stderr)
            return 3
        qemu = [a.replace(PORT_PLACEHOLDER, str(fwd.port)) for a in qemu]
        host = HostUdp(fwd.port)

    # Under /tmp, not $TMPDIR: a gate's TMPDIR is deep enough to overrun
    # sun_path's 107 bytes.
    # SOCK_DIR overrides it where /tmp is private or full (a room's unit).
    sock_dir = tempfile.mkdtemp(prefix="rz_shell_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={sock_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    qemu += com2
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3
    rc = 0
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
            print(f"FAIL: QEMU never connected its serial port {err.strip()}")
            return 1
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if con.expect(PROMPT, timeout) is None:
                print(f"FAIL: no rzsh prompt on the serial console (waited up to "
                      f"{timeout:.0f}s; the guest stopped, panicked or hung up)")
                return 1
            print("PASS: rzsh prompt on the serial console")
            if reboot:
                return reboot_session(con, proc, timeout)
            if host is not None:
                if net_session(con, host, timeout):
                    rc = 1
            else:
                fails = scripted_session(con, timeout)
                if fails is None:
                    return 1
                rc = 1 if fails else 0
            con.type_line("exit")
            tail = con.drain(timeout)
            ok_exit = _in_order(tail, EXIT_MARKERS)
            try:
                qrc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                qrc = None
            if ok_exit and qrc == 0:
                print("PASS: `exit`: rzsh returns to init's shell mode "
                      "(\"[init] Shell exited\"), then init exits, the keys are wiped and the VM powers off")
            else:
                print(f"FAIL: `exit`: want Goodbye!, [init] Shell exited, init's exit, the key wipe, in that "
                      f"order, and a power-off "
                      f"(QEMU status 0); got QEMU status {qrc}, "
                      f"tail {tail[-200:].decode(errors='replace')!r}")
                rc = 1
    finally:
        end_qemu(proc)
        srv.close()
        if host is not None:
            host.close()
        if fwd is not None:
            fwd.release()
        try:
            os.unlink(sock_path)
            os.rmdir(sock_dir)
        except OSError:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
