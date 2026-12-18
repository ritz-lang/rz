"""Every module a staged source imports from its own package is staged too.

projects/builder/stage_tree.py ships a package's sources and drops its
bench/, test/ and docs/ trees. A shipped source that imports a module from
one of those builds on a checkout and fails in the image with "Cannot find
module", seen only when the builder image next ran `rz0 build --all`.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
STAGE_TREE = REPO_ROOT / "projects" / "builder" / "stage_tree.py"

#: `import a.b.c` and `import a.b.c { X, Y }`, at the start of a line.
_IMPORT = re.compile(r"^import\s+([A-Za-z_][\w.]*)", re.MULTILINE)


def _stage_tree():
    spec = importlib.util.spec_from_file_location("stage_tree_imports", STAGE_TREE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _staged_packages(st) -> list[Path]:
    """The packages stage() copies sources of: ritzlib and the libraries."""
    ritz = REPO_ROOT / "projects" / "ritz"
    return [ritz / "ritzlib"] + [p for p in st.library_packages(REPO_ROOT)
                                 if not p.is_relative_to(ritz)]


def unstaged_imports(st, pkg: Path) -> list[str]:
    """`<file> imports <module>` for each import of a staged source of pkg
    that names a module file of pkg the image does not ship."""
    staged = set(st.staged_sources(pkg))
    missing = []
    for src in sorted(p for p in staged if p.suffix == ".ritz"):
        for module in _IMPORT.findall(src.read_text(errors="replace")):
            target = pkg.joinpath(*module.split(".")).with_suffix(".ritz")
            if target.is_file() and target not in staged:
                missing.append(f"{src.relative_to(pkg.parent)} imports {module}")
    return missing


@pytest.mark.unit
def test_a_staged_source_imports_no_module_the_image_drops():
    st = _stage_tree()
    missing = [m for pkg in _staged_packages(st) for m in unstaged_imports(st, pkg)]
    assert not missing, (
        "the builder image drops these modules (stage_tree.py SKIP_DIRS); move "
        "the module under the package's sources:\n" + "\n".join(missing))


@pytest.mark.unit
def test_an_import_from_a_skipped_directory_is_reported(tmp_path):
    """The check itself: src/ importing bench/support/rig is caught, and
    src/ importing src/'s own module is not."""
    pkg = tmp_path / "projects" / "probe"
    (pkg / "src").mkdir(parents=True)
    (pkg / "bench" / "support").mkdir(parents=True)
    (pkg / "ritz.toml").write_text('[package]\nname = "probe"\nversion = "0.1.0"\nsources = ["src"]\n')
    (pkg / "bench" / "support" / "rig.ritz").write_text("pub fn rig() -> i32\n    0\n")
    (pkg / "src" / "util.ritz").write_text("pub fn util() -> i32\n    0\n")
    (pkg / "src" / "main.ritz").write_text(
        "import bench.support.rig { rig }\nimport util { util }\n"
        "fn main() -> i32\n    rig() + util()\n")
    assert unstaged_imports(_stage_tree(), pkg) == [
        "probe/src/main.ritz imports bench.support.rig"]


@pytest.mark.unit
def test_fuzz_targets_are_not_staged(tmp_path):
    """A fuzz/ target is built only by `rz test`, which runs on a checkout,
    so the image drops it like test/ (its targets may import test/support)."""
    pkg = tmp_path / "probe"
    (pkg / "src").mkdir(parents=True)
    (pkg / "fuzz").mkdir()
    (pkg / "ritz.toml").write_text('[package]\nname = "probe"\nversion = "0.1.0"\nsources = ["src"]\n')
    (pkg / "src" / "lib.ritz").write_text("pub fn f() -> i32\n    0\n")
    (pkg / "fuzz" / "lib.ritz").write_text("import test.support.rig { rig }\n")
    staged = _stage_tree().staged_sources(pkg)
    assert [p.relative_to(pkg).as_posix() for p in staged] == ["ritz.toml", "src/lib.ritz"]
