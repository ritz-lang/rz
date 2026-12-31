#!/usr/bin/env python3
"""Drive one boot of a machine whose storage disk may need a key.

test_fde_boot.sh and test_tpm_boot.sh run this once per boot. COM1 is a unix socket this listens
on (shell_session.Console); the passphrase is typed on the guest's keyboard
through QMP send-key, one key at a time, each once the screen has changed for
the one before, and is read from a file: it is never in argv.

  fde_session.py SESSION [--sealed] --log LOG --serial SOCK --qmp SOCK
                 --timeout S [--passphrase-file F] [--kernel-elf ELF] -- QEMU ARGV...

  write    the right passphrase: the unlock stage, then rzsh with
           /sys/storage/state `mounted`; writes MARKER under /home; `exit`
           powers off with the volume's key wiped
  read     the same volume again: MARKER reads back
  refuse   three wrong passphrases: the named failure, no rzsh, the block
           keys wiped, a power-off
  plain    a plain disk: rzsh with no unlock stage, the disk mounted, MARKER
           written; `exit` powers off with no key installed
  greeter  the right passphrase, or the recovery code in the file's place,
           on a machine that boots into Prism: the greeter's login is drawn.
           Stopped at the greeter, not powered off, as every boot below.
  enrol    `greeter` on a pool whose TPM is turned on and holds no key yet:
           the key is sealed to this boot
  unattended  the same pool on the same boot: the greeter's login with no
           prompt and no key pressed
  changed  the same pool on a boot that is not the one the key is sealed to:
           the client says so, and `greeter`; the key is sealed to this boot
  stolen   the same pool beside another TPM: that TPM refuses, and `greeter`

--sealed says the disk is a pool sealed under a machine key, not an encrypted
volume: the kernel names the two differently.

QEMU's argv must open its QMP server at --qmp. A boot into rzsh must end in the
guest's own power-off: QMP's SHUTDOWN event says guest-shutdown, where a reset
(a reboot loop, a triple fault) says guest-reset, and QEMU exits 0.

A check that fails while QEMU is up prints, after its FAIL line, where each
vCPU is and, given --kernel-elf, the kernel's interrupts and scheduler
(harland tools/stall_dump.py): a stage that waits out its timeout on a
stalled guest names the stall from that one occurrence.

Exit: 0 pass; 1 a check failed; 2 usage; 3 QEMU could not be started.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

HARLAND_TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"
sys.path.insert(0, str(HARLAND_TOOLS))

import shell_session as ss  # noqa: E402
from fbcon_screen import Qmp, read_ppm  # noqa: E402
import prism_m1  # noqa: E402
import stall_dump  # noqa: E402

EXIT_FAIL = 1
EXIT_SETUP = 3

# What /home holds between the boots, and what must not be on the raw disk.
MARKER = "fde-gate-plaintext-marker-5a17c3"
MARKER_FILE = "/home/fde-check"

CLIENT = b"fde_unlock:"
ASKING = b"fde_unlock: the volume header opens at keyslot "


@dataclass(frozen=True)
class Locked:
    """What the kernel logs of one kind of disk that needs a key."""
    waiting: bytes
    opened: bytes


ENCRYPTED = Locked(b"Persistent storage (encrypted; waiting for the volume key)",
                   b"kfs: the encrypted volume is attached")
SEALED = Locked(b"Persistent storage (sealed pool; waiting for the machine key)",
                b"kfs: the sealed pool is unlocked")
WIPED = b"[fde] block keys wiped before poweroff: "
# What the client says of the pool's TPM.
TPM_OPENED = b"fde_unlock: the TPM opened the pool"
TPM_REFUSED = b"fde_unlock: the TPM did not open the pool: "
TPM_KEPT = b"fde_unlock: the TPM will open the pool on the next boot like this one"
# Why the TPM did not open it (cryptosec lib/tpm_wire.ritz, TpmError.message).
NOTHING_SEALED = b"no key is sealed yet"
OTHER_BOOT = b"this boot is not the one the key is sealed to"
OTHER_TPM = b"the TPM refused a command"
# The kernel's word that no later program may use the TPM.
TPM_SHUT = b"[tpm] closed"
# A key as the kernel's input driver logs it under the `log-input` boot word:
# at the unlock prompt, a character of the passphrase.
KEY_LOGGED = b"[virtio-input] event type=1 "

# What three wrong passphrases print, in order.
REFUSED = (
    b"fde_unlock: wrong passphrase 3 times; halting",
    b"[init_unlock] the unlock client exited 1; the volume stays locked; halting",
    b"[exit] init exited with code 1, powering off",
    WIPED + b"none installed",
)

# The prompt's background (prism src/fde_unlock.ritz BG), as screendump's RGB.
PROMPT_BG = bytes((0x10, 0x14, 0x18))
FRAME_GAP_S = 0.05
KEY_HOLD_MS = 20


class Failure(Exception):
    """A check that failed; its text is the FAIL line, and `detail` the
    guest's state when it failed, if it was read."""

    def __init__(self, why: str):
        super().__init__(why)
        self.detail: list[str] = []


