"""A freestanding [[bin]]'s profile opt-level reaches its object compile.

Every freestanding object (harland, indium, UEFI, a bare kernel) compiled at
clang's default -O0 whatever the profile said: `--release` and a declared
`opt-level` were silently ignored. The level is now one of the target's
clang flags, so it reaches the `.ll` -> object compile, the store key and the
binary's provenance. -O0 adds no flag, so an unoptimized build's objects and
keys are what they were.

The build tests stub the compiler (ritz0, and ritz1 through the
RITZ1_FAMILY_BINS stub) with one that writes a summing loop as IR, and run
the real clang on it: at -O2 clang folds the loop to its constant, at -O0
it does not, so the object itself shows which level the IR was compiled at.
"""

import importlib.util
import shutil
import stat
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

import cas  # noqa: E402
import manifest  # noqa: E402

# sum(0..100) = 4950 = 0x1356: the constant a -O2 compile folds the loop to.
SUM_IR = textwrap.dedent(
    """\
    define i64 @sum_to_100() {
    entry:
      br label %loop
    loop:
      %i = phi i64 [ 0, %entry ], [ %next, %loop ]
      %acc = phi i64 [ 0, %entry ], [ %acc2, %loop ]
      %acc2 = add i64 %acc, %i
      %next = add i64 %i, 1
      %done = icmp eq i64 %next, 100
      br i1 %done, label %exit, label %loop
    exit:
      ret i64 %acc2
    }
    define void @_start() {
      ret void
    }
    """
)
FOLDED = "$0x1356"

STUB = textwrap.dedent(
    """\
    #!{python}
    import sys
    args = sys.argv[1:]
    with open(args[args.index("-o") + 1], "w") as f:
        f.write({ir!r})
    """
)

needs_clang = pytest.mark.skipif(shutil.which("clang") is None, reason="clang not on PATH")
needs_objdump = pytest.mark.skipif(shutil.which("objdump") is None,
                                   reason="objdump not on PATH")


@pytest.fixture
def buildpy(tmp_path, monkeypatch):
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(tmp_path / "cas"))
    monkeypatch.delenv(cas.STATS_LOG_ENV, raising=False)
    spec = importlib.util.spec_from_file_location(
        f"ritz_buildpy_5515_{tmp_path.name}", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for compiler in ("ritz0", "ritz1_bootstrap", "ritz1"):
        mod.get_build_cache(compiler)._cache_dir = tmp_path / ".ritz-cache"
    return mod


def _bin(buildpy, pkg: Path, target: str, target_os: str = "", toml_extra: str = ""):
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "kern.ritz").write_text("fn _start()\n    return\n")
    os_line = f'target_os = "{target_os}"\n' if target_os else ""
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "fs_pkg"\nversion = "0.1.0"\n\n'
        f'[[bin]]\nname = "kern"\ntarget = "{target}"\n{os_line}'
        'freestanding = true\n' + toml_extra)
    config = tomllib.loads((pkg / "ritz.toml").read_text())
    (bin_config,) = buildpy.get_binaries(pkg, config)
    return bin_config


TARGETS = [("x86_64-unknown-none", "harland"), ("x86_64-unknown-none", ""),
           ("x86_64-unknown-uefi", "uefi")]
# A Harland program compiles at least at HARLAND_OPT_LEVEL, so level 0 is
# its profile's only on the others.
UNFLOORED = [t for t in TARGETS if t[1] != "harland"]


# --- the profile ------------------------------------------------------------


@pytest.mark.unit
def test_release_defaults_to_an_optimized_level():
    assert manifest.get_build_profile({}, "release")["opt_level"] == 2
    assert manifest.get_build_profile({}, None)["opt_level"] == 0


@pytest.mark.unit
@pytest.mark.parametrize("config", [
    {"profile": {"release": {"opt-level": 0}}},
    {"build": {"opt-level": 0}},
])
def test_a_declared_level_wins_over_the_release_default(config):
    assert manifest.get_build_profile(config, "release")["opt_level"] == 0


# --- the target -------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("target,target_os", UNFLOORED)
def test_every_freestanding_target_carries_the_level(buildpy, tmp_path, target, target_os):
    bin_config = _bin(buildpy, tmp_path / "p", target, target_os)
    for level in (1, 2, 3):
        flags = buildpy.freestanding_target(bin_config, opt_level=level).obj_flags
        assert f"-O{level}" in flags, flags


@pytest.mark.unit
def test_a_harland_program_compiles_at_least_at_o2(buildpy, tmp_path):
    bin_config = _bin(buildpy, tmp_path / "p", "x86_64-unknown-none", "harland")
    for level, flag in ((0, "-O2"), (1, "-O2"), (2, "-O2"), (3, "-O3")):
        flags = buildpy.freestanding_target(bin_config, opt_level=level).obj_flags
        assert [f for f in flags if f.startswith("-O")] == [flag], flags


