"""CI boots Prism and plays a WAV + FLAC playlist from jamz-window.

projects/jamz/tools/test_jamz_window_boot.sh boots prismd with jamz-window as
its one client; tools/jamz_window.py types Ctrl+D and Escape over QMP and
reads the window's accessibility tree back off serial. These pin main.yml's
wiring beside the terminal player's boot, and the tree check's verdicts on
trees shaped as iris prints them.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_jamz_window_boot.py -q
"""

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
SCRIPT = "projects/jamz/tools/test_jamz_window_boot.sh"
PLAY_SCRIPT = "projects/harland/tools/test_jamz_play_boot.sh"
DRIVER = REPO / "projects" / "jamz" / "tools" / "jamz_window.py"


def _driver():
    spec = importlib.util.spec_from_file_location("jamz_window", DRIVER)
    mod = importlib.util.module_from_spec(spec)
    # Its dataclass looks its module up by name.
    sys.modules["jamz_window"] = mod
    spec.loader.exec_module(mod)
    return mod


jw = _driver()


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _step_index(steps: list[dict], script: str) -> int:
    hits = [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]
    assert len(hits) == 1, f"want exactly one build-all step running {script}, got {hits}"
    return hits[0]


@pytest.mark.unit
def test_the_window_boot_runs_on_the_built_image_beside_the_player_boot():
    steps = _build_all()
    i = _step_index(steps, SCRIPT)
    assert i == _step_index(steps, PLAY_SCRIPT) + 1, "right after the terminal player's boot"
    uploads = [j for j, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > i, "its logs must be uploaded too"
    step = steps[i]
    assert ci_local.is_boot_step(step["name"]), "judged with the other boots"
    assert "continue-on-error" not in step and "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    assert "SKIP_BUILD=1" in step["run"], "the step must consume the OS image, not build it"
    assert "boot-logs" in step["run"]


# A tree as Prism's host prints it two seconds into "one", with a line the
# console put in the middle of it.
PLAYING = """\
jamz: play 0 one
a11y: 11 nodes
group "jamz"
  group ""
    status "0:03"
    text "-0:01"
[hda] a line of the kernel's
    heading "one"
    image "Visualiser"
      group ""
      group "" selected
  slider "Seek"
    group "" selected
    group ""
"""


def _with(text: str, old: str, new: str) -> str:
    assert old in text
    return text.replace(old, new, 1)


@pytest.mark.unit
def test_a_playing_window_passes():
    tree = jw.read_tree(PLAYING)
    assert tree is not None and len(tree.nodes) == 11, "the console's line is no node"
    assert jw.tree_problems(tree, "one") == []


@pytest.mark.unit
@pytest.mark.parametrize("text, title, problem", [
    ("jamz: play 0 one\n", "one", "no accessibility tree on serial: Ctrl+D never reached the window"),
    (_with(PLAYING, "  slider \"Seek\"\n    group \"\" selected\n    group \"\"\n", ""),
     "one", "the tree on serial is cut up: 8 of 11 node lines whole"),
    # Another process's line written into the middle of a node's.
    (_with(PLAYING, '    heading "one"\n', '    headprismd: frame 3 composite 67us regions 11\ning "one"\n'),
     "one", "the tree on serial is cut up: 10 of 11 node lines whole"),
    (PLAYING, "two", "no heading titled 'two'"),
    (_with(PLAYING, '"0:03"', '"0:00"'), "one", "the clock still reads 0:00"),
    (_with(PLAYING, '      group "" selected\n', '      group ""\n'), "one", "no lit visualiser bar"),
    (_with(PLAYING, '    group "" selected\n    group ""\n', '    group ""\n    group ""\n'),
     "one", "no lit seek segment"),
])
def test_a_window_that_does_not_show_it_fails_naming_what(text, title, problem):
    assert problem in jw.tree_problems(jw.read_tree(text), title)


@pytest.mark.unit
def test_a_lit_node_outside_the_seek_bar_does_not_light_it():
    # The volume bar's segments are lit at unity; they sit after the seek
    # bar, at its depth, not under it.
    text = _with(PLAYING, '  slider "Seek"\n    group "" selected\n    group ""\n',
                 '  slider "Seek"\n    group ""\n  slider "Volume"\n    group "" selected\n')
    text = _with(text, "a11y: 11 nodes", "a11y: 12 nodes")
    assert "no lit seek segment" in jw.tree_problems(jw.read_tree(text), "one")


@pytest.mark.unit
def test_the_last_tree_printed_is_the_one_read():
    stale = _with(PLAYING, '"0:03"', '"0:00"')
    assert jw.tree_problems(jw.read_tree(stale + PLAYING), "one") == []
