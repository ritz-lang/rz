#!/usr/bin/env python3
"""compiler_ledger.py -- the compiler closures a gate has already proven.

tools/compiler_closure.py keys the compiler's inputs.  A gate skips the
compiler steps when its key equals its base's, but a train's base is main:
once a train holds a compiler car, every fix-forward gate of that train
would run the compiler suites again on a key an earlier gate proved.  This
ledger remembers the proofs, one per (key, step), so `ci_local.py --ledger`
skips a step whose key is already proven, and smoke-plan.sh and train.sh
(`compiler_closure.py --proven`) don't count a proven key as a compiler
change.

A proof is one tab-separated line: key, step, the commit the gate tested,
the UTC time, and the gate's tier.  A proof counts for its own tier and the
tiers below it (a train gate never runs the release-only steps).  The
`SUITES` step says every compiler step keyed by the closure passed at that
key, the rule planning asks.

Two stores, read and written together, so every gate host sees one ledger:

  * the git ref REF, one file of proofs, fetched from and pushed to
    $RZ_COMPILER_LEDGER_REMOTE (default `origin`; `none` keeps it local).
    A push that is not a fast-forward merges origin's ledger and retries;
  * $RZ_TOOLCHAIN_PUBLISH_DIR/compiler-proven.tsv, beside the published
    toolchains, when that is set.

Nothing here fails a gate: a store that can't be read proves nothing (the
step runs) and one that can't be written loses only a skip.  Either says
why on its own line.

    compiler_ledger.py show            print every proof
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REF = "refs/rz/compiler-proven"
# Where `load` fetches origin's copy, so a fetch never overwrites a local
# proof that is not pushed yet.
REMOTE_REF = "refs/rz/compiler-proven-remote"
FILE = "proven.tsv"
REMOTE_ENV = "RZ_COMPILER_LEDGER_REMOTE"
DIR_ENV = "RZ_TOOLCHAIN_PUBLISH_DIR"
DIR_FILE = "compiler-proven.tsv"

# The step a gate records when every compiler step keyed by the closure is
# proven at the key: what compiler_closure.decide(ledger=...) asks.
SUITES = "compiler suites"

# ci_local.py's TIERS, lowest first.
TIERS = ("spec", "train", "release")

# A fetch or push that hangs (a host with no route to origin) must not hold
# up a gate.
NET_TIMEOUT_S = 60
PUSH_TRIES = 3


@dataclass(frozen=True)
class Proof:
    """One compiler step that passed at a closure key."""

    key: str
    step: str
    sha: str
    date: str  # UTC, ISO 8601
    tier: str

    def line(self) -> str:
        return "\t".join((self.key, self.step, self.sha, self.date, self.tier))

    def skip_line(self, step: str) -> str:
        return (f"SKIPPED {step}: compiler closure {self.key} proven at "
                f"{self.sha[:7]} ({self.date[:10]})")


def parse(text: str) -> list[Proof]:
    """The proofs in `text`; a line that is not one is ignored."""
    out = []
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) == 5 and all(fields) and fields[4] in TIERS:
            out.append(Proof(*fields))
    return out


@dataclass
class Ledger:
    proofs: list[Proof] = field(default_factory=list)
    # What went wrong reading it, one line each.
    lines: list[str] = field(default_factory=list)

    def find(self, key: str, steps: list[str], tier: str) -> Proof | None:
        """The newest proof of any of `steps` at `key` that covers `tier`."""
        rank = TIERS.index(tier) if tier in TIERS else len(TIERS)
        hits = [p for p in self.proofs if p.key == key and p.step in steps
                and TIERS.index(p.tier) >= rank]
        return max(hits, key=lambda p: p.date, default=None)


def _git(repo: Path, *args: str, stdin: str | None = None,
         timeout: float | None = None,
         env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """git in `repo`, never prompting: a gate has no one to answer."""
    full = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
            "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes"),
            **(env or {})}
    return subprocess.run(["git", "-C", str(repo), *args], input=stdin,
                          capture_output=True, text=True, env=full, timeout=timeout)


# The ledger's commits are the gate's, whatever the host's git identity.
IDENTITY = {"GIT_AUTHOR_NAME": "rz gate", "GIT_AUTHOR_EMAIL": "gate@rz",
            "GIT_COMMITTER_NAME": "rz gate", "GIT_COMMITTER_EMAIL": "gate@rz"}


def _remote() -> str | None:
    r = os.environ.get(REMOTE_ENV, "origin")
    return None if r in ("", "none") else r


def _ref_text(repo: Path, ref: str) -> str:
    out = _git(repo, "cat-file", "-p", f"{ref}:{FILE}")
    return out.stdout if out.returncode == 0 else ""


def _tip(repo: Path, ref: str) -> str | None:
    out = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return out.stdout.strip() if out.returncode == 0 else None


def _fetch(repo: Path, remote: str) -> str | None:
    """Fetch origin's ledger into REMOTE_REF; None, or why it could not."""
    try:
        out = _git(repo, "fetch", "--no-tags", "-q", remote, f"+{REF}:{REMOTE_REF}",
                   timeout=NET_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError) as e:
        return f"compiler ledger: could not fetch {REF} from {remote} ({e})"
    if out.returncode == 0:
        return None
    if "couldn't find remote ref" in out.stderr:
        return None  # no gate has published one yet
    why = out.stderr.strip().splitlines()[-1:] or [f"exit {out.returncode}"]
    return f"compiler ledger: could not fetch {REF} from {remote} ({why[0]})"


