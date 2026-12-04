#!/usr/bin/env python3
"""Drive the `mode=prism-v2` boot gate: greeter, login, a live shell in a
`prismterm` surface, and back to the greeter when the terminal exits.

`mode=prism-v2` runs the split session (`ARCHITECTURE_V2.md` §M1, §M2): init
starts `prismd` and `prism-session`; prism-session runs `prism-greeter` on
prismd, and once a password is accepted, the user's `prismterm`. This tool is
the gate's driver: it boots the image headless, reads prismd's ready line
from the serial log, types through QMP, and proves the result by decoding
the framebuffer, not by trusting a process's word.

  prism_m1.py watch --qmp SOCK --serial LOG --shots DIR --timeout S \
      -- QEMU ARGV...

Starts QEMU (adding `-qmp` and `-serial file:LOG`), then, in order:

  READY   prismd logs a line naming `prismd` and `ready` on the serial
          console. A line that merely mentions prismd (init's "starting
          prismd") is not it.
  SPLASH  the greeter's splash: the Indium art with its translucent bar.
  GREETER the login: the art with one empty field under the bar.
  KEYLAG  each key of the wrong password, struck one at a time, shows in
          the field within the key budget: the time from QMP send-key to
          the first screendump whose field differs. The budget is 250 ms
          under TCG and 50 ms under KVM (`--key-budget-ms` overrides it).
  DENIED  a wrong password leaves the login up, saying so in the field.
  TERM    the right password brings prismterm's shell prompt: the
          greeter is gone and the user's terminal is what is on screen.
  TAB     `ec<TAB>` completes to `echo` (AGAST #5470's path, now through
          prismd's input routing rather than the console).
  ECHO    a completed command's output appears in the framebuffer.
  CLEAR   `clear` leaves the screen blank but for one fresh prompt.
  COLOUR  `printf '\033[31mRED\033[0m\n'` draws RED in a red ink: the gate
          samples the glyph pixels of that row and requires red ones.
  SECOND  a second client (`/bin/prismterm` from the shell) is either
          refused or queued. prismd logs a client it refuses or queues; a
          client that was never granted an endpoint cannot reach prismd at
          all, and its own "no display:" line on the terminal is the
          refusal.
  LOGOUT  `exit` in the terminal ends the session and the greeter's login
          comes back, never the console's boot log.
  SAMEPID one prismd served both logins: one ready line, one pid, and no
          "stopped" line.
  RELOGIN the right password opens a new terminal with a shell prompt.

`prism_m1.py selftest` exercises the ready-line parser, the PPM
readback/decoder, the text and colour assertions, the second-client verdict
and the key encoder without a guest; test_prism_boot.sh runs it before the
live boot.

Exit: 0 pass (watch or selftest); 1 a phase failed or QEMU exited; 3 a
required tool could not be started (a SETUP ERROR, as the boot scripts).
"""

from __future__ import annotations

import argparse
import re
import string
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FBCON_TOOLS = HERE.parents[1] / "harland" / "tools"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402  (QMP, PPM, send-key)
import prism_session  # noqa: E402  (font faces and the text decoder)

EXIT_FAIL = 1
EXIT_SETUP = 3
POLL_S = 0.2

# The longest a typed key may take to reach the screen, from send-key to the
# screendump that shows it, by the machine's accelerator.
KEY_BUDGET_TCG_MS = 250.0
KEY_BUDGET_KVM_MS = 50.0
# How long one key may take to show at all before the phase gives up.
KEY_SHOW_TIMEOUT_S = 10.0

# prismd's readiness announcement, as init reads it. One line, naming both
# the server and the state; init's own chatter ("starting prismd") is not.
def parse_ready(text: str) -> str | None:
    """The ready line in a serial transcript, or None."""
    for line in text.splitlines():
        low = line.lower()
        if "prismd" in low and "ready" in low and "not ready" not in low and "starting" not in low:
            return line
    return None


