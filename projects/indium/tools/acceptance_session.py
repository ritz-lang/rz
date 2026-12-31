#!/usr/bin/env python3
"""Walk an installed Indium as its owner would, stage by stage.

test_acceptance_boot.sh runs this once per boot of the release disk, on the
machine dist/indium-run gives it. The screen is read through QMP screendumps
and every answer is typed on the guest's keyboard. The account's name, its
password and the disk's passphrase come from ANSWERS, a first-boot answer
file, so no secret is in an argv.

  acceptance_session.py setup|walk|again --answers F --qmp SOCK --serial LOG
                        --shots DIR --timeout S [fixtures] -- QEMU ARGV...
  acceptance_session.py verdict LOG

  setup    a blank disk and an answer file: setup makes the account, and the
           greeter comes up
  walk     the disk again: a wrong passphrase is refused and the right one
           unlocks; log in; Alt+Enter opens a terminal; ping and ssh reach the
           host; calc, an image and Music start from the launcher; lx runs a
           static binary and a container; /home and /var are written; `reboot`
  again    the disk a third time: what the walk wrote is still there

Each stage ends with one line, `STAGE <name> PASS|FAIL|SKIP <what>`, and the
first FAIL ends the boot. `verdict` reads those lines back and passes only
when every stage in STAGES passed, in order; only the lx stages may SKIP, and
only on a host that has no VMX or SVM to lend a guest.

Exit: 0 pass; 1 a stage failed; 2 usage; 3 QEMU could not be started.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import fde_session as fde
import prism_m1 as m1
from setup_session import DONE, FROM_FILE, parse_answers

import fbcon_screen  # prism_m1.py puts harland's tools on the path

# The release walk's stages, in order. `audio` is test_acceptance_boot.sh's:
# QEMU's wav file is whole only once QEMU has exited.
STAGES = ("setup", "unlock-refused", "unlock", "login", "terminal", "ping", "ssh", "calc",
          "imgview", "jamz", "lx", "lx-run", "write", "reboot", "audio", "persist")
MAY_SKIP = frozenset({"lx", "lx-run"})
STAGE_LINE = re.compile(r"^STAGE (\S+) (PASS|FAIL|SKIP)(?: (.*))?$")

HOST = "10.0.2.2"
PHRASE = "acceptance walk"
# What the greeter's field has room for of "choose your personal phrase"
# (prism src/greeter/core.ritz PHRASE_PROMPT).
PHRASE_PROMPT = "choose your personal"
TERMINAL_CHORD = "alt-ret"
ONE_REPLY = "1 packets transmitted, 1 received"
KEY = "k"
TRACK = "walktrack"
HELLO = "hello-musl"
KEEPSAKE = "kept-by-the-walk"
HOSTNAME_FILE = "/var/etc/hostname"
SAMPLE = "imgview-sample"
SAMPLE_PATH = f"/share/indium/{SAMPLE}.png"
SAMPLE_SHOWN = re.compile(rf"^imgview: {SAMPLE}\.png  \d+/\d+  \d+%", re.M)
IMAGE = "alpine:3.20"
IMAGE_SAYS = "ID=alpine"
# What lx says on a machine whose CPU has neither, and to a login without
# the grant (projects/harland/libvm/src/error.ritz, projects/lx/lib/vmrun.ritz).
NO_HARDWARE = "no hardware virtualisation"
NOT_GRANTED = "may not make virtual machines"
# A pull that failed, once the prompt is back: lx's line (projects/lx/lib/
# images.ritz) and in it projects/oci/lib/error.ritz's PullError. The
# passing kinds are the network's, and the registry's own trouble.
PULL_FAILED = re.compile(r"lx: pull: (.+?) *~>")
RATE_LIMITED = "unexpected status 429"
PULL_PASSES = re.compile(r"transport: |unexpected status (429|5\d\d)$")
PULL_WAITS_S = (10, 30, 60)
# lx gives up on a silent registry after two minutes.
PULL_TIMEOUT_S = 180
HUB = "https://registry-1.docker.io/v2/"
# The colour of the unlock prompt's status line when it reports a refusal
# (prism src/fde_unlock.ritz WARN), as screendump's RGB.
PROMPT_WARN = bytes((0xF0, 0xB0, 0x50))
PUBLIC_KEY = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{68}")


class StageFailure(Exception):
    """A stage that did not pass; its text is what the FAIL line says."""


@dataclass(frozen=True)
class Skipped:
    """A stage this host can't run, and why."""
    why: str


