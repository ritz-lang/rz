#!/usr/bin/env python3
"""Session suites: many typed-at-rzsh tests in one boot of the image.

    session_suite.py [--out DIR] --work DIR --timeout SECS --kernel F --loader F
                     --bin-dir D --test-dir D --ovmf F [--ovmf-vars F]
                     SUITE[/TEST]... -- QEMU_ACCEL_ARGS...

tools/session_suite.sh finds the image and calls this. SUITES names each
suite: one machine, one boot, and its tests in order. Where a boot suite
(boot_suite.py) has init run guest programs, a test here is a session the
host plays on the guest's console, with host servers beside it
(session_fixtures.py). It is reported the same way: this module writes the
SUITE and TEST lines init would, so boot_suite.run_suites splits the log,
boots again past a test that killed the guest, reruns a failure alone and
writes suite-results.tsv, whose rows ci_local.py reports as steps.

`SUITE/TEST` picks tests of a suite; `SUITE` is all of them. A boot starts
only the fixtures its tests name.

Between tests: a test plays in an rzsh of its own, so its exports and its
cwd end with it, and /tmp is emptied after it. A test marked `console` plays
at init's own shell instead. A failure leaves the console at a prompt for
the next test (Ctrl-C); a guest that gives none is dead, which is a CRASH.

NIC=virtio|e1000e replaces the NIC of a suite that has one, for debugging.

Exit: 0 every test passed; 1 one did not, or a boot failed; 3 QEMU could
not be started, or a test needs an OpenSSH the host lacks.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PROJECTS = TOOLS.parents[1]
ROOT = PROJECTS.parent
# The sessions kept beside what they test, by the path ritz0_scope.py finds
# them by.
for _path in ("projects/tempest/tools/dump_session.py", "projects/rperf/tools/indium_session.py"):
    sys.path.insert(0, str((ROOT / _path).parent))
sys.path.insert(0, str(TOOLS))

import boot_suite  # noqa: E402
import deckard_session  # noqa: E402
import deckard_ssh_session  # noqa: E402
import dig_session  # noqa: E402
import dns_acceptance_session  # noqa: E402
import dump_session  # noqa: E402
import grab_session  # noqa: E402
import indium_session  # noqa: E402
import program_session  # noqa: E402
import resolvd_session  # noqa: E402
import resolve_session  # noqa: E402
import services_session  # noqa: E402
import session_fixtures as fixtures  # noqa: E402
import shell_session  # noqa: E402
import shutdown_session  # noqa: E402
import ssh_elevation_session  # noqa: E402
import ssh_logins_session  # noqa: E402
import sshd_session  # noqa: E402
import tcpdump_session  # noqa: E402
from session_fixtures import CORP_ANSWER, DEFAULT_ANSWER, Host  # noqa: E402
from session_guest import BootFailed, Guest, NoPrompt, QemuMissing, free_port  # noqa: E402
from shell_session import EXIT_MARKERS, NETD_CONFIGURED, _in_order, kernel_lines_apart  # noqa: E402

EXIT_SETUP = 3
RESOLVD_SERVING = b"[resolvd] serving"
# How often a service's log is read for a line still to come.
LOG_POLL = 0.5
# The services whose logs a failed test shows, and how much of each.
SHOWN_LOGS, SHOWN_LINES = ("svcd", "netd", "resolvd", "sshd"), 60
# The boot word that copies the services' lines to the console.
ON_CONSOLE = "services-log=console"
# A netd's line on the console itself, not one of a log read there, which has
# its time before it.
CONTROL_PAGE = re.compile(rb"(?<![0-9Z] )\[netd\] control page from svcd")
NETD_DIED = re.compile(rb"\[net\] netd pid \d+ died \(status (-?\d+)\)")
KERNEL_DEATH = re.compile(r"KERNEL PANIC|!!! EXCEPTION !!!")
FAULT = "[fault]"


# --------------------------------------------------------------------------
# The tests: each plays on a guest at an rzsh prompt
# --------------------------------------------------------------------------


def _asked(guest: Guest, log: fixtures.ServerLog, wants: Sequence[str]) -> None:
    text = log.text()
    for want in wants:
        guest.verdict(want in text, f"the DNS server was asked: {want}", text[-600:])


def _flush_dns(guest: Guest) -> None:
    """Drop what earlier tests cached, so this one's questions reach the
    fixtures."""
    guest.run("resolvctl flush ; echo $?", "resolvd's cache is empty", lambda ls: ls[-1:] == ["0"])


def _has_said(guest: Guest, service: str, line: bytes) -> bool:
    """Whether `service` has logged `line`. The netd that svcd's takes over
    from has no log: it says it on the console."""
    return line in guest.con.seen or any(line.decode() in said for said in guest.service_log(service))


def network_up(guest: Guest, sshd: bool) -> None:
    """Wait until the network services serve. With `sshd`, which has the
    console in every boot, also until it has said it listens."""
    for service, line, what in (("netd", NETD_CONFIGURED, "netd logged no DHCP lease"),
                                ("resolvd", RESOLVD_SERVING, "resolvd logged no `[resolvd] serving`")):
        deadline = time.monotonic() + guest.timeout
        while not _has_said(guest, service, line):
            if time.monotonic() > deadline:
                raise NoPrompt(f"{what} within {guest.timeout:.0f}s")
            guest.con.drain(LOG_POLL)
    if sshd:
        guest.wait_for(sshd_session.LISTENING, "sshd did not listen")


def play_shell(guest: Guest, _host: Host) -> None:
    fails = shell_session.scripted_session(guest.con, guest.timeout)
    if fails is None:
        raise NoPrompt("the session ended early")
    guest.failed += fails


# The wait the kernel gives a debugger (kernel/src/debug/rdb.ritz), and what a
# loaded host may add to it.
DEBUGGER_WAIT_SECS = 5
DEBUGGER_WAIT_MAX_SECS = 60


def play_silent_debugger(guest: Guest, _host: Host) -> None:
    """COM2 is there and nobody answers on it: the traced program is killed
    and the machine goes on, as often as it is asked."""
    killed = re.compile(r"\[rdb\] no debugger on COM2: killing pid \d+")
    for turn in ("first", "second"):
        seen = len(guest.con.seen)
        start = time.monotonic()
        out = guest.typed("trace /test/hello; echo trace=$?", DEBUGGER_WAIT_MAX_SECS)
        took = time.monotonic() - start
        said = guest.con.seen[seen:].decode(errors="replace")
        guest.verdict("trace=131" in said and "Hello, Harland!" not in said,
                      f"{turn} trace: the program is killed before it runs", out.decode(errors="replace"))
        guest.verdict(killed.search(said) is not None, f"{turn} trace: the kernel logs why", said)
        guest.verdict(took >= DEBUGGER_WAIT_SECS - 1, f"{turn} trace: a debugger had its time",
                      f"{took:.1f}s")
    guest.run("/test/hello", "the machine runs programs as before",
              lambda ls: any("Hello, Harland!" in line for line in ls))


def play_reboot(guest: Guest, _host: Host) -> None:
    guest.failed += shell_session.reboot_session(guest.con, guest.proc, guest.timeout)


def play_orderly_poweroff(guest: Guest, _host: Host) -> None:
    shutdown_session.poweroff_checks(guest)


def play_orderly_reboot(guest: Guest, _host: Host) -> None:
    shutdown_session.ends_in_order(guest, "reboot")


def play_busy_poweroff(guest: Guest, host: Host) -> None:
    shutdown_session.busy_checks(guest, _sshd_port(guest), fixtures.ACCOUNT, host.good_key)


def play_exit(guest: Guest, _host: Host) -> None:
    guest.con.type_line("exit")
    tail = guest.con.drain(guest.timeout)
    status = guest.ended()
    guest.verdict(_in_order(tail, EXIT_MARKERS) and status == 0,
                  "`exit`: rzsh returns to init, which wipes the keys and powers off",
                  f"QEMU status {status}, {tail[-300:].decode(errors='replace')}")


def play_dig(guest: Guest, host: Host) -> None:
    log = host.corp_dns.mark()
    dig_session.fixture_checks(guest, host.corp_port, CORP_ANSWER, host.dns_on_v6)
    _asked(guest, log, dig_session.ASKED)
    if host.dns_on_v6:
        _asked(guest, log, [dig_session.ASKED_V6])


def play_dig_lease(guest: Guest, host: Host) -> None:
    log = host.lan.mark()
    dig_session.lease_checks(guest)
    _asked(guest, log, ["dns 10.0.2.3 example.test"])


def play_dns_acceptance(guest: Guest, host: Host) -> None:
    log = host.lan.mark()
    dns_acceptance_session.dns_acceptance_checks(guest)
    _asked(guest, log, ["dns 10.0.2.3 host.test"])
    guest.verdict("(lease dns now 10.0.2.4)" in log.text(), "fakelan changed the lease's server")


def play_grab(guest: Guest, host: Host) -> None:
    grab_session.grab_checks(guest, host.grab_http, host.grab_tls)
    grab_session.wait_check(guest, host.grab_http)


def play_resolvd(guest: Guest, host: Host) -> None:
    _flush_dns(guest)
    default, split = host.default_dns.mark(), host.corp_dns.mark()
    resolvd_session.resolvd_checks(guest, host.default_port, host.corp_port,
                                   DEFAULT_ANSWER, CORP_ANSWER)
    _asked(guest, default, resolvd_session.ASKED)
    for what, log, want in (("default", default, resolvd_session.DEFAULT_ASKED),
                            ("split", split, resolvd_session.SPLIT_ASKED)):
        count = log.text().count(resolvd_session.A_QUESTION)
        guest.verdict(count == want, f"the {what} server was asked example.test A {want} time(s), "
                                     f"the cache answered the rest", f"{count} times")
    stalled = host.stalled_dns.mark()
    resolvd_session.stalled_checks(guest, host.stalled_port)
    _asked(guest, stalled, (resolvd_session.STALLED_ASKED,))
    _netd_stayed(guest)


def _netd_stayed(guest: Guest) -> None:
    """netd drove the NIC from the boot on: once, under svcd, whose takeover
    (status 137, told to exit) is all that ends one."""
    seen = guest.con.seen
    died = [m[0].decode() for m in NETD_DIED.finditer(seen) if m[1] != b"137"]
    guest.verdict(not died, "no netd died of itself", "; ".join(died))
    shown = len(CONTROL_PAGE.findall(kernel_lines_apart(seen)))
    logged = sum("[netd] control page from svcd" in line for line in guest.service_log("netd"))
    pages = max(shown, logged) if guest.services_on_console else shown + logged
    starts = sum("[svcd] started netd pid" in line for line in guest.service_log("svcd"))
    guest.verdict(pages <= starts, "no netd but svcd's took a control page",
                  f"{pages} pages, {starts} starts")


def play_link_up(guest: Guest, _host: Host) -> None:
    guest.verdict(_has_said(guest, "netd", b"] link up"), "netd reported the e1000e's link up")


def play_resolve(guest: Guest, host: Host) -> None:
    _flush_dns(guest)
    default, corp, http = host.default_dns.mark(), host.corp_dns.mark(), host.hello_log.mark()
    resolve_session.resolve_checks(guest, DEFAULT_ANSWER, CORP_ANSWER, host.hello_port)
    _asked(guest, default, ["example.test type 1 -> A"])
    _asked(guest, corp, ["example.test type 1 -> A"])
    guest.verdict("GET /hello" in http.text(), "grab reached the host's HTTP server")


def play_tempest(guest: Guest, host: Host) -> None:
    _flush_dns(guest)
    log = host.default_dns.mark()
    dump_session.dump_checks(guest, host.page_port)
    _asked(guest, log, ["example.test type 1 -> A"])


def play_deckard(guest: Guest, host: Host) -> None:
    _flush_dns(guest)
    log = host.default_dns.mark()
    scratch = host.work / "deckard"
    scratch.mkdir()
    deckard_session.deckard_checks(guest.run, guest.verdict, host.git_ports,
                                   str(host.http_repo.bare), str(host.http_repo.src), str(scratch))
    deckard_session.secret_only_where_typed(guest.verdict, str(guest.log_path))
    _asked(guest, log, ["query git.corp.test type 1 -> A", "query nxdomain.test type 1 -> NXDOMAIN"])


def play_deckard_ssh(guest: Guest, host: Host) -> None:
    scratch = host.work / "deckard-ssh"
    scratch.mkdir()
    deckard_ssh_session.ssh_checks(guest.run, guest.verdict, host.git_ssh_port, host.git_ssh_user,
                                   str(host.ssh_repo.bare), str(host.ssh_repo.src), str(scratch))
    guest.verdict("Accepted publickey" in host.git_sshd_log.text(), "sshd logged a publickey login")


def play_rperf(guest: Guest, _host: Host) -> None:
    rperf = fixtures.built(PROJECTS / "rperf/build/debug/rperf")
    # A service's line after the prompt would read as the first command's
    # output, so the session starts at a prompt of its own.
    if not guest.con.fresh_prompt(guest.timeout):
        raise NoPrompt(f"no rzsh prompt after the lease within {guest.timeout:.0f}s")
    guest.failed += indium_session.session(guest.con, guest.monitor, str(rperf), guest.timeout)


def _sshd_port(guest: Guest) -> int:
    """A port of the host's loopback that reaches the guest's sshd."""
    port = free_port()
    reply = guest.monitor.command(f"hostfwd_add tcp:127.0.0.1:{port}-:22")
    guest.verdict("rror" not in reply, "the monitor forwards a host port to the guest's 22", reply)
    return port


def play_services(guest: Guest, _host: Host) -> None:
    services_session.services_checks(guest, DEFAULT_ANSWER)


def play_sshd_off(guest: Guest, _host: Host) -> None:
    services_session.sshd_checks(guest, on=False)


def play_sshd(guest: Guest, host: Host) -> None:
    services_session.sshd_checks(guest, on=True)
    sshd_session.sshd_checks(guest, _sshd_port(guest), fixtures.ACCOUNT, host.good_key,
                             host.bad_key, "example.test", DEFAULT_ANSWER)


def play_ssh_elevation(guest: Guest, host: Host) -> None:
    ssh_elevation_session.elevation_checks(guest, _sshd_port(guest), fixtures.ACCOUNT,
                                           host.good_key, host.bad_key,
                                           (fixtures.SECOND, host.second_key))


def play_ssh_logins(guest: Guest, host: Host) -> None:
    ssh_logins_session.logins_checks(guest, _sshd_port(guest), fixtures.ACCOUNT, host.good_key)


def play_tcpdump(guest: Guest, host: Host) -> None:
    tcpdump_session.tcpdump_checks(guest, _sshd_port(guest), (fixtures.ADMIN, host.admin_key),
                                   (fixtures.ACCOUNT, host.good_key), host.work)


def play_ritz1(guest: Guest, _host: Host) -> None:
    program_session.ritz1_checks(guest)


def play_toolchain(guest: Guest, _host: Host) -> None:
    program_session.toolchain_checks(guest)


def play_selfhost(guest: Guest, _host: Host) -> None:
    program_session.selfhost_checks(guest)


def ssh_missing() -> str | None:
    """Why the host has no OpenSSH for git_ssh to serve with; None when it does."""
    spec = importlib.util.spec_from_file_location(
        "ssh_harness", ROOT / "projects/ssh/test/harness/harness.py")
    harness = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = harness
    spec.loader.exec_module(harness)
    openssh, why = harness.find_openssh()
    return None if openssh is not None else why


@dataclass(frozen=True)
class Test:
    """One test: what plays it, the fixtures it uses, whether it plays at
    init's own shell, whether the guest or that shell ends with it, and
    whether it is too slow without KVM."""
    name: str
    play: Callable[[Guest, Host], None]
    uses: tuple[Callable[[Host], None], ...] = ()
    console: bool = False
    last: bool = False
    kvm: bool = False


# --------------------------------------------------------------------------
# The suites
# --------------------------------------------------------------------------

NICS = {
    "virtio": "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,"
              "iommu_platform=on",
    "e1000e": "e1000e,netdev=net0,romfile=",
}


@dataclass(frozen=True)
class Suite:
    """One machine and the tests it runs, in order. No `nic`: a machine
    whose NIC no driver takes, so no network service runs. `com2`: a second
    serial port with nobody on it. `words` leave the services' lines in their
    own logs, as a shipped boot does: the tests read commands' answers off
    the console (Guest.service_log reads a log). A suite that ends the machine
    has them on the console, as no log can be read while it ends."""
    tests: tuple[Test, ...]
    nic: str | None = None
    com2: bool = False
    words: str = "mode=shell"


# Shell first: it needs the console as the boot left it. A `last` test ends
# the guest or its shell; without one the boot is stopped after the tests.
SUITES: dict[str, Suite] = {
    "console": Suite(words="mode=shell sshd=off", tests=(
        Test("shell", play_shell, (fixtures.link_inputs, fixtures.rz_workspace), console=True),
        Test("sshd-off", play_sshd_off),
        Test("ritz1", play_ritz1, kvm=True),
        Test("toolchain", play_toolchain, (fixtures.link_inputs, fixtures.isr_stubs), kvm=True),
        Test("selfhost", play_selfhost, (fixtures.compiler_sources,), kvm=True),
        Test("reboot", play_reboot, console=True, last=True),
    )),
    "net": Suite(nic="virtio", words="mode=shell sshd=on", tests=(
        Test("dig", play_dig, (fixtures.dns,)),
        Test("resolvd", play_resolvd, (fixtures.dns, fixtures.stalled_dns)),
        Test("services", play_services, (fixtures.dns, fixtures.scheduled)),
        Test("resolve", play_resolve, (fixtures.dns, fixtures.hello)),
        Test("tempest", play_tempest, (fixtures.dns, fixtures.pages)),
        Test("grab", play_grab, (fixtures.grab,)),
        Test("rperf", play_rperf),
        Test("sshd", play_sshd, (fixtures.dns, fixtures.account)),
        Test("ssh-elevation", play_ssh_elevation,
             (fixtures.account, fixtures.beacon, fixtures.storage, fixtures.installable)),
        Test("ssh-logins", play_ssh_logins,
             (fixtures.account, fixtures.storage, fixtures.installable, fixtures.loners)),
        Test("tcpdump", play_tcpdump, (fixtures.account,)),
        Test("deckard", play_deckard, (fixtures.dns, fixtures.git_http)),
        Test("deckard-ssh", play_deckard_ssh, (fixtures.git_ssh,)),
        Test("exit", play_exit, console=True, last=True),
    )),
    "net-e1000e": Suite(nic="e1000e", com2=True, tests=(
        Test("link-up", play_link_up),
        Test("dig", play_dig, (fixtures.dns,)),
        Test("resolvd", play_resolvd, (fixtures.dns, fixtures.stalled_dns)),
        Test("silent-debugger", play_silent_debugger),
    )),
    # dns-acceptance changes the lease's server, so it is last.
    "lan": Suite(nic="virtio", tests=(
        Test("dig-lease", play_dig_lease, (fixtures.lan,)),
        Test("dns-acceptance", play_dns_acceptance, (fixtures.lan,)),
    )),
    "lan-e1000e": Suite(nic="e1000e", tests=(
        Test("dns-acceptance", play_dns_acceptance, (fixtures.lan,)),
    )),
    # The poweroff leaves the machine started again, for the reboot.
    "shutdown": Suite(nic="virtio", words=f"mode=shell {ON_CONSOLE}", tests=(
        Test("orderly-poweroff", play_orderly_poweroff, (fixtures.ending, fixtures.storage),
             console=True),
        Test("orderly-reboot", play_orderly_reboot, (fixtures.ending,), console=True, last=True),
    )),
    # Its root-critical service would stop after the ones `shutdown` has last.
    "shutdown-busy": Suite(nic="e1000e", words=f"mode=shell {ON_CONSOLE} sshd=on", tests=(
        Test("busy-poweroff", play_busy_poweroff,
             (fixtures.account, fixtures.served_pool, fixtures.silent_channel),
             console=True, last=True),
    )),
}


def chosen(picks: Sequence[str]) -> dict[str, list[Test]]:
    """The tests `picks` names, by suite, each suite's in its own order.
    Raises ValueError for a name SUITES does not have."""
    wanted: dict[str, set[str]] = {}
    for pick in picks:
        suite, _, test = pick.partition("/")
        names = [t.name for t in SUITES[suite].tests] if suite in SUITES else []
        if not names or (test and test not in names):
            raise ValueError(f"no such suite or test: {pick}")
        wanted.setdefault(suite, set()).update([test] if test else names)
    return {s: [t for t in SUITES[s].tests if t.name in names] for s, names in wanted.items()}


def runnable(suite: str, tests: Sequence[Test]) -> list[Test]:
    """`tests` without those too slow for this host, each said."""
    fast = os.environ.get("ACCEL") == "kvm" or os.environ.get("ALLOW_TCG") == "1"
    for test in tests:
        if test.kvm and not fast:
            print(f"SKIP: {suite}/{test.name}: it needs KVM")
    return [t for t in tests if fast or not t.kvm]


# --------------------------------------------------------------------------
# One boot
# --------------------------------------------------------------------------


@dataclass
class Image:
    """The OS build a boot stages, QEMU's accelerator and its firmware."""
    kernel: Path
    loader: Path
    bin_dir: Path
    test_dir: Path
    ovmf: Path
    ovmf_vars: Path | None
    accel: list[str]