# prismd's ready line names its own pid: `prismd: ready, seat seat0, pid N`.
_READY_PID = re.compile(r"prismd: ready\b.*\bpid (\d+)")


def prismd_pids(text: str) -> list[str]:
    """The pid each prismd ready line names, in order."""
    return [m.group(1) for m in _READY_PID.finditer(text)]


def one_prismd(text: str) -> str | None:
    """The pid of the one prismd that served the whole boot: exactly one
    ready line, naming a pid, and no prismd that stopped. None otherwise."""
    pids = prismd_pids(text)
    if len(pids) != 1 or "prismd: stopped" in text:
        return None
    return pids[0]


def parse_second_connection(text: str) -> str | None:
    """How prismd logged a second client: 'refused', 'queued', or None."""
    for line in text.splitlines():
        low = line.lower()
        if "prismd" not in low:
            continue
        if "refused" in low:
            return "refused"
        if "queued" in low:
            return "queued"
    return None


# The line a prismterm with no granted endpoint prints on its terminal.
NO_GRANT_PREFIX = "no display:"


def second_verdict(serial_text: str, lines: list[str]) -> str | None:
    """How the second client was turned away: prismd's own log line, or the
    client's report that no endpoint was granted to it; None until either."""
    logged = parse_second_connection(serial_text)
    if logged is not None:
        return logged
    if any(line.startswith(NO_GRANT_PREFIX) for line in lines):
        return "refused"
    return None


# Typing for commands the high-level key strings do not spell out: the
# colour probe is a printf format, so it needs quotes and a backslash.
_TEXT_KEYS = {
    " ": "spc",
    "\\": "backslash",
    "'": "apostrophe",
    '"': "shift-apostrophe",
    "[": "bracket_left",
    "]": "bracket_right",
    "-": "minus",
    ".": "dot",
    "/": "slash",
    ";": "semicolon",
    ",": "comma",
    "=": "equal",
    ":": "shift-semicolon",
    "~": "shift-grave_accent",
    "_": "shift-minus",
}
_LOWER = set(string.ascii_lowercase)
_DIGITS = set(string.digits)
_UPPER = set(string.ascii_uppercase)


def type_keys(text: str) -> str:
    """A QEMU send-key sequence that types `text` literally."""
    tokens: list[str] = []
    for ch in text:
        if ch in _LOWER or ch in _DIGITS:
            tokens.append(ch)
        elif ch in _UPPER:
            tokens.append("shift-" + ch.lower())
        elif ch in _TEXT_KEYS:
            tokens.append(_TEXT_KEYS[ch])
        else:
            raise ValueError(f"cannot type {ch!r}")
    return " ".join(tokens)


def uses_kvm(qemu_argv: list[str]) -> bool:
    """Whether a QEMU command line runs on KVM rather than TCG."""
    for i, arg in enumerate(qemu_argv):
        if arg == "-enable-kvm":
            return True
        if arg in ("-accel", "-machine", "-M") and i + 1 < len(qemu_argv):
            opts = qemu_argv[i + 1].split(",")
            if opts[0] == "kvm" or "accel=kvm" in opts or any(
                o.startswith("accel=kvm") for o in opts
            ):
                return True
    return False


def key_budget_ms(qemu_argv: list[str], override: float | None) -> float:
    """The key-to-frame budget for this machine: `override`, else by accelerator."""
    if override is not None:
        return override
    return KEY_BUDGET_KVM_MS if uses_kvm(qemu_argv) else KEY_BUDGET_TCG_MS


def key_tokens(keys: str) -> list[str]:
    """The keys of a send-key sequence that type into the field: all but Enter."""
    return [k for k in keys.split() if k != "ret"]


def field_bytes(frame: "Frame") -> bytes:
    """The RGB bytes of the login field's rect, row after row."""
    stage = _art().stage(frame.width, frame.height, _frame_face(frame))
    fx, fy, fw, fh = stage.field
    rows = []
    for y in range(fy, fy + fh):
        start = (y * frame.width + fx) * 3
        rows.append(frame.rgb[start:start + fw * 3])
    return b"".join(rows)


