"""ritz1 out of memory is a named error, never a crash.

A refused allocation (malloc's null, an arena that cannot be mapped) ends
ritz1 with "error: ritz1: out of memory compiling <module>" and exit 70, not
the SIGSEGV or the endless loop of a null it went on to use. Each compiler compiles one program
under a sweep of address-space limits (RLIMIT_AS, so mmap refuses as a full
machine's would): every run either succeeds or names the module, and the
sweep has both kinds. Its refusals land in each phase that maps memory: the
IR arena, the parser arena, and a Vec's grow through malloc's hook.

The suite lives in ritz1/tools because it drives the built compiler, which
`make ritz1-tools-unit` builds first.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parents[1]
COMPILERS = (
    RITZ / "ritz1" / "build" / "ritz1_bootstrap",
    RITZ / "ritz1" / "build" / "ritz1",
)

OUT_OF_MEMORY_STATUS = 70
SRC = RITZ / "ritz1" / "src"
# Where ritz1 may end itself: the out-of-memory exit, and the one internal
# error monomorph raises for a node kind it cannot clone.
EXITS = {"out_of_memory.ritz": "out_of_memory_exit",
         "mono_clone.ritz": "clone_unknown_kind"}
# From too little for the IR arena's smallest share (128 MiB) to enough for
# the whole compile, in steps fine enough to land a refusal in each phase.
LIMITS_MIB = range(64, 320, 2)
# A compile that takes longer than this under a limit is stuck.
STEP_TIMEOUT_S = 30

CALLS = 6000
CALLEES = 50


def program() -> str:
    """Enough calls that the token and IR buffers grow past a few MiB."""
    lines = ["pub fn main() -> i32", "    var t: i64 = 0"]
    lines += [f"    t = t + f{i % CALLEES}({i})" for i in range(CALLS)]
    lines.append("    if t > 0 then 0 else 1")
    for k in range(CALLEES):
        lines += [f"fn f{k}(x: i64) -> i64", f"    x * {k + 1} + {k}"]
    return "\n".join(lines) + "\n"


def under_limit(mib: int, argv: list[str]) -> list[str]:
    """argv run by a shell that first caps RLIMIT_AS at `mib` MiB.

    Not `preexec_fn`: with one, CPython runs the parent's at-fork hooks in
    the child before exec, so whatever the host loaded into pytest runs
    there too. ddtrace (loaded by pytest-django's settings or its own
    plugin) restarts its tokio runtime in the child, and the runtime panics
    onto the child's stderr when the fork closes its fds. The shell sets
    the limit and execs, and no Python runs in between.
    """
    return ["/bin/sh", "-c", f'ulimit -v {mib * 1024} && exec "$0" "$@"', *argv]


@pytest.mark.parametrize("compiler", COMPILERS, ids=lambda p: p.name)
def test_out_of_memory_is_named_at_every_limit(compiler: Path, tmp_path: Path):
    if not compiler.exists():
        pytest.fail(f"no {compiler.name} at {compiler}; "
                    f"run `make -C {RITZ} ritz1-bootstrap`")
    # Its own cache: a cached module is spliced, not compiled.
    env = {"RITZ_PATH": str(RITZ), "PATH": "/usr/bin:/bin",
           "RITZ_CACHE_DIR": str(tmp_path / "cache")}
    outcomes: dict[int, int] = {}
    for mib in LIMITS_MIB:
        src = tmp_path / f"oom_{mib}.ritz"
        src.write_text(program())
        try:
            argv = [str(compiler), str(src), "-o", str(tmp_path / f"oom_{mib}.ll")]
            r = subprocess.run(under_limit(mib, argv), capture_output=True, text=True,
                               timeout=STEP_TIMEOUT_S, env=env)
        except subprocess.TimeoutExpired:
            pytest.fail(f"{mib} MiB: still running after {STEP_TIMEOUT_S} s")
        outcomes[mib] = r.returncode
        if r.returncode == 0:
            continue
        assert r.returncode == OUT_OF_MEMORY_STATUS, (
            f"{mib} MiB: exit {r.returncode}, not the out-of-memory error\n{r.stderr}")
        assert r.stderr == f"error: ritz1: out of memory compiling {src}\n", (
            f"{mib} MiB: {r.stderr!r}")
    assert OUT_OF_MEMORY_STATUS in outcomes.values(), f"no limit ran out: {outcomes}"
    assert 0 in outcomes.values(), f"no limit was enough: {outcomes}"


def exit_sites() -> dict[str, list[str]]:
    """Each ritz1/src file that calls sys_exit: the fns that call it."""
    sites: dict[str, list[str]] = {}
    for path in sorted(SRC.glob("*.ritz")):
        fn = ""
        for line in path.read_text().splitlines():
            m = re.match(r"(?:pub )?fn (\w+)", line)
            if m:
                fn = m.group(1)
            if re.search(r"\bsys_exit\(", line) and not line.lstrip().startswith("#"):
                sites.setdefault(path.name, []).append(fn)
    return sites


def test_ritz1_exits_only_through_its_named_errors():
    """Out of memory is out_of_memory_exit's one line and status, wherever
    it is found, never a site's own message and a literal status."""
    sites = exit_sites()
    assert sites == {f: [fn] for f, fn in EXITS.items()}, sites