def machine(image: Image, suite: Suite, host: Host) -> list[str]:
    """QEMU's command line for `suite`, its files in the host's work
    directory; the console and the monitor are the Guest's to add."""
    work = host.work
    nic = suite.nic and os.environ.get("NIC", suite.nic)
    base = "qemu-system-x86_64 -audio none".split()
    disk, net = "virtio-blk-pci,drive=initramfs", []
    if nic:
        base += ["-machine", "q35,kernel-irqchip=split", "-device",
                 "intel-iommu,intremap=on,eim=on"]
        disk += ",disable-legacy=on"
        net = ["-device", NICS[nic], "-netdev", host.netdev]
    if suite.com2:
        net += ["-chardev", "null,id=debugger",
                "-device", "isa-serial,chardev=debugger,iobase=0x2f8,irq=3"]
    argv = [*base, *image.accel, "-smp", "4", "-m", "2G", "-display", "none", "-no-reboot",
            "-drive", f"if=pflash,format=raw,readonly=on,file={image.ovmf}"]
    if image.ovmf_vars is not None:
        shutil.copyfile(image.ovmf_vars, work / "vars.fd")
        argv += ["-drive", f"if=pflash,format=raw,file={work}/vars.fd"]
    return [*argv, "-drive", f"format=raw,file=fat:rw:{work}/esp", "-device", disk,
            "-drive", f"file={work}/initramfs.qcow2,format=qcow2,if=none,id=initramfs", *host.disks,
            *net]


