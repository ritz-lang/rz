"""A console session whose QEMU dies says so, in QEMU's words.

The sessions of projects/harland/tools play a guest over a socket. When QEMU
itself stops (an assertion, a signal) the socket closes as it does for a guest
that hangs up, so each session must name QEMU's exit and repeat its stderr.

QEMU here is a stub that connects COM1, prints the loader's banner and dies.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects/harland/tools"
sys.path[:0] = [str(TOOLS), str(Path(__file__).resolve().parent)]

from case_table import assert_rows  # noqa: E402
from shell_session import end_qemu  # noqa: E402

BANNER = "Harland UEFI Bootloader"
LAST_WORDS = "stub-qemu: block/vvfat.c: Assertion `size > offset' failed."

STUB = f"""#!{sys.executable}
import os, resource, signal, socket, sys
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
chardev = next(a for a in sys.argv if a.startswith("socket,id=con,path="))
con = socket.socket(socket.AF_UNIX)
con.connect(chardev.split("path=", 1)[1])
con.sendall(b"{BANNER}\\r\\n")
if os.environ["STUB_END"] == "abort":
    sys.stderr.write({LAST_WORDS!r} + "\\n")
    sys.stderr.flush()
    os.kill(os.getpid(), signal.SIGABRT)
con.shutdown(socket.SHUT_WR)
signal.pause()
"""

SESSIONS = {
    "shell": lambda d: ["shell_session.py", f"{d}/log", "20"],
    "scrub": lambda d: ["scrub_session.py", "write", f"{d}/log", "20"],
    "powercut": lambda d: ["powercut_session.py", "cut:100", f"{d}/state", f"{d}/log", "20"],
    "intent_log": lambda d: ["intent_log_session.py", "final:0", f"{d}/log", "20", f"{d}/result"],
}


def _play(name: str, work: Path, end: str) -> str:
    """What session `name` prints when its QEMU ends as `end` says."""
    work.mkdir()
    stub = work / "qemu"
    stub.write_text(STUB)
    stub.chmod(0o755)
    (work / "state").write_text("0\n")
    script, *args = SESSIONS[name](work)
    r = subprocess.run([sys.executable, str(TOOLS / script), *args, "--", str(stub)],
                       capture_output=True, text=True, timeout=60,
                       env={**os.environ, "STUB_END": end})
    assert r.returncode == 1, r.stdout + r.stderr
    return r.stdout


@pytest.mark.integration
def test_a_session_names_qemus_own_death_and_no_other_end(tmp_path, capsys):
    def dies(name):
        out = _play(name, tmp_path / name, "abort")
        assert "FAIL: QEMU itself stopped (SIGABRT)" in out, out
        assert LAST_WORDS in out, out

    def hangs_up():
        out = _play("scrub", tmp_path / "hang-up", "hang-up")
        assert "no rzsh prompt" in out and "QEMU itself" not in out, out

    def power_cut():
        proc = subprocess.Popen(["sleep", "60"], stderr=subprocess.PIPE)
        proc.kill()
        end_qemu(proc)
        out = capsys.readouterr().out
        assert out == "", out

    assert_rows(dies, [(name, (name,)) for name in SESSIONS])
    assert_rows(hangs_up, [("a guest that hangs up", ())])
    assert_rows(power_cut, [("a cut the session made", ())])
