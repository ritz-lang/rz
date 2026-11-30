"""The test runner's `main` is named, not taken by first match.

A packaged ritzunit [[lib]] holds `src/bin_main.ritz` (the runner) and also
`src/bench_main.ritz` and `src/fuzz_main.ritz`, each defining `main`. Pulling
the archive with `ld -r -u main` takes whichever member `ar` lists first, so
the builder image, which links the packed archive, selected `bench_main` and
failed with `undefined reference to __ritz_bench_table`.

test_runner._runner_main_object selects `bin_main`'s member from the archive's
stamp. This builds an archive with three `main`s (bench first), a package
plan that says it is prebuilt, and links a plain runner: the link succeeds
only when bin_main was chosen. The synthetic archive keeps the test seconds
cheap; projects/builder/test.sh links the real packed ritzunit.
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RITZ = Path(__file__).resolve().parents[1]
for _dir in (str(RITZ), str(RITZ / "ritz0")):
    if _dir not in sys.path:
        sys.path.insert(0, _dir)

packages = importlib.import_module("packages")
package_link = importlib.import_module("package_link")
test_runner = importlib.import_module("test_runner")

needs_clang = pytest.mark.skipif(shutil.which("clang") is None,
                                 reason="clang not on PATH")

# bench_main first: `-u main` would take it, and its table is never defined.
_BENCH_MAIN = "extern long __ritz_bench_table(void);\n" \
              "int main(void) { return (int)__ritz_bench_table(); }\n"
_BIN_MAIN = "int main(void) { return 0; }\n"
_FUZZ_MAIN = "int main(void) { return 3; }\n"
_START = "extern int main(void);\nvoid _start(void) { (void)main(); }\n"


def _object(tmp_path: Path, name: str, source: str) -> Path:
    c = tmp_path / f"{name}.c"
    c.write_text(source)
    obj = tmp_path / f"{name}.o"
    result = subprocess.run(["clang", "-c", str(c), "-o", str(obj)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return obj


def _packed_plan(tmp_path: Path, monkeypatch) -> tuple:
    """A ritzunit package whose archive is packed, with bin_main stamped."""
    root = tmp_path / "ritzunit"
    (root / "src").mkdir(parents=True)
    (root / "ritz.toml").write_text(
        '[package]\nname = "ritzunit"\nversion = "0.1.0"\nsources = ["src"]\n')
    main_src = root / "src" / "bin_main.ritz"
    main_src.write_text("fn main() -> i32\n    0\n")
    bench_src = root / "src" / "bench_main.ritz"
    bench_src.write_text("fn main() -> i32\n    0\n")
    fuzz_src = root / "src" / "fuzz_main.ritz"
    fuzz_src.write_text("fn main() -> i32\n    0\n")
    monkeypatch.setattr(test_runner, "RITZUNIT_ROOT", root)
    monkeypatch.setattr(test_runner, "RITZUNIT_MAIN", main_src)

    objects = [_object(tmp_path, "bench_main", _BENCH_MAIN),
               _object(tmp_path, "bin_main", _BIN_MAIN),
               _object(tmp_path, "fuzz_main", _FUZZ_MAIN)]
    archive = root / "lib" / "hosted" / "libritzunit.a"
    archive.parent.mkdir(parents=True)
    result = subprocess.run(["ar", "rcs", str(archive), *[str(o) for o in objects]],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

    def stamp(member: str) -> packages.ModuleStamp:
        return packages.ModuleStamp(key="0" * 64, object_sha256="0" * 64,
                                    member=member)

    arc = packages.ArchiveInfo(
        profile="hosted", path="lib/hosted/libritzunit.a", archive_sha256="0" * 64,
        compiler="ritz0", compiler_fp="0" * 64, target="", triple="",
        object_flags={},
        modules={"src/bin_main.ritz": stamp("bin_main.o"),
                 "src/bench_main.ritz": stamp("bench_main.o"),
                 "src/fuzz_main.ritz": stamp("fuzz_main.o")})
    info = packages.PackageInfo(root, "ritzunit", "0.1.0", "0" * 64, {}, {},
                                (arc,))
    swap = package_link.Swap(info=info, modules=[main_src], archive=arc)
    return package_link.Plan(own=[], swaps=[swap]), {"bin": main_src,
                                                     "bench": bench_src,
                                                     "fuzz": fuzz_src}


@pytest.mark.integration
@needs_clang
def test_a_packed_archive_with_several_mains_links_a_test_runner(tmp_path, monkeypatch):
    plan, _drivers = _packed_plan(tmp_path, monkeypatch)
    out = tmp_path / "out"
    out.mkdir()

    objects, error = test_runner.build_runner_objects(
        str(out), {}, compiler="ritz0", plan=plan, sources=[])
    assert error is None, error

    start = _object(tmp_path, "start", _START)
    exe = tmp_path / "test"
    result = subprocess.run(["clang", "-nostdlib", "-no-pie", *objects,
                             str(start), "-o", str(exe)],
                            capture_output=True, text=True)
    # With `ld -r -u main` this fails: bench_main was pulled, and the table
    # __ritz_bench_table is nowhere. Naming bin_main's member links it.
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
@needs_clang
def test_a_shared_package_returns_its_main_to_the_final_link(tmp_path, monkeypatch):
    """A test that imports a ritzunit module links the archive, not a merge:
    its main must still be named, and returned rather than swallowed."""
    plan, drivers = _packed_plan(tmp_path, monkeypatch)
    out = tmp_path / "out"
    out.mkdir()

    objects, error = test_runner.build_runner_objects(
        str(out), {}, test_modules=[drivers["bin"]], compiler="ritz0",
        plan=plan, sources=[])
    assert error is None, error

    start = _object(tmp_path, "start", _START)
    exe = tmp_path / "test"
    result = subprocess.run(["clang", "-nostdlib", "-no-pie", *objects,
                             str(start), str(plan.swaps[0].path()), "-o", str(exe)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
@needs_clang
def test_the_selected_object_is_bin_main_not_the_first_member(tmp_path, monkeypatch):
    plan, drivers = _packed_plan(tmp_path, monkeypatch)
    swap = plan.swaps[0]

    obj, error = test_runner._runner_main_object(swap, str(tmp_path), {},
                                                 drivers["bin"])
    assert error is None, error
    symbols = subprocess.run(["nm", obj], capture_output=True, text=True)
    assert " T main" in symbols.stdout
    assert "__ritz_bench_table" not in symbols.stdout

    # The archive alone would answer bench_main, so this is not first match.
    listed = subprocess.run(["ar", "t", str(swap.path())],
                            capture_output=True, text=True).stdout.split()
    assert listed[0] == "bench_main.o"
    assert Path(obj).read_bytes() == (tmp_path / "bin_main.o").read_bytes()


@pytest.mark.integration
@needs_clang
def test_the_bench_and_fuzz_drivers_select_their_own_main(tmp_path, monkeypatch):
    """bench_runner and fuzz_runner share this path but root it at their own
    driver; the selection must follow the driver, not always bin_main."""
    plan, drivers = _packed_plan(tmp_path, monkeypatch)
    swap = plan.swaps[0]

    for key in ("bench", "fuzz"):
        obj, error = test_runner._runner_main_object(swap, str(tmp_path), {},
                                                     drivers[key])
        assert error is None, error
        assert Path(obj).read_bytes() == (tmp_path / f"{key}_main.o").read_bytes()