def stage(image: Image, suite: Suite, host: Host) -> None:
    """The boot volume and the initramfs, with what the fixtures add."""
    host.run([sys.executable, TOOLS / "mkinitramfs.py", "--bin-dir", image.bin_dir,
              "--test-dir", image.test_dir, *host.image,
              "--output", host.work / "initramfs.qcow2"])
    esp = host.work / "esp"
    (esp / "EFI/BOOT").mkdir(parents=True)
    (esp / "harland").mkdir()
    shutil.copyfile(image.loader, esp / "EFI/BOOT/BOOTX64.EFI")
    shutil.copyfile(image.kernel, esp / "harland/kernel.elf")
    (esp / "harland/cmdline").write_text(" ".join([*host.kernel_words, "--", suite.words]) + "\n")


def complaints(text: str) -> list[str]:
    """What no passing guest prints: a panic, a faulted process, or a line
    kernel_complaints.sh knows."""
    found = sorted({m.group(0) for m in KERNEL_DEATH.finditer(text)})
    found += [line for line in text.splitlines() if FAULT in line][:3]
    with tempfile.NamedTemporaryFile("w", suffix=".log") as log:   # it reads only a regular file
        log.write(text)
        log.flush()
        scan = subprocess.run(["bash", str(TOOLS / "kernel_complaints.sh"), log.name],
                              text=True, capture_output=True)
    if scan.returncode != 0:
        found += scan.stdout.splitlines()
    return found


