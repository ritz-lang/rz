#!/usr/bin/env python3
"""Indium's release notes and release process.

projects/indium/tools/release_notes.py turns a tag range into the generated
part of a release's notes: commits by layer and `<scope>:`, the AGAST
tickets they cite, the known issues in known-failures/ and the deferred
list, all read at the range's end. These tests run it over a fixture
repository. projects/indium/docs/RELEASE.md names the release artifacts;
the last test holds its list to the release build's (indium_build.py).

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_release_notes.py -q
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

ROOT = HERE.parents[2]
INDIUM = ROOT / "projects" / "indium"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rn = load("release_notes", INDIUM / "tools" / "release_notes.py")

pytestmark = pytest.mark.integration

KNOWN = """\
[[entry]]
gate = "boot"
compiler = "ritz1"
unit = "a"
reason = "lxk records no <owner>"
agast = 77

[[entry]]
gate = "boot"
compiler = "ritz1"
unit = "b"
reason = "lxk records no <owner>"
agast = 77

[[entry]]
gate = "boot"
compiler = "ritz1"
unit = "c"
reason = "a second reason"
agast = 77
"""

DEFERRED = """\
epic = 900
[[item]]
agast = 901
title = "the browser"
"""

# (subject, body, files): one commit each, oldest first.
COMMITS = [
    ("harland: 🤖 a kernel fix (#12)", "", ["projects/harland/k.ritz"]),
    ("ritz-task-34: 🤖 prism,harland: a desktop change", "Refs #35.",
     ["projects/prism/p.ritz", "projects/harland/k.ritz"]),
    ("ritz-task-56: 🤖 calc adds `<n>` keys", "",
     ["projects/calc/c.ritz", "projects/zloc/y.ritz", "projects/zloc/z.ritz",
      "Makefile", "projects/ritz/tools/test_a.py", "projects/ritz/tools/test_b.py",
      "projects/ritz/tools/test_c.py"]),
    ("train: reconcile pins", "", ["projects/rz/pins"]),
    ("ritzlib.cpu: 🤖 faster cpuid", "", ["projects/ritz/ritzlib/cpu.ritz"]),
    ("Bump the docs", "", ["README.md"]),
]


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
           "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo: Path, subject: str, body: str, files: list[str]) -> None:
    for name in files:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(path.read_text() + "x\n" if path.exists() else "x\n")
        git(repo, "add", name)
    git(repo, "commit", "-qm", subject + ("\n\n" + body if body else ""))


def fixture(path: Path) -> Path:
    """A repository tagged `old` before COMMITS and `new` after them."""
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    commit(path, "root", "", ["README.md"])
    git(path, "tag", "old")
    for subject, body, files in COMMITS:
        commit(path, subject, body, files)
    (path / "known-failures").mkdir()
    (path / "known-failures" / "77.toml").write_text(KNOWN)
    (path / "known-failures" / "README.md").write_text("not an entry\n")
    deferred = path / rn.DEFERRED_PATH
    deferred.parent.mkdir(parents=True)
    deferred.write_text(DEFERRED)
    git(path, "add", "-A")
    git(path, "commit", "-qm", "indium: 🤖 the lists")
    git(path, "tag", "new")
    return path


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    """One fixture repository for the module; a test that edits it copies it."""
    return fixture(tmp_path_factory.mktemp("notes") / "r")


def test_scopes_layers_and_tickets(repo):
    notes = rn.collect(repo, "old", "new")
    got = {c.subject: (c.scopes, c.layer, c.tickets) for c in notes.commits}

    def check(subject, want):
        assert got[subject] == want, got[subject]

    assert_rows(check, [
        ("own prefix", (COMMITS[0][0], (("harland",), "kernel", (12,)))),
        ("room, inner scopes, body ref",
         (COMMITS[1][0], (("prism", "harland"), "desktop", (34, 35)))),
        ("room, no scope: projects by code files touched",
         (COMMITS[2][0], (("zloc", "calc"), "apps", (56,)))),
        ("not a project", (COMMITS[3][0], (("train",), "other", ()))),
        ("dotted scope", (COMMITS[4][0], (("ritzlib.cpu",), "toolchain", ()))),
        ("no prefix, top-level file",
         (COMMITS[5][0], (("workspace",), "other", ()))),
    ])
    assert [c.subject for c in notes.commits][-1] == "indium: 🤖 the lists"


def test_rendered_sections(repo):
    text = rn.render(rn.collect(repo, "old", "new"))
    headings = re.findall(r"^#### (\w+)", text, re.M)
    assert headings == ["Kernel", "Distribution", "Desktop", "Apps",
                        "Toolchain", "Other"]
    assert "  - a desktop change (also harland) [#34, #35] `" in text
    assert r"calc adds `<n>` keys" in text          # code span kept as is
    assert "### Tickets cited\n\n#12, #34, #35, #56\n" in text
    assert ("- #77: lxk records no \\<owner>\n  - a second reason\n") in text
    assert "### Deferred to the next release (#900)\n\n- #901: the browser\n" in text
    assert "(7 commits, to " in text


def test_output_depends_only_on_the_refs(repo, tmp_path):
    first = rn.render(rn.collect(repo, "old", "new"))
    copy = tmp_path / "copy"
    shutil.copytree(repo, copy)
    (copy / "known-failures" / "77.toml").write_text("not toml [")
    (copy / rn.DEFERRED_PATH).unlink()
    assert rn.render(rn.collect(copy, "old", "new")) == first
    assert rn.render(rn.collect(repo, "old", "new")) == first


def test_into_and_check(repo, tmp_path, capsys):
    notes = tmp_path / "v1.md"
    notes.write_text("# Hand-written top\n")
    args = ["--root", str(repo)]
    assert rn.main(["old", "new", "--into", str(notes), *args]) == 0
    text = notes.read_text()
    assert text.startswith("# Hand-written top\n\n<!-- BEGIN release_notes.py old new -->")
    assert text.endswith(rn.END + "\n")
    assert rn.main(["--check", str(notes), *args]) == 0
    assert rn.main(["old", "new", "--into", str(notes), *args]) == 0
    assert notes.read_text() == text                # a rerun is a no-op

    notes.write_text(text.replace("a kernel fix", "edited"))
    assert rn.main(["--check", str(notes), *args]) == 1
    assert "stale" in capsys.readouterr().err
    assert rn.main(["nope", "new", *args]) == 1
    assert rn.main(["old", *args]) == 2


def test_release_md_artifacts_are_the_release_builds():
    """RELEASE.md's dist/ table names exactly what `make release` makes."""
    build = load("indium_build", INDIUM / "tools" / "indium_build.py")
    doc = (INDIUM / "docs" / "RELEASE.md").read_text()
    section = doc.split("### In `projects/indium/dist/indium-<ver>/`", 1)[1].split("\n#", 1)[0]
    named = re.findall(r"^\| `([^`]+)` \|", section, re.M)
    assert named, "no artifact table under RELEASE.md's dist/ heading"
    want = build.release_artifacts("<ver>")
    assert tuple(named) == tuple(want), (named, want)