@dataclass(frozen=True)
class PullFailed:
    """An image lx could not pull, in its words."""
    why: str

    def passes(self) -> bool:
        """Whether the same pull may work later."""
        return PULL_PASSES.match(self.why) is not None

    def blame(self, hub_answers: bool) -> str:
        """The FAIL line: whose fault it is. `hub_answers` says whether
        Docker Hub answers the host the guest's network runs on."""
        if self.why == RATE_LIMITED:
            return f"Docker Hub rate-limits this host, no fault of lx's: {self.why}"
        if self.passes() and not self.why.startswith("transport: "):
            return f"Docker Hub is failing, no fault of lx's: {self.why}"
        if self.passes() and not hub_answers:
            return f"Docker Hub is unreachable from the host too, no fault of lx's: {self.why}"
        answered = ", and Docker Hub answers the host" if self.passes() else ""
        return f"lx could not pull {IMAGE}{answered}: {self.why}"


# --- the verdict ------------------------------------------------------------

def verdict(log: str) -> list[str]:
    """What keeps `log`, a whole walk's output, from passing; empty when it
    passes."""
    seen = [m.groups() for line in log.splitlines() if (m := STAGE_LINE.match(line))]
    names = [name for name, _, _ in seen]
    problems = []
    for name, result, what in seen:
        if name not in STAGES:
            problems.append(f"{name}: not a stage of the walk")
        elif result == "FAIL":
            problems.append(f"{name}: failed: {what or 'no reason given'}")
        elif result == "SKIP" and name not in MAY_SKIP:
            problems.append(f"{name}: skipped, and may not be")
        elif result == "SKIP" and not what:
            problems.append(f"{name}: skipped with no reason")
    problems += [f"{name}: never ran" for name in STAGES if name not in names]
    problems += [f"{name}: reported twice" for name in STAGES if names.count(name) > 1]
    if not problems and names != list(STAGES):
        problems.append("the stages ran out of order")
    return problems


def lends_virtualisation(accel: str, cpuinfo: str, nested: dict[str, str]) -> bool:
    """Whether a guest gets VMX or SVM from this host: always under TCG, whose
    CPU indium-run gives svm; under KVM when the host's CPU has one and its
    KVM module, `kvm_intel` or `kvm_amd`, passes it on. `nested` maps each
    loaded module to its `nested` parameter."""
    if accel == "tcg":
        return True
    flags = set(cpuinfo.split())
    return any(flag in flags and nested.get(module, "").strip() in ("Y", "1")
               for flag, module in (("vmx", "kvm_intel"), ("svm", "kvm_amd")))


def host_lends(accel: str) -> bool:
    params = {module: Path(f"/sys/module/{module}/parameters/nested")
              for module in ("kvm_intel", "kvm_amd")}
    nested = {module: path.read_text() for module, path in params.items() if path.exists()}
    return lends_virtualisation(accel, Path("/proc/cpuinfo").read_text(), nested)


def hub_answers() -> bool:
    """Whether Docker Hub answers this host; asked for no token, it says 401."""
    try:
        with urllib.request.urlopen(HUB, timeout=20):
            return True
    except urllib.error.HTTPError as e:
        return e.code < 500 and e.code != 429
    except OSError:
        return False


