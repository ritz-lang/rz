"""tools/hosted_suites.py: which compiles rllvm takes over, and what fails a run."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from hosted_suites import handoff_dir, verdict  # noqa: E402

LINUX = "--target=x86_64-unknown-linux-gnu"


def run_shim(tmp_path: Path, argv: list[str], rllvm_status: int = 0) -> tuple[list[str], str]:
    """The commands the shim runs for `clang argv`, and what it logs."""
    for name, status in {"rllvm": rllvm_status, "clang": 0}.items():
        (tmp_path / name).write_text(f'#!/bin/sh\necho "{name} $*" >>{tmp_path}/ran\necho no can do >&2\nexit {status}\n')
        (tmp_path / name).chmod(0o755)
    log = tmp_path / "log"
    log.touch()
    env = {
        **os.environ,
        "HOSTED_SUITES_RLLVM": str(tmp_path / "rllvm"),
        "HOSTED_SUITES_CLANG": str(tmp_path / "clang"),
        "HOSTED_SUITES_LOG": str(log),
    }
    subprocess.run([TOOLS / "hosted_clang.sh", *argv], env=env, check=True, capture_output=True)
    return (tmp_path / "ran").read_text().splitlines(), log.read_text()


@pytest.mark.parametrize("target", [[LINUX], []])
def test_a_hosted_optimized_module_goes_to_rllvm_without_the_section_flags(tmp_path, target):
    argv = ["-c", *target, "-O2", "-fPIC", "-ffunction-sections", "-fdata-sections", "a.ll", "-o", "a.o"]
    want = " ".join(["rllvm", "-c", *target, "-O2", "-fPIC", "a.ll", "-o", "a.o"])
    assert run_shim(tmp_path, argv) == ([want], "built a.ll\n")


@pytest.mark.parametrize(
    "argv",
    [
        ["-c", LINUX, "a.ll", "-o", "a.o"],
        ["-c", "--target=x86_64-unknown-none-elf", "-O2", "a.ll", "-o", "a.o"],
        ["-c", LINUX, "-O2", "a.c", "-o", "a.o"],
        [LINUX, "-O2", "a.ll", "-o", "a.out"],
        ["--version"],
    ],
)
def test_any_other_command_stays_on_clang(tmp_path, argv):
    assert run_shim(tmp_path, argv) == ([" ".join(["clang", *argv])], "")


def test_a_module_rllvm_refuses_is_logged_and_built_by_clang(tmp_path):
    ran, log = run_shim(tmp_path, ["-c", "-O2", "a b.ll", "-fdata-sections"], rllvm_status=2)
    assert ran == ["rllvm -c -O2 a b.ll", "clang -c -O2 a b.ll -fdata-sections"]
    assert log.startswith("refused a b.ll: no can do")


def test_a_run_fails_on_a_failed_suite_a_refusal_or_no_module_at_all():
    assert verdict(0, ["built a.ll", "built b.ll"])[0] == 0
    assert verdict(1, ["built a.ll"])[0] == 1
    assert verdict(0, ["built a.ll", "refused b.ll: a vector"]) == (
        1,
        "refused b.ll: a vector\nhosted suites on rllvm: 1 modules built, 1 refused, rz test exit 0: FAILED",
    )
    assert verdict(0, [])[0] == 1


def test_the_handoff_is_found_where_the_toolchain_job_left_it(tmp_path):
    assert handoff_dir({}) is None
    assert handoff_dir({"RUNNER_TEMP": str(tmp_path)}) is None
    left = tmp_path / "rz-toolchain-handoff"
    left.mkdir()
    assert handoff_dir({"RUNNER_TEMP": str(tmp_path)}) == left
    assert handoff_dir({"RUNNER_TEMP": str(tmp_path), "RZ_TOOLCHAIN_HANDOFF": "/named"}) == Path("/named")
