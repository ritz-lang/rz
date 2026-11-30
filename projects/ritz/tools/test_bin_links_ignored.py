"""Every `[[bin]]` build link is git-ignored, and the list cannot rot (#5388).

build.py leaves a symlink at `<pkg_dir>/<bin name>` -> `build/<profile>/<bin
name>` for each binary it compiles, so integration tests can fork/exec
`./<name>` with cwd = pkg_dir. An unignored link is an untracked file after
any build, and `adele room rm` refuses to remove a worktree holding one
(#3652: `projects/tempest/tempest-tab`). The held Prism train went red the
same way: `projects/prism/prism_session` had no ignore line (#5388), because
the old test checked the packages it already knew.

This derives the set from the tree instead. Every `ritz.toml` outside the
fixture and retired trees is a package -- the workspace members the `--all`
sweep covers, the examples it excludes, and the projects excluded because
another gate builds them -- and every buildable `[[bin]]` target is a link.
Freestanding targets are included: build.py's link policy has
changed before (#4131), and a link left by an older build still dirties the
tree. git's own `check-ignore --no-index` decides whether a new file at each
path would be ignored, so the test agrees with what `git add -A` would do.

Two failures are covered by fixtures under `fixtures/bin_links/`, so this
test cannot pass vacuously: a package whose link has no ignore line, and a
root `.gitignore` line that names a link no current `[[bin]]` produces.
"""

from __future__ import annotations

import os
import posixpath
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = RITZ_ROOT.parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bin_links"

sys.path.insert(0, str(RITZ_ROOT))
import manifest  # noqa: E402

pytestmark = pytest.mark.integration

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git is not installed; the pure .gitignore matcher is not implemented",
)

# os.walk must not descend into generated or side trees. `.claude/worktrees`
# holds full checkouts of other rooms.
SKIP_DIR_NAMES = {".git", ".claude", "__pycache__", "build", "target", "node_modules"}


def _skip(rel: str) -> bool:
    """True for trees that are not real packages (rz.toml excludes them too).

    `testdata` and `docs/archive` are fixture and retired trees; the
    `fixtures/` below this file holds the throwaway workspaces the checks
    copy to a temp dir, so they are inputs, never links in this tree.
    """
    parts = rel.split("/")
    return (
        "testdata" in parts
        or ("docs" in parts and "archive" in parts)
        or rel == "projects/ritz/tools/fixtures"
        or rel.startswith("projects/ritz/tools/fixtures/")
    )


@dataclass(frozen=True)
class Package:
    """A package directory and the binaries build.py would link there."""

    dir: str  # repo-relative POSIX directory
    bins: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    """An ignore problem and the `.gitignore` that has to change."""

    path: str
    gitignore: str
    line: int = 0
    text: str = ""


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _walk(root: Path):
    """Yield each directory under root, pruning side and fixture trees."""
    for dirpath, dirnames, _ in os.walk(root):
        rel = _rel(Path(dirpath), root)
        if _skip(rel):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIR_NAMES)
        yield Path(dirpath)


def discover_packages(root: Path) -> list[Package]:
    """Every package under root, with the bins plan_binaries() resolves."""
    packages = []
    for directory in _walk(root):
        toml = directory / "ritz.toml"
        if not toml.is_file():
            continue
        plan = manifest.plan_binaries(directory, manifest.load(toml))
        packages.append(
            Package(_rel(directory, root), tuple(b.name for b in plan.buildable))
        )
    return packages


def bin_links(packages: list[Package], root: Path) -> dict[str, str]:
    """`<pkg_dir>/<name>` -> package dir, for every link a build would make.

    A directory already occupies a few candidate names; no symlink can be
    created there, so they are not links.
    """
    links = {}
    for package in packages:
        for name in package.bins:
            path = posixpath.join(package.dir, name)
            if (root / path).is_dir():
                continue
            links[path] = package.dir
    return links


def _git(root: Path, *args: str, stdin: str | None = None):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def nearest_gitignore(root: Path, rel_path: str) -> str:
    """The closest `.gitignore` above rel_path, or the root one."""
    directory = Path(rel_path).parent
    while str(directory) != ".":
        candidate = directory / ".gitignore"
        if (root / candidate).is_file():
            return candidate.as_posix()
        directory = directory.parent
    return ".gitignore"


def unignored_links(root: Path, links: dict[str, str]) -> list[Finding]:
    """Link paths git would leave untracked, each with the file to fix."""
    paths = sorted(links)
    result = _git(
        root, "check-ignore", "--no-index", "--stdin", "-v", "-n",
        stdin="\n".join(paths) + "\n",
    )
    assert result.returncode in (0, 1), result.stderr
    unignored = []
    for line in result.stdout.splitlines():
        matched, _, path = line.partition("\t")
        if matched == "::":  # -n prints "::" for a path no rule matches
            unignored.append(Finding(path, nearest_gitignore(root, path)))
    return unignored