def report(failed: Failure) -> None:
    """The FAIL line, then the guest's state under its heading."""
    print(f"FAIL: {failed}")
    if failed.detail:
        print("----- the guest at the failure (harland tools/stall_dump.py) -----")
        print("\n".join(failed.detail))


# A kernel line with its uptime, as it lands between two of a program's bytes:
# COM1 takes a program's write 16 bytes at a time, and the kernel's own lines
# go out between (kernel/src/klog.ritz).
KERNEL_LINE = rb"(?:\[ *\d+\.\d{6}\] [^\n]*\n)*"


@functools.cache
def said(line: bytes) -> re.Pattern:
    """Matches `line` on serial, whole or torn by kernel lines."""
    return re.compile(KERNEL_LINE.join(re.escape(line[i:i + 1]) for i in range(len(line))))


def said_in_order(serial: bytes, lines) -> bool:
    """True when every line is in serial, each after the one before."""
    at = 0
    for line in lines:
        found = said(line).search(serial, at)
        if found is None:
            return False
        at = found.end()
    return True


def ending_problems(reason: str | None, status: int | None) -> list[str]:
    """What is wrong with how the machine ended."""
    problems = []
    if reason != "guest-shutdown":
        problems.append(f"QMP's SHUTDOWN reason is {reason}, not guest-shutdown (a power-off)")
    if status != 0:
        problems.append(f"QEMU's status is {status}, not 0")
    return problems


def refusal_problems(serial: bytes) -> list[str]:
    """What is wrong with the serial log of a boot given only wrong
    passphrases."""
    problems = []
    if not said_in_order(serial, REFUSED):
        problems.append(f"not on serial in this order: {[m.decode() for m in REFUSED]}")
    if ss.has_prompt(serial):
        problems.append("rzsh prompted over a locked volume")
    if any(kind.opened in serial for kind in (ENCRYPTED, SEALED)):
        problems.append("the volume was opened")
    if ss.FATAL.search(serial):
        problems.append("the kernel panicked or took an exception")
    return problems


def exit_problems(tail: bytes, key: bytes) -> list[str]:
    """What is wrong with what `exit` printed; `key` is `one` or `none`, the
    block keys the power-off must report wiping."""
    markers = (*ss.EXIT_MARKERS[:-1], WIPED + key + b" installed")
    if said_in_order(tail, markers):
        return []
    return [f"`exit` did not print, in order: {[m.decode() for m in markers]}"]


def prompted_tpm_problems(serial: bytes, why: bytes) -> list[str]:
    """What is wrong with the serial log of a pool whose TPM kept its key,
    for `why`, and whose passphrase was typed."""
    markers = (TPM_REFUSED + why, ASKING, TPM_KEPT, TPM_SHUT)
    problems = []
    if not said_in_order(serial, markers):
        problems.append(f"not on serial in this order: {[m.decode() for m in markers]}")
    if said(TPM_OPENED).search(serial):
        problems.append("the TPM opened the pool")
    return problems


def unattended_problems(serial: bytes) -> list[str]:
    """What is wrong with the serial log of a pool its TPM should open."""
    problems = []
    if not said_in_order(serial, (TPM_SHUT, TPM_OPENED)):
        problems.append("the TPM did not open the pool, or was not closed before the client said so")
    if said(ASKING).search(serial):
        problems.append("the client asked for the passphrase")
    return problems


