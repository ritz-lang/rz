"""harland's boot tests start the DNS fixture through `tools/dns_fixture.sh`.

`fixture_start LOG [ADDRESS]` runs the fixture on port 0, so the fixture
takes its own port and nothing can take it between choosing and binding it,
and waits for its listening line for as long as the boot cap: a loaded host
can be slow to start a process. It returns the port the line names, or
fails saying how: the fixture's exit status, or that it stayed silent.

These run `fixture_start` against a stub fixture, a shell script that does
what the test needs, and hold every boot script that starts the fixture to
the helper.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"
HELPER = TOOLS / "dns_fixture.sh"

LISTENING = "fixture: listening on 127.0.0.1:41234, answering 192.0.2.1"


def _start(tmp_path: Path, stub_body: str, *args: str,
           cap: str = "10") -> subprocess.CompletedProcess[str]:
    """Run fixture_start with FIXTURE a stub whose body is `stub_body`; the
    stub records its argv in argv.txt. Prints rc, pid and port at the end."""
    stub = tmp_path / "fixture"
    stub.write_text(f'#!/bin/bash\necho "$@" > "{tmp_path}/argv.txt"\n{stub_body}\n')
    stub.chmod(0o755)
    quoted = " ".join(f'"{a}"' for a in args)
    script = (
        f'. "{HELPER}"\n'
        f'FIXTURE="{stub}"\n'
        f'fixture_start "{tmp_path}/fixture.log" {quoted}\n'
        'rc=$?\n'
        'echo "rc=$rc pid=$FIXTURE_PID port=$FIXTURE_PORT"\n'
        '[ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null\n'
        'exit 0\n'
    )
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          timeout=60, env={"PATH": "/usr/bin:/bin", "TIMEOUT": cap})


# Each case: the stub's body, fixture_start's ADDRESS, the cap, and what the
# run prints.
CASES = [
    ("ready", f'echo "{LISTENING}"\nexec sleep 30', ("192.0.2.1",), "10",
     ["rc=0", "port=41234"]),
    ("ready after five seconds", f'sleep 5.5\necho "{LISTENING}"\nexec sleep 30', (), "15",
     ["rc=0", "port=41234"]),
    ("dies", 'echo "fixture: cannot bind UDP 127.0.0.1:0: boom" >&2\nexit 7', (), "10",
     ["rc=1", "exited with status 7", "cannot bind UDP 127.0.0.1:0: boom"]),
    ("silent", "exec sleep 30", (), "1", ["rc=1", "did not listen within 1s"]),
    ("no port", 'echo "fixture: listening on 127.0.0.1:, answering x"\nexit 0', (), "2",
     ["rc=1"]),
]


@pytest.mark.integration
def test_fixture_start_reads_the_port_waits_to_the_cap_and_says_why_it_failed(tmp_path):
    for name, body, args, cap, wants in CASES:
        work = tmp_path / name.replace(" ", "-")
        work.mkdir()
        began = time.monotonic()
        r = _start(work, body, *args, cap=cap)
        for want in wants:
            assert want in r.stdout, (name, want, r.stdout)
        assert time.monotonic() - began < int(cap) + 10, (name, "stopped at the cap")
    argv = (tmp_path / "ready" / "argv.txt").read_text().split()
    assert argv == ["0", "192.0.2.1"], "the fixture runs on port 0 with the address"


def test_boot_scripts_start_the_fixture_through_the_helper():
    offenders = []
    for p in sorted(TOOLS.glob("test_*boot*.sh")):
        text = p.read_text()
        if "dns/build/debug/fixture" not in text:
            continue
        if '. "$SCRIPT_DIR/dns_fixture.sh"' not in text or "fixture_start " not in text:
            offenders.append(f"{p.name}: does not start the fixture with fixture_start")
        if re.search(r'^\s*"\$FIXTURE"', text, re.M):
            offenders.append(f'{p.name}: launches "$FIXTURE" itself')
    assert not offenders, "\n".join(offenders)
