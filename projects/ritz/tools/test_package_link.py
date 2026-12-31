"""The link swap: a package's prebuilt archive in place of its modules (AGAST #4866).

docs/PACKAGES.md §4 and "Slices" item 4. A build that reaches a package's
modules checks the package's archive for this binary's profile: the
cheap fields (compiler, its fingerprint, the target, the object flags,
the packed-against dependencies), then every module's CAS key against
the stamp `rz lib pack` recorded. Equal: none of the package's modules is
compiled and the archive is linked. Any difference: they are compiled
from the shipped source, archived into a scratch `lib<name>.a`, and that
is linked the same way, so the two binaries are byte-equal. compile_binary,
the test runner and compile_freestanding_binary all do it.

`pk` (test_packages' fixture: two modules, a private fn) is packed with
ritz0 once per module and installed into a fresh root per test.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RITZ = Path(__file__).resolve().parents[1]
for d in (str(RITZ), str(RITZ / "ritz0"), str(RITZ / "tools")):
    if d not in sys.path:
        sys.path.insert(0, d)

# By name: test_tools_requirements reads a bare import as a third-party dep.
bp = importlib.import_module("build_pipeline")
package_link = importlib.import_module("package_link")
packages = importlib.import_module("packages")
package_import_namespaces = importlib.import_module("resolve").package_import_namespaces
_pk = importlib.import_module("test_packages")   # pk, its pack and install
_fixture_package, _run, _write = _pk._fixture_package, _pk._run, _pk._write

needs_clang = pytest.mark.skipif(shutil.which("clang") is None, reason="clang not on PATH")
GROUP = pytest.mark.xdist_group("package_link_4866")


# --- profiles and link lines: no compiler ------------------------------------

@pytest.mark.unit
def test_a_profile_is_hosted_or_the_target_os_and_its_flags_hash():
    assert package_link.profile_name(None) == "hosted"
    flags = {"freestanding": True, "target_os": "harland", "clang": ["-O2"]}
    blob = json.dumps(flags, sort_keys=True, separators=(",", ":")).encode()
    assert package_link.profile_name(flags) == (
        "harland-" + hashlib.sha256(blob).hexdigest()[:8])


def _info(tmp_path: Path, profiles=("hosted",), deps=None) -> packages.PackageInfo:
    arcs = tuple(packages.ArchiveInfo(
        profile=p, path=f"lib/{p}/libq.a", archive_sha256="0" * 64, compiler="ritz0",
        compiler_fp="f" * 64, target="t", triple="x", object_flags={}, modules={})
        for p in profiles)
    return packages.PackageInfo(tmp_path, "q", "1.0.0", "s" * 64, {}, deps or {}, arcs)


# Each cheap check, as (key_flags, compiler, compiler_fp, what its reason says).
CHEAP_CHECKS = [
    ({"freestanding": True, "target_os": "harland", "clang": []}, "ritz0", "f" * 64,
     "no harland-"),
    (None, "ritz1_bootstrap", "f" * 64, "packed by ritz0, this build uses ritz1"),
    (None, "ritz0", "e" * 64, "packed by ritz0 ffffffffffff, this ritz0 is eeeeeeeeeeee"),
]


@pytest.mark.unit
def test_the_cheap_checks_name_their_reason(tmp_path):
    for key_flags, compiler, fp, needle in CHEAP_CHECKS:
        arc, why = package_link.check(_info(tmp_path), [], key_of=lambda p: None,
                                      compiler=compiler, compiler_fp=fp, key_flags=key_flags,
                                      in_build={})
        assert arc is None and needle in why, (needle, why)


@pytest.mark.unit
def test_a_mismatched_dependency_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(package_link.cas, "target_id", lambda: "t")
    info = _info(tmp_path, deps={"base": {"version": "1.0.0", "source_sha256": "a" * 64}})
    other = _info(tmp_path)
    other = packages.PackageInfo(**{**other.__dict__, "name": "base", "version": "1.0.1",
                                    "source_sha256": "b" * 64})
    arc, why = package_link.check(info, [], key_of=lambda p: None, compiler="ritz0",
                                  compiler_fp="f" * 64, key_flags=None,
                                  in_build={"base": other})
    assert arc is None
    assert why == ("packed against base 1.0.0 (aaaaaaaaaaaa), "
                   "this build has base 1.0.1 (bbbbbbbbbbbb)"), why


def _capture_steps(monkeypatch) -> list:
    cmds = []

    def step(cmd, **kw):
        cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(bp.bounded_run, "step", step)
    return cmds


@pytest.mark.unit
def test_archives_link_after_the_objects(tmp_path, monkeypatch):
    """rld resolves archives as one group: they follow the objects, with no
    group flags."""
    cmds = _capture_steps(monkeypatch)
    rld = tmp_path / "rld"
    rld.write_text("#!/bin/sh\n")
    rld.chmod(0o755)
    monkeypatch.setenv("RITZ_RLD", str(rld))
    monkeypatch.delenv("RITZ_LINK_PRODUCER", raising=False)
    a, b = tmp_path / "liba.a", tmp_path / "libb.a"
    assert bp.link_hosted(tmp_path / "bin", tmp_path / "rt.o", [tmp_path / "x.o"],
                          {"opt_level": 0}, archives=[a, b])
    cfg = bp.BinaryConfig(name="k", src_path=tmp_path / "k.ritz", additional_sources=[],
                          freestanding=True)
    assert bp.link_freestanding_elf(cfg, tmp_path / "k.elf", [tmp_path / "x.o"],
                                    archives=[a, b])
    hosted, elf = cmds
    assert hosted[-3:] == [str(tmp_path / "x.o"), str(a), str(b)]
    assert elf[-3:] == [str(tmp_path / "x.o"), str(a), str(b)]


@pytest.mark.unit
def test_a_named_linker_script_that_is_missing_fails_the_link(tmp_path, monkeypatch, capsys):
    """A bin whose manifest names a script the tree lacks fails with the
    path, under either producer, instead of linking at the no-script
    layout."""
    rld = tmp_path / "rld"
    rld.write_text("#!/bin/sh\n")
    rld.chmod(0o755)
    monkeypatch.setenv("RITZ_RLD", str(rld))
    cmds = _capture_steps(monkeypatch)
    for producer in ("rld", "ld"):
        monkeypatch.setenv("RITZ_LINK_PRODUCER", producer)
        script = tmp_path / f"{producer}.ld"
        cfg = bp.BinaryConfig(name="k", src_path=tmp_path / "k.ritz", additional_sources=[],
                              freestanding=True, linker_script=script)
        cmds.clear()
        assert not bp.link_freestanding_elf(cfg, tmp_path / "k.elf", [tmp_path / "x.o"])
        assert cmds == []
        assert str(script) in capsys.readouterr().err
        script.write_text("ENTRY(main)\n")
        assert bp.link_freestanding_elf(cfg, tmp_path / "k.elf", [tmp_path / "x.o"])
        assert cmds[0][cmds[0].index("-T") + 1] == str(script)


@pytest.mark.unit
def test_archives_link_in_a_group_after_the_objects_under_ld(tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_LINK_PRODUCER", "ld")
    cmds = _capture_steps(monkeypatch)
    a, b = tmp_path / "liba.a", tmp_path / "libb.a"
    assert bp.link_hosted(tmp_path / "bin", tmp_path / "rt.o", [tmp_path / "x.o"],
                          {"opt_level": 0}, archives=[a, b])
    cfg = bp.BinaryConfig(name="k", src_path=tmp_path / "k.ritz", additional_sources=[],
                          freestanding=True)
    assert bp.link_freestanding_elf(cfg, tmp_path / "k.elf", [tmp_path / "x.o"],
                                    archives=[a, b])
    hosted, elf = cmds
    i = hosted.index("-Wl,--start-group")
    assert hosted[i - 1] == str(tmp_path / "x.o")
    assert hosted[i:i + 4] == ["-Wl,--start-group", str(a), str(b), "-Wl,--end-group"]
    assert elf[-4:] == ["--start-group", str(a), str(b), "--end-group"]
    assert elf[-5] == str(tmp_path / "x.o")
    # No package: today's link lines, no group.
    cmds.clear()
    bp.link_hosted(tmp_path / "bin", tmp_path / "rt.o", [tmp_path / "x.o"], {"opt_level": 0})
    assert not [c for c in cmds[0] if c.endswith(("--start-group", "--end-group"))]


# --- the swap, with ritz0 ----------------------------------------------------

@pytest.fixture(scope="module")
def packed(tmp_path_factory) -> Path:
    work = tmp_path_factory.mktemp("pack")
    out = work / "pk.tar.gz"
    r = _run("pack", str(_fixture_package(work)), "-o", str(out), root=work / "unused")
    assert r.returncode == 0, r.stdout + r.stderr
    return out


@pytest.fixture
def inst(packed, tmp_path, monkeypatch) -> Path:
    root = tmp_path / "packages"
    r = _run("install", str(packed), root=root)
    assert r.returncode == 0, r.stdout + r.stderr
    monkeypatch.setenv("RITZ_PACKAGES", str(root))
    return root / "pk" / "0.2.0"


def _app(tmp_path: Path, deps: str, main: str = "import pk.a\n\nfn main() -> i32\n"
         "    twice(3)\n", name: str = "app") -> Path:
    app = tmp_path / name
    _write(app / "ritz.toml", f"""
        [package]
        name = "{name}"
        version = "0.1.0"

        [dependencies]
    """)
    with open(app / "ritz.toml", "a") as f:
        f.write(deps + "\n")
    _write(app / "src" / "main.ritz", main)
    return app


def _spy_compiles(monkeypatch) -> list:
    """Every module compile_modules is handed."""
    seen = []
    real = bp.compile_modules

    def spy(sources, *a, **kw):
        seen.extend(Path(s).resolve() for s in sources)
        return real(sources, *a, **kw)
    monkeypatch.setattr(bp, "compile_modules", spy)
    return seen


def _build(app: Path, out: Path) -> Path | None:
    config = importlib.import_module("manifest").load(app / "ritz.toml")
    out.mkdir(parents=True, exist_ok=True)
    return bp.compile_binary("app", app / "src" / "main.ritz", out,
                             dependencies=package_import_namespaces(config, app),
                             pkg_dir=app, source_roots=["src"])


def _pk_modules(seen, inst: Path) -> list:
    return [p for p in seen if p.is_relative_to(inst.resolve())]


@pytest.mark.integration
@needs_clang
@GROUP
def test_a_matching_stamp_compiles_no_package_module(inst, tmp_path, monkeypatch, capsys):
    app = _app(tmp_path, f'pk = {{ path = "{inst}" }}')
    seen = _spy_compiles(monkeypatch)
    binary = _build(app, tmp_path / "out")
    out = capsys.readouterr().out
    assert binary is not None, out
    assert _pk_modules(seen, inst) == [], seen
    assert "pk 0.2.0: linking lib/hosted/libpk.a (prebuilt)" in out, out
    assert subprocess.run([str(binary)]).returncode == 6
    # binary_provenance records the archive it linked.
    record = json.loads(bp.binary_manifest_path(binary).read_text())
    arc = packages.read_package(inst).archives[0]
    assert record["archives"] == [["pk", "0.2.0", "prebuilt", arc.archive_sha256]]


def _repin(pkg: Path, **archive_fields) -> None:
    """Rewrite `pkg`'s marker: [source] to the files as they are now, and
    `archive_fields` into its one archive."""
    info = packages.read_package(pkg)
    source = {rel: packages.file_sha256(pkg / rel) for rel in info.source}
    arcs = tuple(packages.ArchiveInfo(**{**a.__dict__, **archive_fields})
                 for a in info.archives)
    (pkg / packages.MARKER).write_text(packages.render_marker(packages.PackageInfo(
        **{**info.__dict__, "source": source,
           "source_sha256": packages.source_tree_sha256(source), "archives": arcs})))


@pytest.mark.integration
@needs_clang
@GROUP
@pytest.mark.parametrize("change,needle,exit_code", [
    ("compiler", "packed by ritz0 000000000000, this ritz0 is ", 6),
    ("edited", "sub/b.ritz was edited after pack", 12),
])
def test_a_refused_stamp_compiles_the_shipped_source(inst, tmp_path, monkeypatch, capsys,
                                                    change, needle, exit_code):
    if change == "compiler":
        _repin(inst, compiler_fp="0" * 64)
    else:
        (inst / "sub" / "b.ritz").write_text("pub fn b_one() -> i32\n    2\n")
    app = _app(tmp_path, f'pk = {{ path = "{inst}" }}')
    seen = _spy_compiles(monkeypatch)
    binary = _build(app, tmp_path / "out")
    out = capsys.readouterr().out
    assert binary is not None, out
    assert "pk 0.2.0: compiling 2 module(s) from source: " + needle in out, out
    assert sorted(p.name for p in _pk_modules(seen, inst)) == ["a.ritz", "b.ritz"]
    assert subprocess.run([str(binary)]).returncode == exit_code
    record = json.loads(bp.binary_manifest_path(binary).read_text())
    assert record["archives"] == [["pk", "0.2.0", "source", None]]


@pytest.mark.integration
@needs_clang
@GROUP
def test_a_package_packed_against_another_dependency_falls_back(inst, tmp_path, monkeypatch,
                                                                capsys):
    """`top` packed against pk 0.2.0 as installed; the build names a pk
    with other sources (an added fn), so top's archive is refused."""
    top = tmp_path / "src-top"
    _write(top / "ritz.toml", f"""
        [package]
        name = "top"
        version = "1.0.0"
        sources = ["."]

        [[lib]]
        name = "top"

        [dependencies]
        pk = {{ path = "{inst}" }}
    """)
    _write(top / "t.ritz", "import pk.a\n\npub fn quad(x: i32) -> i32\n    twice(twice(x))\n")
    r = _run("pack", str(top), "-o", str(tmp_path / "top.tar.gz"),
             root=Path(packages.packages_root()))
    assert r.returncode == 0, r.stdout + r.stderr
    r = _run("install", str(tmp_path / "top.tar.gz"), root=Path(packages.packages_root()))
    assert r.returncode == 0, r.stdout + r.stderr
    other = tmp_path / "other-pk"
    shutil.copytree(inst, other)
    with open(other / "sub" / "b.ritz", "a") as f:
        f.write("\npub fn b_two() -> i32\n    2\n")
    _repin(other)
    app = _app(tmp_path, f'pk = {{ path = "{other}" }}\ntop = {{ version = "1.0.0" }}',
               main="import top.t\n\nfn main() -> i32\n    quad(1)\n")
    binary = _build(app, tmp_path / "out")
    out = capsys.readouterr().out
    assert binary is not None, out
    want = packages.read_package(inst).source_sha256[:12]
    have = packages.read_package(other).source_sha256[:12]
    assert (f"top 1.0.0: compiling 1 module(s) from source: packed against pk 0.2.0 "
            f"({want}), this build has pk 0.2.0 ({have})") in out, out
    assert subprocess.run([str(binary)]).returncode == 4