def leak_problems(serial: bytes, passphrase: str) -> list[str]:
    """What the serial log gives away of a typed passphrase."""
    problems = []
    if passphrase and passphrase.encode() in serial:
        problems.append("the passphrase is on the serial console")
    if KEY_LOGGED in serial:
        problems.append("the kernel logged the keys typed at the prompt")
    return problems


def wrong_passphrases(right: str) -> list[str]:
    """Three wrong lines: a short one, the right one cut short, and the right
    one with its last digit changed."""
    last = "0" if right[-1] != "0" else "1"
    return ["wrong", right[:-1], right[:-1] + last]


def shutdown_reason(qmp: Qmp, deadline: float) -> str | None:
    """The reason in QMP's SHUTDOWN event, read until QEMU hangs up."""
    data, qmp.buf = qmp.buf, b""
    while time.monotonic() < deadline:
        qmp.sock.settimeout(max(0.1, deadline - time.monotonic()))
        try:
            chunk = qmp.sock.recv(65536)
        except (TimeoutError, ConnectionResetError):
            break
        if not chunk:
            break
        data += chunk
    for line in data.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") == "SHUTDOWN":
            return event["data"].get("reason")
    return None


class Keyboard:
    """The guest's keyboard and the prompt it types into, over QMP.

    Every screendump also reads the console: a serial socket nobody reads
    fills after a few lines, and the guest then blocks in its next print."""

    def __init__(self, qmp: Qmp, con: ss.Console, shot: Path, timeout: float):
        self.qmp = qmp
        self.con = con
        self.shot = shot
        self.timeout = timeout

    def frame(self) -> bytes:
        while select.select([self.con.conn], [], [], 0)[0]:
            if not self.con._recv():
                raise Failure("the guest hung up at the prompt")
        reply = self.qmp.call("screendump", filename=str(self.shot))
        if "error" in reply:
            raise Failure(f"screendump: {reply['error']}")
        return self.shot.read_bytes()

    def settled(self, good, what: str) -> bytes:
        """The first frame `good` accepts that the next screendump repeats."""
        deadline = time.monotonic() + self.timeout
        last = self.frame()
        while time.monotonic() < deadline:
            time.sleep(FRAME_GAP_S)
            now = self.frame()
            if now == last and good(now):
                return now
            last = now
        raise Failure(f"the screen never showed {what}")

    def wait_for_prompt(self) -> None:
        def is_prompt(ppm: bytes) -> bool:
            _, _, rgb = read_ppm(ppm)
            return rgb[:3] == PROMPT_BG and rgb[-3:] == PROMPT_BG
        self.settled(is_prompt, "the passphrase prompt")

    def press(self, key: str) -> None:
        keys = [{"type": "qcode", "data": key}]
        reply = self.qmp.call("send-key", **{"keys": keys, "hold-time": KEY_HOLD_MS})
        if "error" in reply:
            raise Failure(f"send-key: {reply['error']}")

    def type_text(self, text: str) -> None:
        """Type lower-case letters and digits, whose QMP key names are
        themselves: each key's mask character is on screen before the next."""
        for n, key in enumerate(text, 1):
            before = self.frame()
            self.press(key)
            deadline = time.monotonic() + self.timeout
            while self.frame() == before:
                if time.monotonic() > deadline:
                    raise Failure(f"key {n} of {len(text)} drew nothing on the prompt")

    def submit(self) -> None:
        self.press("ret")

    def retry(self) -> None:
        """Submit a wrong line and wait for the prompt to come back."""
        typed = self.settled(lambda _: True, "a still prompt")
        self.submit()
        self.settled(lambda ppm: ppm != typed, "the prompt after a wrong passphrase")