class Dead(Exception):
    """The guest is gone, or gives no prompt: nothing more can be played."""


@dataclass
class Transcript:
    """The boot's log as boot_suite.split reads it: the console between the
    lines that frame each test, and the test's checks after its console."""
    lines: list[str] = field(default_factory=list)
    read: int = 0               # how much of the console is logged

    def add(self, line: str) -> None:
        self.lines.append(line)

    def console(self, seen: bytes) -> str:
        """Log what `seen`, the whole console, holds past the last call."""
        text = seen[self.read:].decode(errors="replace").replace("\r", "")
        self.read = len(seen)
        self.lines += text.split("\n")
        return text

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


class _Tee(io.TextIOBase):
    """stdout, kept as well as printed."""

    def __init__(self, out):
        self.out = out
        self.kept = io.StringIO()

    def write(self, s: str) -> int:
        self.kept.write(s)
        return self.out.write(s)

    def flush(self) -> None:
        self.out.flush()


def play(guest: Guest, host: Host, test: Test, log: Transcript) -> None:
    """Play `test` and log it. Raises Dead, with no verdict logged, when the
    guest does not survive it."""
    guest.settle()
    began = time.monotonic()
    guest.failed = 0
    log.add(f"TEST {test.name} START")
    print(f"=== {test.name}", flush=True)
    alive, tee = True, _Tee(sys.stdout)
    with contextlib.redirect_stdout(tee):
        try:
            if not test.console:
                guest.typed("/bin/rzsh")
            test.play(guest, host)
        except (NoPrompt, BootFailed, OSError, subprocess.SubprocessError, fixtures.FixtureFailed) as e:
            guest.verdict(False, f"{test.name} stopped early", f"{type(e).__name__}: {e}")
        if not test.last:
            alive = leave(guest, test)
        found = complaints(log.console(guest.con.seen))
        guest.verdict(not found, "the kernel had no complaint", "; ".join(found))
    log.lines += tee.kept.getvalue().splitlines()
    if not alive:
        raise Dead(f"no prompt after {test.name}")
    if guest.failed and not test.last:
        show_services(guest, test.name)
        log.read = len(guest.con.seen)      # not part of the next test's console
    verdict = "PASS" if guest.failed == 0 else "FAIL"
    log.add(f"TEST {test.name} {verdict} secs={time.monotonic() - began:.3f}")


