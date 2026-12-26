"""The laptop stick's scenario (`prism_session.py watch --laptop`), which
harland's tools/test_laptop_prism_boot.sh runs on the Acer machine: the
watcher takes the flag, and the scenario's terminal check is one that
`echo hi` passes and an empty prompt does not."""

import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import prism_session  # noqa: E402


def test_watch_takes_the_laptop_scenario():
    r = subprocess.run([sys.executable, str(TOOLS / "prism_session.py"), "watch", "--help"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "--laptop" in r.stdout


def test_the_laptop_echo_is_done_only_once_hi_and_a_prompt_show():
    typed = ["~> echo hi"]
    assert not (prism_session.echo_done(typed) and prism_session.lines_end_at_prompt(typed))
    done = ["~> echo hi", "hi", "~>"]
    assert prism_session.echo_done(done) and prism_session.lines_end_at_prompt(done)
    after_cd = ["~> cd /", "/> echo hi", "hi", "/>"]
    assert prism_session.echo_done(after_cd) and prism_session.lines_end_at_prompt(after_cd)
