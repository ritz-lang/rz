"""AGAST #5382: the monomorphisation pressure metric and its baseline.

`mono_metrics.sh` compiles a fixed corpus with ritz1 and records,
per case, the emitted function count by monomorphised prefix and the IR byte
size.  The checked-in `mono_baseline.tsv` is a ratchet: a count may fall, not
rise, and an accepted rise is written deliberately with `--update`.  Compile
wall time is reported by the tool and never compared, so the tool is
deterministic.

The module is a pytest suite rather than a `[[test]]` file because it drives
a shell tool over the workspace sources; `make ritz1-tools-unit`, which
`make ritz1-unit` (and so CI's bootstrap job) runs, is its gate.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parents[1]
REPO = RITZ.parents[1]
SCRIPT = TOOLS / "mono_metrics.sh"
BASELINE = TOOLS / "mono_baseline.tsv"
FIXTURE = TOOLS / "mono_fixture.ritz"
COMPILER = RITZ / "ritz1" / "build" / "ritz1"

BASELINE_HEADER = "# case\tir_bytes\tir_tol_pct\tfn_allowance\tprefixes\n"
MEASURED_HEADER = "# case\tir_bytes\tprefixes\n"


def tool_at(script: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script), *(str(a) for a in args)],
        capture_output=True,
        text=True,
        timeout=300,
    )


def tool(*args: object) -> subprocess.CompletedProcess[str]:
    return tool_at(SCRIPT, *args)


def require_compiler() -> None:
    if not COMPILER.exists():
        pytest.fail(
            f"no ritz1 at {COMPILER}; "
            f"run `make -C {RITZ} ritz1-bootstrap`"
        )


def compare(tmp_path: Path, baseline: str, measured: str):
    baseline_file = tmp_path / "baseline.tsv"
    measured_file = tmp_path / "measured.tsv"
    baseline_file.write_text(baseline)
    measured_file.write_text(measured)
    return tool("--compare", measured_file, "--baseline", baseline_file)


def test_tool_reproduces_the_checked_in_baseline():
    """A clean tree measures within the baseline it ships."""
    require_compiler()
    r = tool("--check")
    assert r.returncode == 0, r.stderr
    assert "baseline reproduced" in r.stderr
    assert r.stdout.startswith("# case\tir_bytes\tprefixes\n")


def test_a_synthetic_extra_instantiation_names_the_prefix(tmp_path: Path):
    """One more Vec instantiation in the fixture is a named regression."""
    require_compiler()
    marker = "    (r + identity<i64>(1)) as i32\n"
    source = FIXTURE.read_text()
    assert marker in source, "the fixture marker this test injects at"
    injected = tmp_path / "mono_fixture.ritz"
    injected.write_text(
        source.replace(
            marker,
            "    var vx: Vec<i16> = vec_new<i16>()\n"
            "    vx.push(7)\n"
            "    (r + identity<i64>(1) + vx.len()) as i32\n",
        )
    )
    r = tool("--check", "--only", "fixture", "--fixture", injected)
    assert r.returncode == 1, r.stderr
    assert "REGRESSION fixture" in r.stderr
    assert "prefix Vec" in r.stderr


def test_update_rewrites_the_baseline_deterministically(tmp_path: Path):
    """--update writes, says so, and the same tree writes the same bytes."""
    require_compiler()
    baseline = tmp_path / "mono_baseline.tsv"
    args = ("--update", "--only", "fixture", "--baseline", baseline)
    first = tool(*args)
    assert first.returncode == 0, first.stderr
    assert "wrote baseline" in first.stderr
    once = baseline.read_bytes()
    second = tool(*args)
    assert second.returncode == 0, second.stderr
    assert baseline.read_bytes() == once, "two updates of one tree differ"
    assert b" ms" not in once, "a clock reached the compared value"
    check = tool("--check", "--only", "fixture", "--baseline", baseline)
    assert check.returncode == 0, check.stderr


def test_time_is_reported_but_never_compared():
    """Wall time is a report; the measurement is clock-free and stable."""
    require_compiler()
    first = tool("--report", "--only", "fixture")
    assert first.returncode == 0, first.stderr
    assert " ms" in first.stderr
    assert " ms" not in first.stdout
    second = tool("--report", "--only", "fixture")
    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout
    assert " ms" not in BASELINE.read_text()


def checkout_copy(root: Path) -> Path:
    """The corpus `mono_metrics.sh` reads, copied under `root`.

    The copy carries no `.git` and no `rz.toml`, so ritz1 finds no checkout
    root to name its files from and emits each one's absolute path: the
    measurement has to discount it.
    """
    for rel in ("projects/ritz/ritzlib", "projects/ritz/ritz1/tools",
                "projects/buddhafinger"):
        shutil.copytree(REPO / rel, root / rel)
    return root / "projects/ritz/ritz1/tools/mono_metrics.sh"


def test_report_is_independent_of_the_checkout_path(tmp_path: Path):
    """Two checkouts at paths of different length report the same bytes."""
    require_compiler()
    reports = []
    for name in ("w", "a-checkout-whose-path-is-much-longer-than-the-other"):
        script = checkout_copy(tmp_path / name)
        r = tool_at(script, "--report", "--compiler", COMPILER)
        assert r.returncode == 0, r.stderr
        reports.append(r.stdout)
    assert reports[0] == reports[1]


# A stand-in for ritz1 whose IR names its source absolutely and hashes it into
# a private name whose hex is as long as the path: the two ways a checkout's
# location reaches ritz1's IR when no checkout root is found.
PATH_ECHOING_COMPILER = """#!/usr/bin/env bash
src=$1 out=$3
hash=$(printf '%*s' "${#src}" '' | tr ' ' a)
{
    printf 'define void @Arena__0x%s$Vec_drop() {\\n  ret void\\n}\\n' "$hash"
    printf '!1 = !DIFile(filename: "f.ritz", directory: "%s")\\n' "${src%/*}"
} >"$out"
"""


def test_ir_bytes_discount_the_checkout_path_and_its_hash(tmp_path: Path):
    """The checkout's path and a private name's hash of it count no bytes."""
    compiler = path_echoing_compiler(tmp_path)
    reports = []
    for name in ("w", "a-checkout-whose-path-is-much-longer-than-the-other"):
        tools = tmp_path / name / "projects/ritz/ritz1/tools"
        shutil.copytree(TOOLS, tools)
        r = tool_at(tools / "mono_metrics.sh", "--report", "--only", "fixture",
                    "--compiler", compiler)
        assert r.returncode == 0, r.stderr
        reports.append(r.stdout)
    assert reports[0] == reports[1]
    assert reports[0].endswith("fixture\t122\tArena=1\n"), reports[0]


def path_echoing_compiler(tmp_path: Path) -> Path:
    compiler = tmp_path / "ritz1"
    compiler.write_text(PATH_ECHOING_COMPILER)
    compiler.chmod(0o755)
    return compiler


# Rows a stub-compiled --update --only must leave alone, tolerances included.
KEPT_ROWS = (
    "buddhafinger\t9000\t7\t1\tSave=2\n",
    "test_option\t5000\t5\t0\t-\n",
)


def test_update_only_replaces_its_own_row_and_keeps_the_rest(tmp_path: Path):
    """--update --only CASE rewrites CASE's row in place; others survive."""
    baseline = tmp_path / "mono_baseline.tsv"
    baseline.write_text(
        BASELINE_HEADER + KEPT_ROWS[0] + "fixture\t1\t5\t0\tStale=9\n"
        + KEPT_ROWS[1]
    )
    r = tool("--update", "--only", "fixture", "--baseline", baseline,
             "--compiler", path_echoing_compiler(tmp_path))
    assert r.returncode == 0, r.stderr
    rows = [line + "\n" for line in baseline.read_text().splitlines()
            if not line.startswith("#")]
    assert rows == [KEPT_ROWS[0], "fixture\t122\t5\t0\tArena=1\n",
                    KEPT_ROWS[1]]