def lx_outcome(rows: list[str], want: str, lent: bool) -> str | Skipped | PullFailed | None:
    """What the rows a terminal shows say of an lx command that prints `want`:
    the row, Skipped, PullFailed, or None while it says nothing yet. Raises on
    a refusal this host does not explain."""
    for row in rows:
        if row.strip() == want:
            return row.strip()
    # A long message wraps at the terminal's edge.
    text = " ".join(" ".join(rows).split())
    if NOT_GRANTED in text:
        raise StageFailure("lx says this login may not make virtual machines: "
                           "setup did not grant the first account HYPERVISOR")
    if NO_HARDWARE in text:
        if lent:
            raise StageFailure("lx found no VMX or SVM, and this host lends the guest one")
        return Skipped("this host lends a guest neither VMX nor SVM")
    failed = PULL_FAILED.search(text)
    return PullFailed(failed.group(1)) if failed else None


# --- a boot -----------------------------------------------------------------

@dataclass
class Walk:
    """One boot: its machine, the account's answers and the host's fixtures."""
    state: m1.Watch
    qmp: fbcon_screen.Qmp
    answers: dict[str, str]
    args: argparse.Namespace
    lent: bool = True
    # Set by the terminal stage.
    screen: tuple[int, int] = field(default=(0, 0))

    @property
    def log(self) -> str:
        return m1._serial(self.state.serial_path)

    def send(self, keys: str) -> None:
        self.state.send(self.qmp, keys)

    def type_line(self, text: str) -> None:
        self.send(m1.type_keys(text) + " ret")

    def need(self, got, what: str):
        """`got`, which a prism_m1 helper gave, or the stage's failure: the
        helper has printed what it was waiting for."""
        if got is None or got is False:
            raise StageFailure(f"{what}{self.shown()}")
        return got

    def shown(self) -> str:
        """The text on the screen, for a failure."""
        if self.state.qemu.poll() is not None:
            return ""
        frame = self.state.shot(self.qmp)
        # A picture decodes as rows of "?".
        rows = [row for row in frame.screen().lines if row.strip(" ?")] if frame else []
        return f"; the screen reads {rows[-6:]}" if rows else ""

    def wait_line(self, line: str, since: int = 0) -> None:
        self.need(m1._wait_line(self.state, self.qmp, line, since), f"serial never showed {line!r}")

    def rows(self, command: str, what: str, find: Callable[[list[str]], object]):
        """Type `command` on a cleared terminal: what `find` makes of the rows
        it printed, once it finds something."""
        self.type_line(f"clear; {command}")
        found: list[object] = []

        def check(screen: m1.Screen) -> bool:
            rows = [row for row in screen.lines if row.strip() and "clear;" not in row]
            got = find(rows)
            if got is None or got is False:
                return False
            found.append(got)
            return True

        self.need(self.state.wait_screen(self.qmp, what, check), f"no {what}")
        return found[0]

    def prints(self, command: str, want: str) -> None:
        """Check that `command` prints the line `want` and ends."""
        self.rows(command, f"`{want}` from `{command}`",
                  lambda rows: want in [row.strip() for row in rows]
                  and m1.starts_with_prompt(rows[-1]))


# --- the stages -------------------------------------------------------------

def set_up(walk: Walk) -> str:
    walk.wait_line(FROM_FILE.decode())
    walk.wait_line(DONE.decode())
    greeter(walk)
    return "setup took the answer file, and the greeter asks for a name"


def greeter(walk: Walk) -> None:
    prompt = m1._art().k.name_prompt
    walk.need(walk.state.wait_frame(walk.qmp, "the greeter's login",
                                    lambda f: m1.login_field(f) == prompt),
              "the greeter never asked for a name")


def at_unlock_prompt(frame: m1.Frame) -> bool:
    return frame.rgb[:3] == fde.PROMPT_BG and frame.rgb[-3:] == fde.PROMPT_BG


