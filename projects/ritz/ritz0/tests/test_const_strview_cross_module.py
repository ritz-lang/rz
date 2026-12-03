"""Same-named private StrView consts in two files are both emitted.

Two files may each declare a private constant of the same name:

    # la.ritz                     # lb.ritz
    import lb                     const OBJECTS_DIR: StrView
    const OBJECTS_DIR: StrView        = "b/objects"
        = "a/objects"

When the module being compiled imports the other, both constants reach the
emitter: the imported one under its per-file name and its legacy private
view (AGAST #5478), the compiled file's own under the written name.  The
backing string and StrView globals used to carry the bare Ritz name, so
llvmlite rejected the second `.str.OBJECTS_DIR` (DuplicatedNameError).
Deckard hit it with four private `OBJECTS_DIR` consts, and its `rz build`
failed under every compiler that runs ritz0.

The names are internal: a reader reaches a const through `const_strviews`
by its Ritz name.  They are now suffixed per emit.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[2]        # projects/ritz
BUILD_PY = RITZ_ROOT / "build.py"

RITZ_TOML = """\
[package]
name = "privtest"
version = "0.1.0"
sources = ["lib"]

[[lib]]
name = "privtest_lib"
sources = ["lib"]
"""

LB_SRC = """\
const OBJECTS_DIR: StrView = "b/objects"

pub fn lb_objects() -> StrView
    OBJECTS_DIR
"""

LA_SRC = """\
import lb

const OBJECTS_DIR: StrView = "a/objects"

pub fn la_objects() -> StrView
    OBJECTS_DIR
"""


@pytest.mark.integration
def test_same_private_const_name_in_two_files(tmp_path):
    pkg = tmp_path / "privtest"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "ritz.toml").write_text(RITZ_TOML)
    (pkg / "lib" / "lb.ritz").write_text(LB_SRC)
    (pkg / "lib" / "la.ritz").write_text(LA_SRC)

    env = dict(os.environ)
    comp = subprocess.run(
        [sys.executable, str(BUILD_PY), "build", str(pkg),
         "--compiler", "ritz0", "--no-cache"],
        capture_output=True, text=True, timeout=600, env=env)
    assert comp.returncode == 0, comp.stdout + comp.stderr
