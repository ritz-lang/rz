#!/usr/bin/env python3
"""jamz_window.py: drive jamz-window's Prism boot and read its window back.

projects/jamz/tools/test_jamz_window_boot.sh boots Indium with prismd and
jamz-window as its one client. The window plays its playlist by itself; this
tool is the user at the keyboard, through QEMU's QMP socket:

  drive --qmp SOCK --serial LOG --timeout S -- QEMU ARGV...
      start QEMU (it gets -qmp ... appended) and follow the serial LOG.
      DESCRIBE_AFTER_S after `jamz: play 0 ` it types Ctrl+D, which asks the
      window to print its accessibility tree; PLAYOUT_S after `jamz: end`,
      once the output's ring has played out, it types Escape, which closes
      the window, so init stops prismd and powers off. Exits with QEMU's
      status, or 124 when QEMU outlives S seconds; 3 when QEMU or QMP could
      not be started.

  tree LOG --title T
      the accessibility tree in LOG (Prism's `a11y: <n> nodes`, then a line a
      node) must show the title T in the display's heading, the clock past
      0:00, a lit seek segment and a lit visualiser bar. Exits 0 when it
      does, 1 when not.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))

import fbcon_screen  # noqa: E402  (the QMP client)

# Track 0 must be past its first second, so the clock reads past 0:00, and
# short of its end: the deck runs up to the ring's 1.4 s ahead of the audio.
DESCRIBE_AFTER_S = 2.0
# The ring holds about 1.4 s; Escape any sooner cuts off the playlist's end.
PLAYOUT_S = 3.0
POLL_S = 0.05

PLAYING = "jamz: play 0 "
ENDED = "jamz: end"
DESCRIBE_KEYS = ["ctrl", "d"]
CLOSE_KEYS = ["esc"]

EXIT_FAIL = 1
EXIT_SETUP = 3
EXIT_TIMEOUT = 124

HEADER = re.compile(r"a11y: (\d+) nodes$")
NODE = re.compile(r'^( *)([a-z][a-z ]*) "(.*?)"(?: value ".*")?(?: masks \d+)?( selected)?$')
CLOCK = re.compile(r"^(\d+):(\d\d)$")


@dataclass
class Node:
    depth: int
    role: str
    name: str
    selected: bool


@dataclass
class Tree:
    promised: int       # the node count its header gives
    nodes: list[Node]   # the node lines found whole, up to that many


def read_tree(text: str) -> Tree | None:
    """The last accessibility tree printed in `text`, or None for none.

    A line the console put between the tree's own is skipped, not taken for
    a node: only a line shaped as iris prints a node, and where the tree's
    shape allows one (the root alone at depth 0, each node at most one
    deeper than the one before), counts toward the n the header promises.
    The tail of a node line another process's line cut in two fails that,
    so a cut-up tree comes back short of its promise."""
    lines = text.splitlines()
    start = None
    promised = 0
    for i, line in enumerate(lines):
        m = HEADER.search(line)
        if m:
            start, promised = i + 1, int(m.group(1))
    if start is None:
        return None
    nodes: list[Node] = []
    for line in lines[start:]:
        if len(nodes) == promised:
            break
        m = NODE.match(line)
        if m is None:
            continue
        depth = len(m.group(1)) // 2
        fits = depth == 0 if not nodes else 1 <= depth <= nodes[-1].depth + 1
        if fits:
            nodes.append(Node(depth, m.group(2), m.group(3), m.group(4) is not None))
    return Tree(promised, nodes)


def children(nodes: list[Node], index: int) -> list[Node]:
    """Every node under nodes[index], at any depth."""
    under = []
    for n in nodes[index + 1:]:
        if n.depth <= nodes[index].depth:
            break
        under.append(n)
    return under


def find(nodes: list[Node], role: str, name: str) -> int | None:
    for i, n in enumerate(nodes):
        if n.role == role and n.name == name:
            return i
    return None


def clock_seconds(nodes: list[Node]) -> int | None:
    """The seconds the display's clock (its status node) shows."""
    for n in nodes:
        if n.role != "status":
            continue
        m = CLOCK.match(n.name)
        if m:
            return int(m.group(1)) * 60 + int(m.group(2))
    return None