class Boot:
    """One running machine: its console, its QMP socket and its process."""

    def __init__(self, con: ss.Console, qmp: Qmp, proc: subprocess.Popen,
                 keyboard: Keyboard, timeout: float, disk: Locked = ENCRYPTED):
        self.disk = disk
        self.con = con
        self.qmp = qmp
        self.proc = proc
        self.keyboard = keyboard
        self.timeout = timeout

    def expect(self, marker: bytes | re.Pattern, what: str) -> bytes:
        pattern = said(marker) if isinstance(marker, bytes) else marker
        out = self.con.expect(pattern, self.timeout)
        if out is None:
            raise Failure(f"{what}: {marker!r} never reached the serial console")
        return out

    def run(self, command: str, want: list[str]) -> None:
        self.con.type_line(command)
        out = self.expect(ss.PROMPT, f"after `{command}`")
        problem = ss.wrong_answer(out, command, want)
        if problem:
            raise Failure(problem)
        print(f"PASS: `{command}` prints {want!r}")

    def wait_for_prompt(self) -> None:
        self.expect(ASKING, "the unlock stage")
        if self.disk.waiting not in self.con.seen:
            raise Failure(f"the kernel never logged {self.disk.waiting.decode()!r}")
        if ss.has_prompt(self.con.seen):
            raise Failure("rzsh prompted before the volume was unlocked")
        self.keyboard.wait_for_prompt()

    def finish(self) -> tuple[bytes, list[str]]:
        """What the guest printed on its way down, and what is wrong with how
        it ended."""
        tail = self.con.drain(self.timeout)
        reason = shutdown_reason(self.qmp, time.monotonic() + 15)
        try:
            status = self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            status = None
        return tail, ending_problems(reason, status)

    def exit_shell(self, key: bytes) -> None:
        self.con.type_line("exit")
        tail, problems = self.finish()
        problems += exit_problems(tail, key)
        if problems:
            raise Failure("; ".join(problems))
        print(f"PASS: `exit` powers the machine off, block keys wiped: {key.decode()} installed")


def type_passphrase(boot: Boot, passphrase: str) -> None:
    boot.wait_for_prompt()
    boot.keyboard.type_text(passphrase)
    boot.keyboard.submit()


def unlock(boot: Boot, passphrase: str) -> None:
    type_passphrase(boot, passphrase)
    boot.expect(ss.PROMPT, "rzsh after the right passphrase")
    if boot.disk.opened not in boot.con.seen:
        raise Failure(f"rzsh prompted and the kernel never logged {boot.disk.opened.decode()!r}")
    print("PASS: the right passphrase unlocks the volume and rzsh prompts")
    boot.run("cat /sys/storage/state", ["mounted"])


def write_marker(boot: Boot) -> None:
    boot.run(f"echo {MARKER} > {MARKER_FILE}", [])
    boot.run(f"cat {MARKER_FILE}", [MARKER])


def write_boot(boot: Boot, passphrase: str) -> None:
    unlock(boot, passphrase)
    write_marker(boot)
    boot.exit_shell(b"one")


def read_boot(boot: Boot, passphrase: str) -> None:
    unlock(boot, passphrase)
    boot.run(f"cat {MARKER_FILE}", [MARKER])
    boot.exit_shell(b"one")


def refuse_boot(boot: Boot, passphrase: str) -> None:
    boot.wait_for_prompt()
    *again, last = wrong_passphrases(passphrase)
    for line in again:
        boot.keyboard.type_text(line)
        boot.keyboard.retry()
    if said(REFUSED[0]).search(boot.con.seen):
        raise Failure("the client halted before the third wrong passphrase")
    boot.keyboard.type_text(last)
    boot.keyboard.submit()
    _, problems = boot.finish()
    problems += refusal_problems(boot.con.seen)
    if problems:
        raise Failure("; ".join(problems))
    print("PASS: three wrong passphrases: the named failure, no session, no key, a power-off")


def is_login(ppm: bytes) -> bool:
    return prism_m1.greeter_screen(prism_m1.Frame(*read_ppm(ppm))) == "login"


def await_greeter(boot: Boot) -> None:
    boot.expect(boot.disk.opened, "the kernel's mount")
    boot.keyboard.settled(is_login, "the greeter's login")
    if ss.FATAL.search(boot.con.seen):
        raise Failure("the kernel panicked or took an exception")


def greeter_boot(boot: Boot, passphrase: str) -> None:
    type_passphrase(boot, passphrase)
    await_greeter(boot)
    print("PASS: the disk unlocks and Prism draws the greeter's login")
    boot.qmp.call("quit")


def unattended_boot(boot: Boot, _passphrase: str) -> None:
    await_greeter(boot)
    problems = unattended_problems(boot.con.seen)
    if problems:
        raise Failure("; ".join(problems))
    print("PASS: the TPM opens the pool and Prism draws the greeter's login, with nobody typing")
    boot.qmp.call("quit")


