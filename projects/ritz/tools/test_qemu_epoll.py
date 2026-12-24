"""Every boot test's QEMU runs its main loop on epoll, not io_uring.

QEMU 10.2's io_uring main loop loses the completion of a block request that
a vCPU starts from an MMIO write; under KVM nothing else wakes the loop, so
OVMF times out on the USB or AHCI ESP and reports the boot disk Not Found.
`projects/harland/tools/qemu_epoll.sh` puts a `qemu-system-x86_64` shim
first on PATH that refuses io_uring_setup (QEMU then falls back to epoll)
and execs the real QEMU. These tests hold the shim to that and every QEMU
launcher to sourcing it.

The shim also logs each guest's start and end to $RZ_QEMU_LOG
(tools/qemu_log.py reads it); the tests here pin that log.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qemu_log  # noqa: E402

PROJECTS = HERE.parents[1]
TOOLS = PROJECTS / "harland" / "tools"
QEMU_EPOLL_SH = TOOLS / "qemu_epoll.sh"
SHIM_DIR = TOOLS / "qemu_epoll"
ENOSYS = 38
BASH = shutil.which("bash") or "/bin/bash"

# A stand-in QEMU: prints its argv and what io_uring_setup returned, exits 7.
FAKE_QEMU = """#!/usr/bin/env python3
import ctypes, sys
libc = ctypes.CDLL(None, use_errno=True)
rc = libc.syscall(425, 8, None)
print("argv=" + "|".join(sys.argv[1:]))
print("io_uring_setup=%d errno=%d" % (rc, ctypes.get_errno()))
sys.exit(7)
"""


def _fake_qemu_dir(tmp_path: Path) -> Path:
    d = tmp_path / "bin"
    d.mkdir()
    q = d / "qemu-system-x86_64"
    q.write_text(FAKE_QEMU)
    q.chmod(0o755)
    return d


def _bash(script: str, path: str) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                          env={**os.environ, "PATH": path}, timeout=60)


def _system_path() -> str:
    return os.pathsep.join(p for p in ("/usr/local/bin", "/usr/bin", "/bin")
                           if Path(p).is_dir())


@pytest.mark.integration
def test_qemu_runs_with_io_uring_setup_refused_and_its_args_and_status(tmp_path):
    fake = _fake_qemu_dir(tmp_path)
    r = _bash(f'. "{QEMU_EPOLL_SH}"; qemu-system-x86_64 -name "a b" -S',
              f"{fake}{os.pathsep}{_system_path()}")
    assert r.returncode == 7, r.stderr
    assert "argv=-name|a b|-S" in r.stdout
    assert f"io_uring_setup=-1 errno={ENOSYS}" in r.stdout, r.stdout + r.stderr


@pytest.mark.integration
def test_without_a_qemu_on_path_nothing_changes(tmp_path):
    r = _bash(f'. "{QEMU_EPOLL_SH}"; command -v qemu-system-x86_64 || echo none; echo "$PATH"',
              str(tmp_path))
    assert r.stdout.splitlines() == ["none", str(tmp_path)], r.stdout + r.stderr


@pytest.mark.integration
def test_sourcing_twice_puts_the_shim_on_path_once(tmp_path):
    fake = _fake_qemu_dir(tmp_path)
    r = _bash(f'. "{QEMU_EPOLL_SH}"; . "{QEMU_EPOLL_SH}"; echo "$PATH"; qemu-system-x86_64',
              f"{fake}{os.pathsep}{_system_path()}")
    entries = r.stdout.splitlines()[0].split(os.pathsep)
    assert entries.count(str(SHIM_DIR)) == 1 and entries[0] == str(SHIM_DIR), entries
    assert r.returncode == 7, r.stderr


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("qemu-system-x86_64") is None, reason="no QEMU")
def test_real_qemu_main_loop_has_no_io_uring():
    p = subprocess.Popen(
        [BASH, "-c", f'. "{QEMU_EPOLL_SH}"; exec qemu-system-x86_64 -machine none '
                       "-nodefaults -display none -monitor none -S"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        fds: list[str] = []
        deadline = time.monotonic() + 30
        # The pid becomes QEMU's at exec; QEMU's eventfds say its loop is up.
        while time.monotonic() < deadline and p.poll() is None:
            try:
                fds = [os.readlink(f) for f in Path(f"/proc/{p.pid}/fd").iterdir()]
            except OSError:
                fds = []
            if any("eventfd" in f for f in fds):
                time.sleep(0.5)
                fds = [os.readlink(f) for f in Path(f"/proc/{p.pid}/fd").iterdir()]
                break
            time.sleep(0.1)
        assert any("eventfd" in f for f in fds), f"QEMU did not start: {fds}"
        assert not [f for f in fds if "io_uring" in f], fds
    finally:
        p.kill()
        p.wait()


# A stand-in guest: runs for the seconds its -m names, then exits 7.
FAKE_GUEST = """#!/usr/bin/env python3
import sys, time
time.sleep(float(sys.argv[sys.argv.index("-m") + 1]) if "-m" in sys.argv else 0)
sys.exit(7)
"""


@pytest.fixture
def guests(tmp_path):
    """(run, read): `run` starts a bash script with the shim before a fake
    QEMU on PATH, logging as the step `[j] Boot x`; `read` waits until every
    guest in the log has its end and returns them."""
    fake = _fake_qemu_dir(tmp_path)
    (fake / "qemu-system-x86_64").write_text(FAKE_GUEST)
    log = tmp_path / "qemu.tsv"
    env = {**os.environ, "PATH": f"{fake}{os.pathsep}{_system_path()}",
           qemu_log.LOG_ENV: str(log), qemu_log.STEP_ENV: "[j] Boot x"}

    def run(script: str) -> subprocess.CompletedProcess:
        return subprocess.run([BASH, "-c", f'. "{QEMU_EPOLL_SH}"; {script}'],
                              capture_output=True, text=True, env=env, timeout=60)

    def read() -> list[qemu_log.Guest]:
        deadline = time.monotonic() + 20
        while True:
            found = qemu_log.read(log)
            if all(g.end is not None for g in found) or time.monotonic() > deadline:
                return found
            time.sleep(0.02)

    return run, read


@pytest.mark.integration
def test_the_log_counts_each_guest_and_its_seconds(guests):
    run, read = guests
    r = run("qemu-system-x86_64 -m 0.6 & qemu-system-x86_64 -m 0.2; echo $?; wait $!; echo $?")
    assert r.stdout.split() == ["7", "7"], r.stderr
    found = sorted(read(), key=lambda g: g.end - g.start)
    assert [g.step for g in found] == ["[j] Boot x"] * 2
    assert 0.2 <= found[0].end - found[0].start < 0.6 <= found[1].end - found[1].start < 10


@pytest.mark.integration
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_killed_guest_ends_when_it_is_killed(guests, sig):
    run, read = guests
    # The signal goes to the guest itself, and the script sees its status.
    r = run(f"qemu-system-x86_64 -m 50 & sleep 1; kill -{int(sig)} $!; wait $!; echo $?")
    assert r.stdout.split() == [str(128 + sig)], r.stderr
    (guest,) = read()
    assert guest.end is not None and guest.end - guest.start < 20


@pytest.mark.integration
def test_a_guest_killed_with_its_process_group_still_logs_its_end(guests):
    run, read = guests
    # How a step that ran out of time ends; -m makes the guest its own group.
    r = run("set -m; qemu-system-x86_64 -m 50 & sleep 1; kill -9 -- -$!; wait $!; echo $?")
    assert r.stdout.split() == ["137"], r.stderr
    (guest,) = read()
    assert guest.end is not None and guest.end - guest.start < 20


@pytest.mark.integration
def test_probes_are_not_guests(guests):
    run, read = guests
    for args in ("-accel kvm -machine none -display none", "-M none,accel=kvm",
                 "-device help", "-device virtio-net,help", "--version"):
        assert run(f"qemu-system-x86_64 {args}").returncode == 7
    assert read() == []
    assert run("qemu-system-x86_64 -machine q35").returncode == 7
    assert len(read()) == 1


@pytest.mark.integration
def test_a_log_that_cannot_be_written_does_not_stop_the_guest(guests, tmp_path):
    run, _ = guests
    r = run(f"export {qemu_log.LOG_ENV}={tmp_path}/no/such/log; qemu-system-x86_64")
    assert r.returncode == 7
    assert "not counted" in r.stderr


def test_the_rootless_container_keeps_the_log():
    """The two boots whose QEMU runs in a runc container start it with an
    environment queue_bundle.py lists by name."""
    text = (PROJECTS / "rperf" / "tools" / "queue_bundle.py").read_text()
    kept = re.search(r"for key in \(([^)]*)\)", text).group(1)
    assert f'"{qemu_log.LOG_ENV}"' in kept and f'"{qemu_log.STEP_ENV}"' in kept


# A line that starts QEMU: names the binary, and is not a comment, an echo
# or a `command -v` check.
LAUNCH = re.compile(r"^(?!\s*#)(?!\s*echo\b)(?!.*command -v).*\bqemu-system-x86_64\b", re.M)
SOURCES_EPOLL = re.compile(r"^\s*\.\s+\S*/(accel|qemu_epoll)\.sh\"?\s*$", re.M)


def test_every_qemu_launcher_sources_qemu_epoll():
    assert re.search(r'^\.\s+"\$\(dirname "\$\{BASH_SOURCE\[0\]\}"\)/qemu_epoll\.sh"\s*$',
                     (TOOLS / "accel.sh").read_text(), re.M), \
        "accel.sh does not source qemu_epoll.sh beside it"
    offenders = []
    for p in sorted(PROJECTS.glob("*/**/*.sh")):
        if "/build/" in str(p) or p.parent == SHIM_DIR or p.name == "accel.sh":
            continue
        text = p.read_text(errors="replace")
        if LAUNCH.search(text) and not SOURCES_EPOLL.search(text):
            offenders.append(str(p.relative_to(PROJECTS)))
    assert not offenders, "QEMU launchers that do not source accel.sh or qemu_epoll.sh:\n" \
        + "\n".join(offenders)
