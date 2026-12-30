"""ritz1/mkdeps.py finds exactly the import lines IMPORT_RE describes.

mkdeps runs once per module of every ritz1 build, so it finds imports with a
literal-led pattern and a prefix check rather than IMPORT_RE itself.  These
tests hold the two to the same answer: a missed import is a missing Make
dependency, and a stale object linked into ritz1.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

RITZ_DIR = Path(__file__).resolve().parent.parent  # projects/ritz
MKDEPS_PATH = RITZ_DIR / "ritz1" / "mkdeps.py"


def _load_mkdeps():
    spec = importlib.util.spec_from_file_location("mkdeps_under_test", MKDEPS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mkdeps = _load_mkdeps()

EDGE_CASES = [
    "import a\n",
    "pub import a.b\n",
    "  \tpub \t import\t c_d.e1\n",
    "fn f()\n    import inner\n",
    "x import notaline\n",
    "pubimport no\n",
    "pub  import yes\n",
    "import a import b\n",
    "importer x\n",
    "import\nnext\n",
    "// import commented\n",
    "import first\nimport second\n  import third",
    "\r\nimport after_cr\n",
    "",
]


def test_imports_matches_import_re_on_edge_cases_and_every_source() -> None:
    """One case, a table of texts (tools/ has a test-count cap): the edge
    cases, then every ritz1 and ritzlib source."""
    sources = [*(RITZ_DIR / "ritz1" / "src").glob("*.ritz"), *(RITZ_DIR / "ritzlib").rglob("*.ritz")]
    assert len(sources) > 100, sources
    rows = [(repr(t), t) for t in EDGE_CASES]
    rows += [(str(p), p.read_text(errors="replace")) for p in sources]
    wrong = [name for name, text in rows if mkdeps.imports(text) != mkdeps.IMPORT_RE.findall(text)]
    assert not wrong, wrong


@pytest.mark.integration
def test_mkdeps_runs_without_site_packages(tmp_path: Path) -> None:
    """The Makefile starts it with `python3 -S`: it must need only the stdlib."""
    (tmp_path / "dep.ritz").write_text("fn g() -> i32\n    0\n")
    (tmp_path / "main.ritz").write_text("import dep\n")
    proc = subprocess.run(
        [sys.executable, "-S", str(MKDEPS_PATH), str(tmp_path / "main.ritz"), "main.ll"],
        check=False, capture_output=True, text=True, cwd=tmp_path, env={"RITZ_PATH": ""},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "main.ll: dep.ritz\n\ndep.ritz:\n"
