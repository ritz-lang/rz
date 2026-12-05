"""tools/compiler_closure.py: did a change reach ritz1's build closure? (AGAST #5903)

The gate skips the compiler steps, a room's smoke plans `pkg:` rather than
`parity:`, and the train puts a car in a non-compiler train, all on this
one verdict.  Misjudging a compiler change as unchanged is the failure
mode, so every doubt says "changed".

Each test builds a throwaway repo shaped like this one: ritz1 imports
ritzlib.io, which imports ritzlib.sys; ritzlib.net is a module ritz1 never
imports; ritz0's entry point imports cas.py beside it.  The path matrices
are table rows judged one commit at a time, each against its parent
(docs/TESTING.md: one test per rule, not per row).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compiler_closure

pytestmark = pytest.mark.integration  # every test starts a process (AGAST #4092)

RITZ = "projects/ritz"
TREE = {
    f"{RITZ}/ritz0/ritz0.py": "import cas\n",
    f"{RITZ}/ritz0/tests/test_parse.py": "def test_x():\n    pass\n",
    f"{RITZ}/cas.py": "x = 1\n",
    f"{RITZ}/build_cli.py": "x = 1\n",
    f"{RITZ}/Makefile": "matrix-full:\n",
    f"{RITZ}/ritz1/src/main.ritz": "import ritzlib.io\n\nfn main() -> i32\n    0\n",
    f"{RITZ}/ritz1/Makefile": "all:\n",
    f"{RITZ}/ritz1/test/test_lexer.ritz": "fn t() -> i32\n    0\n",
    f"{RITZ}/ritzlib/io.ritz": "import ritzlib.sys\n",
    f"{RITZ}/ritzlib/sys.ritz": "fn f() -> i32\n    0\n",
    f"{RITZ}/ritzlib/net.ritz": "fn g() -> i32\n    0\n",
    f"{RITZ}/runtime/start.ll": "; start\n",
    f"{RITZ}/grammars/ritz1.grammar": "x\n",
    f"{RITZ}/test/t1/main.ritz": "fn main() -> i32\n    0\n",
    f"{RITZ}/examples/e1/main.ritz": "fn main() -> i32\n    0\n",
    f"{RITZ}/scripts/regression.sh": "#!/bin/sh\n",
    f"{RITZ}/tools/some_tool.py": "x = 1\n",
    f"{RITZ}/docs/ROADMAP.md": "# roadmap\n",
    "projects/prism/src/main.ritz": "import ritzlib.net\n",
    "docs/guide.md": "# guide\n",
}

# (path, new text or None to delete): edits that leave the closure alone.
OUTSIDE = [
    (f"{RITZ}/ritzlib/net.ritz", "edited\n"),          # ritzlib, not ritz1's imports
    (f"{RITZ}/ritzlib/new_module.ritz", "edited\n"),   # a new module nothing imports
    (f"{RITZ}/tools/some_tool.py", "edited\n"),
    (f"{RITZ}/docs/ROADMAP.md", "edited\n"),
    ("projects/prism/src/main.ritz", "edited\n"),
    ("docs/guide.md", "edited\n"),
]

# Edits that move it: a compiler source, a ritzlib module ritz1 imports,
# the build system, the corpus.
INSIDE = [
    (f"{RITZ}/ritz1/src/main.ritz", "import ritzlib.io\n"),
    (f"{RITZ}/ritz1/Makefile", "edited\n"),
    (f"{RITZ}/ritz1/test/test_lexer.ritz", "edited\n"),
    (f"{RITZ}/ritzlib/io.ritz", "import ritzlib.sys\n# edited\n"),  # imported by ritz1
    (f"{RITZ}/ritzlib/sys.ritz", "edited\n"),                       # imported transitively
    (f"{RITZ}/ritz0/ritz0.py", "import cas\n# edited\n"),
    (f"{RITZ}/ritz0/tests/test_parse.py", None),                    # deleted
    (f"{RITZ}/cas.py", "edited\n"),            # outside ritz0/, imported by it
    (f"{RITZ}/build_cli.py", "edited\n"),      # the build system the suite drives
    (f"{RITZ}/Makefile", "edited\n"),          # the compiler gate's targets
    (f"{RITZ}/runtime/start.ll", "edited\n"),
    (f"{RITZ}/grammars/ritz1.grammar", "edited\n"),
    (f"{RITZ}/test/t1/main.ritz", "edited\n"),       # the matrix corpus
    (f"{RITZ}/examples/e1/main.ritz", "edited\n"),   # the differential corpus
    (f"{RITZ}/scripts/regression.sh", "edited\n"),
]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def new_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@t")
    git(path, "config", "user.name", "t")
    return path


@pytest.fixture
def repo(tmp_path: Path):
    """A committed tree; returns (repo, base sha)."""
    r = new_repo(tmp_path / "repo")
    return r, change(r, *TREE.items())


def change(r: Path, *edits: tuple[str, str | None]) -> str:
    """Commit (path, new text | None to delete) edits; return the commit."""
    for rel, text in edits:
        p = r / rel
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    git(r, "add", "-A")
    git(r, "commit", "-qm", "change")
    return git(r, "rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _no_force(monkeypatch):
    monkeypatch.delenv(compiler_closure.FORCE_ENV, raising=False)


def test_a_change_outside_the_closure_leaves_it_unchanged(repo):
    r, _ = repo
    for path, text in OUTSIDE:
        tip = change(r, (path, text))
        d = compiler_closure.decide(r, f"{tip}^")
        assert not d.changed, (path, d.lines)
        assert d.lines[0].startswith("compiler closure unchanged: "), path


def test_the_unchanged_line_prints_both_matching_keys(repo):
    r, base = repo
    tip = change(r, ("projects/prism/src/main.ritz", "edited\n"))
    line = compiler_closure.decide(r, base).lines[0]
    m = re.fullmatch(r"compiler closure unchanged: ([0-9a-f]{16}) at ([0-9a-f]{12}), "
                     r"([0-9a-f]{16}) at base ([0-9a-f]{12}) \((\d+) files\)", line)
    assert m, line
    assert m[1] == m[3]
    assert (m[2], m[4]) == (tip[:12], base[:12])


def test_a_change_in_the_closure_changes_it(repo):
    r, _ = repo
    for path, text in INSIDE:
        tip = change(r, (path, text))
        d = compiler_closure.decide(r, f"{tip}^")
        assert d.changed, (path, d.lines)
        assert f"  in the closure: {path}" in d.lines, (path, d.lines)


def test_an_import_that_pulls_a_module_into_ritz1_changes_it(repo):
    r, base = repo
    change(r, (f"{RITZ}/ritzlib/sys.ritz", "import ritzlib.net\n"))
    assert f"{RITZ}/ritzlib/net.ritz" in compiler_closure.closure_key(r, "HEAD")[1]
    assert compiler_closure.decide(r, base).changed


def test_tip_judges_a_commit_that_is_not_checked_out(repo):
    """A train's car is judged by its own diff, wherever HEAD is."""
    r, base = repo
    compiler_car = change(r, (f"{RITZ}/ritzlib/io.ritz", "edited\n"))
    userland_car = change(r, ("projects/prism/src/main.ritz", "edited\n"))
    git(r, "checkout", "-q", base)
    assert compiler_closure.decide(r, f"{compiler_car}^", compiler_car).changed
    assert not compiler_closure.decide(r, f"{userland_car}^", userland_car).changed