def reddish(pixel: tuple[int, int, int]) -> bool:
    """A red ink: the red channel clearly above both others."""
    r, g, b = pixel
    return r >= 90 and r - max(g, b) >= 40


@dataclass
class Screen:
    """Decoded text over the pixels it came from, at the grid's origin."""

    width: int
    height: int
    rgb: bytes
    face: tuple[int, int, dict[int, str]]
    origin: tuple[int, int]
    lines: list[str]

    def has(self, want: str) -> bool:
        return any(line == want for line in self.lines)

    def row_with(self, want: str) -> int | None:
        for row, line in enumerate(self.lines):
            if line == want:
                return row
        return None

    def cleared(self) -> bool:
        shown = [line for line in self.lines if line]
        return len(shown) == 1 and shown[0].startswith("rzsh>")

    def prompt_ready(self) -> bool:
        return any(line.startswith("rzsh>") for line in self.lines)

    def has_red_text(self, want: str, min_pixels: int = 4) -> bool:
        """Whether `want`'s row is drawn in red ink, by sampling its glyph
        pixels. Anti-aliased edges are included; the count is over the
        row's cells so a single stray pixel cannot pass it."""
        row = self.row_with(want)
        if row is None:
            return False
        fw, fh, _ = self.face
        ox, oy = self.origin
        reds = 0
        for col in range(len(want)):
            x0, y0 = ox + col * fw, oy + row * fh
            for gy in range(fh):
                for gx in range(fw):
                    x, y = x0 + gx, y0 + gy
                    if x < 0 or y < 0 or x >= self.width or y >= self.height:
                        continue
                    p = prism_session.pixel(self.rgb, self.width, x, y)
                    if reddish(p) and prism_session.luma(self.rgb, self.width, x, y) > 40:
                        reds += 1
        return reds >= min_pixels


