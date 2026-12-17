"""A generic instance only a pointer global names is defined where a generic fn reads it (AGAST #6700).

    var g_box: *Box<i64> = null
    pub fn read<T>(x: T) -> i64
        (*g_box).get()        # ritz1: "Cannot call method 'get' on unknown type"

A generic fn's body is emitted in the module that instantiates it, so there
the only thing naming `Box<i64>` is the imported global's type.  ritz1's
monomorphiser registered a global's instance from its by-value type name
only; a `*S<T>` global keeps `S<T>` as its pointee, so the instantiating
module never had `Box$i64` and the method call (or a field read) through
the global found no struct.

Each row is `lib.ritz` and a `main.ritz` that imports it and instantiates
`read`, each compiled on its own as build.py does, so only the separate
compile shows the bug.  `pad` comes first, so a read at the wrong offset
returns the wrong word, not 41.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]


def _lib(body):
    """lib.ritz: `g_box` points at a Box<i64> holding 41; `read<T>` is `body`."""
    return ("pub struct Box<T>\n    pad: i64\n    v: T\n"
            "impl<T> Box<T>\n    fn get(self: *Box<T>) -> T\n        self.v\n"
            "var g_words: [2]i64\nvar g_box: *Box<i64> = null\n"
            "pub fn init()\n    g_words[1] = 41\n    g_box = @&g_words[0] as *Box<i64>\n"
            f"pub fn read<T>(x: T) -> i64\n{body}")


MAIN = "import lib\nfn main() -> i32\n    init()\n    (read<i32>(1) + 1) as i32\n"

# name -> lib.ritz; each exits 42.
ROWS = {
    # The ticket's repro: a method call through the dereferenced global.
    "method": _lib("    (*g_box).get()\n"),
    # ... and through the pointer, auto-dereferenced: this one compiled, but
    # called a `Box$i64_get` no module defined, so it would not link.
    "method_through_pointer": _lib("    g_box.get()\n"),
    # A field read through the global, auto-dereferenced.
    "field": _lib("    g_box.v\n"),
}


def _compile(request, compiler, src, work):
    ll = work / f"{src.stem}.ll"
    env = dict(os.environ, RITZ_PATH=f"{work}:{RITZ_ROOT}", RITZ_CACHE_DIR=str(work / "cas"))
    if compiler == "ritz0":
        proc = run_ritz0(["--no-runtime", str(src), "-o", str(ll)], cwd=work, env=env,
                         timeout=300)
    else:
        request.getfixturevalue("ritz1_bin")
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(src), "-o", str(ll)], cwd=work, env=env,
                              capture_output=True, text=True, timeout=300, check=False)
    assert proc.returncode == 0, f"{compiler} refused {src.name}:\n{(proc.stdout + proc.stderr)[-2000:]}"
    return ll


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(ROWS))
def test_a_pointer_globals_instance_is_defined(request, tmp_path, compiler, name):
    (tmp_path / "lib.ritz").write_text(ROWS[name])
    (tmp_path / "main.ritz").write_text(MAIN)
    lls = [_compile(request, compiler, tmp_path / f"{m}.ritz", tmp_path) for m in ("lib", "main")]
    exe = tmp_path / "prog"
    link = fast_link.clang(["clang", "-w", *map(str, lls), str(RITZ_START), "-o", str(exe),
                            "-nostdlib"], cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}, {name}: would not link:\n{link.stderr[-2000:]}"
    assert subprocess.run([str(exe)], check=False, timeout=60).returncode == 42, f"{compiler}, {name}"
