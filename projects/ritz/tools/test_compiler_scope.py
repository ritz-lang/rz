"""tools/compiler_scope.py: may a gate skip the `bootstrap` job? (AGAST #5476)

The rule is an allowlist that fails safe: every changed path must be
userland (a non-compiler project, or docs/archive/bench); anything else --
a compiler project, the root, .github/, an unknown dir, no base, an empty
diff or a git error -- runs the bootstrap.  Misclassifying a compiler change
is the failure mode, so a false positive is the acceptable direction.

Each test builds a throwaway repo shaped like this one, so the verdicts are
the module's, not a fixture's guess.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import builder_src_key
import compiler_scope

pytestmark = pytest.mark.integration  # every test starts a process (AGAST #4092)

# The compiler's projects and one userland package, plus the paths a gate
# actually sees (root files, docs, .github, an unknown dir).
TREE = {
    "projects/ritz/ritz0/parser.py": "x = 1\n",
    "projects/ritz/ritz1/src/main.ritz": "fn main() -> i32\n    0\n",
    "projects/ritz/ritzlib/io.ritz": "fn f() -> i32\n    0\n",
    "projects/ritz/runtime/start.ll": "; start\n",
    "projects/ritz/Makefile": "ritz1-bootstrap:\n\techo hi\n",
    "projects/ritz/tools/some_tool.py": "x = 1\n",
    "projects/ritz/docs/ROADMAP.md": "# roadmap\n",
    "projects/ritzlib/ritz.toml": '[package]\nname = "ritzlib"\n',
    "projects/rllvm/ritz.toml": '[package]\nname = "rllvm"\n',
    "projects/razm/ritz.toml": '[package]\nname = "razm"\n',
    "projects/rld/ritz.toml": '[package]\nname = "rld"\n',
    "projects/builder/Dockerfile": "FROM scratch\n",
    "projects/builder/stage_tree.py": "x = 1\n",
    "projects/prism/src/main.ritz": "fn main() -> i32\n    0\n",
    "projects/prism/docs/design.md": "# design\n",
    "projects/coreutils/src/true.ritz": "fn main() -> i32\n    0\n",
    "projects/harland/src/main.ritz": "fn main() -> i32\n    0\n",
    "docs/guide.md": "# guide\n",
    "archive/old.txt": "old\n",
    "bench/run.txt": "bench\n",
    ".github/workflows/main.yml": "jobs: {}\n",
    "known-failures/x.toml": "[[entry]]\n",
    "README.md": "# readme\n",
    "rz.toml": '[workspace]\nmembers = ["projects/*"]\n',
    "newtop/thing.txt": "x\n",
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path):
    """A committed tree; returns (repo, base sha)."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    for rel, text in TREE.items():
        p = r / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(r, "add", "-A")
    git(r, "commit", "-qm", "base")
    return r, git(r, "rev-parse", "HEAD")


def change(r: Path, *edits: tuple[str, str | None], commit: bool = True) -> None:
    """Apply (path, new text | None to delete) edits, committed by default."""
    for rel, text in edits:
        p = r / rel
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    if commit:
        git(r, "add", "-A")
        git(r, "commit", "-qm", "change")


def decide(r: Path, base: str | None):
    return compiler_scope.decide(r, base)


# --------------------------------------------------------------------------
# Skips: every changed path is userland.
# --------------------------------------------------------------------------

# Userland edits, each judged against its own parent: table rows, not a
# matrix (docs/TESTING.md).  Each row's text differs from the rows before.
USERLAND = [
    [("projects/prism/src/main.ritz", "fn main() -> i32\n    1\n")],      # a source
    [("projects/prism/src/new.ritz", "fn g() -> i32\n    0\n")],         # added
    [("projects/prism/docs/design.md", None)],                           # deleted
    [("projects/coreutils/src/true.ritz", "fn main() -> i32\n    1\n")],  # a second project
    [("projects/harland/src/main.ritz", "fn main() -> i32\n    1\n")],    # the OS
    [("docs/guide.md", "# new\n")],                                      # root docs
    [("archive/old.txt", "older\n")],
    [("bench/run.txt", "more\n")],
    [("projects/prism/src/main.ritz", "fn main() -> i32\n    2\n"),       # mixed
     ("docs/guide.md", "# newer\n")],
]


def test_a_userland_only_diff_skips_the_bootstrap(repo):
    r, _ = repo
    for edits in USERLAND:
        change(r, *edits)
        d = decide(r, git(r, "rev-parse", "HEAD^"))
        assert d.skip, (edits, d.lines)


