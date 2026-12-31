#!/usr/bin/env python3
"""shard_gate.py -- run one gate's ci-local jobs as shards across hosts.

A train gate's ci-local jobs run 20-45 min on one host while the other
train hosts idle.  This runs them as `shard_plan.py`'s balanced shards (the
manifest `ci_local.py --shard-plan N` prints), one per host, and gives the
verdict the same jobs would give on one host.

    python3 tools/shard_gate.py run --hosts "h1 h2" --name train \\
        [--ref rz-train/<sha12>] [--base REV] -- <ci_local args>

run-gate.sh runs it as a train gate's command when RZ_GATE_SHARD_HOSTS
names other hosts, from projects/ritz in the gate's checkout, so the gate's
log, slot, SHA check and EXIT= line, and so `train.sh gate/wait/land`, are
those of any gate.

Shard 0 runs here; shard k runs on the k-th host, through that host's own
run-gate.sh (its gate slots, its train priority, its TMPDIR and venv
checks) in its own checkout of the pushed `--ref`, with RZ_GATE_CMD set to
`ci_local.py <args> --job ... --results <its log>.results.json`.  The
remote half is REMOTE_SH, fed to `bash -l -s` over ssh (RZ_TRAIN_SSH, else
`ssh -F ~/.ssh/rz_hosts`).  Each shard runs every job its set needs too
(ci_local's `needs:`): the toolchain job, ~2 min on a warm CAS, runs on
each shard that needs it rather than being shipped between hosts.

The verdict.  Each job of the manifest takes the verdict its shard's
results give it (ci_local's JOB_VERDICTS); a job any shard failed, the
needed jobs a shard ran for itself included, fails the gate.  The exit is
ci_local's: 1 for a failed, not-run or missing job, else 3 (setup), else 6
(budget), else 7 if a shard's run was over its wall budget, else 0.

A shard is never assumed to pass.  A shard whose host can't
start it, whose ssh fails SSH_FAILS times in a row, whose gate unit dies
without a verdict, or whose results leave a job out has those jobs rerun
here, once; the rerun's verdict is the job's, and a job with none is
`missing`, which is red.  Results count only when the run's own exit is the
one they add up to (`settled`): run-gate.sh's 99 (HEAD moved, result void)
over all-`pass` results is no verdict.  A spot host whose
/run/skronk-minutes-left is under its shard's predicted seconds plus
RZ_GATE_SHARD_MARGIN_S (default 900), or can't be read, gets no shard: it
runs here.

The log is this host's: a plan line per shard, then each shard's log in a
section as it ends.  A shard log's `KEY=value` lines (its own run-gate.sh
header and trailer: UNIT=, SHA=, EXIT=) are prefixed `[shard k] `, so
they can't pass for the gate's.  The job sections stay as they are, so
`shard_plan.py refresh` reads a sharded gate's log as it reads any.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parent
REPO = RITZ.parent.parent

# The coordinator: the host this runs on.
LOCAL = "local"
# ci_local's exits (EXIT_SETUP, EXIT_BUDGET, EXIT_WALL_BUDGET).
EXIT_SETUP = 3
EXIT_BUDGET = 6
EXIT_WALL_BUDGET = 7
# ci_local's JOB_VERDICTS.
VERDICTS = frozenset({"fail", "not-run", "setup", "budget", "pass"})
# ssh failures in a row that make a shard's host lost (train.sh's bound).
SSH_FAILS = 5
# Seconds one remote `run-gate.sh --wait` slice may take.
WAIT_SLICE_S = 540
DEFAULT_MARGIN_S = 900
_IDENTITY = re.compile(r"^[A-Z][A-Z0-9_]*=")
# In a repository's common git dir: held around every `git worktree add`,
# `remove` and `prune` the repo's scripts run (run-gate.sh and train.sh take
# it through host-env.sh's rz_worktree).  git makes `.git/worktrees` for the
# first worktree and deletes it with the last, so an unlocked remove can
# delete it under another's add.
WORKTREE_LOCK = "rz-worktree.lock"


@dataclass
class ShardRun:
    """One run of a shard's jobs on a host.  `verdicts` is its --results
    file's jobs (None: no file); `lost` says why the run gave no results
    at all (None: it ran to an end)."""
    host: str
    jobs: list[str]
    verdicts: dict[str, str] | None
    rc: int | None
    log: str
    lost: str | None


Runner = Callable[[str, list[str], str], ShardRun]


def shard_args(args: list[str]) -> list[str]:
    """The gate's ci_local args without its job selection and results file:
    each shard selects its own."""
    out: list[str] = []
    it = iter(args)
    for a in it:
        if a in ("--job", "--results", "--shard-plan"):
            next(it, None)
        elif not a.startswith(("--job=", "--results=", "--shard-plan=")) and a != "--jobs":
            out.append(a)
    return out


def _exit_of(verdicts: dict[str, str], extra_fail: bool, wall: bool) -> int:
    """ci_local's exit for these job verdicts (the module docstring)."""
    got = set(verdicts.values())
    if extra_fail or got & {"fail", "not-run", "missing"}:
        return 1
    if "setup" in got:
        return EXIT_SETUP
    if "budget" in got:
        return EXIT_BUDGET
    return EXIT_WALL_BUDGET if wall else 0