def show_services(guest: Guest, after: str) -> None:
    """Print what the services said last, for a failure's reader: it is not
    on the console."""
    try:
        for name in SHOWN_LOGS:
            lines = guest.service_log(name)[-SHOWN_LINES:]
            print(f"----- {name}'s log after {after}: the last {len(lines)} lines -----")
            print("\n".join(f"  | {line}" for line in lines), flush=True)
    except NoPrompt as e:
        print(f"the services' logs can't be read: {e}", flush=True)
        guest.prompt_again()


def leave(guest: Guest, test: Test) -> bool:
    """End the test's shell and empty /tmp: False when the guest gives no
    prompt to do it at."""
    if guest.failed and not guest.prompt_again():
        return False
    try:
        if not test.console:
            guest.typed("exit")
        names = [n.rstrip("/") for line in guest.capture("/bin/ls -a /tmp") for n in line.split()]
        litter = " ".join(f"/tmp/{n}" for n in names if n not in (".", ".."))
        if litter:
            left = guest.capture(f"/bin/rm -rf {litter}")
            guest.verdict(left == [], "/tmp is emptied for the next test", "\n".join(left))
    except NoPrompt as e:
        guest.verdict(False, f"{test.name} leaves the shell usable", str(e))
        return guest.prompt_again()
    return True


