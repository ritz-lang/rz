#!/usr/bin/env python3
"""release_notes.py - the generated part of an Indium release's notes.

  release_notes.py FROM TO [--root DIR]            print the notes, Markdown
  release_notes.py FROM TO --into FILE [--root DIR]
                                                   rewrite FILE's generated
                                                   block (between the
                                                   BEGIN/END markers below)
  release_notes.py --check FILE [--root DIR]       exit 1 if FILE's block is
                                                   not what its markers'
                                                   range generates

FROM and TO are git refs: the last release's tag (`indium-v1.0.0`) and the
new one's, or any commit. The notes cover `FROM..TO`, oldest first, and
read everything else at TO, never the working tree:

  Changes      each commit under its layer (LAYERS: kernel, distribution,
               desktop, apps, toolchain, other) and its scope. The scope is
               the subject's `<scope>[,<scope>...]:` prefix; a room's
               `ritz-task-<id>: 🤖 <scope>: ...` takes the scope after the
               emoji; a subject with neither takes the projects its files
               are under (`projects/<p>/`), the most-touched first, else
               `workspace`. A commit with scopes in several layers is
               listed once, under its first.
  Tickets      every AGAST ticket the commits cite: `ritz-task-<id>`,
               `#<id>` in the subject or body.
  Known issues known-failures/*.toml at TO, one bullet per ticket.
  Deferred     projects/indium/release-notes/deferred.toml at TO: the
               open items moved to the next release, `epic` and
               `[[item]] agast, title`.

The output depends only on the two commits: no dates, no host, no clock.
Exit: 0 done; 1 a git error, a bad TOML file, or --check found a stale
block; 2 usage. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFERRED_PATH = "projects/indium/release-notes/deferred.toml"
KNOWN_FAILURES_DIR = "known-failures"

BEGIN = "<!-- BEGIN release_notes.py {frm} {to} -->"
END = "<!-- END release_notes.py -->"
BEGIN_RE = re.compile(r"<!-- BEGIN release_notes\.py (\S+) (\S+) -->")

# The layer each scope belongs to. A scope is looked up by its first
# segment (`ritzlib.cpu` is `ritzlib`); one not listed is `other`.
LAYERS: dict[str, tuple[str, ...]] = {
    "kernel": (
        "harland", "lx", "lxk", "goliath", "goliath2", "kfs", "fde", "vmx",
        "boot_abi", "driver_abi", "fat_abi", "hda_abi", "net_abi", "prof_abi",
        "rdb_abi", "sys_abi", "usb_abi", "virtio_abi", "netstack", "nic",
        "libnet", "system", "nvdisp", "tier1", "proftools", "kernel",
    ),
    "distribution": (
        "indium", "init", "coreutils", "rzsh", "ls", "authd", "svc", "svcd",
        "dns", "dns-harland", "resolvd", "nettools", "netd", "hexdump",
        "login", "sshd", "fakelan",
    ),
    "desktop": (
        "prism", "prismd", "prism-wm", "prism-session", "prismterm", "iris",
        "angelo", "vulkan-samples", "launcher",
    ),
    "apps": (
        "calc", "imgview", "richtext", "jamz", "vidz", "audio", "media",
        "imaging", "doom", "panic-panda", "dash", "steven", "ssh", "grab",
        "rperf", "zloc", "tempest", "sage", "lexis", "rdb", "nexus", "spire",
        "valet", "tome", "zeus", "http", "oci", "squeeze", "cryptosec",
        "mausoleum", "ritz-stats", "buddhafinger", "deckard",
    ),
    "toolchain": (
        "ritz", "ritz0", "ritz1", "ritzlib", "rz", "rllvm", "razm", "rld",
        "ritzunit", "ritzc", "ritzgen", "ritz-lsp", "runtime", "builder",
    ),
}
LAYER_ORDER = (*LAYERS, "other")
LAYER_OF = {scope: layer for layer, scopes in LAYERS.items() for scope in scopes}

ROOM_HEAD = re.compile(r"ritz-task-(\d+)")
SCOPE_LIST = r"[a-z0-9][a-z0-9_.-]*(?:,[a-z0-9][a-z0-9_.-]*)*"
SUBJECT = re.compile(rf"(?P<head>{SCOPE_LIST}): (?:🤖 )?(?P<rest>.*)")
INNER = re.compile(rf"(?P<head>{SCOPE_LIST}): (?P<rest>.*)")
TICKET = re.compile(r"ritz-task-(\d+)|#(\d+)\b")
TEST_PATH = re.compile(r"(^|/)(tests?/|test_[^/]*$)")


class NotesError(Exception):
    """The notes cannot be made: a git failure or a malformed input file."""


@dataclass
class Commit:
    sha: str
    subject: str
    scopes: tuple[str, ...]
    text: str               # the subject after its scope prefix
    tickets: tuple[int, ...]

    @property
    def layer(self) -> str:
        return layer_of(self.scopes[0])


@dataclass
class Notes:
    frm: str
    to: str
    to_sha: str
    commits: list[Commit] = field(default_factory=list)
    known: dict[int, list[str]] = field(default_factory=dict)
    deferred_epic: int | None = None
    deferred: list[tuple[int, str]] = field(default_factory=list)


def layer_of(scope: str) -> str:
    return LAYER_OF.get(re.split(r"[./]", scope, maxsplit=1)[0], "other")


def git(root: Path, *args: str) -> str:
    run = subprocess.run(["git", "-C", str(root), *args],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise NotesError(f"git {' '.join(args)}: {run.stderr.strip()}")
    return run.stdout


def tickets_in(text: str) -> set[int]:
    return {int(a or b) for a, b in TICKET.findall(text)}


def path_scopes(paths: list[str]) -> tuple[str, ...]:
    """The projects a commit's files are under, the most-touched first.

    Files outside projects/ are `workspace`, named only when no project is.
    Tests count only in a commit of nothing but tests: most of the tools'
    tests live in projects/ritz, whatever they test.
    """
    code = [p for p in paths if not TEST_PATH.search(p)]
    counts: dict[str, int] = {}
    for path in code or paths:
        parts = path.split("/")
        if parts[0] == "projects" and len(parts) > 2:
            counts[parts[1]] = counts.get(parts[1], 0) + 1
    return tuple(sorted(counts, key=lambda p: (-counts[p], p))) or ("workspace",)


def parse_commit(sha: str, subject: str, body: str, paths: list[str]) -> Commit:
    tickets = tickets_in(subject) | tickets_in(body)
    text = subject
    scopes: tuple[str, ...] = ()
    match = SUBJECT.fullmatch(subject)
    if match and ROOM_HEAD.fullmatch(match["head"]):
        text = match["rest"]
        inner = INNER.fullmatch(text)
        if inner:
            scopes, text = tuple(inner["head"].split(",")), inner["rest"]
    elif match:
        scopes, text = tuple(match["head"].split(",")), match["rest"]
    return Commit(sha=sha, subject=subject, scopes=scopes or path_scopes(paths),
                  text=text, tickets=tuple(sorted(tickets)))


def read_commits(root: Path, frm: str, to: str) -> list[Commit]:
    out = git(root, "log", "--reverse", "--no-merges", "--name-only",
              "--format=%x1e%H%x00%s%x00%b%x00", f"{frm}..{to}")
    commits = []
    for record in out.split("\x1e")[1:]:
        sha, subject, body, names = record.split("\x00", 3)
        commits.append(parse_commit(sha, subject, body,
                                    [n for n in names.splitlines() if n]))
    return commits


def read_toml_at(root: Path, ref: str, path: str) -> dict:
    try:
        return tomllib.loads(git(root, "show", f"{ref}:{path}"))
    except tomllib.TOMLDecodeError as exc:
        raise NotesError(f"{ref}:{path}: {exc}") from exc


def read_known(root: Path, to: str) -> dict[int, list[str]]:
    """Each known-failures ticket's distinct reasons, in file order."""
    names = git(root, "ls-tree", "--name-only", to, f"{KNOWN_FAILURES_DIR}/")
    known: dict[int, list[str]] = {}
    for path in names.splitlines():
        if not path.endswith(".toml"):
            continue
        for entry in read_toml_at(root, to, path).get("entry", []):
            reasons = known.setdefault(int(entry["agast"]), [])
            if entry["reason"] not in reasons:
                reasons.append(entry["reason"])
    return dict(sorted(known.items()))