def test_update_only_appends_a_case_the_baseline_lacks(tmp_path: Path):
    """A case new to the baseline is added after the rows it keeps."""
    baseline = tmp_path / "mono_baseline.tsv"
    baseline.write_text(BASELINE_HEADER + "".join(KEPT_ROWS))
    r = tool("--update", "--only", "fixture", "--baseline", baseline,
             "--compiler", path_echoing_compiler(tmp_path))
    assert r.returncode == 0, r.stderr
    rows = [line + "\n" for line in baseline.read_text().splitlines()
            if not line.startswith("#")]
    assert rows == [*KEPT_ROWS, "fixture\t122\t5\t0\tArena=1\n"]


def test_compare_accepts_a_case_within_its_threshold(tmp_path: Path):
    r = compare(
        tmp_path,
        BASELINE_HEADER + "fixture\t1000\t5\t2\tVec=3\n",
        MEASURED_HEADER + "fixture\t1040\tVec=5\n",
    )
    assert r.returncode == 0, r.stderr


def test_compare_names_a_prefix_count_regression(tmp_path: Path):
    r = compare(
        tmp_path,
        BASELINE_HEADER + "fixture\t1000\t5\t2\tVec=3\n",
        MEASURED_HEADER + "fixture\t1040\tVec=6\n",
    )
    assert r.returncode == 1, r.stderr
    assert "REGRESSION fixture: prefix Vec 3 -> 6 (allowed +2)" in r.stderr


def test_compare_names_an_ir_byte_regression(tmp_path: Path):
    r = compare(
        tmp_path,
        BASELINE_HEADER + "fixture\t1000\t5\t0\tVec=3\n",
        MEASURED_HEADER + "fixture\t1060\tVec=3\n",
    )
    assert r.returncode == 1, r.stderr
    assert "REGRESSION fixture: IR bytes 1000 -> 1060 (allowed +5%)" in r.stderr