def boot_and_play(image: Image, name: str, tests: Sequence[Test], work: Path, serial: Path,
                  timeout: float, repeat: bool = False) -> boot_suite.BootLog:
    """Boot the machine of suite `name` with the fixtures `tests` use, and
    play them. A `repeat` is for a failure's reader and passes nothing: its
    services write to the console too, as a guest that hangs shows no log."""
    suite, log, host = SUITES[name], Transcript(), Host(work, image.bin_dir, timeout)
    if repeat and ON_CONSOLE not in suite.words:
        suite = replace(suite, words=f"{suite.words} {ON_CONSOLE}")
    guest = None
    try:
        for start in dict.fromkeys(f for t in tests for f in t.uses):
            start(host)
        stage(image, suite, host)
        began = time.monotonic()
        guest = Guest.boot(machine(image, suite, host), serial, timeout)
        guest.services_on_console = ON_CONSOLE in suite.words
        if suite.nic:
            network_up(guest, sshd="sshd=on" in suite.words)
        guest.settle()
        booted = log.console(guest.con.seen)
        log.add(f"SUITE {name} BOOT secs={time.monotonic() - began:.3f}")
        if found := complaints(booted):
            log.add(f"SUITE {name} ERROR the boot: {'; '.join(found)}")
        for test in tests:
            play(guest, host, test, log)
        log.add(f"SUITE {name} DONE")
        return boot_suite.BootLog(log.text(), boot_suite.POWER_OFF)
    except (BootFailed, NoPrompt, fixtures.FixtureFailed) as e:
        print(f"FAIL: {name} did not boot: {e}")
        if guest is not None:
            show_services(guest, "the boot")
        return boot_suite.BootLog(log.text(), boot_suite.SILENT)
    except Dead as e:
        print(f"FAIL: the guest is gone: {e}")
        log.console(guest.con.seen)
        died = KERNEL_DEATH.search(guest.con.seen.decode(errors="replace"))
        return boot_suite.BootLog(log.text(), boot_suite.PANIC if died else boot_suite.SILENT)
    finally:
        if guest is not None:
            guest.close()
        host.stop()