@dataclass
class Frame:
    """One QMP screendump."""

    width: int
    height: int
    rgb: bytes

    @classmethod
    def read(cls, path: Path) -> "Frame":
        width, height, rgb = fbcon_screen.read_ppm(path.read_bytes())
        return cls(width, height, rgb)

    def screen(self) -> Screen:
        """Decode the frame at the origin that reads the most text.

        A fullscreen prismterm may inset its grid like the old tile or fill
        the frame; the gate accepts either and picks the one that decodes,
        so it does not bake in a padding decision made elsewhere."""
        large_at, faces = _faces()
        face = faces["LARGE" if self.width > large_at else "SMALL"]
        fw, fh, _ = face
        candidates = ((0, 0), prism_session.tile_origin(self.width, self.height))
        best: Screen | None = None
        for origin in dict.fromkeys(candidates):
            cols = max((self.width - origin[0]) // fw, 1)
            rows = max((self.height - origin[1]) // fh, 1)
            lines = prism_session.decode(
                self.width, self.height, self.rgb, face,
                origin=origin, cols=cols, rows=rows,
            )
            scored = Screen(self.width, self.height, self.rgb, face, origin, lines)
            if best is None or len([l for l in lines if l]) > len([l for l in best.lines if l]):
                best = scored
        assert best is not None
        return best


_ART_CACHE: "prism_session.Art | None" = None


def _art() -> "prism_session.Art":
    global _ART_CACHE
    if _ART_CACHE is None:
        _ART_CACHE = prism_session.Art()
    return _ART_CACHE


def _frame_face(frame: "Frame"):
    large_at, faces = _faces()
    return faces["LARGE" if frame.width > large_at else "SMALL"]


def splash_shown(frame: "Frame") -> bool:
    """The greeter's splash: the art everywhere but its translucent bar."""
    return _art().splash_frame(frame.width, frame.height, frame.rgb, _frame_face(frame))


def login_field(frame: "Frame") -> str | None:
    """The login field's text when the greeter's login is on screen; None
    when the frame is anything else."""
    art = _art()
    face = _frame_face(frame)
    if not art.login_frame(frame.width, frame.height, frame.rgb, face):
        return None
    return art.field_line(frame.width, frame.height, frame.rgb, face)


_FACES_CACHE: tuple[int, dict[str, tuple[int, int, dict[int, str]]]] | None = None


def _faces() -> tuple[int, dict[str, tuple[int, int, dict[int, str]]]]:
    global _FACES_CACHE
    if _FACES_CACHE is None:
        _FACES_CACHE = prism_session.load_faces()
    return _FACES_CACHE


def _ppm(width: int, height: int, rgb: bytes) -> bytes:
    return b"P6\n%d %d\n255\n" % (width, height) + rgb


def _blank_rgb(width: int, height: int, colour: tuple[int, int, int]) -> bytearray:
    return bytearray(bytes(colour) * (width * height))


# --------------------------------------------------------------------------
# Selftest: the harness, without a guest.
# --------------------------------------------------------------------------


def selftest() -> int:
    ready_cases = [
        ("[prismd] ready\n", True),
        ("prismd: ready, seat default\n", True),
        ("log\nprismd ready after 3 frames\nmore\n", True),
        ("[init_prism] starting prismd...\n", False),
        ("[init_prism] starting prismd\n[init_prism] starting Indium...\n", False),
        ("[prismd] not ready\n", False),
        ("nothing here\n", False),
    ]
    for text, want in ready_cases:
        got = parse_ready(text) is not None
        if got != want:
            print(f"FAIL: selftest ready {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    pid_cases = [
        ("prismd: ready, seat seat0, pid 7\nprismd: client connected (pid 9)\n", "7"),
        ("prismd: ready, seat seat0, pid 7\nprismd: ready, seat seat0, pid 12\n", None),
        ("prismd: ready, seat seat0, pid 7\nprismd: stopped after 3 frame(s)\n", None),
        ("prismd: ready, seat seat0\n", None),
        ("", None),
    ]
    for text, want in pid_cases:
        got = one_prismd(text)
        if got != want:
            print(f"FAIL: selftest one prismd {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    second_cases = [
        ("[prismd] client 2 refused: single client\n", "refused"),
        ("[prismd] client 2 queued behind the fullscreen seat\n", "queued"),
        ("[prismd] client 1 welcome\n", None),
        ("[init_prism] starting prismd\n", None),
    ]
    for text, want in second_cases:
        got = parse_second_connection(text)
        if got != want:
            print(f"FAIL: selftest second connection {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    no_grant = ["rzsh> /bin/prismterm",
                "no display: prismd has not granted this process a connection"]
    if second_verdict("", no_grant) != "refused":
        print("FAIL: selftest second client without a grant is not refused")
        return EXIT_FAIL
    if second_verdict("", ["rzsh> /bin/prismterm"]) is not None:
        print("FAIL: selftest second client verdict before it answered")
        return EXIT_FAIL

    kvm_cases = [
        (["-cpu", "Haswell-v1"], False),
        (["-enable-kvm"], True),
        (["-accel", "kvm"], True),
        (["-accel", "tcg"], False),
        (["-machine", "q35,accel=kvm"], True),
        (["-machine", "q35,kernel-irqchip=split"], False),
    ]
    for argv, want in kvm_cases:
        if uses_kvm(argv) != want:
            print(f"FAIL: selftest accelerator {argv}: want kvm={want}")
            return EXIT_FAIL
    if key_budget_ms(["-enable-kvm"], None) != KEY_BUDGET_KVM_MS \
            or key_budget_ms([], None) != KEY_BUDGET_TCG_MS \
            or key_budget_ms([], 75.0) != 75.0:
        print("FAIL: selftest key budget")
        return EXIT_FAIL
    if key_tokens("n o p e ret") != ["n", "o", "p", "e"]:
        print("FAIL: selftest key tokens")
        return EXIT_FAIL

    keys = type_keys("printf '\\033[31mRED\\033[0m\\n'")
    if "backslash" not in keys or "apostrophe" not in keys or "shift-r" not in keys:
        print(f"FAIL: selftest key encoder: {keys}")
        return EXIT_FAIL
    fbcon_screen.parse_keys(keys)  # raises if the sequence is malformed

    # Framebuffer readback: a synthetic PPM must come back with the pixels
    # that were written, decode to text, and fail an assertion it should.
    width, height = 320, 96
    rgb = _blank_rgb(width, height, (0x10, 0x10, 0x10))
    for y in range(8, 24):
        for x in range(8, 24):
            i = (y * width + x) * 3
            rgb[i], rgb[i + 1], rgb[i + 2] = 0xCD, 0x00, 0x00
    with tempfile.TemporaryDirectory() as tmp:
        ppm = Path(tmp) / "frame.ppm"
        ppm.write_bytes(_ppm(width, height, bytes(rgb)))
        frame = Frame.read(ppm)
    if (frame.width, frame.height) != (width, height):
        print("FAIL: selftest readback dimensions")
        return EXIT_FAIL
    if not reddish(frame.rgb[(12 * width + 12) * 3:(12 * width + 12) * 3 + 3]):
        print("FAIL: selftest readback pixel")
        return EXIT_FAIL
    screen = frame.screen()
    if screen.has("RED") or screen.cleared():
        print("FAIL: selftest blank screen asserts too much")
        return EXIT_FAIL

    # The colour assertion: a hand-built screen whose RED row is red passes,
    # and the same row in the default ink does not.
    face = _faces()[1]["SMALL"]
    fw, fh, _ = face
    red = bytearray(rgb)
    for y in range(fh, 2 * fh):
        for x in range(0, 3 * fw):
            i = (y * width + x) * 3
            red[i], red[i + 1], red[i + 2] = 0xCD, 0x00, 0x00
    red_screen = Screen(width, height, bytes(red), face, (0, 0), ["", "RED"])
    if not red_screen.has_red_text("RED"):
        print("FAIL: selftest red row not seen")
        return EXIT_FAIL
    ink_screen = Screen(
        width, height, bytes(_blank_rgb(width, height, (0x10, 0x10, 0x10))),
        face, (0, 0), ["", "RED"],
    )
    if ink_screen.has_red_text("RED"):
        print("FAIL: selftest dark row read as red")
        return EXIT_FAIL

    print("PASS: M1.5 harness selftest (ready line, prismd pid, readback, echo/clear/tab/colour, second connection, key budget)")
    return 0


# --------------------------------------------------------------------------
# Live driver.
# --------------------------------------------------------------------------


# The boot's serial log so far, read as the v1 reader reads it.
_serial = prism_session.read_serial


@dataclass
class Watch:
    qmp_path: Path
    serial_path: Path
    shots: Path
    deadline: float
    key_budget_ms: float = KEY_BUDGET_TCG_MS
    qemu: subprocess.Popen = field(init=False)

    def shot(self, qmp: fbcon_screen.Qmp) -> Frame | None:
        path = self.shots / "m1.ppm"
        path.unlink(missing_ok=True)
        reply = qmp.call("screendump", filename=str(path))
        if "error" in reply or not path.exists():
            return None
        return Frame.read(path)

    def send(self, qmp: fbcon_screen.Qmp, keys: str) -> None:
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))

    def wait(self, qmp: fbcon_screen.Qmp, what: str, check):
        """Poll `check` until it returns something truthy, or fail."""
        while time.monotonic() < self.deadline:
            if self.qemu.poll() is not None:
                print(f"FAIL: QEMU exited ({self.qemu.returncode}) while waiting for {what}")
                return None
            value = check(qmp)
            if value is not None and value is not False:
                return value
            time.sleep(POLL_S)
        print(f"FAIL: timed out waiting for {what}")
        return None

    def wait_frame(self, qmp: fbcon_screen.Qmp, what: str, predicate):
        def check(_qmp):
            frame = self.shot(qmp)
            if frame is None:
                return None
            return frame if predicate(frame) else None

        return self.wait(qmp, what, check)

    def login(self, qmp: fbcon_screen.Qmp, tag: str) -> bool:
        """At the greeter's login: a wrong password is denied, then the
        right one brings the terminal's prompt."""
        placeholder = _art().k.placeholder
        denied = _art().k.denied
        if self.wait_frame(
            qmp, f"{tag}: the greeter's login",
            lambda f: login_field(f) == placeholder,
        ) is None:
            return False
        print(f"{tag} the login is up, one field under the bar")
        if not self.type_timed(qmp, tag, prism_session.WRONG):
            return False
        if self.wait_frame(
            qmp, f"{tag}: a wrong password denied",
            lambda f: login_field(f) == denied,
        ) is None:
            return False
        print(f"DENIED {tag.lower()}: a wrong password left the login up")
        self.send(qmp, prism_session.PASSWORD)
        return True

    def key_to_frame(self, qmp: fbcon_screen.Qmp, key: str) -> float | None:
        """Strike `key` and return the seconds until a screendump shows the
        login field changed; None when it never does. The time is taken when
        that screendump returns, so it bounds the latency from above."""
        before = self.shot(qmp)
        if before is None:
            return None
        baseline = field_bytes(before)
        start = time.monotonic()
        reply = qmp.call("send-key", keys=[{"type": "qcode", "data": key}])
        if "error" in reply:
            raise ConnectionError(f"send-key {key}: {reply['error']}")
        give_up = min(self.deadline, start + KEY_SHOW_TIMEOUT_S)
        while time.monotonic() < give_up:
            frame = self.shot(qmp)
            if frame is not None and field_bytes(frame) != baseline:
                return time.monotonic() - start
        return None

    def type_timed(self, qmp: fbcon_screen.Qmp, tag: str, keys: str) -> bool:
        """Type `keys` into the login one at a time, timing each key from
        send-key to the frame that shows it, then press Enter. Fails when a
        key misses the budget or the field does not read one mask per key."""
        typed = key_tokens(keys)
        lags: list[float] = []
        for n, key in enumerate(typed, start=1):
            lag = self.key_to_frame(qmp, key)
            if lag is None:
                print(f"FAIL: {tag}: key {n} ({key}) never reached the login field")
                return False
            lags.append(lag * 1000)
            masks = "*" * n
            if self.wait_frame(
                qmp, f"{tag}: the field to show {masks}",
                lambda f: login_field(f) == masks,
            ) is None:
                return False
            # The key's release (send-key's hold time) lands before the next.
            time.sleep(fbcon_screen.KEY_GAP_S)
        worst = max(lags)
        shown = ", ".join(f"{ms:.0f}" for ms in lags)
        if worst > self.key_budget_ms:
            print(f"FAIL: {tag}: key-to-frame {worst:.0f} ms over the "
                  f"{self.key_budget_ms:.0f} ms budget (keys: {shown} ms)")
            return False
        print(f"KEYLAG {tag.lower()}: key-to-frame max {worst:.0f} ms, "
              f"budget {self.key_budget_ms:.0f} ms (keys: {shown} ms)")
        self.send(qmp, "ret")
        return True

    def wait_screen(self, qmp: fbcon_screen.Qmp, what: str, predicate):
        def check(_qmp):
            frame = self.shot(qmp)
            if frame is None:
                return None
            screen = frame.screen()
            return screen if predicate(screen) else None

        return self.wait(qmp, what, check)