def read_deferred(root: Path, to: str) -> tuple[int | None, list[tuple[int, str]]]:
    if not git(root, "ls-tree", "--name-only", to, DEFERRED_PATH).strip():
        return None, []
    data = read_toml_at(root, to, DEFERRED_PATH)
    items = [(int(i["agast"]), str(i["title"])) for i in data.get("item", [])]
    return data.get("epic"), items


def collect(root: Path, frm: str, to: str) -> Notes:
    to_sha = git(root, "rev-parse", "--verify", f"{to}^{{commit}}").strip()
    git(root, "rev-parse", "--verify", f"{frm}^{{commit}}")
    epic, deferred = read_deferred(root, to)
    return Notes(frm=frm, to=to, to_sha=to_sha,
                 commits=read_commits(root, frm, to),
                 known=read_known(root, to),
                 deferred_epic=epic, deferred=deferred)


def md(text: str) -> str:
    """Escape `<` outside code spans, so `<id>` is not read as HTML."""
    parts = text.split("`")
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].replace("<", r"\<")
    return "`".join(parts)


def refs(tickets: tuple[int, ...] | list[int]) -> str:
    return ", ".join(f"#{t}" for t in tickets)


def render(notes: Notes) -> str:
    lines = [f"### Changes: `{notes.frm}..{notes.to}` "
             f"({len(notes.commits)} commits, to {notes.to_sha[:12]})", ""]
    for layer in LAYER_ORDER:
        mine = [c for c in notes.commits if c.layer == layer]
        if not mine:
            continue
        lines += [f"#### {layer.capitalize()}", ""]
        for scope in sorted({c.scopes[0] for c in mine}):
            lines.append(f"- **{scope}**")
            for c in (c for c in mine if c.scopes[0] == scope):
                also = f" (also {', '.join(c.scopes[1:])})" if c.scopes[1:] else ""
                cite = f" [{refs(c.tickets)}]" if c.tickets else ""
                lines.append(f"  - {md(c.text)}{also}{cite} `{c.sha[:12]}`")
        lines.append("")
    cited = sorted({t for c in notes.commits for t in c.tickets})
    lines += ["### Tickets cited", "", refs(cited) if cited else "None.", ""]
    lines += ["### Known issues", ""]
    if notes.known:
        lines.append("Failures the gates excuse at this release "
                     "(`known-failures/`):")
        lines.append("")
        for ticket, reasons in notes.known.items():
            lines.append(f"- #{ticket}: {md(reasons[0])}")
            lines += [f"  - {md(r)}" for r in reasons[1:]]
    else:
        lines.append("None excused by the gates.")
    lines.append("")
    epic = f" (#{notes.deferred_epic})" if notes.deferred_epic else ""
    lines += [f"### Deferred to the next release{epic}", ""]
    lines += [f"- #{t}: {md(title)}" for t, title in notes.deferred] or ["None."]
    return "\n".join(lines) + "\n"


