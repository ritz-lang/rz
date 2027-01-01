"""tools/api_importers.py: who must still build after a package's public API
changed (AGAST #7740).

#7672 added a variant to rld's `pub enum LinkError`; ritz-c matches every
variant, so it stopped building, and the car's smoke never built it.  Each
row is one commit in a small workspace and the packages it must name: a miss
is a break the train finds, an extra is minutes of every room's smoke.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import api_importers
import gate_scope
from case_table import assert_rows

pytestmark = pytest.mark.integration  # each case is a git repository

RLD = """\
pub enum LinkError
    TooLarge(i64)

fn size_of(n: i64) -> i64
    n

pub fn link(n: i64) -> Result<i64, LinkError>
    Ok(size_of(n))

pub fn first<T>(v: T) -> T
    v
"""


def manifest(name: str, *deps: str, sources: str = "src") -> str:
    lines = [f'[package]\nname = "{name}"\nsources = ["{sources}"]\n\n[dependencies]']
    return "\n".join(lines + [f'{d} = {{ path = "../{d}" }}' for d in deps]) + "\n"


WORKSPACE = {
    "rz.toml": ('[workspace]\nmembers = ["projects/**"]\n\n[workspace.exclude]\n'
                '"projects/paused" = "on hold (Aaron): suspended"\n'
                '"projects/buddhafinger" = "ritz1 only"\n'),
    "projects/rld/ritz.toml": manifest("rld"),
    "projects/rld/src/input.ritz": RLD,
    "projects/rld/src/lonely.ritz": "pub fn alone() -> i64\n    1\n",
    # Reads rld itself.
    "projects/ritz-c/ritz.toml": manifest("ritzc", "rld", sources="lib"),
    "projects/ritz-c/lib/harland.ritz": "import rld.input\n\npub fn go() -> i64\n    1\n",
    # Reads rld through ritz-c, by a re-export.
    "projects/ide/ritz.toml": manifest("ide", "ritzc").replace("../ritzc", "../ritz-c"),
    "projects/ide/src/main.ritz": "pub import ritzc.harland { go }\n",
    # Depends on rld, imports nothing of it that changes below.
    "projects/other/ritz.toml": manifest("other", "rld"),
    "projects/other/src/main.ritz": "import rld.lonely\n",
    # A module of its own with the name of rld's.
    "projects/namesake/ritz.toml": manifest("namesake"),
    "projects/namesake/src/input.ritz": "pub fn x() -> i64\n    1\n",
    "projects/namesake/src/main.ritz": "import input\n",
    # Only its tests read rld: its build does not.
    "projects/tester/ritz.toml": manifest("tester", "rld"),
    "projects/tester/test/test_link.ritz": "import rld.input\n",
    # No declared dependency: resolved through projects/.
    "projects/bare/ritz.toml": manifest("bare"),
    "projects/bare/src/main.ritz": "import rld.src.input\n",
    # Excluded from the sweep: one suspended, one with its own gate.
    "projects/paused/ritz.toml": manifest("paused", "rld"),
    "projects/paused/src/main.ritz": "import rld.input\n",
    "projects/buddhafinger/ritz.toml": manifest("buddhafinger", "rld"),
    "projects/buddhafinger/src/main.ritz": "import rld.input\n",
}
READERS = ["bare", "buddhafinger", "ide", "ritz-c"]


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    return subprocess.run(["git", "-C", str(repo), *who, *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo: Path, files: dict[str, str | None]) -> None:
    for name, text in files.items():
        p = repo / name
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "c")


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    repo = tmp_path_factory.mktemp("ws")
    git(repo, "init", "-q")
    commit(repo, WORKSPACE)
    return repo, git(repo, "rev-parse", "HEAD")


INPUT = "projects/rld/src/input.ritz"


def edit(old: str, new: str) -> dict[str, str | None]:
    assert old in RLD
    return {INPUT: RLD.replace(old, new)}


def test_who_must_still_build(workspace, capsys):
    repo, start = workspace

    def check(files, want):
        git(repo, "checkout", "-q", "--detach", start)
        commit(repo, files)
        # The tip is judged, not the work tree: rz's `check` runs elsewhere.
        tip = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "--detach", start)
        assert api_importers.main(["x", "--repo", str(repo), start, tip]) == 0
        assert capsys.readouterr().out.split() == want

    assert_rows(check, [
        ("a new enum variant", (
            edit("TooLarge(i64)", "TooLarge(i64)\n    Assertion(i64)"), READERS)),
        ("a changed signature", (edit("link(n: i64)", "link(n: i32)"), READERS)),
        ("a deleted module", ({INPUT: None}, READERS)),
        ("a module that does not parse", ({INPUT: "pub fn (\n"}, READERS)),
        ("a generic's body, compiled by who uses it", (
            edit("T\n    v", "T\n    let w: T = v\n    w"), READERS)),
        ("a body", (edit("Ok(size_of(n))", "Ok(size_of(n) + 1)"), [])),
        ("comments and moved lines", ({INPUT: "# A note.\n\n" + RLD}, [])),
        ("a module one package reads", (
            {"projects/rld/src/lonely.ritz": "pub fn alone() -> i32\n    1\n"}, ["other"])),
        ("a module no package reads", (
            {"projects/rld/src/fresh.ritz": "pub fn f() -> i64\n    1\n"}, [])),
        ("a test", ({"projects/rld/test/test_a.ritz": "pub fn t() -> i64\n    1\n"}, [])),
        ("where the package's modules are", (
            {"projects/rld/ritz.toml": manifest("rld", sources="lib")},
            ["buddhafinger", "ide", "other", "ritz-c", "tester"])),
        ("a manifest's other tables", (
            {"projects/rld/ritz.toml": manifest("rld") + "\n[indium]\ntier = \"base\"\n"}, [])),
        ("the compiler's tree, which builds every package", (
            {"projects/ritz/ritzlib/io.ritz": "pub fn f() -> i64\n    1\n"}, [])),
        ("a doc", ({"projects/rld/DESIGN.md": "x\n"}, [])),
    ])
    # What can't be told is an error, never an empty list.
    assert api_importers.main(["x", "--repo", str(repo), "nosuchrev", start]) == 1
    assert "nosuchrev" in capsys.readouterr().err


def test_this_tree():
    """On the real tree: #7672's break, and the packages it can name, which
    are `rz build --all`'s and the excluded ones a gate of their own builds."""
    graph = api_importers.Graph.at(gate_scope.REPO_ROOT, "HEAD")
    assert "ritz-c" in graph.readers({INPUT})
    found = set(api_importers.packages_at(gate_scope.REPO_ROOT, "HEAD"))
    swept = {m for m in gate_scope.load_workspace().members if not m.startswith("../")}
    assert found ^ swept == {"buddhafinger"}