def _start(args: argparse.Namespace) -> Watch | None:
    """Start QEMU with the QMP socket and serial log added; None when it
    cannot be started."""
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    serial = Path(args.serial)
    serial.unlink(missing_ok=True)
    argv = args.qemu + [
        "-qmp", f"unix:{args.qmp},server=on,wait=off",
        "-serial", f"file:{serial}",
    ]
    try:
        with (shots / "qemu.out").open("wb") as qemu_out:
            qemu = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL,
                stdout=qemu_out, stderr=subprocess.STDOUT,
            )
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return None
    state = Watch(Path(args.qmp), serial, shots, time.monotonic() + args.timeout,
                  key_budget_ms(args.qemu, args.key_budget_ms))
    state.qemu = qemu
    return state


def _to_prompt(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """READY, SPLASH, GREETER, DENIED and TERM: boot to the user's first
    shell prompt."""
    ready = state.wait(qmp, "prismd's ready line", lambda _q: parse_ready(_serial(state.serial_path)))
    if ready is None:
        return False
    print(f"READY {ready.strip()}")

    if state.wait_frame(qmp, "the greeter's splash", splash_shown) is None:
        return False
    print("SPLASH the Indium art with a translucent bar")

    if not state.login(qmp, "GREETER"):
        return False
    if state.wait_screen(qmp, "the prismterm shell prompt", lambda s: s.prompt_ready()) is None:
        return False
    print("TERM prismterm surface shows a shell prompt")
    return True


def watch(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    serial = state.serial_path
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if not _to_prompt(state, qmp):
            return EXIT_FAIL

        state.send(qmp, prism_session.TAB_COMMAND)
        if state.wait_screen(
            qmp, "TAB to complete ec -> echo",
            lambda s: any(l.startswith(prism_session.TAB_COMMAND_TEXT) for l in s.lines),
        ) is None:
            return EXIT_FAIL
        print("TAB ec<TAB> completed to echo")

        # The tab completed `echo` in place; finish the command on that line.
        state.send(qmp, prism_session.ECHO_REST)
        if state.wait_screen(
            qmp, "the echo output on screen",
            lambda s: s.has("hi") and s.prompt_ready(),
        ) is None:
            return EXIT_FAIL
        print("ECHO echoed output appears in the framebuffer")

        state.send(qmp, prism_session.CLEAR)
        if state.wait_screen(qmp, "clear to leave one prompt", lambda s: s.cleared()) is None:
            return EXIT_FAIL
        print("CLEAR left the screen blank but for one prompt")

        state.send(qmp, type_keys("printf '\\033[31mRED\\033[0m\\n'") + " ret")
        if state.wait_screen(
            qmp, "RED drawn in red ink",
            lambda s: s.has("RED") and s.has_red_text("RED"),
        ) is None:
            return EXIT_FAIL
        print("COLOUR printed RED in red ink")

        state.send(qmp, type_keys("/bin/prismterm") + " ret")
        second = state.wait_screen(
            qmp, "a second connection to be refused or queued",
            lambda s: second_verdict(_serial(serial), s.lines) is not None,
        )
        if second is None:
            return EXIT_FAIL
        verdict = second_verdict(_serial(serial), second.lines)
        print(f"SECOND second connection {verdict}")

        state.send(qmp, prism_session.EXIT)
        if not state.login(qmp, "LOGOUT"):
            return EXIT_FAIL
        pid = one_prismd(_serial(serial))
        if pid is None:
            print(f"FAIL: prismd did not persist across the logout: ready pids "
                  f"{prismd_pids(_serial(serial))}")
            return EXIT_FAIL
        print(f"SAMEPID one prismd, pid {pid}, served both logins")
        if state.wait_screen(qmp, "the second login's prompt", lambda s: s.prompt_ready()) is None:
            return EXIT_FAIL
        print("RELOGIN the right password opened a new terminal")

        print("PASS: make prism boots splash, greeter, a live shell in a prismterm surface, and back to the greeter")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        qemu.kill()
        qemu.wait()


def _live_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--qmp", required=True)
    p.add_argument("--serial", required=True)
    p.add_argument("--shots", required=True)
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--key-budget-ms", type=float, default=None,
                   help="key-to-frame budget (default 250 under TCG, 50 under KVM)")
    p.add_argument("qemu", nargs=argparse.REMAINDER)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="exercise the harness without a guest")
    w = sub.add_parser("watch", help="boot QEMU and run the live phases")
    _live_args(w)
    args = ap.parse_args(argv)
    if args.cmd == "selftest":
        return selftest()
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error(f"{args.cmd} needs -- QEMU ARGV")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
