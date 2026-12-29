"""An xdist worker's share of the module compiles one build may run at once.

`build.py build` compiles a package's modules RITZ_BUILD_JOBS at a time, or
the CPU count when it is unset (build_pipeline.module_jobs). Tests that
build a package under N xdist workers would then start N times the CPU
count of compilers between them, enough to run a 10 GiB room out of memory.
So a worker with no exported value takes its share: the CPU count divided
by the worker count, at least one. An exported value always wins.
"""

from collections.abc import MutableMapping

# build_pipeline.BUILD_JOBS_ENV: the conftest runs before that module is
# importable from here.
BUILD_JOBS_ENV = "RITZ_BUILD_JOBS"
WORKER_ENV = "PYTEST_XDIST_WORKER"
WORKER_COUNT_ENV = "PYTEST_XDIST_WORKER_COUNT"


def apply_worker_default(env: MutableMapping[str, str], cpus: int) -> None:
    """Set `env`'s RITZ_BUILD_JOBS to this worker's share of `cpus`, when
    `env` is an xdist worker's and names no value of its own."""
    if env.get(BUILD_JOBS_ENV) or WORKER_ENV not in env:
        return
    try:
        workers = int(env.get(WORKER_COUNT_ENV, "1"))
    except ValueError:
        workers = 1
    env[BUILD_JOBS_ENV] = str(max(1, cpus // max(1, workers)))