def settled(r: ShardRun) -> tuple[dict[str, str], str | None]:
    """The verdicts `r` proves, and why it proves none (None: it does)."""
    if r.lost:
        return {}, f"LOST on {r.host}: {r.lost}"
    if r.verdicts is None:
        return {}, f"on {r.host}: no results (exit {r.rc})"
    known = {j: v for j, v in r.verdicts.items() if v in VERDICTS}
    want = _exit_of(known, False, False)
    if r.rc != want and not (want == 0 and r.rc == EXIT_WALL_BUDGET):
        return {}, f"on {r.host}: exit {r.rc}, but its results add up to {want}"
    return known, None


def _quoted(k: int, log: str) -> str:
    """A shard's log, its identity lines prefixed (the module docstring)."""
    return "".join(f"[shard {k}] {ln}" if _IDENTITY.match(ln) else ln
                   for ln in log.splitlines(keepends=True))


def gate(manifest: dict, hosts: list[str], runner: Runner, *,
         minutes_left: Callable[[str], float | None], margin_s: int,
         out: TextIO) -> int:
    """Run `manifest`'s shards, shard 0 here and shard k on hosts[k-1], and
    return the gate's exit (the module docstring)."""
    lock = threading.Lock()

    def say(text: str) -> None:
        with lock:
            out.write(text if text.endswith("\n") else text + "\n")
            out.flush()

    plan: list[tuple[int, str, list[str]]] = []
    for k, shard in enumerate(manifest["shards"]):
        host = LOCAL if k == 0 else hosts[k - 1]
        if host != LOCAL:
            left = minutes_left(host)
            if left is not None and left * 60 < shard["seconds"] + margin_s:
                say(f"[shard-gate] {host} has {left:g} min left, under shard {k}'s "
                    f"~{shard['seconds']}s + {margin_s}s margin: it runs here")
                host = LOCAL
        plan.append((k, host, list(shard["jobs"])))
        say(f"[shard-gate] shard {k} -> {host}: {' '.join(shard['jobs'])} "
            f"(~{shard['seconds']}s)")

    def section(k: int, r: ShardRun, what: str) -> None:
        bar = "=" * 70
        state = f"LOST: {r.lost}" if r.lost else f"rc={r.rc}"
        say(f"{bar}\n[shard-gate] shard {k} {what} on {r.host}: "
            f"{' '.join(r.jobs)} {state}\n{bar}\n{_quoted(k, r.log)}")

    def attempt(k: int, host: str, jobs: list[str], label: str, what: str):
        try:
            r = runner(host, jobs, label)
        except Exception as e:  # noqa: BLE001 -- any crash is a lost shard, not a lost gate
            r = ShardRun(host, jobs, None, None, "", f"{type(e).__name__}: {e}")
        section(k, r, what)
        return r, *settled(r)

    def one(k: int, host: str, jobs: list[str]):
        r, proved, why = attempt(k, host, jobs, f"shard{k}", "ran")
        proofs, wall = [proved], not why and r.rc == EXIT_WALL_BUDGET
        missing = [j for j in jobs if j not in proved]
        if missing:
            why = why or f"on {r.host}: no verdict for {' '.join(missing)}"
            say(f"[shard-gate] shard {k} {why}; rerunning {' '.join(missing)} here")
            r, again, why = attempt(k, LOCAL, missing, f"shard{k}-rerun", "rerun")
            if why:
                say(f"[shard-gate] shard {k} rerun {why}")
            proofs.append(again)
            wall = wall or (not why and r.rc == EXIT_WALL_BUDGET)
        got = {j: v for p in reversed(proofs) for j, v in p.items()}
        verdicts = {j: got.get(j, "missing") for j in jobs}
        # A job this shard ran only because its set needs it: its failure
        # is the gate's too.
        extra = any(v == "fail" for p in proofs for j, v in p.items() if j not in jobs)
        return verdicts, extra, wall

    with ThreadPoolExecutor(max_workers=max(1, len(plan))) as pool:
        results = list(pool.map(lambda p: one(*p), plan))
    verdicts: dict[str, str] = {}
    for v, _, _ in results:
        verdicts.update(v)
    ordered = {j: verdicts.get(j, "missing") for j in manifest["jobs"]}
    rc = _exit_of(ordered, any(x for _, x, _ in results), any(w for _, _, w in results))
    say("[shard-gate] verdicts: " + " ".join(f"{j}={v}" for j, v in ordered.items()))
    say(f"[shard-gate] exit {rc} over {len(plan)} shard(s)")
    return rc


