#!/usr/bin/env python3
"""Run the workspace's test suites with hosted -O2 objects built by rllvm.

    projects/rllvm/tools/hosted_suites.py [--dir DIR] [<rz test arguments>]

A hosted -O2 build goes to clang (`stays_on_clang`), so the suites say nothing
about rllvm's -O2 code by themselves. This puts hosted_clang.sh first on PATH
as `clang`: it hands those compiles to the tree's own rllvm and everything else
to the real clang. The build's routing is not touched, so rz's tests of it hold.

It runs in a clone of HEAD (commit first) with its own cache: objects built
here must not be taken for clang's in the checkout, nor clang's for rllvm's.
DIR (by default under $TMPDIR) is kept, and a rerun of one commit reuses it.
Where a gate's toolchain job handed off its build (toolchain-handoff.sh), the
clone starts from that compiler instead of a bootstrap of its own.
With no arguments it runs `rz test --all`, about 20 minutes on a cold cache.

Exits 0 only when every suite passes, rllvm built at least one module and it
refused none.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def verdict(status: int, log: list[str]) -> tuple[int, str]:
    """The exit status and last line for a run that ended in `status`."""
    refused = [line for line in log if line.startswith("refused ")]
    built = len(log) - len(refused)
    ok = status == 0 and built > 0 and not refused
    said = f"hosted suites on rllvm: {built} modules built, {len(refused)} refused, rz test exit {status}"
    return (0 if ok else 1), "\n".join([*refused, f"{said}: {'OK' if ok else 'FAILED'}"])


def clone_of_head(where: Path) -> None:
    """Make `where` a clone of HEAD, seeded with the hand-off if there is one."""
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    if not where.exists():
        subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", ROOT, where], check=True)
        subprocess.run(["git", "-C", where, "checkout", "-q", "--detach", head], check=True)
        if handoff_dir(os.environ):
            subprocess.run(["bash", "projects/ritz/scripts/toolchain-handoff.sh", "seed"], cwd=where, check=True)
    there = subprocess.run(["git", "-C", where, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    if there != head:
        sys.exit(f"{where} is a clone of {there[:12]}, not of HEAD {head[:12]}: name another --dir")


def handoff_dir(env: Mapping[str, str]) -> Path | None:
    """The toolchain job's hand-off, where toolchain-handoff.sh looks for it."""
    if env.get("RZ_TOOLCHAIN_HANDOFF"):
        return Path(env["RZ_TOOLCHAIN_HANDOFF"])
    if env.get("RUNNER_TEMP"):
        where = Path(env["RUNNER_TEMP"]) / "rz-toolchain-handoff"
        return where if where.is_dir() else None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path)
    opts, tests = parser.parse_known_args()
    if subprocess.run(["git", "-C", ROOT, "diff", "--quiet", "HEAD"]).returncode != 0:
        sys.exit("commit first: the suites run on a clone of HEAD")
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short=12", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    where = (opts.dir or Path(tempfile.gettempdir()) / f"hosted-suites-{head}").resolve()
    clang = shutil.which("clang")
    if clang is None:
        sys.exit("no clang on PATH")
    clone_of_head(where / "rz")
    tools = where / "bin"
    tools.mkdir(exist_ok=True)
    for tool in ("rllvm", "rld"):
        subprocess.run(["./rz", "build", tool], cwd=ROOT, check=True)
        shutil.copy2(ROOT / "projects" / tool / "build/debug" / tool, tools / tool)
    if not (tools / "clang").exists():
        (tools / "clang").symlink_to(where / "rz/projects/rllvm/tools/hosted_clang.sh")
    log = where / "modules.log"
    log.touch()
    env = {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
        "RITZ_CACHE_DIR": str(where / "cache"),
        "RITZ_RLLVM": str(tools / "rllvm"),
        "RITZ_RLD": str(tools / "rld"),
        "HOSTED_SUITES_RLLVM": str(tools / "rllvm"),
        "HOSTED_SUITES_CLANG": clang,
        "HOSTED_SUITES_LOG": str(log),
    }
    done = subprocess.run(["./rz", "test", *(tests or ["--all"])], cwd=where / "rz", env=env)
    status, said = verdict(done.returncode, log.read_text().splitlines())
    print(said)
    return status


if __name__ == "__main__":
    sys.exit(main())