def booter(image: Image, name: str, tests: Sequence[Test], work: Path, out: Path,
           timeout: float) -> Callable[[str], boot_suite.BootLog]:
    """A boot for boot_suite.run_suites: the tests its words leave after
    `skip=` and `only=`, each boot in a directory of its own."""
    count = 0

    def boot(words: str) -> boot_suite.BootLog:
        nonlocal count
        count += 1
        given = dict(w.split("=", 1) for w in words.split())
        left = list(tests)[int(given.get("skip", 0)):]
        if "only" in given:
            left = [t for t in left if t.name == given["only"]]
        label = name if count == 1 else f"{name}.{count}"
        here = work / label
        here.mkdir()
        print(f"--- {label}: {', '.join(t.name for t in left)}", flush=True)
        try:
            serial = out / f"{label}.log"
            log = boot_and_play(image, name, left, here, serial, timeout, repeat="only" in given)
            if "only" in given and log.end != boot_suite.POWER_OFF:
                print("\n".join(boot_suite.last_words(log.text)), flush=True)
            if not serial.exists() or "BOOT secs=" in log.text:
                return log
            again = out / f"{label}.again.log"
            shutil.rmtree(here)
            here.mkdir()
            print(f"--- {label}: the boot again, the services on the console", flush=True)
            boot_and_play(image, name, left[:0], here, again, timeout, repeat=True)
            print("\n".join(boot_suite.last_words(again.read_text(errors="replace"))), flush=True)
            return log
        finally:
            for made in here.glob("*.log"):
                shutil.copyfile(made, out / f"{label}-{made.name}")
            shutil.rmtree(here, ignore_errors=True)

    return boot


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_suite.py")
    ap.add_argument("picks", nargs="+", metavar="SUITE[/TEST]")
    for flag in ("--work", "--out", "--kernel", "--loader", "--bin-dir", "--test-dir", "--ovmf"):
        ap.add_argument(flag, type=Path, required=True)
    ap.add_argument("--ovmf-vars", type=Path)
    ap.add_argument("--timeout", type=float, required=True, help="seconds a boot or a command may take")
    ours, accel = argv, []
    if "--" in argv:
        ours, accel = argv[: argv.index("--")], argv[argv.index("--") + 1:]
    args = ap.parse_args(ours)
    try:
        picked = chosen(args.picks)
    except ValueError as e:
        ap.error(str(e))
    if any(fixtures.git_ssh in t.uses for tests in picked.values() for t in tests):
        if why := ssh_missing():
            print(f"SETUP ERROR: {why}", file=sys.stderr)
            return EXIT_SETUP
    image = Image(args.kernel, args.loader, args.bin_dir, args.test_dir, args.ovmf,
                  args.ovmf_vars, accel)

    args.out.mkdir(parents=True, exist_ok=True)
    total = boot_suite.Run(boot_suite.Boot([]), [], {})
    try:
        for name, tests in picked.items():
            tests = runnable(name, tests)
            if not tests:
                continue
            boot = booter(image, name, tests, args.work, args.out, args.timeout)
            run = boot_suite.run_suites(boot, [name], {})
            total.boot.suites += run.boot.suites
            total.results += run.results
            total.alone.update(run.alone)
    except QemuMissing as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return EXIT_SETUP
    return boot_suite.report(total.boot, total.results, args.out, total.alone)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