@pytest.mark.unit
@pytest.mark.parametrize("target,target_os", UNFLOORED)
def test_level_zero_leaves_flags_and_store_key_unchanged(buildpy, tmp_path, target, target_os):
    bin_config = _bin(buildpy, tmp_path / "p", target, target_os)
    at_zero = buildpy.freestanding_target(bin_config, opt_level=0)
    assert at_zero == buildpy.freestanding_target(bin_config)
    assert not any(f.startswith("-O") for f in at_zero.obj_flags), at_zero.obj_flags
    assert buildpy.freestanding_target(bin_config, opt_level=2).key_flags != at_zero.key_flags


@pytest.mark.unit
def test_an_out_of_range_level_is_refused(buildpy, tmp_path):
    bin_config = _bin(buildpy, tmp_path / "p", "x86_64-unknown-none", "harland")
    with pytest.raises(ValueError, match="opt-level"):
        buildpy.freestanding_target(bin_config, opt_level=7)


@pytest.mark.integration
def test_the_level_is_part_of_the_binary_provenance(buildpy, tmp_path, monkeypatch):
    # The record names clang's version: a fresh memo asks clang for it here
    # rather than reusing another test's answer.
    monkeypatch.setattr(buildpy.producers, "_MEMO", {})
    bin_config = _bin(buildpy, tmp_path / "p", "x86_64-unknown-none")
    o0 = buildpy.freestanding_provenance(bin_config, [], "ritz0", "H", tmp_path)
    o2 = buildpy.freestanding_provenance(bin_config, [], "ritz0", "H", tmp_path, opt_level=2)
    assert o0 == buildpy.freestanding_provenance(bin_config, [], "ritz0", "H", tmp_path,
                                                 opt_level=0)
    assert o2 != o0, "a release build would reuse the -O0 binary"


# --- the build, through each compiler ---------------------------------------


def _stub_compilers(buildpy, tmp_path, monkeypatch):
    stub = tmp_path / "compiler_stub.py"
    stub.write_text(STUB.format(python=sys.executable, ir=SUM_IR))
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(buildpy, "RITZ0", stub)
    bins = {k: (stub, hint) for k, (_, hint) in buildpy.RITZ1_FAMILY_BINS.items()}
    monkeypatch.setattr(buildpy, "RITZ1_FAMILY_BINS", bins)


def _record_objects(buildpy, tmp_path, monkeypatch):
    """Every object compile as (flags, disassembly of the object it wrote)."""
    seen = []
    real = buildpy.compile_ll_to_obj

    def recording(ll_path, obj_path, src, flags=None):
        error = real(ll_path, obj_path, src, flags)
        text = ""
        if error is None:
            text = subprocess.run(["objdump", "-d", str(obj_path)], capture_output=True,
                                  text=True, check=True).stdout
        seen.append((list(flags or []), text))
        return error

    monkeypatch.setattr(buildpy, "compile_ll_to_obj", recording)
    return seen


@pytest.mark.integration
@needs_clang
@needs_objdump
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap", "ritz1"])
@pytest.mark.parametrize("release,toml_extra,level", [
    (True, "", "-O2"),
    (False, "\n[profile.debug]\nopt-level = 3\n", "-O3"),
    (False, "", None),
], ids=["release", "debug-declares-3", "debug"])
def test_the_profile_level_reaches_the_object_compile(
        buildpy, tmp_path, monkeypatch, compiler, release, toml_extra, level):
    bin_config = _bin(buildpy, tmp_path / "p", "x86_64-unknown-none", "", toml_extra)
    # clang's folding is the witness that the level arrived; a freestanding
    # -O2 would otherwise go to rllvm.
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    _stub_compilers(buildpy, tmp_path, monkeypatch)
    seen = _record_objects(buildpy, tmp_path, monkeypatch)
    config = tomllib.loads((tmp_path / "p" / "ritz.toml").read_text())
    profile = buildpy.get_build_profile(config, "release" if release else None)
    out = tmp_path / "out"
    out.mkdir()
    buildpy.compile_freestanding_binary(bin_config, out, tmp_path / "p", use_cache=False,
                                        profile=profile, source_roots=["src"],
                                        compiler=compiler)  # link outcome irrelevant
    assert len(seen) == 1, "the module was not compiled to an object"
    flags, disassembly = seen[0]
    levels = [f for f in flags if f.startswith("-O")]
    assert levels == ([level] if level else []), flags
    if level:
        assert FOLDED in disassembly, f"{level} did not reach clang:\n{disassembly}"
    else:
        assert FOLDED not in disassembly, "an -O0 build was optimized"
