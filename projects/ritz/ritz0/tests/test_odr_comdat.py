"""AGAST #201: an ODR definition (`linkonce_odr` / `weak_odr`) is in a comdat.

A monomorph was defined `linkonce_odr` in every object that instantiates it
(ritz0 is_monomorphized, ritz1 fn_linkage), and the linker was meant to keep
one copy.  On ELF it does: a linkonce definition is a weak symbol.  ritz0's
copies are `internal` now, each object's own; ritz1's are `linkonce_odr` under
a symbol that ends in a digest of their code, so the two `pick$Box` of two
types `Box` (LANGUAGE_SPEC §15.3) are two symbols.  On COFF
(a `*-uefi` [[bin]] compiles for x86_64-windows-gnu) a definition without a
comdat lowers to a plain weak external, and lld-link refuses two of them:

    lld-link: error: duplicate symbol: vec_push$u8

harland's hwinv hit this when ritzlib.io and ritzlib.string both came to
instantiate `Vec<u8>`.  Clang puts every C++ inline/template definition in a
same-named `comdat any` for this reason, on every target; both compilers now
do the same for every ODR function.  Globals do not get one: their comdat
groups would match by name across unrelated modules (see the last test).

    # g.ritz                 # a.ritz               # b.ritz
    pub fn ident<T>(v: T)    pub fn a_val() -> i64  pub fn b_val() -> i64
        -> T                     ident<i64>(20)         ident<i64>(22)
        v

Each of a.o and b.o defines `ident$i64`; the UEFI link must accept both.
(The real pair below also prints and checks an addition.)
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import test_ir
from test_ref_into_value import COMPILERS

pytestmark = [pytest.mark.xdist_group("tree"), pytest.mark.integration]

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BINS = {
    "ritz1_bootstrap": RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap",
    "ritz1": RITZ_ROOT / "ritz1" / "build" / "ritz1",
}

sys.path.insert(0, str(RITZ_ROOT))
from build_pipeline import find_llvm_tool

G = """\
pub fn ident<T>(v: T) -> T
    v
"""

A = """\
import g

pub fn a_val(n: i64) -> i64
    print("a\\n")
    ident<i64>(n + 20)
"""

B = """\
import g

pub fn b_val(n: i64) -> i64
    print("b\\n")
    ident<i64>(n + 22)
"""

MAIN = """\
import a
import b

pub fn efi_main(image: u64, table: *u8) -> u64
    (a_val(0) + b_val(0)) as u64
"""


def _build_uefi(pkg: Path, compiler: str) -> subprocess.CompletedProcess:
    src = pkg / "src"
    src.mkdir(parents=True)
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "odr"\nversion = "0.1.0"\n\n'
        '[[bin]]\nname = "odr"\nentry = "main::efi_main"\n'
        'target = "x86_64-unknown-uefi"\nfreestanding = true\n'
        'sources = ["src"]\n')
    for name, text in (("g", G), ("a", A), ("b", B), ("main", MAIN)):
        (src / f"{name}.ritz").write_text(text)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    return subprocess.run(
        ["python3", str(RITZ_ROOT / "build.py"), "build", str(pkg), "--no-cache",
         "--compiler", compiler],
        cwd=pkg, env=env, capture_output=True, text=True, timeout=600, check=False)


def test_a_monomorph_in_two_objects_links_for_uefi(tmp_path):
    """So do the weak stdout hooks each object's print and overflow check
    bring (ritz_platform_stdout_write, ritz_platform_stdout_release)."""
    if find_llvm_tool("lld-link") is None:
        pytest.skip("lld-link not installed (the build reports it as a setup miss)")
    for compiler in COMPILERS:
        proc = _build_uefi(tmp_path / compiler, compiler)
        out = f"{compiler}: {(proc.stdout + proc.stderr)[-3000:]}"
        assert "duplicate symbol" not in out, out
        assert proc.returncode == 0, out


def _emit_ir(compiler: str, src: Path, out: Path) -> str:
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        cmd = ["python3", str(RITZ_ROOT / "ritz0" / "ritz0.py"), "--no-runtime",
               str(src), "-o", str(out)]
    else:
        cmd = [str(RITZ1_BINS[compiler]), str(src), "-o", str(out)]
    proc = subprocess.run(cmd, cwd=out.parent, env=env, capture_output=True,
                          text=True, timeout=600, check=False)
    assert proc.returncode == 0 and out.exists(), proc.stdout[-2000:] + proc.stderr[-2000:]
    return out.read_text()


_ODR_DEFINE = re.compile(
    r'^define (?:linkonce_odr|weak_odr) [^\n]*?@("[^"]+"|[-\w.$]+)\(([^\n]*)$', re.MULTILINE)
_ODR_GLOBAL = re.compile(r'^@("[^"]+"|[-\w.$]+) = (?:linkonce_odr|weak_odr) ([^\n]*)$', re.MULTILINE)


def test_every_odr_definition_has_its_comdat(tmp_path):
    """ritzlib.string instantiates Vec<u8>: its object carries its own copies,
    ritz0's internal and ritz1's one-definition.  Every ODR function is in its
    comdat.

    Functions only.  A comdat group is matched by name across objects, and
    globals of unrelated modules share names (`g_out`, every test file's
    capture buffer); the ritzunit runner localizes its own copy, so a test's
    group was discarded and its references bound to nothing (`@g_out[0]`
    became 0 -- every capture test SIGSEGVd).  Since AGAST #5027 a global
    is not ODR at all: external or internal, in its own module only.
    """
    for compiler in COMPILERS:
        _check_comdats(tmp_path, compiler)


def _check_comdats(tmp_path, compiler):
    ir = _emit_ir(compiler, RITZ_ROOT / "ritzlib" / "string.ritz", tmp_path / "string.ll")
    comdats = set(re.findall(r'^\$("[^"]+"|[-\w.$]+) = comdat any$', ir, re.MULTILINE))
    defines = _ODR_DEFINE.findall(ir)
    linkage = "internal" if compiler == "ritz0" else "linkonce_odr"
    assert re.search(rf'^define {linkage} [^\n]*@"?Vec\$u8_push"?\(',
                     test_ir.plain_instances(ir), re.MULTILINE), \
        f"expected ritzlib.string's own {linkage} Vec$u8_push"
    for name, rest in defines:
        assert re.search(r'\bcomdat\b', rest), f"@{name} has no comdat: {rest[:200]}"
        assert name in comdats, f"no `${name} = comdat any` for @{name}"
    # ritz1, as ritz0, defines a global only in its own
    # module, external or internal: none is ODR, so none can join a group.
    # memory.ritz defines some.
    ir = _emit_ir(compiler, RITZ_ROOT / "ritzlib" / "memory.ritz", tmp_path / "memory.ll")
    assert re.search(r'^@\S+ = (?:internal )?global ', ir, re.MULTILINE), \
        "expected ritzlib.memory to define its globals"
    assert not _ODR_GLOBAL.findall(ir), _ODR_GLOBAL.findall(ir)
    assert not re.search(r'^@\S+ = [^\n]*global [^\n]*, comdat', ir, re.MULTILINE)
