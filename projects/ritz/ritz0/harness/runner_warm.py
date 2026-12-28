"""Warm ritzunit's runner objects for a pytest session (conftest item 17).

Every test binary links ritzunit's closure, compiled into the session's CAS
(conftest item 3: a private store per session).  The first build pays for it
cold, ~86 CPU-s under ritz0 and ~26 under each ritz1, and a cost meter bills
that to whichever test file got there first (AGAST #7501).

The xdist controller starts one warmer per compiler before any worker runs a
test (`start`).  Each holds an exclusive flock on `lock_path(compiler)` until
it exits; `install` makes a worker's `test_runner.build_runner_objects` take
that lock shared first (`wait_for`), so a test that needs the runner waits,
without spending CPU, and then finds every object in the store.  With no
warmer the lock is free and the wait is nothing.

This lives here, not in test_runner.py: ritz0/harness/ is outside the
compiler's codegen hash, so the protocol can change without invalidating a
cached artifact.

    python3 runner_warm.py COMPILER     the warmer itself
"""

from __future__ import annotations

import fcntl
import functools
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# The directory holding each compiler's lock.  The controller sets it before
# xdist starts a worker (conftest.pytest_configure), so every worker, and any
# nested session, inherits it.
WARM_DIR_ENV = "RITZ_RUNNER_WARM_DIR"

RITZ0_DIR = Path(__file__).resolve().parents[1]


def lock_path(compiler: str) -> Path | None:
    """The lock `compiler`'s warmer holds, or None outside a warmed session."""
    d = os.environ.get(WARM_DIR_ENV)
    return Path(d) / f"{compiler}.lock" if d else None


def wait_for(compiler: str) -> None:
    """Return once no warmer of `compiler`'s runner objects is running."""
    lock = lock_path(compiler)
    if lock is None or not lock.exists():
        return
    with open(lock) as f:
        fcntl.flock(f, fcntl.LOCK_SH)


def install(test_runner=None) -> None:
    """Make `test_runner.build_runner_objects` wait for its compiler's warmer.

    An xdist worker's conftest calls this; only a worker imports the module."""
    if test_runner is None:
        import test_runner
    build = test_runner.build_runner_objects
    if getattr(build, "waits_for_warmer", False):
        return

    @functools.wraps(build)
    def build_runner_objects(tmpdir, ll_cache, test_modules=(), compiler="ritz0",
                             *args, **kwargs):
        wait_for(compiler)
        return build(tmpdir, ll_cache, test_modules, compiler, *args, **kwargs)

    build_runner_objects.waits_for_warmer = True
    test_runner.build_runner_objects = build_runner_objects


def start(compiler: str, cmd: list[str] | None = None,
          stdin=subprocess.DEVNULL) -> subprocess.Popen:
    """Start `compiler`'s warmer, its lock already held when this returns.

    The lock is taken here and the open file handed to the child, so it is
    held from before any worker can ask for it until the child exits.  The
    child leads its own process group, for `stop`."""
    lock = lock_path(compiler)
    if lock is None:
        raise RuntimeError(f"{WARM_DIR_ENV} is not set")
    cmd = cmd or [sys.executable, str(Path(__file__).resolve()), compiler]
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return subprocess.Popen(cmd, cwd=RITZ0_DIR, pass_fds=(fd,), stdin=stdin,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    finally:
        os.close(fd)


def stop(proc: subprocess.Popen) -> None:
    """End a warmer the session no longer needs, its compiles with it."""
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, 15)
        except ProcessLookupError:
            pass
    proc.wait()


def main(argv: list[str]) -> int:
    """Compile `argv[1]`'s runner objects into the session's store.

    The outcome is not reported: a test that builds the runner compiles
    whatever this left out and reports any error as its own."""
    compiler = argv[1]
    sys.path[:0] = [str(RITZ0_DIR), str(RITZ0_DIR / "harness")]
    os.environ.setdefault("RITZ_PATH", str(RITZ0_DIR.parent))
    import test_runner
    with tempfile.TemporaryDirectory(prefix=f"ritz-runner-warm-{compiler}-") as d:
        test_runner.build_runner_objects(d, {}, compiler=compiler)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
