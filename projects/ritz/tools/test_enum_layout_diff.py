"""The enum-layout differential harness (AGAST #5383).

#5336 and #5341 are one class: an enum payload's declared aggregate is lost.
ritz1 stored `Some(t.cells[i])`'s `%Cell` as `i64` (#5336), and ritz0 picked
the wrong `Option<Struct>` monomorph (#5341), so a field read came from the
wrong offset.  This test compiles `enum_layout/corpus/*.ritz` with ritz0 and
ritz1, links and runs both, and compares what the program printed,
the tag widths, and the IR's declared payload store types.  ritz0 is the
reference; `enum_layout/expected.json` is its recorded result.

A fixture whose `known_fail` entry names an open ticket is expected to
disagree today (strict: a fixture that now agrees fails until the entry is
removed, like known-failures/*.toml).  `driver.payload_store_violations` is
the "a scalar replaced the aggregate" check, pinned by a pure unit test so it
holds even where the toolchain is absent.

Skipped (non-gating) when clang, a built ritz1, or the runtime
start object is absent: it links and runs real binaries, and tools/ runs
before the gate's ritz1 build.  `make enum-layout-diff` builds them first and
runs this file alone.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "enum_layout_driver", _HERE / "enum_layout" / "driver.py")
driver = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = driver  # dataclasses resolves the defining module
_spec.loader.exec_module(driver)

EXPECTED = driver.load_expected()["fixtures"]
_REFERENCE_KEYS = ("status", "rc", "stdout", "detail", "payload_stores", "tags")

_TOOLCHAIN_MISSING = (
    shutil.which("clang") is None
    or driver.executable("ritz1") is None
    or driver.start_object() is None
)
needs_toolchain = pytest.mark.skipif(
    _TOOLCHAIN_MISSING,
    reason="needs clang, a built ritz1 and the runtime start object "
           "(make enum-layout-diff builds them)",
)


def _divergences(reference: dict, observed: driver.Observation) -> list[str]:
    """How ritz1's result differs from ritz0's recorded one."""
    problems: list[str] = []
    if not (observed.status == reference["status"]
            and observed.rc == reference["rc"]
            and observed.stdout == reference["stdout"]):
        problems.append(
            f"ritz1 {observed.status} rc={observed.rc} "
            f"stdout={observed.stdout!r}, ritz0 {reference['status']} "
            f"rc={reference['rc']} stdout={reference['stdout']!r}")
        if observed.detail:
            problems.append(f"  {observed.detail}")
    for line, why, text in observed.violations:
        problems.append(f"IR line {line}: {why}: {text.strip()}")
    for name, width in reference["tags"].items():
        if "$" in name:
            continue  # a generic instantiation's spelling differs per compiler
        got = observed.tags_all.get(name)
        if got != width:
            problems.append(f"enum {name}: {got}-bit tag, ritz0 {width}")
    return problems


@pytest.mark.unit
def test_detector_flags_a_scalar_store_of_an_aggregate():
    """The #5336 shape: a `%Cell` loaded then stored as `i64` (opaque `ptr`)."""
    ir = (
        'target triple = "x86_64-unknown-linux-gnu"\n'
        '%"struct.Cell" = type { i64, [4 x i8] }\n'
        "define void @f(ptr %p) {\n"
        '  %.v = load %"struct.Cell", ptr %p\n'
        "  store i64 %.v, ptr %p\n"
        "  ret void\n"
        "}\n")
    found = driver.payload_store_violations(ir)
    assert len(found) == 1, found
    line, why, _ = found[0]
    assert line == 5 and "scalar i64" in why and "Cell" in why, found


@pytest.mark.unit
def test_detector_reads_a_register_by_its_own_definition():
    """`%.v` is an array in @f and an `i8` in @g: g's store is fine."""
    ir = (
        "define [4 x i8] @f(ptr %p) {\n"
        "  %.v = load [4 x i8], ptr %p\n"
        "  ret [4 x i8] %.v\n"
        "}\n"
        "define void @g(ptr %p, i64 %n) {\n"
        "  %.v = trunc i64 %n to i8\n"
        "  store i8 %.v, ptr %p\n"
        "  ret void\n"
        "}\n")
    assert driver.payload_store_violations(ir) == ()


@pytest.mark.unit
def test_detector_flags_a_scalar_into_a_typed_aggregate_pointer():
    ir = (
        '%"struct.Cell" = type { i64, [4 x i8] }\n'
        'define void @f(%"struct.Cell"* %p) {\n'
        '  store i64 7, %"struct.Cell"* %p\n'
        "  ret void\n"
        "}\n")
    found = driver.payload_store_violations(ir)
    assert found and "aggregate pointer" in found[0][1], found


@pytest.mark.unit
def test_detector_accepts_a_scalar_store_into_a_scalar_pointer():
    ir = "define void @g(i64* %p) {\n  store i64 7, i64* %p\n  ret void\n}\n"
    assert driver.payload_store_violations(ir) == ()


@needs_toolchain
@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_enum_layout_matches_ritz0(tmp_path, name):
    source = driver.CORPUS / f"{name}.ritz"
    reference = EXPECTED[name]

    ritz0 = driver.observe("ritz0", source, tmp_path / "ritz0")
    expected_now = {key: reference[key] for key in _REFERENCE_KEYS}
    assert ritz0.reference() == expected_now, (
        f"{name}: ritz0's result changed; regenerate "
        f"tools/enum_layout/expected.json with --write-expected")
    assert not ritz0.violations, (
        f"{name}: ritz0 emitted an invalid payload store: {ritz0.violations}")

    ritz1 = driver.observe("ritz1", source, tmp_path / "ritz1")
    problems = _divergences(reference, ritz1)
    known = reference.get("known_fail")
    if known:
        assert problems, (
            f"{name} now agrees with ritz0; remove its known_fail entry "
            f"(AGAST #{known['ticket']}) and regenerate expected.json")
        return
    assert not problems, (
        f"{name}: ritz1 diverges from ritz0:\n" + "\n".join(problems))