def test_the_skip_line_names_the_inputs_and_the_base(repo):
    r, base = repo
    change(r, ("projects/prism/src/main.ritz", "fn main() -> i32\n    1\n"))
    d = decide(r, base)
    assert d.skip
    head = d.lines[0]
    assert head.startswith("SKIPPED the compiler bootstrap: no change under ")
    assert head.endswith(f" (base {base[:7]})")
    for needle in ("projects/{", "ritz", "rllvm", "razm", "rld", "builder",
                   "docs/", "archive/", "bench/"):
        assert needle in head, head
    assert any("projects/prism/src/main.ritz" in ln for ln in d.lines[1:]), d.lines


# --------------------------------------------------------------------------
# Runs: anything under a compiler project, or anything not measured.
# --------------------------------------------------------------------------

# Paths that may reach the compiler build, each changed on its own.
MAY_REACH = [
    "projects/ritz/ritz0/parser.py",
    "projects/ritz/ritz1/src/main.ritz",
    "projects/ritz/ritzlib/io.ritz",
    "projects/ritz/runtime/start.ll",
    "projects/ritz/Makefile",
    # Conservative: even a doc or tool under the compiler project runs it.
    "projects/ritz/docs/ROADMAP.md",
    "projects/ritz/tools/some_tool.py",
    "projects/ritzlib/ritz.toml",
    "projects/rllvm/ritz.toml",
    "projects/razm/ritz.toml",
    "projects/rld/ritz.toml",
    "projects/builder/Dockerfile",
    "projects/builder/stage_tree.py",
    ".github/workflows/main.yml",
    "known-failures/x.toml",
    "README.md",
    "rz.toml",
    "newtop/thing.txt",
]


def test_a_path_that_may_reach_the_compiler_runs_the_bootstrap(repo):
    r, _ = repo
    for path in MAY_REACH:
        change(r, (path, "changed\n"))
        d = decide(r, git(r, "rev-parse", "HEAD^"))
        assert not d.skip, (path, d.lines)
        assert path in d.lines[0], d.lines
        assert any(f"may reach it: {path}" in ln for ln in d.lines[1:]), d.lines


def test_an_added_or_deleted_compiler_path_runs(repo):
    r, base = repo
    change(r, ("projects/ritz/ritz1/src/added.ritz", "fn f() -> i32\n    0\n"))
    assert not decide(r, base).skip
    change(r, ("projects/ritz/ritz1/src/added.ritz", None))
    assert not decide(r, base).skip


def test_one_compiler_path_among_userland_still_runs(repo):
    r, base = repo
    change(r, ("projects/prism/src/main.ritz", "fn main() -> i32\n    1\n"),
           ("projects/ritz/ritzlib/io.ritz", "fn f() -> i32\n    1\n"))
    d = decide(r, base)
    assert not d.skip
    assert "projects/ritz/ritzlib/io.ritz" in d.lines[0]


# --------------------------------------------------------------------------
# Any doubt runs it.
# --------------------------------------------------------------------------

def test_no_base_runs(repo):
    d = decide(repo[0], None)
    assert not d.skip
    assert "no diff base" in d.lines[0]


def test_an_unresolvable_base_runs(repo):
    d = decide(repo[0], "does-not-exist")
    assert not d.skip
    assert "does not resolve" in d.lines[0]


def test_an_empty_diff_runs(repo):
    """A skip on an empty diff would prove nothing."""
    d = decide(repo[0], repo[1])
    assert not d.skip
    assert "nothing differs" in d.lines[0]


def test_a_git_failure_runs(tmp_path):
    d = decide(tmp_path, "HEAD")  # not a repository
    assert not d.skip


# --------------------------------------------------------------------------
# The allowlist and the toolchain key cannot drift apart.
# --------------------------------------------------------------------------

def test_every_toolchain_input_project_is_a_compiler_project():
    """builder_src_key names what `make ritz1-bootstrap` reads.  Every
    project it names must classify as compiler, or a compiler input could
    be mistaken for userland."""
    roots = builder_src_key.toolchain_input_roots(compiler_scope.REPO_ROOT)
    projects = {PurePosixPath(rel).parts[1]
                for rel in roots if rel.startswith("projects/")}
    missing = projects - compiler_scope.COMPILER_PROJECTS
    assert not missing, missing


def test_compiler_scope_cli_exit_codes(repo, tmp_path):
    r, base = repo
    change(r, ("projects/prism/src/main.ritz", "fn main() -> i32\n    1\n"))
    assert compiler_scope.main(["compiler_scope.py", base], repo=r) == 0
    change(r, ("projects/ritz/ritz1/src/main.ritz", "fn main() -> i32\n    1\n"))
    assert compiler_scope.main(["compiler_scope.py", base], repo=r) == 1
    assert compiler_scope.main(["compiler_scope.py"], repo=r) == 2
