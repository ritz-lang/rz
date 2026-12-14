"""An import error is located, in one wording, on all three compilers (AGAST #6407).

Goal 3 is "ritz1 rejects everything ritz0 rejects, with the same
diagnostics".  Two import errors fell short of it:

    import nosuch.mod             ritz0  Import error: Cannot find module: nosuch.mod
                                  ritz1  Error: Could not read import: nosuch.mod.ritz
                                         Error: Import resolution failed

    fn helper() ... (twice)       ritz0  Import error: Conflicting function definition
                                         for 'helper': defined in both t.ritz and t.ritz
                                  ritz1  Error: t.ritz:4: Conflicting ... (no column)

ritz0 said neither where, ritz1 said the module's file name rather than its
path, and both named one file twice.  Now each is `<file>:L:C: <message>`,
the same on every compiler:

    a module no root has          at its `import` (a `pub import`'s `import`),
                                  in the file that imports it:
                                  "Cannot find module: nosuch.mod"
    a fn defined twice            at the later definition:
                                  "Conflicting function definition for 'f':
                                  defined in both <earlier> and <later>", or
                                  "... defined twice in <file> (first at line N)"
                                  when both are in one file
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

# `<file>.ritz:L:C: [error: ]message`, after any `Import error: ` prefix.
_LOCATED = re.compile(r"(\S+\.ritz):(\d+):(\d+): (?:error: )?(.*)")

_PUB_HELPER = "pub fn helper() -> i32\n    1\n\npub fn fa() -> i32\n    helper()\n"

# name -> ({file: text}, (file, line, col), message); `{d}` is the directory.
ROWS = {
    "missing_in_main": (
        {"t": "import nosuch.mod\n\nfn main() -> i32\n    0\n"},
        ("t", 1, 1), "Cannot find module: nosuch.mod"),
    # The error is in the file with the `import`, not the main file.
    "missing_in_import": (
        {"a": "\nimport nosuch.mod\n\npub fn a_val() -> i32\n    0\n",
         "t": "import a\n\nfn main() -> i32\n    a_val()\n"},
        ("a", 2, 1), "Cannot find module: nosuch.mod"),
    # A re-export is located at its `import`, as ritz0's parser spans it.
    "missing_pub_import": (
        {"t": "pub import nosuch.mod\n\nfn main() -> i32\n    0\n"},
        ("t", 1, 5), "Cannot find module: nosuch.mod"),
    # The main file is registered after its imports, so its fn is the later.
    "fn_main_vs_import": (
        {"ma": _PUB_HELPER,
         "t": "import ma\n\nfn helper() -> i32\n    7\n\nfn main() -> i32\n    fa() + helper()\n"},
        ("t", 3, 1), "Conflicting function definition for 'helper': "
                     "defined in both {d}/ma.ritz and {d}/t.ritz"),
    "fn_import_vs_import": (
        {"ma": _PUB_HELPER,
         "mb": "\npub fn helper() -> i32\n    2\n\npub fn fb() -> i32\n    helper()\n",
         "t": "import ma\nimport mb\n\nfn main() -> i32\n    fa() + fb()\n"},
        ("mb", 2, 1), "Conflicting function definition for 'helper': "
                      "defined in both {d}/ma.ritz and {d}/mb.ritz"),
    "fn_twice_in_one_file": (
        {"t": "fn helper() -> i32\n    1\n\npub fn helper() -> i32\n    2\n\n"
              "fn main() -> i32\n    helper()\n"},
        ("t", 4, 1), "Conflicting function definition for 'helper': "
                     "defined twice in {d}/t.ritz (first at line 1)"),
    # Two variants gated to one target: the parser's own check.
    "fn_gated_twice": (
        {"t": '[[target_os = "linux"]]\nfn helper() -> i32\n    1\n\n'
              '[[target_os = "linux"]]\nfn helper() -> i32\n    2\n\n'
              "fn main() -> i32\n    helper()\n"},
        ("t", 6, 1), "Conflicting function definition for 'helper': "
                     "defined twice in {d}/t.ritz (first at line 2)"),
}


def _compile(compiler, tmp_path):
    src, ll = tmp_path / "t.ritz", tmp_path / f"t_{compiler}.ll"
    # Only the test's own directory: `nosuch.mod` is found under no root.
    env = dict(os.environ, RITZ_PATH=str(tmp_path))
    args = [str(src), "-o", str(ll)]
    if compiler == "ritz0":
        return run_ritz0(args, cwd=tmp_path, env=env, timeout=300)
    binary = RITZ1_BUILD / compiler
    # Never skip: the gate builds both ritz1 binaries before pytest.
    assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    return subprocess.run([str(binary)] + args, cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=300)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", list(ROWS))
def test_import_error_is_located(compiler, row, tmp_path):
    files, (where, line, col), message = ROWS[row]
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)
    proc = _compile(compiler, tmp_path)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"{compiler} accepted {row}:\n{out}"
    located = [m.groups() for m in map(_LOCATED.search, out.splitlines()) if m]
    want = (str(tmp_path / f"{where}.ritz"), str(line), str(col), message.format(d=tmp_path))
    assert located and located[0] == want, f"{compiler}: want {want}:\n{out}"
