"""login_session._printed: a slow host disk is not part of a command's output.

The kernel logs `request still pending after 2 s` on the console when the
disk under the guest is slow, then goes on waiting and the request completes.
The line lands in the output of whatever command is running, and the flake
census (AGAST #7656) saw it fail a check that wants a command to print
nothing. A request that never completes says something else, and stays.
"""

from __future__ import annotations

import sys
from pathlib import Path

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
