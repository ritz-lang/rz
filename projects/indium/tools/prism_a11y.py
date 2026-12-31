#!/usr/bin/env python3
"""`iris-mcp --prism` on a booted Prism: the checks calc/test/test_mcp.ritz
makes of the preview's tools, made of the calculator an agent opened on the
desktop (projects/iris/docs/DESIGN.md §14.7).

test_prism_boot.sh's `a11y` stage runs it on `-- mode=prism-v2 sshd=on
a11y=on`, with a second QMP socket for iris-mcp and the guest's port 22
forwarded. It logs in at the greeter as prism_m1.py does, then:

  NOSESSION  before the login an ssh login is refused: there is no session
  UNGRANTED  a program of the desktop itself is refused: it may not ask
  OPEN       `open` starts calc from the launcher and its tree is placed
  CLICK      `7` clicked by name shows 7, then `1` twice shows 711
  KEYS       keys typed and pressed work a sum
  HAND       drag, wheel and wait change nothing
  PICTURE    the screen and one button of it are PNGs
  CHECK      `check` finds what the preview's does
  NEAREST    an unknown name is answered with the nearest
  PREVIEW    the preview's own tools say so
  LOGOUT     after the logout the same login is refused
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import select
import shlex
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import prism_m1 as m1  # noqa: E402

ASKER = "/bin/prism-a11y"
SSH_S = 60.0
ANSWER_S = 90.0
PNG = b"\x89PNG\r\n\x1a\n"


class CheckFailed(Exception):
    """One check of the transcript failed."""


def check(ok: bool, what: str, said: object = "") -> None:
    if not ok:
        raise CheckFailed(f"{what}: {str(said)[-1500:]}")


def display_of(tree: str) -> str:
    """What the calculator's display shows in `tree`."""
    found = re.search(r'status "([^"]*)"', tree)
    check(found is not None, "the tree has the display", tree)
    return found.group(1)


def png_width(data: bytes) -> int:
    check(data.startswith(PNG), "a PNG", data[:16])
    return struct.unpack(">I", data[16:20])[0]


class Tools:
    """An `iris-mcp` process, asked one tool at a time."""

    def __init__(self, argv: list[str], log: Path, root: Path) -> None:
        self.log = log
        with log.open("wb") as err:
            self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, cwd=root)
        self.next_id = 0
        self.unread = b""
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "gate", "version": "1"}})

    def request(self, method: str, params: dict) -> dict:
        self.next_id += 1
        line = json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        self.proc.stdin.write(line.encode() + b"\n")
        self.proc.stdin.flush()
        deadline = time.monotonic() + ANSWER_S
        while b"\n" not in self.unread:
            left = deadline - time.monotonic()
            ready = left > 0 and select.select([self.proc.stdout], [], [], left)[0]
            got = self.proc.stdout.read1(1 << 20) if ready else b""
            check(bool(got), f"iris-mcp answers {method}", self.log.read_text(errors="replace"))
            self.unread += got
        answer, self.unread = self.unread.split(b"\n", 1)
        return json.loads(answer)["result"]

    def call(self, tool: str, **args: object) -> tuple[bool, list[dict]]:
        result = self.request("tools/call", {"name": tool, "arguments": args})
        return not result.get("isError", False), result["content"]

    def said(self, tool: str, **args: object) -> str:
        ok, content = self.call(tool, **args)
        text = "".join(item.get("text", "") for item in content)
        check(ok, f"`{tool}` {args} works", text)
        return text

    def refused(self, tool: str, **args: object) -> str:
        ok, content = self.call(tool, **args)
        text = "".join(item.get("text", "") for item in content)
        check(not ok, f"`{tool}` {args} is refused", text)
        return text

    def png(self, **args: object) -> bytes:
        ok, content = self.call("screenshot", **args)
        check(ok and "data" in content[0], f"`screenshot` {args} works", content[0].get("text"))
        return base64.b64decode(content[0]["data"])

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()


