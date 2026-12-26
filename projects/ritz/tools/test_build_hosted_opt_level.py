"""`[bin.NAME.flags] opt-level` sets the level a hosted [[bin]]'s objects compile at.

A hosted object is clang's at -O2 unless its bin says otherwise; at level 0 it
is rllvm's. The level is one of the target's object flags, so it reaches the
object compile, the store key and the binary's provenance, and a bin that
declares none keeps the keys and the record it always had.
"""

import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

import cas  # noqa: E402
import producers  # noqa: E402

# What a store key reads for the host and its clang. Fixed, so a key spawns no
# `clang --version` on a host that has not remembered one: these are unit tests.
TARGET = "linux/x86_64/clang version 0 (test)"


@pytest.fixture
def buildpy(tmp_path, monkeypatch):
    monkeypatch.setattr(cas, "target_id", lambda: TARGET)
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(tmp_path / "cas"))
    monkeypatch.delenv("RITZ_OBJ_PRODUCER", raising=False)
    spec = importlib.util.spec_from_file_location("ritz_buildpy_hosted_opt", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.get_build_cache("ritz0")._cache_dir = tmp_path / ".ritz-cache"
    return mod


def _bin(buildpy, pkg: Path, flags: str = "", extra: str = ""):
    (pkg / "src").mkdir(parents=True, exist_ok=True)
    (pkg / "src" / "main.ritz").write_text("fn main() -> i32\n    0\n")
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "app"\n\n[[bin]]\nname = "app"\n'
        f'entry = "main::main"\n{extra}\n[bin.app.flags]\n{flags}')
    config = tomllib.loads((pkg / "ritz.toml").read_text())
    (bin_config,) = buildpy.get_binaries(pkg, config)
    return bin_config


@pytest.mark.unit
def test_an_undeclared_level_keeps_the_hosted_target(buildpy, tmp_path):
    bin_config = _bin(buildpy, tmp_path)
    assert bin_config.opt_level is None
    target = buildpy.hosted_target(bin_config.opt_level)
    assert target.obj_flags == buildpy.OBJ_CLANG_FLAGS
    assert target.key_flags is None, "a key other than the one every stored object has"
    assert buildpy.hosted_target(2).key_flags is None, "2 is the default, declared"


@pytest.mark.unit
def test_level_0_goes_to_rllvm_and_changes_the_store_key(buildpy, tmp_path, monkeypatch):
    monkeypatch.setattr(producers, "obj_identity", lambda flags: {"flags": list(flags)})
    bin_config = _bin(buildpy, tmp_path, "opt-level = 0\n")
    quick = buildpy.hosted_target(bin_config.opt_level)
    assert not [f for f in quick.obj_flags if f.startswith("-O")]
    assert producers.routes_to_rllvm(quick.obj_flags)
    cache = buildpy.get_build_cache("ritz0")
    cache.set_import_context(project_root=tmp_path)
    keys = {buildpy.cas_module_key(bin_config.src_path, cache, "ritz0", t.key_flags)
            for t in (buildpy.HOSTED, quick, buildpy.hosted_target(3))}
    assert None not in keys and len(keys) == 3


@pytest.mark.unit
def test_the_level_is_in_the_up_to_date_record(buildpy, tmp_path, monkeypatch):
    monkeypatch.setattr(producers, "obj_identity", lambda flags: {"flags": list(flags)})
    monkeypatch.setattr(producers, "link_identity", lambda: {"rld": "x"})
    src = _bin(buildpy, tmp_path).src_path

    def record(**level):
        return buildpy.hosted_provenance([src], "ritz0", "H", {}, **level)

    assert "opt_level" not in record()
    assert record(opt_level=0)["opt_level"] == 0
    binary = tmp_path / "app"
    binary.write_bytes(b"linked")
    buildpy.write_binary_manifest(binary, record())
    assert buildpy.binary_is_up_to_date(binary, record())
    assert not buildpy.binary_is_up_to_date(binary, record(opt_level=0))


@pytest.mark.unit
def test_a_level_outside_0_to_3_is_refused(buildpy, tmp_path, capsys):
    bin_config = _bin(buildpy, tmp_path, "opt-level = 4\n")
    built = buildpy.compile_binary("app", bin_config.src_path, tmp_path, pkg_dir=tmp_path,
                                   opt_level=bin_config.opt_level)
    assert built is None
    assert "app: opt-level 4 is not one of 0-3" in capsys.readouterr().err


@pytest.mark.unit
def test_a_freestanding_bins_level_replaces_the_profiles(buildpy, tmp_path):
    kernel = 'freestanding = true\ntarget = "x86_64-none-elf"\n'
    bin_config = _bin(buildpy, tmp_path, "opt-level = 1\n", kernel)
    assert "-O1" in buildpy.freestanding_target(bin_config, 3).clang_flags
    bin_config.target_os = "harland"
    assert "-O2" in buildpy.freestanding_target(bin_config, 3).clang_flags
