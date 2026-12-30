#!/usr/bin/env python3
"""tools/rebuild_cause.py names the recorded input of a binary's manifest
that no longer matches the tree: a source, an assembler file, the compiler
binary or a producer (rllvm, rld, razm). Each test builds a small tree with
a manifest that matches it, then moves one input."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import rebuild_cause

pytestmark = pytest.mark.unit


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class Tree:
    """A workspace with projects/ritz (the compiler root, a build driver,
    the ritz1 binary, the producer copies) and a kernel binary whose
    manifest records all of it as it is now."""

    def __init__(self, base: Path):
        self.projects = base / "projects"
        self.root = self.projects / "ritz"
        write(self.root / "build.py", b"driver")
        self.ritz1 = write(self.root / "ritz1" / "build" / "ritz1", b"ritz1 v1")
        tools = self.root / "build" / "producers" / rebuild_cause.root_key(self.root)
        self.rllvm = write(tools / "rllvm", b"rllvm v1")
        self.rld = write(tools / "rld", b"rld v1")
        self.razm = write(tools / "razm", b"razm v1")
        self.source = write(self.projects / "harland" / "kernel" / "main.ritz", b"fn main")
        self.asm = write(self.projects / "harland" / "kernel" / "boot.s", b"boot:")
        self.binary = write(self.projects / "harland" / "build" / "debug" / "harland.elf",
                            b"\x7fELF")
        manifest = {
            "asm": [[str(self.asm), sha(b"boot:"), [], {"razm": sha(b"razm v1")}]],
            "binary_sha256": sha(b"\x7fELF"),
            "compiler": "ritz1",
            "compiler_hash": rebuild_cause.ritz1_compiler_hash(self.root, self.ritz1),
            "linker": {"rld": sha(b"rld v1")},
            "producer": {"clang": "clang 21", "rllvm": sha(b"rllvm v1")},
            "runtime": [],
            "sources": [[str(self.source), sha(b"fn main")]],
        }
        write(Path(f"{self.binary}.manifest.json"), json.dumps(manifest).encode())

    def causes(self) -> list:
        return rebuild_cause.causes(self.binary, self.root, self.ritz1)


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    return Tree(tmp_path)


def test_an_unmoved_tree_has_no_cause(tree: Tree):
    assert tree.causes() == []


def test_a_changed_source_is_named(tree: Tree):
    tree.source.write_bytes(b"fn main2")
    [cause] = tree.causes()
    assert cause.startswith("source ") and str(tree.source) in cause


def test_a_changed_assembler_file_is_named(tree: Tree):
    tree.asm.write_bytes(b"boot2:")
    [cause] = tree.causes()
    assert cause.startswith("asm ") and str(tree.asm) in cause


def test_a_rebuilt_ritz1_is_named(tree: Tree):
    tree.ritz1.write_bytes(b"ritz1 v2")
    [cause] = tree.causes()
    assert cause.startswith("compiler ritz1") and str(tree.ritz1) in cause


def test_a_rebuilt_rllvm_is_named_with_its_candidates(tree: Tree):
    tree.rllvm.write_bytes(b"rllvm v2")
    [cause] = tree.causes()
    assert cause.startswith("producer rllvm")
    assert str(tree.rllvm) in cause
    assert str(tree.projects / "rllvm" / "build" / "debug" / "rllvm") in cause


def test_a_package_copy_that_still_matches_is_not_a_cause(tree: Tree):
    """ensure_tool takes the first current candidate: a package build that
    holds the recorded bytes keeps the kernel current."""
    tree.rllvm.unlink()
    write(tree.projects / "rllvm" / "build" / "debug" / "rllvm", b"rllvm v1")
    assert tree.causes() == []


def test_rebuilt_rld_and_razm_are_both_named(tree: Tree):
    tree.rld.write_bytes(b"rld v2")
    tree.razm.write_bytes(b"razm v2")
    named = sorted(c.split(":")[0] for c in tree.causes())
    assert named == ["producer razm", "producer rld"]


def test_a_missing_manifest_is_a_cause(tree: Tree):
    Path(f"{tree.binary}.manifest.json").unlink()
    [cause] = tree.causes()
    assert cause.startswith("manifest ")


def test_a_record_taken_before_the_rebuild_names_what_the_rebuild_overwrote(tree: Tree):
    """A rebuild that finishes before it is stopped writes the binary and a
    manifest that match the moved inputs, so the record beside the binary
    names nothing. The record taken before the build still names the moved
    compiler, and not the binary the rebuild rewrote."""
    before = write(tree.projects.parent / "before.manifest.json",
                   Path(f"{tree.binary}.manifest.json").read_bytes())
    tree.ritz1.write_bytes(b"ritz1 v2")
    tree.binary.write_bytes(b"\x7fELF rebuilt")
    rewritten = json.loads(before.read_text())
    rewritten["binary_sha256"] = sha(b"\x7fELF rebuilt")
    rewritten["compiler_hash"] = rebuild_cause.ritz1_compiler_hash(tree.root, tree.ritz1)
    Path(f"{tree.binary}.manifest.json").write_text(json.dumps(rewritten))
    assert tree.causes() == []

    [cause] = rebuild_cause.causes(tree.binary, tree.root, tree.ritz1, before)
    assert cause.startswith("compiler ritz1") and str(tree.ritz1) in cause


def test_main_reads_the_record_given_by_manifest(tree: Tree, capsys):
    before = write(tree.projects.parent / "before.manifest.json",
                   Path(f"{tree.binary}.manifest.json").read_bytes())
    tree.source.write_bytes(b"fn main2")
    Path(f"{tree.binary}.manifest.json").unlink()
    rc = rebuild_cause.main([str(tree.binary), "--root", str(tree.root),
                             "--ritz1", str(tree.ritz1), "--manifest", str(before)])
    assert rc == 1
    out = capsys.readouterr().out
    assert str(tree.source) in out and "moved: manifest" not in out


def test_main_exits_1_and_prints_each_cause(tree: Tree, capsys):
    tree.source.write_bytes(b"fn main2")
    rc = rebuild_cause.main([str(tree.binary), "--root", str(tree.root),
                             "--ritz1", str(tree.ritz1)])
    assert rc == 1
    assert str(tree.source) in capsys.readouterr().out


def test_main_exits_0_when_nothing_moved(tree: Tree):
    assert rebuild_cause.main([str(tree.binary), "--root", str(tree.root),
                               "--ritz1", str(tree.ritz1)]) == 0