def test_every_doubt_says_changed(repo, tmp_path, monkeypatch):
    """No base, a base git cannot resolve, a git failure, the force switch."""
    r, _ = repo
    change(r, ("docs/guide.md", "edited\n"))
    for base in (None, "", "no-such-rev"):
        assert compiler_closure.decide(r, base).changed, base
    assert compiler_closure.decide(new_repo(tmp_path / "empty"), "HEAD").changed
    monkeypatch.setenv(compiler_closure.FORCE_ENV, "1")
    d = compiler_closure.decide(r, "HEAD^")
    assert d.changed and "RZ_GATE_COMPILER=1" in d.lines[0]


def test_a_tree_with_little_or_no_compiler_is_keyed(tmp_path):
    """`git archive` refuses a pathspec that matches nothing: a tree with no
    compiler, or ritzlib but no ritz1, is judged, not failed safe."""
    for name, extra in (("none", ()), ("ritzlib-only", ((f"{RITZ}/ritzlib/a.ritz", "x\n"),))):
        r = new_repo(tmp_path / name)
        base = change(r, ("projects/pkg/a.ritz", "x\n"), *extra)
        change(r, ("projects/pkg/a.ritz", "y\n"))
        d = compiler_closure.decide(r, base)
        assert not d.changed, (name, d.lines)


def test_cli_exit_codes_and_key(repo, capsys):
    r, base = repo
    assert compiler_closure.main(["x", "--repo", str(r), base]) == 0
    change(r, (f"{RITZ}/ritzlib/io.ritz", "edited\n"))
    assert compiler_closure.main(["x", "--repo", str(r), base]) == 1
    assert compiler_closure.main(["x", "--repo", str(r), "--tip", base, base]) == 0
    assert compiler_closure.main(["x"]) == 2
    capsys.readouterr()
    assert compiler_closure.main(["x", "--repo", str(r), "key", base]) == 0
    assert capsys.readouterr().out.strip() == compiler_closure.closure_key(r, base)[0]


def test_every_ritzlib_module_ritz1_links_is_in_the_closure():
    """ritz1/Makefile's RITZLIB_MODULES are the ritzlib objects ritz1_bootstrap
    links; each must be in the walk's closure, or a change to it would
    pass as unchanged."""
    root = compiler_closure.REPO_ROOT
    make = (root / RITZ / "ritz1" / "Makefile").read_text()
    names = re.search(r"^RITZLIB_MODULES = (.*)$", make, re.MULTILINE)[1].split()
    found = compiler_closure.closure_paths(root)
    for name in names:
        flat = f"{RITZ}/ritzlib/{name}.ritz"
        nested = f"{RITZ}/ritzlib/{name.replace('_', '/', 1)}.ritz"
        assert flat in found or nested in found, name


def test_every_file_ritz0_imports_is_in_a_closure_root():
    """The key covers ritz0 as ritz0/** plus projects/ritz/*.py; that holds
    only while ritz0's entry points import nothing else (a package under
    projects/ritz, say).  compiler_identity walks the real imports."""
    sys.path.insert(0, str(compiler_closure.RITZ_DIR / "ritz0"))
    import compiler_identity
    root = compiler_closure.REPO_ROOT
    for p in compiler_identity.ritz0_sources(compiler_closure.RITZ_DIR / "ritz0"):
        rel = Path(p).resolve().relative_to(root).as_posix()
        assert (rel.startswith(f"{RITZ}/ritz0/")
                or compiler_closure._build_system(rel)), rel