def stale_ignores(
    root: Path, links: dict[str, str], packages: list[Package]
) -> list[Finding]:
    """Root-`.gitignore` lines naming a link no current `[[bin]]` produces.

    Only anchored lines resolving to a package child are inspected: every
    such line names a link the build makes, so one no longer backed by a
    `[[bin]]` is rot. Unanchored and package-level lines also ignore sources
    and build by-products, which a filename alone cannot tell from a link.
    """
    package_dirs = {package.dir for package in packages}
    stale = []
    gitignore = root / ".gitignore"
    for lineno, raw in enumerate(gitignore.read_text().splitlines(), 1):
        text = raw.strip()
        if not text.startswith("/") or text.endswith("/"):
            continue
        if any(ch in text for ch in "*?[]"):
            continue
        body = text[1:]
        if "/" not in body:
            continue
        resolved = posixpath.normpath(body)
        if resolved in links or posixpath.dirname(resolved) not in package_dirs:
            continue
        stale.append(Finding(resolved, ".gitignore", lineno, text))
    return stale


def _report(findings: list[Finding]) -> str:
    lines = []
    for finding in findings:
        where = f"line {finding.line}" if finding.line else "add the path"
        lines.append(
            f"  {finding.path}  ({where} in {finding.gitignore}: "
            f"{finding.text or 'no rule matches'})"
        )
    return "\n".join(lines)


def _fixture_repo(tmp_path: Path, case: str) -> Path:
    """A throwaway git workspace copied from fixtures/bin_links/<case>.

    The templates keep their manifests as `ritz.toml.in` so the repo's own
    `*ritz.toml` walkers never mistake a fixture for a package; materialised
    here, they are real packages to the checks below.
    """
    root = tmp_path / case
    shutil.copytree(FIXTURES / case, root)
    for template in root.rglob("ritz.toml.in"):
        template.rename(template.with_suffix(""))
    result = subprocess.run(
        ["git", "-C", str(root), "init", "-q"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    return root


def test_walk_finds_the_links():
    # Guard the walk: an empty or partial list would pass the checks below.
    links = bin_links(discover_packages(WORKSPACE), WORKSPACE)
    for probe in (
        "projects/tempest/tempest-tab",
        "projects/zeus/zeus",
        "projects/prism/prism_session",
        "projects/ritz/examples/tier1_basics/01_hello/hello",
        "projects/ritz/examples/tier5_async/53_async/async_test",
    ):
        assert probe in links, f"walk missed {probe}"
    # build.py never compiles ritz0's Python entry point, so it makes no link.
    assert "projects/ritz/ritz0" not in links
    assert len(links) > 150
    # The fixture workspaces are inputs to this test, never links in the tree.
    assert not any(p.startswith("projects/ritz/tools/fixtures/") for p in links)


@requires_git
def test_every_bin_link_is_ignored():
    unignored = unignored_links(
        WORKSPACE, bin_links(discover_packages(WORKSPACE), WORKSPACE)
    )
    assert not unignored, (
        "build.py symlinks each [[bin]] to <pkg_dir>/<name>; these would be "
        "left untracked and block room teardown. Add each path to the "
        ".gitignore named beside it:\n" + _report(unignored)
    )


def test_no_stale_bin_link_ignore_line():
    packages = discover_packages(WORKSPACE)
    stale = stale_ignores(
        WORKSPACE, bin_links(packages, WORKSPACE), packages
    )
    assert not stale, (
        "these ignore lines name a bin-link path no current [[bin]] "
        "produces; delete them so the list cannot rot:\n" + _report(stale)
    )


@requires_git
def test_fixture_missing_line_reports_path_and_file(tmp_path):
    root = _fixture_repo(tmp_path, "missing_line")
    packages = discover_packages(root)
    links = bin_links(packages, root)
    unignored = unignored_links(root, links)
    assert [(f.path, f.gitignore) for f in unignored] == [
        ("projects/app/widget", ".gitignore")
    ]
    # The fixture's only defect is the missing line.
    assert stale_ignores(root, links, packages) == []


@requires_git
def test_fixture_stale_line_reports_path_and_file(tmp_path):
    root = _fixture_repo(tmp_path, "stale_line")
    packages = discover_packages(root)
    links = bin_links(packages, root)
    stale = stale_ignores(root, links, packages)
    assert [(f.path, f.gitignore, f.text) for f in stale] == [
        ("projects/app/ghost", ".gitignore", "/projects/app/ghost")
    ]


@requires_git
def test_fixture_clean_tree_passes(tmp_path):
    # Proves the two failures above come from the defects, not the fixture
    # harness: the same code reports nothing on a correctly ignored tree.
    root = _fixture_repo(tmp_path, "clean")
    packages = discover_packages(root)
    links = bin_links(packages, root)
    assert unignored_links(root, links) == []
    assert stale_ignores(root, links, packages) == []