def tree_problems(tree: Tree | None, title: str) -> list[str]:
    """What the window's tree fails to show; empty when it shows it all."""
    if tree is None:
        return ["no accessibility tree on serial: Ctrl+D never reached the window"]
    if len(tree.nodes) < tree.promised:
        return [f"the tree on serial is cut up: {len(tree.nodes)} of {tree.promised} node lines whole"]
    nodes = tree.nodes
    problems = []
    if find(nodes, "heading", title) is None:
        problems.append(f"no heading titled {title!r}")
    seconds = clock_seconds(nodes)
    if seconds is None:
        problems.append("no clock")
    elif seconds == 0:
        problems.append("the clock still reads 0:00")
    for role, name, what in (("slider", "Seek", "seek segment"), ("image", "Visualiser", "visualiser bar")):
        at = find(nodes, role, name)
        if at is None:
            problems.append(f"no {role} {name!r}")
        elif not any(n.selected for n in children(nodes, at)):
            problems.append(f"no lit {what}")
    return problems


def cmd_tree(args: argparse.Namespace) -> int:
    tree = read_tree(Path(args.log).read_text(errors="replace"))
    problems = tree_problems(tree, args.title)
    for p in problems:
        print(f"FAIL: the window's tree: {p}")
    if problems:
        return EXIT_FAIL
    print(f"PASS: the window showed {args.title!r} at {clock_seconds(tree.nodes)} s, "
          f"a lit seek segment and a lit visualiser bar")
    return 0


def send_keys(qmp: fbcon_screen.Qmp, keys: list[str]) -> None:
    """Presses `keys` together, then lets them go."""
    reply = qmp.call("send-key", keys=[{"type": "qcode", "data": k} for k in keys])
    if "error" in reply:
        raise ConnectionError(f"send-key {'+'.join(keys)}: {reply['error']}")


def cmd_drive(args: argparse.Namespace) -> int:
    argv = list(args.qemu)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        print("SETUP ERROR: no QEMU command line", file=sys.stderr)
        return EXIT_SETUP
    Path(args.qmp).unlink(missing_ok=True)
    argv += ["-qmp", f"unix:{args.qmp},server=on,wait=off"]
    started = time.monotonic()
    deadline = started + args.timeout
    try:
        qemu = subprocess.Popen(argv)
    except OSError as e:
        print(f"SETUP ERROR: QEMU did not start: {e}", file=sys.stderr)
        return EXIT_SETUP
    try:
        qmp = fbcon_screen.Qmp(args.qmp, min(deadline, started + 30))
    except (OSError, ConnectionError) as e:
        qemu.kill()
        qemu.wait()
        print(f"SETUP ERROR: no QMP on {args.qmp}: {e}", file=sys.stderr)
        return EXIT_SETUP
    serial = Path(args.serial)
    # (the line that arms it, its delay, its keys, when it fired)
    steps = [[PLAYING, DESCRIBE_AFTER_S, DESCRIBE_KEYS, None],
             [ENDED, PLAYOUT_S, CLOSE_KEYS, None]]
    seen_at: dict[str, float] = {}
    while qemu.poll() is None:
        now = time.monotonic()
        if now > deadline:
            qemu.kill()
            qemu.wait()
            return EXIT_TIMEOUT
        text = serial.read_text(errors="replace") if serial.exists() else ""
        for step in steps:
            line, delay, keys, fired = step
            if fired is not None:
                continue
            if line not in seen_at and line in text:
                seen_at[line] = now
            if line in seen_at and now - seen_at[line] >= delay:
                try:
                    send_keys(qmp, keys)
                except (OSError, ConnectionError) as e:
                    print(f"drive: {e}")
                    continue
                step[3] = now
                print(f"drive: {'+'.join(keys)} at {now - started:.1f} s, "
                      f"{now - seen_at[line]:.1f} s after {line.strip()!r}")
        time.sleep(POLL_S)
    for line, _delay, keys, fired in steps:
        if fired is None:
            print(f"drive: never typed {'+'.join(keys)}: {line.strip()!r} not seen in time")
    return qemu.returncode


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    drive = sub.add_parser("drive")
    drive.add_argument("--qmp", required=True)
    drive.add_argument("--serial", required=True)
    drive.add_argument("--timeout", type=float, required=True)
    drive.add_argument("qemu", nargs=argparse.REMAINDER)
    tree = sub.add_parser("tree")
    tree.add_argument("log")
    tree.add_argument("--title", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "drive":
        return cmd_drive(args)
    return cmd_tree(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