def warned(frame: m1.Frame) -> bool:
    """Whether the unlock prompt's status line reports a refusal."""
    return at_unlock_prompt(frame) and any(
        frame.rgb[at:at + 3] == PROMPT_WARN for at in range(0, len(frame.rgb) // 4, 3))


def type_passphrase(walk: Walk, text: str) -> None:
    """Type `text` at the unlock prompt, each key once the one before has
    changed the screen."""
    for n, key in enumerate(text, 1):
        before = walk.need(walk.state.shot(walk.qmp), "no screendump at the unlock prompt")
        walk.send(key)
        walk.need(walk.state.wait_frame(walk.qmp, "the prompt to show a key",
                                        lambda f: f.rgb != before.rgb),
                  f"key {n} of the passphrase drew nothing")
    walk.send("ret")


def refuse_wrong(walk: Walk) -> str:
    walk.wait_line(fde.ASKING.decode())
    walk.need(walk.state.wait_frame(walk.qmp, "the unlock prompt", at_unlock_prompt),
              "the unlock prompt never drew")
    type_passphrase(walk, fde.wrong_passphrases(walk.answers["passphrase"])[-1])
    walk.need(walk.state.wait_frame(walk.qmp, "the prompt to refuse it", warned),
              "the unlock prompt never refused a wrong passphrase")
    if fde.ENCRYPTED.opened.decode() in walk.log:
        raise StageFailure("a wrong passphrase opened the volume")
    return "a passphrase wrong in its last character is refused, and the prompt asks again"


def unlock(walk: Walk) -> str:
    walk.need(walk.state.wait_frame(walk.qmp, "the unlock prompt", at_unlock_prompt),
              "the unlock prompt never came back")
    type_passphrase(walk, walk.answers["passphrase"])
    walk.wait_line(fde.ENCRYPTED.opened.decode())
    return "the right passphrase attaches the volume"


def log_in(walk: Walk, first: bool) -> str:
    """Log in at the greeter. An account's first login also chooses the
    phrase the trusted prompt will show."""
    greeter(walk)
    user = walk.answers["user"]
    walk.need(walk.state.give_name(walk.qmp, "LOGIN", user), "the greeter never asked for a password")
    walk.type_line(walk.answers["password"])
    if first:
        walk.need(walk.state.wait_frame(walk.qmp, "the greeter to ask for a phrase",
                                        lambda f: (m1.login_field(f) or "").startswith(PHRASE_PROMPT)),
                  "the greeter never asked for a personal phrase")
        walk.type_line(PHRASE)
    walk.need(m1._session_job(walk.state, walk.qmp, 1), "the login started no session")
    walk.screen = walk.need(
        walk.state.wait(walk.qmp, "prism-wm's start", lambda _q: m1.wm_screen(walk.log)),
        "prism-wm never started")
    return f"{user}'s session is up, prism-wm on a {walk.screen[0]}x{walk.screen[1]} screen"


def terminal(walk: Walk) -> str:
    """Open a second terminal beside the one the login opened, and leave it:
    the later stages type in the first, alone on the screen."""
    walk.need(walk.state.wait_screen(walk.qmp, "the login terminal's prompt", lambda s: s.prompt_ready()),
              "the login's terminal showed no prompt")
    since, before = len(walk.log), len(m1.prismd_connections(walk.log))
    walk.send(TERMINAL_CHORD)
    walk.wait_line(m1.TERMINAL_ASKED, since)
    _, conn = walk.need(m1._app_connected(walk.state, walk.qmp, "prismterm", since, before),
                        "Alt+Enter's terminal never reached prismd")
    walk.need(m1._window_shows(walk.state, walk.qmp, "a prompt in Alt+Enter's terminal",
                               window(walk, "Alt+Enter's terminal", conn, since), m1.terminal_lines,
                               lambda lines: any(m1.starts_with_prompt(line) for line in lines)),
              "Alt+Enter's terminal showed no prompt")
    walk.type_line("exit")
    walk.need(walk.state.wait(walk.qmp, "Alt+Enter's terminal to close",
                              lambda _q: m1.revoked(m1._serial_since(walk.state, since), conn.id) or None),
              "`exit` did not close Alt+Enter's terminal")
    walk.need(walk.state.wait_screen(walk.qmp, "the first terminal alone", lambda s: s.prompt_ready()),
              "the first terminal did not get the screen back")
    walk.prints("uname -n", walk.answers["hostname"])
    return f"Alt+Enter opens a second terminal at a prompt, on {walk.answers['hostname']}"


def ping(walk: Walk) -> str:
    walk.rows(f"ping -c 1 {HOST}", "one reply",
              lambda rows: any(ONE_REPLY in row for row in rows))
    return f"`ping -c 1 {HOST}` got its reply"


def over_ssh(walk: Walk, command: str) -> str:
    """The line that runs `command` on the host."""
    return (f"ssh -i {KEY} -o StrictHostKeyChecking=accept-new -p {walk.args.ssh_port} "
            f"-l {walk.args.ssh_user} {HOST} {command}")


def ssh(walk: Walk) -> str:
    """The guest makes a key, the host lets it in, and what later stages need
    comes over ssh: nothing is added to the release disk."""
    walk.prints(f"ssh-keygen -t ed25519 -N '' -f {KEY} > keygen.log; echo made=$?", "made=0")
    public = walk.rows(f"cat {KEY}.pub", "the public key",
                       lambda rows: PUBLIC_KEY.search("".join(row.strip("\n") for row in rows)))
    with Path(walk.args.authorized_keys).open("a", encoding="ascii") as keys:
        keys.write(public.group(0) + "\n")
    walk.prints(over_ssh(walk, "echo reached"), "reached")
    files = Path(walk.args.files)
    for name in (f"{TRACK}.wav", HELLO):
        size = (files / name).stat().st_size
        # wc's row: lines, words, bytes and the name.
        walk.rows(f"{over_ssh(walk, f'cat {files / name}')} > {name}; wc {name}", f"{name}'s {size} bytes",
                  lambda rows: any(row.split()[-2:] == [str(size), name] for row in rows))
    return f"the guest's own key opens the host's sshd, and {TRACK}.wav and {HELLO} came over it"


def launched(walk: Walk, app: str, query: str, files: bool, asked: str) -> tuple[int, m1.Connection]:
    """Start `app` from the launcher's row for `query`: the serial log's
    length before, and prismd's connection for its window, once placed."""
    before = len(m1.prismd_connections(walk.log))
    since = walk.need(m1._launcher_query(walk.state, walk.qmp, query, files),
                      f"the launcher never listed {query}")
    walk.send("ret")
    walk.wait_line(asked, since)
    _, conn = walk.need(m1._app_connected(walk.state, walk.qmp, app, since, before),
                        f"{app} never reached prismd")
    return since, conn


def closed(walk: Walk, app: str, conn: m1.Connection, since: int) -> None:
    walk.need(m1._app_ended(walk.state, walk.qmp, walk.screen, app, conn, since),
              f"{app} did not close back to the terminal")


def window(walk: Walk, what: str, conn: m1.Connection, since: int) -> tuple[int, int, int, int]:
    """Where `conn`'s window is on the screen, once it has one."""
    return walk.need(
        walk.state.wait(walk.qmp, f"{what}'s window",
                        lambda _q: m1.window_rect(m1._serial_since(walk.state, since), conn.id, conn.pid)),
        f"{what} was given no window")


def drawn(walk: Walk, what: str, conn: m1.Connection, since: int) -> None:
    """Check the screen shows something in `conn`'s window."""
    rect = window(walk, what, conn, since)
    walk.need(walk.state.wait_frame(walk.qmp, f"{what} on the screen",
                                    lambda f: m1.drawn_in(f.width, f.rgb, rect)),
              f"{what}'s window at {rect} is blank")


def calc(walk: Walk) -> str:
    since, conn = launched(walk, m1.CALC_APP, m1.CALC_APP, False, m1.CALC_ASKED)
    walk.wait_line(m1.CALC_READY, since)
    walk.send(m1.CALC_SUM)
    walk.wait_line(m1.CALC_ANSWER, since)
    drawn(walk, "calc", conn, since)
    closed(walk, m1.CALC_APP, conn, since)
    return "calc from the launcher makes 12*3 36"


def imgview(walk: Walk) -> str:
    since, conn = launched(walk, "imgview", SAMPLE, True,
                           f"prism-wm: asked the session: open {SAMPLE_PATH}")
    walk.need(walk.state.wait(walk.qmp, f"imgview to show {SAMPLE}.png",
                              lambda _q: SAMPLE_SHOWN.search(m1._serial_since(walk.state, since))),
              f"imgview never said it shows {SAMPLE}.png")
    drawn(walk, "imgview", conn, since)
    closed(walk, "imgview", conn, since)
    return f"the launcher's row for {SAMPLE}.png opens it in imgview"


def jamz(walk: Walk) -> str:
    path = f"/home/{walk.answers['user']}/{TRACK}.wav"
    since, conn = launched(walk, m1.MUSIC_APP, TRACK, True,
                           f"prism-wm: asked the session: open {path}")
    walk.wait_line(f"jamz: play 0 {TRACK}", since)
    walk.wait_line(m1.TRACK_END, since)
    time.sleep(m1.RING_DRAIN_S)
    closed(walk, m1.MUSIC_APP, conn, since)
    return f"the launcher's row for {path} plays it to its end in Music"


def lx_says(walk: Walk, command: str, want: str) -> str | Skipped | PullFailed:
    said = walk.rows(command, f"`{want}` from `{command}`",
                     lambda rows: lx_outcome(rows, want, walk.lent))
    if not isinstance(said, Skipped):
        walk.need(walk.state.wait_screen(walk.qmp, "the prompt after lx", lambda s: s.prompt_ready()),
                  f"`{command}` never came back")
    return said


def lx(walk: Walk) -> str | Skipped:
    said = lx_says(walk, f"lx ./{HELLO}", "hello")
    return said if isinstance(said, Skipped) else f"lx runs {HELLO}, a static musl binary"


def lx_run(walk: Walk) -> str | Skipped:
    """Pull an image from Docker Hub, the one registry a release install
    reaches, and run a container from it. A failure that may pass is tried
    again, each try with a deadline of its own."""
    for wait_s in (*PULL_WAITS_S, None):
        walk.state.deadline = time.monotonic() + max(walk.args.timeout, PULL_TIMEOUT_S)
        said = lx_says(walk, f"lx run --rm {IMAGE} -- cat /etc/os-release", IMAGE_SAYS)
        if isinstance(said, Skipped):
            return said
        if isinstance(said, str):
            return f"`lx run {IMAGE}` pulled it and ran it"
        if wait_s is None or not said.passes():
            break
        print(f"lx-run: {said.why}; trying again in {wait_s}s", flush=True)
        time.sleep(wait_s)
    raise StageFailure(said.blame(hub_answers()))


def write(walk: Walk) -> str:
    """Write in /home. /var is not a login's to write: what the walk leaves
    there is what authd saved, the phrase chosen at the first login, beside
    what setup did, the machine's name."""
    walk.prints(f"echo {KEEPSAKE} > keepsake; cat keepsake", KEEPSAKE)
    kept(walk)
    return f"a file in /home is written, and {HOSTNAME_FILE} names the machine"


def kept(walk: Walk) -> None:
    walk.prints("cat keepsake", KEEPSAKE)
    walk.prints(f"cat {HOSTNAME_FILE}", walk.answers["hostname"])


def reboot(walk: Walk) -> str:
    """The guest's own `reboot`, which QEMU's -no-reboot ends the boot at."""
    walk.type_line("clear; reboot")
    reason = fde.shutdown_reason(walk.qmp, time.monotonic() + walk.args.timeout)
    if reason != "guest-reset":
        raise StageFailure(f"QMP's SHUTDOWN reason is {reason}, not guest-reset")
    if walk.state.qemu.wait(timeout=60) != 0:
        raise StageFailure(f"QEMU exited {walk.state.qemu.returncode}")
    return "`reboot` in the terminal resets the machine"


def persist(walk: Walk) -> str:
    """The third boot: unlock, log in and read back what the walk wrote. The
    login goes from the password to the session only if authd's store in
    /var/lib kept the phrase: without one the greeter asks for it."""
    walk.wait_line(fde.ASKING.decode())
    unlock(walk)
    log_in(walk, first=False)
    terminal(walk)
    kept(walk)
    return "after the reboot /home's file, and the phrase and the name in /var, are as written"


BOOTS = {
    "setup": (("setup", set_up),),
    "walk": (("unlock-refused", refuse_wrong), ("unlock", unlock),
             ("login", lambda walk: log_in(walk, first=True)), ("terminal", terminal),
             ("ping", ping), ("ssh", ssh), ("calc", calc), ("imgview", imgview), ("jamz", jamz),
             ("lx", lx), ("lx-run", lx_run), ("write", write), ("reboot", reboot)),
    "again": (("persist", persist),),
}


def run_stages(stages, walk) -> bool:
    """Run `stages` in order, each with a deadline of its own, printing its
    STAGE line; stop at the first that fails."""
    for name, stage in stages:
        started = time.monotonic()
        walk.state.deadline = started + walk.args.timeout
        try:
            done = stage(walk)
        except (StageFailure, OSError, subprocess.TimeoutExpired) as e:
            print(f"STAGE {name} FAIL {' '.join(str(e).split())}", flush=True)
            return False
        result, what = ("SKIP", done.why) if isinstance(done, Skipped) else ("PASS", done)
        print(f"STAGE {name} {result} {what} ({time.monotonic() - started:.0f}s)", flush=True)
    return True


def secrets_on_serial(log: str, answers: dict[str, str]) -> list[str]:
    return [key for key in ("password", "passphrase") if answers[key] in log]


def boot(args: argparse.Namespace) -> int:
    answers = parse_answers(args.answers.read_text())
    args.key_budget_ms = None
    state = m1._start(args)
    if state is None:
        return m1.EXIT_SETUP
    qmp = None
    try:
        qmp = fbcon_screen.Qmp(args.qmp, time.monotonic() + 30)
        accel = args.qemu[args.qemu.index("-accel") + 1]
        walk = Walk(state, qmp, answers, args, lent=host_lends(accel))
        passed = run_stages(BOOTS[args.session], walk)
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        passed = False
    finally:
        m1.quit_qemu(state.qemu, qmp)
        print(state.timeline.report(state.shots))
    for key in secrets_on_serial(m1._serial(state.serial_path), answers):
        print(f"FAIL: the {key} is on the serial console")
        passed = False
    return 0 if passed else m1.EXIT_FAIL


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="session", required=True)
    judge = sub.add_parser("verdict")
    judge.add_argument("log", type=Path)
    for name in BOOTS:
        p = sub.add_parser(name)
        p.add_argument("--answers", type=Path, required=True)
        p.add_argument("--qmp", required=True)
        p.add_argument("--serial", required=True)
        p.add_argument("--shots", required=True)
        p.add_argument("--timeout", type=float, required=True)
        p.add_argument("--ssh-port", type=int)
        p.add_argument("--ssh-user")
        p.add_argument("--authorized-keys")
        p.add_argument("--files", help="the directory of the files the guest copies over ssh")
        p.add_argument("qemu", nargs="+")
    args = ap.parse_args(argv)
    if args.session != "verdict":
        return boot(args)
    problems = verdict(args.log.read_text(errors="replace"))
    for problem in problems:
        print(f"FAIL: {problem}")
    return m1.EXIT_FAIL if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
