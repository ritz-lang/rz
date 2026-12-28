"""The adele live boot's MEND turn waits, bounded, for the session.

adele writes its state file once per pass of its room loop, and a pass can
hold a read slice, so the session can reach the file after steven's turn
starts. projects/indium/tools/adele_session.py renders adele_live/script.json's
@WAIT_FOR_SESSION@ into LIVE_WAIT_TRIES `rg -q LIVE_SESSION ... || sleep 1`
tries before the read, and its boot check wants LIVE_WORKING in what was read.

This pins that shape without a build or a boot. How rzsh runs such tries (a
late session is read, a missing one still reads as missing) is tested in
projects/rzsh/test/test_shell.ritz.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

INDIUM_TOOLS = Path(__file__).resolve().parents[2] / "indium" / "tools"


def _adele_session():
    """projects/indium/tools/adele_session.py, loaded by path."""
    spec = importlib.util.spec_from_file_location(
        "indium_adele_session", INDIUM_TOOLS / "adele_session.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
def test_the_live_turn_reads_the_state_after_a_bounded_wait_for_the_session():
    s = _adele_session()
    calls = s.live_script()["MEND"]
    command = next(c["input"]["command"] for c in calls if c["name"] == "Bash")
    try_ = f"rg -q '{s.LIVE_SESSION}' adele.state || sleep 1"

    assert s.LIVE_WAIT_MARK not in command, command
    assert 1 < s.LIVE_WAIT_TRIES <= 30, s.LIVE_WAIT_TRIES
    assert command.count(try_) == s.LIVE_WAIT_TRIES, command
    assert command.endswith("; ".join([try_] * s.LIVE_WAIT_TRIES) + "; cat adele.state"), command

    # The tries and the boot check read the session with the one regex.
    assert s.LIVE_SESSION in s.LIVE_WORKING.pattern
    assert s.LIVE_WORKING.search('{"connected": true, "turn": "working", "session": "1798458741643"}')
    assert not s.LIVE_WORKING.search('{"connected": true, "turn": "working", "session": ""}')

    # The boot hands the stand-in the rendered script, not the marked one.
    boot = (INDIUM_TOOLS / "test_adele_boot.sh").read_text()
    assert 'adele_session.py" live-script >' in boot
    assert '--script "$SCRIPT_DIR/adele_live/script.json"' not in boot