def block(notes: Notes) -> str:
    return (BEGIN.format(frm=notes.frm, to=notes.to) + "\n\n" + render(notes)
            + "\n" + END)


def splice(text: str, new_block: str) -> str:
    """TEXT with its generated block replaced, or NEW_BLOCK appended."""
    start = BEGIN_RE.search(text)
    if start is None:
        return text.rstrip("\n") + "\n\n" + new_block + "\n"
    end = text.find(END, start.start())
    if end < 0:
        raise NotesError(f"a BEGIN marker with no `{END}`")
    return text[:start.start()] + new_block + text[end + len(END):]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="release_notes.py",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("frm", nargs="?", metavar="FROM")
    parser.add_argument("to", nargs="?", metavar="TO")
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).resolve().parents[3])
    parser.add_argument("--into", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    if args.check is None and (args.frm is None or args.to is None):
        parser.print_usage(sys.stderr)
        return 2
    try:
        if args.check is not None:
            text = args.check.read_text()
            marker = BEGIN_RE.search(text)
            if marker is None:
                raise NotesError(f"{args.check}: no BEGIN marker")
            want = splice(text, block(collect(args.root, marker[1], marker[2])))
            if want != text:
                print(f"{args.check}: stale; rerun release_notes.py "
                      f"{marker[1]} {marker[2]} --into {args.check}",
                      file=sys.stderr)
                return 1
            return 0
        notes = collect(args.root, args.frm, args.to)
        if args.into is None:
            sys.stdout.write(render(notes))
            return 0
        old = args.into.read_text() if args.into.exists() else ""
        args.into.write_text(splice(old, block(notes)))
        return 0
    except NotesError as exc:
        print(f"release_notes.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
