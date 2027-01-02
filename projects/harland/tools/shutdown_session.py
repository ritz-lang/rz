"""`poweroff` and `reboot` typed at the console (session_suite.py;
docs/SUPERVISOR.md 16.3): init has svcd stop the services before the machine
ends. No command is answered meanwhile, so the services write to the console
in these suites. Four services of their own run beside the image's:

  end_base, end_mid, end_top   each depends on the one before and takes a
                               moment to drain, so they stop last started
                               first, each once the one after it has ended
  end_stuck                    never drains and may take a minute to: it is
                               ended when its share of the time is over, and
                               holds up neither the others nor the machine.
                               It counts until then, so its log shows whether
                               its last lines were stored, and is started by
                               the test, as they would run through the output
                               of the ones before it

In poweroff_checks `end_room@porch` runs too, an instance of a template, which
svcd supervises from a record and not from a manifest of the image. The
console may not make one: `end_maker`, a one-shot, does.

busy_checks ends a machine that is in the middle of something: someone is
logged in over ssh, and `update-check` waits for the channel's server, which
takes a connection and never says a word, through `updated` and the fetcher.
A file was just written to a pool that `goliathd`, a root-critical service,
serves and has not made durable yet.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from session_guest import Guest
from shell_session import kernel_lines_apart
from ssh_logins_session import LISTENING, Login

CHAIN = ("end_base", "end_mid", "end_top")
STUCK = "end_stuck"
TEMPLATE = "end_room@"
ROOM = TEMPLATE + "porch"
MAKER = "end_maker"
# health_probe's count on the console, and in a log, where each line is stamped.
SAID = re.compile(rb"\[health_probe\] count (\d+)")
LOGGED = re.compile(r"Z \[health_probe\] count (\d+)")


def _manifest(name: str, mode: str, deps: str = "", drain_ms: int = 5000) -> str:
    return (f'# One of the services shutdown_session.py has the machine end with.\n'
            f'name = "{name}"\nexec = "/test/health_probe"\nargs = ["{mode}"]\n'
            f'control = true\ndrain_ms = {drain_ms}\n{deps}')


MANIFESTS = {
    "end_base": _manifest("end_base", "drain"),
    "end_mid": _manifest("end_mid", "drain", 'requires = ["end_base"]\n'),
    "end_top": _manifest("end_top", "drain", 'after = ["end_mid"]\n'),
    STUCK: _manifest(STUCK, "count", "enabled = false\n", drain_ms=60000),
    TEMPLATE: _manifest(TEMPLATE, "drain", '[instance]\nroot = "/var/rooms"\n'),
    MAKER: f'''# Makes {ROOM}: its one right at svcd is on the template.
name = "{MAKER}"
exec = "/bin/svc"
args = ["instance", "create", "{ROOM}"]
kind = "oneshot"

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["instances"]
template = "{TEMPLATE.rstrip("@")}"
''',
}

# The pool of a service (session_fixtures.served_pool), and what is written
# there just before the machine ends, sooner than goliathd commits by itself
# (goliathd/src/pool.ritz COMMIT_WINDOW_NS).
POOL = "/srv/pool"
LAST_FILE, LAST_WORDS = f"{POOL}/last", "written at the last moment"
STORE = "goliathd"
STORE_MANIFEST = f'''# Serves the disk busy_checks writes to (shutdown_session.py).
name = "{STORE}"
exec = "/bin/goliathd"
args = ["--format", "{POOL}"]
root_critical = true
control = true
serves = ["storage"]

[[cap]]
kind = "device"
class = "block"
rights = ["assign"]
'''

# What the whole stop may take (init_shutdown.ritz SERVICES_MS), and what the
# console and a loaded host may add.
LIMIT_SECS = 10.0
# The services at work in busy_checks. None has a drain to wait for.
CHECK = "update-check"
BUSY = (CHECK, "updated", "updatefetch", "sshd")
SLACK_SECS = 5.0
# What stopping them may take, none having a drain: no wait runs to its end.
AT_ONCE_MS = 4000
STOPPED = re.compile(rb"\[svcd\] stopped ([\w@-]+) pid \d+")
TOOK = re.compile(rb"\[init\] svcd passed: every service has stopped, in (\d+) ms")
SVCD_AGAIN = re.compile(rb"\[init\] (?:svcd started|restarting svcd)")
KERNEL_TAKES_IT = {"poweroff": b"[syscall] ACPI poweroff requested",
                   "reboot": b"[syscall] reboot requested"}


def _start_all(guest: Guest) -> None:
    guest.typed(f"svc start {STUCK}")
    for name in (*CHAIN, STUCK):
        guest.wait_for(f"[svcd] {name} is ready".encode(), f"{name} is not ready")
    guest.wait_for(b"[svcd] started netd ", "svcd did not start netd")


def _services_end(guest: Guest, command: str) -> tuple[bytes, list[str]]:
    """Type `command`: init has svcd stop the services within the limit, and
    the kernel is asked to end the machine. What the console said meanwhile,
    and the services in the order they stopped."""
    guest.settle()
    began = time.monotonic()
    guest.con.type_line(command)
    asked = guest.con.expect(KERNEL_TAKES_IT[command], LIMIT_SECS + SLACK_SECS)
    took = time.monotonic() - began
    seen = kernel_lines_apart(asked or guest.con.buf)
    guest.verdict(asked is not None, f"`{command}`: the services delay it {LIMIT_SECS:.0f} s "
                  "at most", f"no {KERNEL_TAKES_IT[command].decode()!r} after {took:.1f} s: "
                  f"{seen[-600:].decode(errors='replace')}")
    guest.verdict(f"[init] {command}: stopping the services".encode() in seen,
                  f"`{command}`: init takes the request", seen[-600:].decode(errors="replace"))
    whole = TOOK.search(seen)
    guest.verdict(whole is not None and int(whole[1]) <= LIMIT_SECS * 1000,
                  f"`{command}`: svcd answers within the limit",
                  whole[0].decode() if whole else "no answer")
    return seen, [m[1].decode() for m in STOPPED.finditer(seen)]


def _machine_ends(guest: Guest, command: str) -> None:
    guest.con.drain(guest.timeout)
    status = guest.ended()
    guest.verdict(status == 0, f"`{command}`: the machine ends", f"QEMU status {status}")


def _start_room(guest: Guest) -> None:
    guest.wait_for(f"[svcd] passed: {ROOM} is made".encode(), f"{MAKER} did not make {ROOM}")
    guest.typed(f"svc enable --now {ROOM}")
    guest.wait_for(f"[svcd] {ROOM} is ready".encode(), f"{ROOM} is not ready")


def ends_in_order(guest: Guest, command: str) -> tuple[bytes, list[str]]:
    """Type `command`: the services stop in reverse order and within the
    limit, and then the machine ends. What _services_end saw."""
    _start_all(guest)
    seen, stopped = _services_end(guest, command)
    chain = [name for name in stopped if name in CHAIN]
    guest.verdict(chain == list(reversed(CHAIN)), f"`{command}`: services stop in reverse order, "
                  "each once", f"stopped: {stopped}")
    for name in CHAIN:
        guest.verdict(f"[svcd] {name} drained".encode() in seen, f"`{command}`: {name} drained first")
    late = f"[svcd] {STUCK} did not stop in time".encode()
    guest.verdict(seen.count(late) == 1, f"`{command}`: the stuck one is ended at its limit")
    guest.verdict(stopped[-1:] == [STUCK] and "netd" in stopped,
                  f"`{command}`: it holds none of the others up, the image's own among them",
                  f"stopped: {stopped}")
    guest.verdict(b"the last logs are not stored" not in seen,
                  f"`{command}`: svcstore stores the last logs at once")
    guest.verdict(SVCD_AGAIN.search(seen) is None, f"`{command}`: init starts no svcd again")
    _machine_ends(guest, command)
    return seen, stopped


def busy_checks(guest: Guest, port: int, account: str, key: Path) -> None:
    """`poweroff` while `account` is logged in over ssh at the host's `port`
    with `key`, and a check for updates is under way."""
    guest.wait_for(LISTENING, "sshd did not listen")
    login = Login(guest, port, account, key)
    said = login.run("true")
    guest.verdict("over-0" in said, "a login over ssh is open", said)
    guest.typed(f"svc start {CHECK} &")     # it waits for the check to end
    guest.wait_for(b"[svcd] started updatefetch ", f"{CHECK} had nothing fetched")

    guest.typed(f"svc start {STORE}")       # done once it serves the pool
    guest.typed(f"echo {LAST_WORDS} > {LAST_FILE}")
    seen, stopped = _services_end(guest, "poweroff")
    for name in BUSY:
        guest.verdict(stopped.count(name) == 1, f"{name}, at work, is stopped once",
                      f"stopped: {stopped}")
    guest.verdict("sshd" in stopped and "netd" in stopped[stopped.index("sshd"):],
                  "sshd stops before the network it came after", f"stopped: {stopped}")
    # That it stopped may not have reached the console by the end.
    guest.verdict(STORE not in stopped[:-1], "the root-critical service stops last",
                  f"stopped: {stopped}")
    whole = TOOK.search(seen)
    guest.verdict(whole is not None and int(whole[1]) < AT_ONCE_MS,
                  "with no service to wait for, they stop at once",
                  whole[0].decode() if whole else "no answer")
    guest.verdict(b"did not stop in time" not in seen and b"would not end" not in seen,
                  "and none outlasts its time", seen[-600:].decode(errors="replace"))
    _machine_ends(guest, "poweroff")
    login.kill()
    guest.power_on()
    guest.typed(f"svc start {STORE}")
    guest.run(f"cat {LAST_FILE}", "a file written just before is on the disk a service serves",
              lambda lines: LAST_WORDS in lines)


def poweroff_checks(guest: Guest) -> None:
    """ends_in_order, with an instance of a template among the services, and
    the next boot has every line the services wrote until they were ended."""
    _start_room(guest)
    seen, stopped = ends_in_order(guest, "poweroff")
    guest.verdict(stopped.count(ROOM) == 1 and f"[svcd] {ROOM} drained".encode() in seen,
                  f"`poweroff`: {ROOM}, an instance, drained and stopped with them",
                  f"stopped: {stopped}")
    said = max((int(n) for n in SAID.findall(kernel_lines_apart(guest.con.seen))), default=0)
    guest.power_on()
    guest.run(f"svc logs -n 200 {STUCK}", f"{STUCK}'s last line before the poweroff is on the disk",
              lambda lines: 0 < said == _last_of_first_run(lines))


def _last_of_first_run(lines: list[str]) -> int:
    """The number the first run in `lines` got to: the next starts at 1."""
    last = 0
    for n in map(int, LOGGED.findall("\n".join(lines))):
        if n <= last:
            break
        last = n
    return last
