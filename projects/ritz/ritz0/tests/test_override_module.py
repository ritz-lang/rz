"""AGAST #4978: clang never overrides a Ritz module's target triple.

clang warns `-Woverride-module` when the `target triple` a .ll declares is not
the one clang compiles for.  Two causes printed it once per ritz1 module:

- ritz1 wrote `x86_64-unknown-linux-gnu` whatever its `--target` said, so a
  harland module (clang `--target=x86_64-unknown-none`) or a kernel module
  (`x86_64-none-elf`) declared a Linux triple;
- a hosted `.ll` reached clang with no `--target`, so clang used its own
  default (`x86_64-pc-linux-gnu` on Ubuntu) over the module's.

The fix makes the two agree instead of silencing the warning: ritz1 emits the
triple it compiles for (and keys its IR cache on it), and every hosted
`clang -c` of a `.ll` passes `--target=` the triple the module declares.  No
command may silence the warning (`-Wno-` plus its name) to hide a mismatch again.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import test_table_rows as table_rows

RITZ_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = RITZ_ROOT.parents[1]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
if str(RITZ_ROOT) not in sys.path:
    sys.path.insert(0, str(RITZ_ROOT))

import build_pipeline  # noqa: E402
from manifest import BinaryConfig  # noqa: E402

HOSTED = build_pipeline.HOSTED_TRIPLE
TRIPLE_LINE = re.compile(r'^target triple = "([^"]*)"$', re.M)
# Spelled in two halves so this file is not a hit for its own search.
SILENCER = "-Wno-" + "override-module"

SRC = "fn add(a: i64, b: i64) -> i64\n    a + b\n"


def _triple(ll: Path) -> str:
    found = TRIPLE_LINE.findall(ll.read_text())
    assert len(found) == 1, f"{ll}: want one `target triple` line, got {found}"
    return found[0]


def _freestanding(target: str, target_os: str = "") -> build_pipeline.Target:
    return build_pipeline.freestanding_target(BinaryConfig(
        name="b", src_path=Path("main.ritz"), additional_sources=[],
        freestanding=True, target=target, target_os=target_os))


# The targets a module is built for: hosted, harland userspace, the kernel.
TARGETS = {
    "hosted": build_pipeline.HOSTED,
    "harland": _freestanding("x86_64-unknown-none", "harland"),
    "kernel": _freestanding("x86_64-none-elf", "harland"),
}


# Spellings clang rewrites, or keeps, before comparing a module's triple.
SPELLINGS = (
    "x86_64-none-elf", "x86_64-unknown-none", "x86_64-unknown-none-elf",
    "x86_64-unknown-linux-gnu", "x86_64-linux-gnu", "x86_64-linux",
    "x86_64-pc-linux-gnu", "x86_64-unknown-windows-gnu", "x86_64-unknown-uefi")

SHIMS = sorted((RITZ_ROOT / "runtime").glob("ritz_start*.ll"))
RITZ1S = ("ritz1_bootstrap", "ritz1_selfhosted")


def _normalize_triple_spells_triples_as_clang_does(triple):
    clang = subprocess.run(["clang", f"--target={triple}", "-print-target-triple"],
                           capture_output=True, text=True, timeout=60)
    assert clang.returncode == 0, clang.stderr
    assert build_pipeline.normalize_triple(triple) == clang.stdout.strip()


def _no_command_silences_the_warning():
    """A mismatch is fixed, never hidden: no tracked file passes the flag."""
    hits = subprocess.run(["git", "grep", "-n", "-F", "-e", SILENCER],
                          cwd=REPO_ROOT, capture_output=True, text=True)
    assert hits.returncode == 1, f"{SILENCER} is back:\n{hits.stdout}"


def _hosted_object_flags_name_the_module_triple():
    assert f"--target={HOSTED}" in build_pipeline.OBJ_CLANG_FLAGS


def _the_hosted_shim_declares_the_hosted_triple():
    assert _triple(RITZ_ROOT / "runtime" / "ritz_start.x86_64.ll") == HOSTED


def _each_shim_compiles_for_the_triple_it_declares(shim, work):
    flags = build_pipeline.runtime_obj_flags(shim)
    assert f"--target={_triple(shim)}" in flags
    obj = subprocess.run(["clang", *flags, str(shim), "-o", str(work / "s.o")],
                         capture_output=True, text=True, timeout=300)
    assert obj.returncode == 0 and obj.stderr == "", obj.stderr


def _ritz1_makefile_compiles_every_ll_for_the_hosted_triple():
    """`make -C ritz1` compiles .ll by hand, outside build_pipeline."""
    make = (RITZ_ROOT / "ritz1" / "Makefile").read_text()
    recipes = [ln.strip() for ln in make.splitlines() if ln.startswith("\t")
               and re.search(r"(\bclang\b|\$\(CLANG_OBJ\)).*\s-c\b", ln)]
    assert len(recipes) >= 3, f"ritz1/Makefile's .ll compiles moved: {recipes}"
    for line in recipes:
        assert line.startswith("$(CLANG_OBJ) "), line
    assert re.search(rf"^CLANG_OBJ\s*=\s*clang --target={re.escape(HOSTED)}\s*$",
                     make, re.M), "CLANG_OBJ must name the hosted triple"


def _ritz1_binary(name: str) -> Path:
    binary = RITZ1_BUILD / name
    # Never skip (#1327): the gate builds both ritz1 binaries before pytest.
    assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    return binary


def _ritz1(binary: Path, work: Path, out: Path, target: build_pipeline.Target):
    src = work / "main.ritz"
    src.write_text(SRC)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT), RITZ_CACHE_DIR=str(work / "cache"))
    comp = subprocess.run([str(binary), str(src), "-o", str(out), *target.compiler_args()],
                          cwd=work, env=env, capture_output=True, text=True, timeout=300)
    assert comp.returncode == 0, comp.stdout + comp.stderr


def _clang_compiles_ritz1_output_without_a_warning(compiler, name, work):
    """The module's triple is its target's, and clang, given the build's own
    object flags, says nothing at all about it."""
    target = TARGETS[name]
    ll = work / "m.ll"
    _ritz1(_ritz1_binary(compiler), work, ll, target)
    assert _triple(ll) == (target.triple or HOSTED)
    obj = subprocess.run(["clang", *target.obj_flags, str(ll), "-o", str(work / "m.o")],
                         capture_output=True, text=True, timeout=300)
    assert obj.returncode == 0 and obj.stderr == "", f"{name}: {obj.stderr}"


def _ritz1_cache_keys_on_the_triple(compiler, work):
    """Two freestanding triples share every other cache input (both are
    `-none-`): the second compile must not reuse the first one's IR."""
    ll = work / "m.ll"
    for triple in ("x86_64-none-elf", "x86_64-unknown-none"):
        target = _freestanding(triple)
        _ritz1(_ritz1_binary(compiler), work, ll, target)
        assert _triple(ll) == target.triple


