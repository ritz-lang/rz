"""tools/ runs under xdist, and the state its tests share stays safe (AGAST #2792).

`make tools-unit` ran its 717 tests one at a time: 312 s of a merge gate on
omegalisk, while the ritz0 suite next to it already ran `-n $(PYTEST_J)
--dist loadgroup`.  Running tools/ the same way is only honest if the tests
do not race each other, so this file pins both halves:

* the Makefile recipe runs tools/ under xdist, with the same knob (PYTEST_J,
  where PYTEST_J=0 means serial) and the same `--dist loadgroup` as `unit`,
  so a test that truly must run alone can use xdist_group;
* `build.py`'s `ensure_runtime_object` publishes `runtime/<shim>.o`
  atomically.  Those objects live at a fixed path in the tree and are built
  on demand by every `build.py build` that links a runtime.  clang used to
  write straight onto the final path, so on a fresh tree a second worker saw
  a present, newer-than-.ll, half-written object and linked it.  clang now
  writes a private temp file that is renamed into place only on success.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
PKG_DIR = TOOLS.parent
MAKEFILE = PKG_DIR / "Makefile"


def _recipe(target: str) -> str:
    """The recipe lines of `target` in projects/ritz/Makefile, joined."""
    lines = MAKEFILE.read_text().splitlines()
    start = lines.index(f"{target}:")
    body = []
    for line in lines[start + 1:]:
        if not line.startswith("\t"):
            break
        body.append(line.strip())
    return "\n".join(body)


# --- the Makefile recipe -----------------------------------------------------

def test_tools_unit_runs_under_xdist_like_the_ritz0_suite():
    recipe = _recipe("tools-unit")
    pytest_line = next(ln for ln in recipe.splitlines() if "-m pytest" in ln)
    assert "tools/" in pytest_line
    assert "-n $(PYTEST_J)" in pytest_line, (
        "tools-unit runs serially; it must use the same -n $(PYTEST_J) as `unit`")
    assert "--dist loadgroup" in pytest_line, (
        "without --dist loadgroup an xdist_group mark would not keep a group together")


def test_unit_and_tools_unit_share_one_parallelism_knob():
    """One PYTEST_J for both suites, so `PYTEST_J=0 make test` is serial."""
    text = MAKEFILE.read_text()
    assert len(re.findall(r"^PYTEST_J\s*\?=", text, re.M)) == 1
    assert "-n $(PYTEST_J)" in _recipe("unit")


# --- runtime/<shim>.o is published atomically ---------------------------------

@pytest.fixture
def buildpy(request):
    # build.py does `from cache import BuildCache`; load a fresh copy so a
    # monkeypatch cannot leak into another test.
    sys.path.insert(0, str(PKG_DIR))
    request.addfinalizer(lambda: sys.path.remove(str(PKG_DIR)))
    spec = importlib.util.spec_from_file_location(
        "ritz_buildpy_2792", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_compile(obj_path: Path, *, ok: bool, seen: list):
    """An object compile (compile_ll_to_obj: rllvm, else clang) that writes
    HALF an object to its output and records what it saw.

    When it runs, the final path must not exist yet: a concurrent reader
    checks exactly `obj_path.exists()` and its mtime. On failure it unlinks
    its output, as compile_ll_to_obj does.
    """
    def compile_ll_to_obj(ll, out, src, flags=None):
        out = Path(out)
        seen.append({"out": out, "final_existed": obj_path.exists()})
        out.write_bytes(b"\x7fELF-half")
        if ok:
            return None
        out.unlink()
        return "rllvm -c failed: boom"
    return compile_ll_to_obj


@pytest.fixture
def clang_producer(monkeypatch):
    """Clang's identity in the shim's stamp, so no rllvm is built or hashed
    (AGAST #4808), and a pinned target, so no `clang --version` runs."""
    import cas
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    monkeypatch.setattr(cas, "_TARGET", "test-os/test-machine/test-clang")


def test_runtime_object_is_not_written_in_place(buildpy, tmp_path, monkeypatch,
                                                clang_producer):
    ll = tmp_path / "ritz_start.x86_64.ll"
    ll.write_text("; shim\n")
    # Under the clang producer the shim is lowered to its own object.
    obj = tmp_path / "ritz_start.x86_64.clang.o"
    seen: list = []
    monkeypatch.setattr(buildpy, "compile_ll_to_obj", _fake_compile(obj, ok=True, seen=seen))

    assert buildpy.ensure_runtime_object(ll.with_suffix(".o")) == obj

    assert len(seen) == 1
    assert seen[0]["out"] != obj, "the compile wrote straight onto the shared runtime object"
    assert seen[0]["out"].parent == obj.parent, (
        "temp must be on the same filesystem to rename")
    assert seen[0]["final_existed"] is False, "a reader could see the object mid-write"
    assert obj.read_bytes() == b"\x7fELF-half"
    stamp = buildpy.runtime_stamp_path(obj)
    source = buildpy.runtime_source_path(obj)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        [ll.name, obj.name, stamp.name, source.name]), "temp file left behind"


def test_failed_runtime_build_publishes_nothing(buildpy, tmp_path, monkeypatch,
                                                clang_producer):
    ll = tmp_path / "ritz_start.x86_64.ll"
    ll.write_text("; shim\n")
    obj = tmp_path / "ritz_start.x86_64.clang.o"
    seen: list = []
    monkeypatch.setattr(buildpy, "compile_ll_to_obj", _fake_compile(obj, ok=False, seen=seen))

    assert buildpy.ensure_runtime_object(ll.with_suffix(".o")) is None

    assert not obj.exists(), (
        "a failed compile left a partial object a later build would trust")
    assert [p.name for p in tmp_path.iterdir()] == [ll.name], "temp file left behind"
