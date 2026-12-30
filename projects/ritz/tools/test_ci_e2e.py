"""CI must run the valet -> zeus -> nexus e2e (AGAST #2107).

projects/nexus/test/e2e_large_page.sh (#2104) needs debug builds of zeus,
valet and nexus. It cannot be nexus's package test.sh: `rz test --all -j N`
would then build zeus and valet from inside nexus's test while their own
tests build them too, racing the same build dirs (build.py has no out-dir).

So it is a step in main.yml's build-all job, after `./rz build --all` has
built all three serially. These tests pin that wiring: the script ran only
by hand for as long as nothing referenced it, and a test nobody runs is a
green tick asserting nothing.

projects/valet/test/test_tls_socket.sh (#2190) runs valet HTTPS against
OpenSSL over a real socket. It needs the debug valet for the same reason, and
shell suites are not part of `rz test` (#1403), so the same wiring holds it.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_e2e.py -q
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local
from case_table import assert_rows

E2ES = [
    "projects/nexus/test/e2e_large_page.sh",
    "projects/valet/test/test_tls_socket.sh",
    # plain-HTTP short sends under a small SO_SNDBUF.
    "projects/valet/test/test_short_send.sh",
    # request framing (CL/TE, chunked, pipelining, Range).
    "projects/valet/test/test_framing.sh",
    # a >8 KB request answered with a >8 KB response.
    "projects/valet/test/test_large_echo.sh",
    # static 416/403 keep-alive vs close on a live connection.
    "projects/valet/test/test_static_conn.sh",
    # valet's command line (argspec usage errors, paths, help).
    "projects/valet/test/test_cli.sh",
    # the stack smoke gate, same constraints (needs the debug
    # binaries, real servers, must exit 0 or 1 only). A package run as a
    # directory: its __main__.py calls cli.main().
    "projects/ritz/tools/smoke_stack",
]
REPO = ci_local.WORKFLOW.resolve().parents[2]

# Each test below checks one property of every script in E2ES, as table rows
# (case_table.py): the rows share one body and differ only in
# the path, and a failure names each script that broke the property.  Five
# 8-row matrices were 40 collected cases of the tools/ budget's cap.


def _rows() -> list[tuple[str, tuple[str]]]:
    return [(e2e, (e2e,)) for e2e in E2ES]


def _build_all_steps() -> list[ci_local.Step]:
    return [s for s in ci_local.load_steps() if s.job == "build-all"]


def _e2e_index(steps: list[ci_local.Step], e2e: str) -> int:
    hits = [i for i, s in enumerate(steps) if e2e in s.run]
    assert len(hits) == 1, (
        f"want exactly one build-all step running {e2e}, got {len(hits)}"
    )
    return hits[0]


def test_e2e_script_exists():
    def check(e2e):
        path = REPO / e2e
        assert path.is_file() or (path / "__main__.py").is_file()

    assert_rows(check, _rows())


def _python_entry(path: Path) -> tuple[str, str] | None:
    """(every line of source, main()'s module source) of a Python e2e: a
    script, or a package directory whose __main__ calls cli.main()."""
    if path.suffix == ".py":
        src = path.read_text()
        return src, src
    if (path / "__main__.py").is_file():
        src = "\n".join(p.read_text() for p in sorted(path.glob("*.py")))
        return src, (path / "cli.py").read_text() + (path / "__main__.py").read_text()
    return None


def test_build_all_runs_e2e_after_building_the_workspace():
    steps = _build_all_steps()
    builds = [i for i, s in enumerate(steps) if "./rz build --all" in s.run]
    assert builds, "build-all no longer runs ./rz build --all"

    def check(e2e):
        index = _e2e_index(steps, e2e)
        assert builds[0] < index, (
            "the e2e step must come after the binaries it needs are built"
        )

    assert_rows(check, _rows())


def test_e2e_step_runs_from_repo_root():
    steps = _build_all_steps()

    def check(e2e):
        # The script resolves its binaries relative to itself, but a workdir
        # would make the relative path in `run:` wrong.
        assert steps[_e2e_index(steps, e2e)].workdir == "."

    assert_rows(check, _rows())


def test_e2e_step_is_a_real_gate():
    """No continue-on-error, no `|| true`, and a timeout: the script talks to
    three live servers, and a wedged one should fail in minutes, not burn the
    job-level six hours."""
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    assert not spec["jobs"]["build-all"].get("continue-on-error", False)

    def check(e2e):
        raw = [
            s
            for s in spec["jobs"]["build-all"]["steps"]
            if e2e in str(s.get("run", ""))
        ]
        assert len(raw) == 1
        step = raw[0]
        assert not step.get("continue-on-error", False)
        assert "|| true" not in step["run"]
        assert 0 < int(step.get("timeout-minutes", 0)) <= 10

    assert_rows(check, _rows())


def test_e2e_never_exits_with_the_setup_code():
    """ci_local reads exit 3 as SETUP ERROR (a missing tool, no verdict on
    the code) and does not stop --fail-fast for it. A red e2e must read as
    a regression, so the script may only exit 0 or 1."""
    assert_rows(_check_exit_codes, _rows())


def _check_exit_codes(e2e):
    py = _python_entry(REPO / e2e)
    if py:
        # Python: every sys.exit(N) / exit(N) literal and every `return N`
        # out of main(). The script exits via sys.exit(main()).
        src, main_mod = py
        codes = set(re.findall(r"\bexit\((\d+)\)", src))
        main_src = main_mod[main_mod.index("\ndef main(") :]
        codes |= set(re.findall(r"^\s+return (\d+)\b", main_src, re.MULTILINE))
        assert "sys.exit(main())" in main_mod
        assert codes <= {"0", "1"}, f"{e2e} exits with {sorted(codes)}"
        return
    src = (REPO / e2e).read_text()
    # Statements, not prose: "curl exit $rc" in a message is not one.
    codes = set(re.findall(r"(?<!curl )\bexit\s+([^\s;})\"']+)", src))
    assert codes <= {"0", "1"}, f"{e2e} exits with {sorted(codes)}"
