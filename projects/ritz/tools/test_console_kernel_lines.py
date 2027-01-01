"""Kernel lines on a console the services and the shell share.

login_session._printed: a slow host disk is not part of a command's output.

The kernel logs `request still pending after 2 s` on the console when the
disk under the guest is slow, then goes on waiting and the request completes.
The line lands in the output of whatever command is running, and the flake
census (AGAST #7656) saw it fail a check that wants a command to print
nothing. A request that never completes says something else, and stays.

test_netd_edit_swap_boot.sh's service_count: a kernel line can also land inside
a service's line, which is then still that one line.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import login_session  # noqa: E402

ECHOED = b"linux --root sh -c ': > /etc/roots; : > ~/roots'\n"
# As a gate host's guest printed it, once the caller has taken the OSC marks out.
SLOW = b"[   13.693261] [virtio-blk] device 2: request still pending after 2 s\n"


def test_a_slow_disk_note_is_not_the_commands_output():
    lost = b"[   43.693261] [virtio-blk] device 2: request timed out\n"
    said = b"grep: request still pending after 2 s\n"
    for printed, want, why in (
            (SLOW, [], "a command that prints nothing"),
            (b"one\n" + SLOW + b"two\n", ["one", "two"], "its own lines stay around the note"),
            (lost, [lost.decode().strip()], "every other kernel line stays"),
            (said, [said.decode().strip()], "a command that prints those words keeps them")):
        assert login_session._printed(ECHOED + printed + b"~> ") == want, why


@pytest.mark.integration
def test_a_service_line_a_kernel_line_split_is_still_counted(tmp_path):
    script = (REPO / "projects/harland/tools/test_netd_edit_swap_boot.sh").read_text()
    helpers = "\n".join(re.findall(r"^(?:service_)?count\(\) \{.*?\}$", script, re.M | re.S))
    log = tmp_path / "serial.log"
    # The census's failed run, where init's netd was told to go as svcd wrote
    log.write_text("[svcd] serving svcd.admin\r\n"
                   "[svcd] started n[    4.582461] [device] nic: owner pid 2 told to exit for pid 4\r\n"
                   "etd pid 4 job 3 from /bin/netd\r\n"
                   "[    4.630621] [quiesce] pid 2 status 0\r\n"
                   "~> [    5.000001] [fault] pid 9\r\n")

    def counted(call):
        return subprocess.run(["bash", "-c", f"LOG={log}\n{helpers}\n{call}"],
                              capture_output=True, text=True).stdout.strip()

    assert counted(r"service_count '\[svcd\] started netd pid'") == "1"
    assert counted(r"service_count '^\[svcd\] serving svcd.admin$'") == "1"
    assert counted(r"count '\[fault\]'") == "1", "the kernel's own lines are counted as they came"