def transcript(tools: Tools) -> None:
    opened = tools.said("open", package="calc")
    check(opened.startswith("opened calc"), "calc opened", opened)
    tree = tools.said("tree")
    for want in ('status "0" [', 'button "⌫" [', 'button "=" ['):
        check(want in tree, f"the tree has {want}", tree)
    print("OPEN calc from the launcher, every button placed")

    clicked = tools.said("click", role="button", name="7")
    check('\n+ status "7" [' in clicked, "7 is on the display", clicked)
    twice = tools.said("double_click", role="button", name="1")
    check('\n+ status "711" [' in twice, "two presses of 1", twice)
    shown = display_of(tools.said("tree"))
    check(shown == "711", "711 on show", shown)
    print("CLICK 7 and 1 by name, the display read from the tree: 711")

    tools.said("click", role="button", name="C")
    typed = tools.said("type", text="12+3")
    check(typed.startswith('type "12+3"\n'), "the step", typed)
    pressed = tools.said("press", key="Enter")
    check('\n+ status "15" [' in pressed, "Enter is =", pressed)
    print("KEYS 12+3 and Enter show 15")

    dragged = tools.said("drag", role="button", name="8", to={"x": 200, "y": 0})
    check(dragged.startswith('drag button "8" at '), "the drag", dragged)
    wheeled = tools.said("wheel", role="button", name="8", notches=2)
    check(wheeled.startswith('wheel 2 on button "8"'), "the wheel", wheeled)
    waited = tools.said("wait", ms=250)
    check(waited.startswith("wait 250\nnothing in the tree changed"), "time passes", waited)
    shown = display_of(tools.said("tree"))
    check(shown == "15", "no digit was pressed", shown)
    print("HAND a drag, a wheel and a wait left 15")

    whole, seven = png_width(tools.png()), png_width(tools.png(role="button", name="7"))
    check(0 < seven < whole, "the button is narrower than the screen", (seven, whole))
    print(f"PICTURE the screen {whole} wide, the button {seven}")

    found = tools.said("check")
    check('button "⌫"' in found, "the cut backspace", found)
    print("CHECK the backspace the face cuts")

    why = tools.refused("click", role="button", name="CC")
    check(why.startswith('no button "CC"; the nearest: button "C", button "CE"'), "C and CE first", why)
    role = tools.refused("click", role="key", name="7")
    check("the roles on show: " in role and "button" in role, "the roles", role)
    print("NEAREST C and CE for CC")

    for tool in ("state", "resize", "theme", "reset"):
        why = tools.refused(tool)
        check("only a preview" in why, f"`{tool}` says why not", why)
    print("PREVIEW state, resize, theme and reset are a preview's")


def refused_by_guest(guest: list[str], why: str) -> str:
    """Runs the asker over ssh, which must fail saying `why`."""
    ran = subprocess.run([*guest, ASKER], capture_output=True, text=True, timeout=SSH_S,
                         stdin=subprocess.DEVNULL)
    said = ran.stdout + ran.stderr      # the guest's sshd sends both as one
    check(ran.returncode == 1 and why in said and "{" not in said, f"refused with {why!r}",
          (ran.returncode, said))
    return said.strip()


def live(args: argparse.Namespace, state: m1.Watch) -> None:
    qmp = m1.fbcon_screen.Qmp(args.qmp, state.deadline)
    guest = shlex.split(args.guest)
    up = state.wait(qmp, "sshd to listen",
                    lambda _q: "sshd: listening on port 22" in m1._serial(state.serial_path))
    check(bool(up), "sshd listens")
    check(state.wait_frame(qmp, "the greeter", m1.greeter_screen) is not None, "the greeter is up")
    print("NOSESSION " + refused_by_guest(guest, "no session on the display"))
    check(m1._to_prompt(state, qmp), "a login to a prompt")

    state.send(qmp, m1.type_keys(ASKER) + " ret")
    check(state.wait_screen(qmp, "the desktop's own program refused",
                            lambda s: any("may not ask" in line for line in s.lines)) is not None, "refused in the terminal")
    print("UNGRANTED a program of the desktop may not ask")

    tools = Tools([args.iris_mcp, "--prism", args.iris_qmp, "--guest", args.guest],
                  state.shots / "iris-mcp.err", m1.ROOT)
    try:
        transcript(tools)
    finally:
        tools.close()

    state.send(qmp, "alt-shift-q")
    check(state.wait_frame(qmp, "the greeter again", m1.login_field) is not None, "a logout")
    print("LOGOUT " + refused_by_guest(guest, "no one is logged in"))


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--iris-mcp", required=True, help="the host's iris-mcp")
    p.add_argument("--iris-qmp", required=True, help="the QMP socket iris-mcp is given")
    p.add_argument("--guest", required=True, help="the command line that runs a command in the guest")
    m1._live_args(p)
    args = p.parse_args(argv)
    args.qemu = args.qemu[1:] if args.qemu[:1] == ["--"] else args.qemu
    state = m1._start(args)
    if state is None:
        return m1.EXIT_SETUP
    try:
        live(args, state)
        print("PASS: iris-mcp --prism worked the calculator by role and name")
        return 0
    except (CheckFailed, OSError, subprocess.TimeoutExpired) as e:
        print(f"FAIL: {e}")
        return m1.EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        state.qemu.kill()
        state.qemu.wait()
        print(state.timeline.report(state.shots))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