@pytest.mark.integration
@needs_clang
@GROUP
def test_the_archive_and_the_source_build_are_byte_equal(inst, tmp_path, capsys):
    """`main` names both modules' fns, so the link pulls both members in
    one pass, in archive order: the scratch archive must hold them as the
    prebuilt one does."""
    main = "import pk.a\nimport pk.sub.b\n\nfn main() -> i32\n    twice(b_one() + 2)\n"
    prebuilt = _build(_app(tmp_path, f'pk = {{ path = "{inst}" }}', main, name="a1"),
                      tmp_path / "out1")
    source = _build(_app(tmp_path, f'pk = {{ path = "{inst}", prebuilt = false }}', main,
                         name="a2"), tmp_path / "out2")
    out = capsys.readouterr().out
    assert "(prebuilt)" in out and "from source: prebuilt = false" in out, out
    assert subprocess.run([str(prebuilt)]).returncode == 6
    assert prebuilt.read_bytes() == source.read_bytes()


# --- the test runner ---------------------------------------------------------

@pytest.fixture
def private_store(tmp_path, monkeypatch):
    """A store of this test's own (conftest's warm_store seeds it), not the
    session's: a cold one compiles ritzunit's whole closure first."""
    cas = importlib.import_module("cas")
    root = tmp_path / "cas"
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(root))
    monkeypatch.delenv(cas.STATS_LOG_ENV, raising=False)
    monkeypatch.delenv("RITZ_NO_CAS", raising=False)
    monkeypatch.setattr(cas, "STATS", cas.Stats())
    return root


