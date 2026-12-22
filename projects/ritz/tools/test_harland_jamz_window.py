"""jamz-window's checks in the prismd boot suite.

projects/harland/tools/suite_drivers.py types Ctrl+D and Escape at the
window over QMP and reads its accessibility tree back off serial;
projects/jamz/tools/jamz_window.py judges the tree. These pin the
judgement on trees shaped as iris prints them.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_jamz_window.py -q
"""

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DRIVER = REPO / "projects" / "jamz" / "tools" / "jamz_window.py"


def _driver():
    spec = importlib.util.spec_from_file_location("jamz_window", DRIVER)
    mod = importlib.util.module_from_spec(spec)
    # Its dataclass looks its module up by name.
    sys.modules["jamz_window"] = mod
    spec.loader.exec_module(mod)
    return mod


jw = _driver()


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