def prompted_tpm_boot(why: bytes):
    """The session of a boot whose TPM keeps the pool's key for `why`."""
    def session(boot: Boot, passphrase: str) -> None:
        type_passphrase(boot, passphrase)
        await_greeter(boot)
        problems = prompted_tpm_problems(boot.con.seen, why)
        if problems:
            raise Failure("; ".join(problems))
        print(f"PASS: the TPM keeps the key ({why.decode()}), and the passphrase opens the pool")
        boot.qmp.call("quit")
    return session


def plain_boot(boot: Boot, _passphrase: str) -> None:
    boot.expect(ss.PROMPT, "rzsh on a plain disk")
    if said(CLIENT).search(boot.con.seen) or boot.disk.waiting in boot.con.seen:
        raise Failure("the unlock stage ran on a plain disk")
    print("PASS: a plain disk boots to rzsh with no unlock stage")
    boot.run("cat /sys/storage/state", ["mounted"])
    write_marker(boot)
    boot.exit_shell(b"none")


def run_session(session, boot: Boot, passphrase: str, kernel_elf: str | None,
                cpus: int) -> None:
    """`session` on `boot`; a check that fails takes the guest's state with
    it, read before QEMU is stopped."""
    try:
        session(boot, passphrase)
    except Failure as failed:
        try:
            failed.detail = stall_dump.stall_report(boot.qmp, kernel_elf, cpus)
        except OSError as e:
            failed.detail = [f"no guest state: {e}"]
        raise


SESSIONS = {"write": write_boot, "read": read_boot, "refuse": refuse_boot,
            "plain": plain_boot, "greeter": greeter_boot,
            "enrol": prompted_tpm_boot(NOTHING_SEALED),
            "unattended": unattended_boot,
            "changed": prompted_tpm_boot(OTHER_BOOT),
            "stolen": prompted_tpm_boot(OTHER_TPM)}


def drive(args: argparse.Namespace, passphrase: str, srv: socket.socket,
          proc: subprocess.Popen, shot: Path) -> None:
    try:
        conn, _ = srv.accept()
    except TimeoutError:
        raise Failure("QEMU never connected its serial port") from None
    qmp = Qmp(args.qmp, time.monotonic() + 30)
    with open(args.log, "wb") as log:
        con = ss.Console(conn, log)
        keyboard = Keyboard(qmp, con, shot, args.timeout)
        disk = SEALED if args.sealed else ENCRYPTED
        boot = Boot(con, qmp, proc, keyboard, args.timeout, disk)
        run_session(SESSIONS[args.session], boot, passphrase, args.kernel_elf,
                    stall_dump.smp_cpus(args.qemu))
        if args.session == "plain":
            return
        problems = leak_problems(con.seen, passphrase)
        if problems:
            raise Failure("; ".join(problems))
        print("PASS: neither the passphrase nor its keys are on the serial console")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", choices=sorted(SESSIONS))
    ap.add_argument("--sealed", action="store_true")
    ap.add_argument("--log", required=True)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--qmp", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    ap.add_argument("--passphrase-file", type=Path)
    ap.add_argument("--kernel-elf", help="the booted kernel, whose symbols a failure's dump reads")
    ap.add_argument("qemu", nargs="+")
    args = ap.parse_args(argv)
    if args.passphrase_file is None and args.session != "plain":
        ap.error(f"{args.session} needs --passphrase-file")
    passphrase = args.passphrase_file.read_text().strip() if args.passphrase_file else ""

    for path in (args.serial, args.qmp):
        Path(path).unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(args.serial)
    srv.listen(1)
    srv.settimeout(30)
    qemu = args.qemu + ["-chardev", f"socket,id=con,path={args.serial}",
                        "-serial", "none",
                        "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    with srv, tempfile.TemporaryDirectory() as work:
        try:
            proc = subprocess.Popen(qemu, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except OSError as e:
            print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
            return EXIT_SETUP
        try:
            drive(args, passphrase, srv, proc, Path(work) / "shot.ppm")
        except Failure as failed:
            report(failed)
            return EXIT_FAIL
        except OSError as e:
            print(f"FAIL: {e}")
            return EXIT_FAIL
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
