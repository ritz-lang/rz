#!/usr/bin/env python3
"""Read harland's framebuffer console back out of a screendump (AGAST #4868).

The kernel draws text with the 8x16 font in
kernel/src/drivers/display/font8x16.ritz (doubled on modes wider than 2000
px), cells packed from the top-left corner, each in its own two colours
(SGR inks from the terminal palette). This parses that same table, cuts a
QEMU screendump (binary PPM) into cells, takes each cell's commonest colour
as its background and every other pixel as on, and matches the on/off
pixels against the glyphs. The on pixels' colour is the cell's ink. A cell
under the cursor matches on its top 14 rows. Anything else is '?'.

  fbcon_screen.py decode SHOT.ppm
      print the screen's text

  fbcon_screen.py watch --qmp SOCK --shots DIR --timeout S
                        [--poll S] [--expect RE]... [--absent RE]...
                        [--idle-after RE]
                        [--send RE KEYS]... [--qmp-do RE CMD]... -- QEMU ARGV...
      start QEMU with `-qmp unix:SOCK,server=on,wait=off` appended, take a
      screendump every second, and pass once every --expect regex has been
      on screen (in any shot: the boot log scrolls) and, with --idle-after,
      CPU 0 has been seen halted (HLT=1: idle in sti;hlt) after that regex
      appeared. --expect-ink RE RRGGBB passes once a line shows a match of
      RE whose every non-blank character is drawn in that colour. An --absent regex on screen fails at once. QEMU is killed
      at the end; the last screen's text is in DIR/screen.txt, every
      screen's in DIR/screens.txt.

      --send RE KEYS types at the guest's keyboard (AGAST #4888): once RE is
      on screen, each of KEYS (space-separated QEMU key names, `-` joining a
      chord: "e c h o spc h i ret", "ctrl-c", "shift-4"; `@MS` holds it
      down MS milliseconds: "a@1200") goes to QMP send-key in turn. The
      --send steps run in order, each only after the one before it was
      sent, and the watch passes only once all were sent.

      --qmp-do RE CMD runs one QMP command once RE is on screen (AGAST
      #4889's hot-plug): CMD is its name and key=value arguments,
      "device_del id=kbd" or "device_add driver=usb-kbd id=kbd bus=xhci1.0".
      It is a step in the same order as the --send steps; a QMP error fails
      the watch.

Exit: 0 pass; 1 fail (timeout, an --absent match, QEMU exited early);
3 QEMU could not be started (a SETUP ERROR, as the other boot scripts).
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT_SRC = HERE.parent / "kernel/src/drivers/display/font8x16.ritz"

FONT_W = 8
FONT_H = 16
FONT_FIRST = 32
SCALE2_MIN_WIDTH = 2000  # textgrid.ritz GRID_SCALE2_MIN_WIDTH
CURSOR_ROWS = 2  # fbcon.ritz CURSOR_ROWS

EXIT_FAIL = 1
EXIT_SETUP = 3


def load_font(src: Path = FONT_SRC) -> dict[bytes, str]:
    """Glyph bitmap (16 row bytes) -> character, from FONT_8X16's table."""
    m = re.search(
        r"^const FONT_8X16: \[\d+\]u8 = \[(.*?)^\]",
        src.read_text(),
        re.DOTALL | re.MULTILINE,
    )
    if m is None:
        raise ValueError(f"{src}: no FONT_8X16 table")
    body = re.sub(r"#[^\n]*", "", m.group(1))
    values = [int(v, 16) for v in re.findall(r"0x[0-9A-Fa-f]{2}", body)]
    if len(values) % FONT_H:
        raise ValueError(
            f"{src}: FONT_8X16 has {len(values)} bytes, not a multiple of {FONT_H}"
        )
    glyphs: dict[bytes, str] = {}
    for i in range(len(values) // FONT_H):
        bitmap = bytes(values[i * FONT_H : (i + 1) * FONT_H])
        glyphs.setdefault(bitmap, chr(FONT_FIRST + i))
    return glyphs


def read_ppm(data: bytes) -> tuple[int, int, bytes]:
    """(width, height, RGB bytes) of a binary (P6, maxval 255) PPM."""
    fields: list[bytes] = []
    pos = 0
    while len(fields) < 4:
        while data[pos : pos + 1].isspace():
            pos += 1
        if data[pos : pos + 1] == b"#":
            pos = data.index(b"\n", pos) + 1
            continue
        end = pos
        while not data[end : end + 1].isspace():
            end += 1
        fields.append(data[pos:end])
        pos = end
    if fields[0] != b"P6" or fields[3] != b"255":
        raise ValueError("not a binary 8-bit PPM")
    width, height = int(fields[1]), int(fields[2])
    pos += 1
    return width, height, data[pos : pos + width * height * 3]


Cell = tuple[str, "int | None"]  # the character, its ink as 0xRRGGBB (None: blank)


def decode_cells(
    width: int, height: int, rgb: bytes, glyphs: dict[bytes, str]
) -> list[list[Cell]]:
    """The screen's cells, row by row: each one's character and ink."""
    scale = 2 if width > SCALE2_MIN_WIDTH else 1
    cw, ch = FONT_W * scale, FONT_H * scale
    cols, rows = width // cw, height // ch
    top_rows = FONT_H - CURSOR_ROWS
    by_top = {}
    for bitmap, c in glyphs.items():
        by_top.setdefault(bitmap[:top_rows], c)

    def colour(x: int, y: int) -> int:
        i = (y * width + x) * 3
        return (rgb[i] << 16) | (rgb[i + 1] << 8) | rgb[i + 2]

    screen = []
    for row in range(rows):
        cells: list[Cell] = []
        for col in range(cols):
            x0, y0 = col * cw, row * ch
            px = [
                [colour(x0 + gx * scale, y0 + gy * scale) for gx in range(FONT_W)]
                for gy in range(FONT_H)
            ]
            counts = Counter(p for line in px for p in line)
            bg = counts.most_common(1)[0][0]
            bitmap = bytes(
                sum(0x80 >> gx for gx in range(FONT_W) if line[gx] != bg)
                for line in px
            )
            c = glyphs.get(bitmap)
            if c is None:
                c = by_top.get(bitmap[:top_rows], "?")
            del counts[bg]
            ink = counts.most_common(1)[0][0] if counts else None
            cells.append((c, ink))
        screen.append(cells)
    return screen


def text_of(cells: list[Cell]) -> str:
    return "".join(c for c, _ in cells).rstrip()


def decode(width: int, height: int, rgb: bytes, glyphs: dict[bytes, str]) -> list[str]:
    """The screen's text, one string per row, trailing blanks dropped."""
    return [text_of(row) for row in decode_cells(width, height, rgb, glyphs)]


def inked(screen: list[list[Cell]], pattern: "re.Pattern[str]", ink: int) -> bool:
    """Whether a line shows a match of `pattern` with every non-blank
    character in it drawn in `ink`."""
    for row in screen:
        line = text_of(row)
        for m in pattern.finditer(line):
            span = row[m.start() : m.end()]
            if span and all(c == " " or i == ink for c, i in span):
                return True
    return False


def decode_file(path: Path, glyphs: dict[bytes, str] | None = None) -> list[str]:
    return [text_of(row) for row in decode_file_cells(path, glyphs)]


def decode_file_cells(
    path: Path, glyphs: dict[bytes, str] | None = None
) -> list[list[Cell]]:
    width, height, rgb = read_ppm(path.read_bytes())
    return decode_cells(width, height, rgb, glyphs or load_font())


def qemu_exit(qemu: subprocess.Popen, qemu_out: Path) -> str | None:
    """How QEMU ended, with the last line it printed; None while it runs."""
    if qemu.poll() is None:
        return None
    said = qemu_out.read_text(errors="replace").strip().splitlines()
    return f"QEMU exited ({qemu.returncode})" + (f": {said[-1]}" if said else "")


class Qmp:
    """A QMP connection, waited for until `deadline`. Given the QEMU process
    and its output file, the wait also ends when that QEMU has exited."""

    def __init__(self, path: str, deadline: float,
                 qemu: subprocess.Popen | None = None, qemu_out: Path | None = None):
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(path)
                break
            except OSError:
                self.sock.close()
                if qemu is not None and qemu_out is not None:
                    ended = qemu_exit(qemu, qemu_out)
                    if ended is not None:
                        raise ConnectionError(ended) from None
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        self.buf = b""
        # One command and its reply at a time: a harness may type from a
        # second thread (prism_session's SerialTail) while it screendumps.
        self._lock = threading.Lock()
        self._read()  # greeting
        self.call("qmp_capabilities")

    def _read(self) -> dict:
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("QMP closed")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def call(self, cmd: str, **args) -> dict:
        msg = {"execute": cmd}
        if args:
            msg["arguments"] = args
        with self._lock:
            self.sock.sendall(json.dumps(msg).encode() + b"\n")
            while True:
                reply = self._read()
                if "return" in reply or "error" in reply:
                    return reply

    def event(self) -> dict:
        """The next event, waited for. One that comes while `call` waits for
        its reply is dropped."""
        with self._lock:
            while True:
                message = self._read()
                if "event" in message:
                    return message

    def hmp(self, command: str, cpu: int = 0) -> str:
        """An HMP command's answer, read from `cpu`. Each command gets a
        monitor of its own, so an HMP `cpu N` does not reach the next one."""
        reply = self.call("human-monitor-command", **{"command-line": command, "cpu-index": cpu})
        return reply.get("return", "")


KEY_GAP_S = 0.1  # between keys: each send-key is a press and a release


Chord = tuple[list[str], int | None]


def parse_keys(keys: str) -> list[Chord]:
    """'e ctrl-c a@900' -> [(['e'], None), (['ctrl', 'c'], None), (['a'], 900)]:
    one chord per key, with its hold time in ms if it has one."""
    chords: list[Chord] = []
    for token in keys.split():
        names, at, hold = token.partition("@")
        chord = names.split("-")
        if any(not n for n in chord) or (at and not hold.isdigit()):
            raise ValueError(f"bad key list: {keys!r}")
        chords.append((chord, int(hold) if hold else None))
    if not chords:
        raise ValueError(f"bad key list: {keys!r}")
    return chords


def parse_qmp_do(cmd: str) -> tuple[str, dict[str, str]]:
    """'device_del id=kbd' -> ('device_del', {'id': 'kbd'})."""
    name, *pairs = cmd.split()
    args: dict[str, str] = {}
    for p in pairs:
        k, eq, v = p.partition("=")
        if not k or not eq:
            raise ValueError(f"bad QMP command: {cmd!r}")
        args[k] = v
    return name, args


def qmp_do(qmp: Qmp, cmd: tuple[str, dict[str, str]]) -> None:
    reply = qmp.call(cmd[0], **cmd[1])
    if "error" in reply:
        raise ConnectionError(f"{cmd[0]}: {reply['error']}")


class Step(argparse.Action):
    """--send and --qmp-do append to one list, so they keep their order."""

    def __call__(self, parser, namespace, values, option_string=None):
        steps = getattr(namespace, self.dest) or []
        setattr(namespace, self.dest, steps + [(self.const, values[0], values[1])])


def send_keys(qmp: Qmp, chords: list[Chord]) -> None:
    for chord, hold in chords:
        args: dict = {"keys": [{"type": "qcode", "data": n} for n in chord]}
        if hold is not None:
            args["hold-time"] = hold
        reply = qmp.call("send-key", **args)
        if "error" in reply:
            raise ConnectionError(f"send-key {'-'.join(chord)}: {reply['error']}")
        # send-key returns at once; a held key is released hold ms later.
        time.sleep(KEY_GAP_S + (hold or 0) / 1000)


def cpu0_halted(qmp: Qmp) -> bool:
    qmp.hmp("cpu 0")
    return re.search(r"\bHLT=1\b", qmp.hmp("info registers")) is not None


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    glyphs = load_font()
    argv = args.qemu + ["-qmp", f"unix:{args.qmp},server=on,wait=off"]
    try:
        with open(shots / "qemu.out", "wb") as qemu_out:
            qemu = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=qemu_out,
                stderr=subprocess.STDOUT,
            )
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP
    deadline = time.monotonic() + args.timeout
    pending = list(args.expect)
    pending_ink = [(re.compile(r), int(c, 16)) for r, c in args.expect_ink]
    idle_re = re.compile(args.idle_after) if args.idle_after else None
    idle_armed = False
    idle_seen = idle_re is None
    absent = [re.compile(a) for a in args.absent]
    steps = [
        (re.compile(r), kind, parse_keys(x) if kind == "keys" else parse_qmp_do(x))
        for kind, r, x in args.steps
    ]
    screens = (shots / "screens.txt").open("w")
    lines: list[str] = []
    rc = EXIT_FAIL
    why = "timeout"
    try:
        qmp = Qmp(args.qmp, deadline)
        n = 0
        while time.monotonic() < deadline:
            if qemu.poll() is not None:
                why = f"QEMU exited ({qemu.returncode})"
                break
            shot = shots / "shot.ppm"
            reply = qmp.call("screendump", filename=str(shot))
            if "error" in reply or not shot.exists():
                time.sleep(args.poll)
                continue
            screen = decode_file_cells(shot, glyphs)
            lines = [text_of(row) for row in screen]
            text = "\n".join(lines)
            n += 1
            screens.write(f"===== screen {n} =====\n{text}\n")
            bad = [a.pattern for a in absent if a.search(text)]
            if bad:
                why = f"on screen, must not be: {bad}"
                break
            pending = [e for e in pending if not re.search(e, text)]
            pending_ink = [(r, c) for r, c in pending_ink if not inked(screen, r, c)]
            if steps and steps[0][0].search(text):
                _, kind, what = steps.pop(0)
                if kind == "keys":
                    send_keys(qmp, what)
                else:
                    qmp_do(qmp, what)
                time.sleep(1)
                continue
            if idle_re is not None and not idle_armed and idle_re.search(text):
                idle_armed = True
            if idle_armed and not idle_seen:
                idle_seen = any(cpu0_halted(qmp) for _ in range(20))
            if not pending and not pending_ink and idle_seen and not steps:
                rc = 0
                why = "pass"
                break
            time.sleep(args.poll)
    except (OSError, ConnectionError) as e:
        why = f"QMP: {e}"
    finally:
        qemu.kill()
        qemu.wait()
        screens.close()
        (shots / "screen.txt").write_text("\n".join(lines) + "\n")
    if rc != 0:
        print(f"FAIL: {why}")
        for e in pending:
            print(f"  never on screen: {e}")
        for r, c in pending_ink:
            print(f"  never on screen in {c:06X}: {r.pattern}")
        if idle_re is not None and not idle_seen:
            state = "after it appeared" if idle_armed else "(it never appeared)"
            print(f"  CPU 0 never idle (HLT=1) {state}: {args.idle_after}")
        for r, kind, _ in steps:
            act = "type at" if kind == "keys" else "run its QMP command at"
            print(f"  never on screen to {act}: {r.pattern}")
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decode")
    d.add_argument("shot")
    w = sub.add_parser("watch")
    w.add_argument("--qmp", required=True)
    w.add_argument("--shots", required=True)
    w.add_argument("--timeout", type=float, default=300)
    w.add_argument("--poll", type=float, default=1.0,
                   help="seconds between screendumps: lower catches a line that "
                        "a fast boot scrolls past in under the default")
    w.add_argument("--expect", action="append", default=[])
    w.add_argument("--absent", action="append", default=[])
    w.add_argument("--expect-ink", nargs=2, action="append", default=[], metavar=("RE", "RRGGBB"))
    w.add_argument("--idle-after")
    w.add_argument("--send", nargs=2, action=Step, const="keys", dest="steps", default=[], metavar=("RE", "KEYS"))
    w.add_argument("--qmp-do", nargs=2, action=Step, const="qmp", dest="steps", default=[], metavar=("RE", "CMD"))
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.cmd == "decode":
        print("\n".join(decode_file(Path(args.shot))))
        return 0
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    for _, c in args.expect_ink:
        if not re.fullmatch(r"[0-9A-Fa-f]{6}", c):
            ap.error(f"--expect-ink colour is RRGGBB hex: {c!r}")
    for kind, _, x in args.steps:
        try:
            parse_keys(x) if kind == "keys" else parse_qmp_do(x)
        except ValueError as e:
            ap.error(str(e))
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