def _checks(tmp_path: Path) -> dict:
    """{row id: check}, each id the test it was (`name[param]`), each check
    with its own directory."""
    def work(rid: str) -> Path:
        d = tmp_path / re.sub(r"[^\w.-]+", "_", rid)
        d.mkdir()
        return d

    checks = {}
    for t in SPELLINGS:
        checks[f"normalize_triple_spells_triples_as_clang_does[{t}]"] = (
            lambda t=t: _normalize_triple_spells_triples_as_clang_does(t))
    for fn in (_no_command_silences_the_warning,
               _hosted_object_flags_name_the_module_triple,
               _the_hosted_shim_declares_the_hosted_triple,
               _ritz1_makefile_compiles_every_ll_for_the_hosted_triple):
        checks[fn.__name__.lstrip("_")] = fn
    for shim in SHIMS:
        rid = f"each_shim_compiles_for_the_triple_it_declares[{shim.name}]"
        checks[rid] = lambda shim=shim, rid=rid: (
            _each_shim_compiles_for_the_triple_it_declares(shim, work(rid)))
    for compiler in RITZ1S:
        for name in TARGETS:
            rid = f"clang_compiles_ritz1_output_without_a_warning[{compiler}-{name}]"
            checks[rid] = lambda c=compiler, n=name, rid=rid: (
                _clang_compiles_ritz1_output_without_a_warning(c, n, work(rid)))
        rid = f"ritz1_cache_keys_on_the_triple[{compiler}]"
        checks[rid] = lambda c=compiler, rid=rid: (
            _ritz1_cache_keys_on_the_triple(c, work(rid)))
    return checks


# One table, every row the test it was (AGAST #5005's collapse, for the
# suite cap): a failure names each row that broke.
@pytest.mark.integration
def test_no_module_triple_is_overridden(ritz1_bin, tmp_path):
    table_rows.assert_checks("override-module", _checks(tmp_path))
