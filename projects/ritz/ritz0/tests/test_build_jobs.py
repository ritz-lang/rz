"""build_jobs: an xdist worker's share of the module compiles a build may run
at once (RITZ_BUILD_JOBS), so N workers each running `build.py build` do not
start N times the CPU count of compilers."""

import pytest

import build_jobs


@pytest.mark.unit
def test_a_worker_without_an_export_gets_its_share_of_the_cpus():
    env = {"PYTEST_XDIST_WORKER": "gw1", "PYTEST_XDIST_WORKER_COUNT": "4"}
    build_jobs.apply_worker_default(env, cpus=28)
    assert env["RITZ_BUILD_JOBS"] == "7"


@pytest.mark.unit
def test_an_exported_value_wins():
    env = {"PYTEST_XDIST_WORKER": "gw0", "PYTEST_XDIST_WORKER_COUNT": "4", "RITZ_BUILD_JOBS": "2"}
    build_jobs.apply_worker_default(env, cpus=28)
    assert env["RITZ_BUILD_JOBS"] == "2"


@pytest.mark.unit
def test_more_workers_than_cpus_still_gives_one():
    env = {"PYTEST_XDIST_WORKER": "gw0", "PYTEST_XDIST_WORKER_COUNT": "8"}
    build_jobs.apply_worker_default(env, cpus=3)
    assert env["RITZ_BUILD_JOBS"] == "1"


@pytest.mark.unit
def test_a_serial_run_is_left_alone():
    env: dict[str, str] = {}
    build_jobs.apply_worker_default(env, cpus=28)
    assert "RITZ_BUILD_JOBS" not in env