@pytest.mark.integration
@needs_clang
@GROUP
def test_the_test_runner_links_the_archive(inst, tmp_path, monkeypatch, warm_store):
    test_runner = importlib.import_module("test_runner")
    app = _app(tmp_path, f'pk = {{ path = "{inst}" }}')
    t = _write(app / "test" / "test_pk.ritz", """
        import pk.a

        [[test]]
        fn test_twice() -> i32
            assert twice(4) == 8
            0
    """)
    compiled, linked = [], []
    real_compile, real_link = test_runner.compile_dependencies, test_runner._link

    def spy_compile(sources, *a, **kw):
        compiled.extend(Path(s).resolve() for s in sources)
        return real_compile(sources, *a, **kw)

    def spy_link(objects, exe_path, archives=()):
        linked.extend(archives)
        return real_link(objects, exe_path, archives)
    monkeypatch.setattr(test_runner, "compile_dependencies", spy_compile)
    monkeypatch.setattr(test_runner, "_link", spy_link)
    result = test_runner.run_test_file(str(t))
    assert result[:2] == (1, 0), result
    assert _pk_modules(compiled, inst) == [], compiled
    assert [Path(a) for a in linked] == [inst / "lib" / "hosted" / "libpk.a"]


@pytest.mark.unit
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_package_link_py_is_in_every_compiler_fingerprint(tmp_path, compiler):
    """package_link.py decides which objects a binary links, as
    build_pipeline.py does, so an edit to it must miss the CAS and relink."""
    from cache import compute_compiler_hash
    (tmp_path / "ritz0").mkdir()
    (tmp_path / "ritz0" / "ritz0.py").write_text("# x")
    (tmp_path / "ritz1" / "build").mkdir(parents=True)
    (tmp_path / "ritz1" / "build" / "ritz1_bootstrap").write_bytes(b"binary")
    (tmp_path / "package_link.py").write_text("# v1")
    before = compute_compiler_hash(tmp_path, compiler)
    (tmp_path / "package_link.py").write_text("# v2")
    assert compute_compiler_hash(tmp_path, compiler) != before