def _dir_file() -> Path | None:
    d = os.environ.get(DIR_ENV)
    return Path(d) / DIR_FILE if d else None


def load(repo: Path, fetch: bool = True) -> Ledger:
    """Every proof the local ref, origin's (fetched first, unless `fetch`
    is False) and the publish dir hold."""
    ledger = Ledger()
    remote = _remote()
    if fetch and remote:
        why = _fetch(repo, remote)
        if why:
            ledger.lines.append(why)
    text = _ref_text(repo, REF) + _ref_text(repo, REMOTE_REF)
    f = _dir_file()
    if f is not None:
        try:
            text += f.read_text() if f.is_file() else ""
        except OSError as e:
            ledger.lines.append(f"compiler ledger: could not read {f} ({e})")
    ledger.proofs = sorted(set(parse(text)), key=lambda p: (p.date, p.line()))
    return ledger


def _commit(repo: Path, proofs: list[Proof]) -> str:
    """Commit the union of `proofs`, REF's and REMOTE_REF's to REF; its sha."""
    text = _ref_text(repo, REF) + _ref_text(repo, REMOTE_REF)
    union = sorted(set(parse(text)) | set(proofs), key=lambda p: (p.date, p.line()))
    blob = _git(repo, "hash-object", "-w", "--stdin",
                stdin="".join(p.line() + "\n" for p in union))
    blob.check_returncode()
    tree = _git(repo, "mktree", stdin=f"100644 blob {blob.stdout.strip()}\t{FILE}\n")
    tree.check_returncode()
    parents = []
    for ref in (REF, REMOTE_REF):
        tip = _tip(repo, ref)
        if tip and tip not in parents:
            parents += ["-p", tip]
    commit = _git(repo, "commit-tree", tree.stdout.strip(), *parents,
                  "-m", f"compiler ledger: {len(proofs)} proof(s)", env=IDENTITY)
    commit.check_returncode()
    sha = commit.stdout.strip()
    _git(repo, "update-ref", REF, sha).check_returncode()
    return sha


def _push(repo: Path, remote: str, proofs: list[Proof], sha: str) -> list[str]:
    """Push REF to `remote`; a rejected push (another host recorded first)
    merges origin's proofs and retries.  The lines that say why it failed."""
    lines = []
    for _ in range(PUSH_TRIES):
        try:
            out = _git(repo, "push", "-q", remote, f"{sha}:{REF}", timeout=NET_TIMEOUT_S)
        except (subprocess.TimeoutExpired, OSError) as e:
            return [f"compiler ledger: could not push {REF} to {remote} ({e})"]
        if out.returncode == 0:
            return []
        why = _fetch(repo, remote)
        if why:
            lines.append(why)
            break
        sha = _commit(repo, proofs)
    return [*lines, f"compiler ledger: could not push {REF} to {remote}"]


def record(repo: Path, proofs: list[Proof]) -> list[str]:
    """Add `proofs` to every store; the lines that say what happened.
    Never raises: a ledger that can't be written costs a skip, not a gate."""
    if not proofs:
        return []
    lines: list[str] = []
    kept = False
    remote = _remote()
    try:
        why = _fetch(repo, remote) if remote else None
        if why:
            lines.append(why)
        sha = _commit(repo, proofs)
        kept = True
        if remote:
            lines += _push(repo, remote, proofs, sha)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
        lines.append(f"compiler ledger: could not record in {repo} ({e})")
    f = _dir_file()
    if f is not None:
        try:
            with open(f, "a") as out:
                out.write("".join(p.line() + "\n" for p in proofs))
            kept = True
        except OSError as e:
            lines.append(f"compiler ledger: could not append to {f} ({e})")
    if kept:
        lines += [f"compiler ledger: recorded {p.step} at {p.key} ({p.sha[:12]}, {p.tier})"
                  for p in proofs]
    return lines


def main(argv: list[str]) -> int:
    if argv[1:] != ["show"]:
        print("usage: compiler_ledger.py show", file=sys.stderr)
        return 2
    repo = Path(__file__).resolve().parents[3]
    ledger = load(repo)
    print("\n".join([*ledger.lines, *(p.line() for p in ledger.proofs)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
