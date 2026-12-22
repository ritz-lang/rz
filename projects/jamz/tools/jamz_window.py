"""The jamz-window boot test: when to type at the window, and what the
accessibility tree it prints must show.

The window plays its playlist by itself. suite_drivers.py
(projects/harland/tools) is the user at the keyboard: DESCRIBE_AFTER_S after
the line PLAYING it types Ctrl+D, which asks the window to print its tree
(Prism's `a11y: <n> nodes`, then a line a node); PLAYOUT_S after ENDED, once
the output's ring has played out, it types Escape, which closes the window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Track 0 must be past its first second, so the clock reads past 0:00, and
# short of its end: the deck runs up to the ring's 1.4 s ahead of the audio.
DESCRIBE_AFTER_S = 2.0
# The ring holds about 1.4 s; Escape any sooner cuts off the playlist's end.
PLAYOUT_S = 3.0

PLAYING = "jamz: play 0 "
ENDED = "jamz: end"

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