# --------------------------------------------------------------------------
# Runners
# --------------------------------------------------------------------------

def _read_verdicts(text: str) -> dict[str, str] | None:
    """--results' jobs, or None for a file that isn't one."""
    try:
        data = json.loads(text)
        jobs = data["jobs"]
    except (ValueError, KeyError, TypeError):
        return None
    return {str(j): str(v) for j, v in jobs.items()} if isinstance(jobs, dict) else None


def worktree_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """`git -C root worktree <args>` under root's WORKTREE_LOCK."""
    common = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute",
                             "--git-common-dir"], capture_output=True, text=True)
    if common.returncode != 0:
        return common
    with open(Path(common.stdout.strip()) / WORKTREE_LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return subprocess.run(["git", "-C", str(root), "worktree", *args],
                              capture_output=True, text=True)


class LocalRunner:
    """A shard here: ci_local in a worktree of its own, so two local runs
    (shard 0 and a rerun) never share a tree."""

    def __init__(self, ci_args: list[str], scratch: Path, root: Path = REPO):
        self.ci_args, self.scratch, self.root = ci_args, scratch, root

    def __call__(self, host: str, jobs: list[str], label: str) -> ShardRun:
        wt = self.scratch / label
        res = self.scratch / f"{label}.results.json"
        logf = self.scratch / f"{label}.log"
        add = worktree_git(self.root, "add", "-q", "--detach", str(wt), "HEAD")
        if add.returncode != 0:
            return ShardRun(LOCAL, jobs, None, None, add.stderr,
                            "could not check out a worktree here")
        try:
            cmd = [sys.executable, "tools/ci_local.py", *self.ci_args,
                   *[a for j in jobs for a in ("--job", j)], "--results", str(res)]
            with open(logf, "wb") as log:
                rc = subprocess.run(cmd, cwd=wt / "projects" / "ritz", stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT).returncode
            verdicts = _read_verdicts(res.read_text()) if res.is_file() else None
            return ShardRun(LOCAL, jobs, verdicts, rc, logf.read_text(errors="replace"), None)
        finally:
            worktree_git(self.root, "remove", "--force", str(wt))
            shutil.rmtree(wt, ignore_errors=True)


# The remote half, run as `bash -l -s -- <verb> <args>` on a shard's host.
#   start <ref> <sha> <base> <name> <cmd>   fetch <ref>, check out <sha> in
#            ~/dev/ritz-lang/rz-shard-<name>, start its run-gate.sh as a
#            train gate running <cmd>; prints the log path
#   wait <log> <secs>   run-gate.sh --wait for at most <secs> (124: running)
#   cat <file>          the file
#   left                /run/skronk-minutes-left, or `-` for a host with none
# Like train.sh's REMOTE_SH, main runs in a subshell: a login shell's
# `exit` runs ~/.bash_logout, whose failing clear_console turned every
# exit code into 1.
REMOTE_SH = r'''
# git worktree <args> in repository $1 under its lock (WORKTREE_LOCK).
rz_worktree() {
    local repo="$1"; shift
    flock "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/rz-worktree.lock" \
        git -C "$repo" worktree "$@"
}
main() {
    export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    local verb="$1"; shift
    case "$verb" in
    start)
        local repo="${RZ_SHARD_REPO:-$HOME/dev/ritz-lang/rz}" wt got
        wt="$HOME/dev/ritz-lang/rz-shard-$4"
        git -C "$repo" fetch -q origin "refs/heads/$1"
        got="$(git -C "$repo" rev-parse FETCH_HEAD)"
        [ "$got" = "$2" ] || { echo "error: origin $1 is $got, not $2" >&2; exit 1; }
        if [ -e "$wt/.git" ]; then git -C "$wt" checkout -q -f --detach "$2"
        else rz_worktree "$repo" add -q --detach "$wt" "$2"; fi
        # shellcheck source=/dev/null
        source "$wt/.claude/host-env.sh"
        PATH="$(rz_venv_path "$PATH")"; export PATH
        RZ_GATE_TRAIN=1 RZ_GATE_BASE="$3" RZ_GATE_CMD="$5" \
            bash "$wt/.claude/skills/rz-iterate/run-gate.sh" "$wt" "$4" ;;
    wait)
        local wt
        wt="$(sed -n 's/^WT=//p' "$1" | head -1)"
        timeout "$2" bash "$wt/.claude/skills/rz-iterate/run-gate.sh" --wait "$1" >/dev/null ;;
    cat) cat "$1" ;;
    left) cat /run/skronk-minutes-left 2>/dev/null || echo - ;;
    *) echo "error: unknown verb $verb" >&2; exit 2 ;;
    esac
}
set +e
echo "@@rz-shard-out@@"; echo "@@rz-shard-out@@" >&2
( set -euo pipefail; main "$@" ) </dev/null
'''

# Printed (to both streams) just before main runs: whatever a host's login
# profile writes first (bangerang's pyenv.sh: "pyenv: cannot rehash") is cut.
OUT_MARK = "@@rz-shard-out@@\n"


def after_mark(text: str) -> str:
    """`text` past the first OUT_MARK; all of it when the mark is missing."""
    _, mark, rest = text.partition(OUT_MARK)
    return rest if mark else text

Ssh = Callable[..., tuple[int, str]]


def ssh_call(ssh_cmd: list[str], timeout_s: int = WAIT_SLICE_S + 120) -> Ssh:
    """`ssh(host, verb, *args) -> (rc, output)`: REMOTE_SH on `host`.  A
    timeout is an ssh failure (255).  Output is stdout, and stderr too on a
    non-zero exit."""
    def call(host: str, verb: str, *args: str) -> tuple[int, str]:
        line = "bash -l -s -- " + shlex.join([verb, *args])
        try:
            p = subprocess.run([*ssh_cmd, host, line], input=REMOTE_SH,
                               capture_output=True, text=True, errors="replace",
                               timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return 255, ""
        out = after_mark(p.stdout)
        return p.returncode, out if p.returncode == 0 else out + after_mark(p.stderr)
    return call


def ssh_command(env: Mapping[str, str]) -> list[str]:
    """RZ_TRAIN_SSH, else ssh with the train hosts' config; the keepalives
    end a session whose host vanished within a minute."""
    return shlex.split(env.get("RZ_TRAIN_SSH") or
                       f"ssh -F {Path.home()}/.ssh/rz_hosts -o ConnectTimeout=10 "
                       "-o ServerAliveInterval=15 -o ServerAliveCountMax=4")


class SshGone(Exception):
    """ssh to a host failed SSH_FAILS times in a row."""


class RemoteRunner:
    """A shard on another host, through its run-gate.sh (REMOTE_SH)."""

    def __init__(self, ssh: Ssh, *, sha: str, ref: str, base: str, name: str,
                 ci_args: list[str], pause: float = 30, slice_s: int = WAIT_SLICE_S):
        self.ssh, self.sha, self.ref, self.base, self.name = ssh, sha, ref, base, name
        self.ci_args, self.pause, self.slice_s = ci_args, pause, slice_s

    def command(self, jobs: list[str]) -> str:
        """The shard's RZ_GATE_CMD: run in the remote gate's checkout, where
        RZ_LOG names its log."""
        args = shlex.join([*self.ci_args, *[a for j in jobs for a in ("--job", j)]])
        return ("rm -rf projects/ritz/.regression projects/ritz/ritz1/build && "
                f"cd projects/ritz && python3 tools/ci_local.py {args} "
                '--results "${RZ_LOG%.log}.results.json"')

    def __call__(self, host: str, jobs: list[str], label: str) -> ShardRun:
        def lost(why: str, log: str = "") -> ShardRun:
            return ShardRun(host, jobs, None, None, log, why)
        rc, out = self.ssh(host, "start", self.ref, self.sha, self.base,
                           f"{self.name}-{label}", self.command(jobs))
        lines = out.strip().splitlines()
        if rc != 0 or not lines:
            return lost(f"could not start on {host} (exit {rc}): {out.strip()[-400:]}")
        log = lines[-1]
        try:
            while (rc := self._retried(host, "wait", log, str(self.slice_s))[0]) == 124:
                pass
            if rc == 98:
                return lost(f"its gate on {host} died without a verdict ({log})")
            _, text = self._retried(host, "cat", log)
            got, res = self._retried(host, "cat", log.removesuffix(".log") + ".results.json")
        except SshGone as e:
            return lost(f"{e} ({log})")
        verdicts = _read_verdicts(res) if got == 0 else None
        return ShardRun(host, jobs, verdicts, rc, text, None)

    def _retried(self, host: str, verb: str, *args: str) -> tuple[int, str]:
        """An ssh call that only reads, so an ssh failure (255) is retried."""
        for n in range(SSH_FAILS):
            if n:
                time.sleep(self.pause)
            rc, out = self.ssh(host, verb, *args)
            if rc != 255:
                return rc, out
        raise SshGone(f"ssh to {host} failed {SSH_FAILS} times in a row")

    def minutes_left(self, host: str) -> float | None:
        """`host`'s spot minutes left; None for a host with no deadline, 0
        (it gets no shard) for one ssh can't reach or whose answer is no
        number."""
        rc, out = self.ssh(host, "left")
        if rc != 0:
            return 0.0
        text = out.strip()
        if text == "-":
            return None
        try:
            left = float(text)
        except ValueError:
            return 0.0
        return left if math.isfinite(left) else 0.0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def plan(ci_args: list[str], shards: int) -> dict:
    """ci_local's shard manifest for this gate."""
    p = subprocess.run([sys.executable, "tools/ci_local.py", *ci_args,
                        "--shard-plan", str(shards)],
                       cwd=RITZ, capture_output=True, text=True)
    sys.stderr.write(p.stderr)
    if p.returncode != 0:
        raise SystemExit(p.returncode or 2)
    return json.loads(p.stdout)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("verb", choices=["run"])
    p.add_argument("--hosts", default="", help="space-separated shard hosts besides this one")
    p.add_argument("--name", required=True, help="the gate's name (run-gate.sh's)")
    p.add_argument("--ref", help="the pushed branch holding HEAD (default rz-train/<sha12>)")
    p.add_argument("--base", default="", help="the gate's base (RZ_GATE_BASE)")
    p.epilog = "ci_local's args follow a --"
    # Split by hand: argparse.REMAINDER after a positional takes the options too.
    argv = sys.argv[1:] if argv is None else argv
    cut = argv.index("--") if "--" in argv else len(argv)
    args, ci_args = p.parse_args(argv[:cut]), argv[cut + 1:]

    me = socket.gethostname().split(".")[0]
    hosts = list(dict.fromkeys(h for h in args.hosts.split() if h != me))
    sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    manifest = plan(ci_args, 1 + len(hosts))
    each = shard_args(ci_args)
    ssh = ssh_call(ssh_command(os.environ))
    far = RemoteRunner(ssh, sha=sha, ref=args.ref or f"rz-train/{sha[:12]}",
                       base=args.base, name=args.name, ci_args=each,
                       pause=float(os.environ.get("RZ_TRAIN_SSH_RETRY", 30)))
    scratch = Path(tempfile.mkdtemp(prefix="ritz-shard-gate-"))
    near = LocalRunner(each, scratch)
    margin = int(os.environ.get("RZ_GATE_SHARD_MARGIN_S", DEFAULT_MARGIN_S))
    print(f"[shard-gate] {sha[:12]}: {len(manifest['shards'])} shard(s) over "
          f"{' '.join([me, *hosts])}", flush=True)
    try:
        return gate(manifest, hosts,
                    lambda host, jobs, label: (near if host == LOCAL else far)(host, jobs, label),
                    minutes_left=far.minutes_left, margin_s=margin, out=sys.stdout)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
