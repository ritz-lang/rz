"""toolchain_gate.py: a room gate builds out/ from the unpacked toolchain
(AGAST #5071).

The gate has no Docker; it resolves the content-addressed tarball for the
commit, unpacks it once per key, installs the tarball's compiler where
build_pipeline looks, puts the tarball's native tools first on PATH, and
runs the checkout's OS build.  These tests pin:

- the artifact is found from a descriptor or a tarball+sha256, and a
  tampered tarball is refused (delegated to toolchain_tarball.verify);
- the same key resolves to the same extraction without a second unpack;
- build-os seeds the compiler and runs `build_os.sh` with the toolchain on
  PATH (a fake checkout proves the wiring without a compiler build);
- `--dry-run` changes nothing.

Cost (AGAST #5071 train gate): packing and unpacking are the only work
here, so the artifact is packed once per module and the read-only tests
share one unpacked `root`; a test that needs `created=True`, a tampered
tarball or a stage-1 artifact builds its own.  That keeps this file's
contribution to `tools/ unit tests`' CPU-s budget near zero.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import toolchain_gate as gate  # noqa: E402
import toolchain_tarball as tt  # noqa: E402

KEY = "0123456789abcdef"


def _toolchain(tmp_path: Path, *, stage1: bool = False) -> Path:
    """Pack a stand-in for the image's /rz and /toolchain; return the root."""
    rz = tmp_path / "src" / "rz"
    toolchain = tmp_path / "src" / "toolchain"
    build = rz / "projects" / "ritz" / "ritz1" / "build"
    build.mkdir(parents=True)
    (rz / "rz").write_text("#!/usr/bin/env python3\n")
    compiler = build / "ritz1"
    compiler.write_text("#!/bin/sh\necho selfhosted\n")
    compiler.chmod(0o755)
    if stage1:
        stage1_bin = build / "ritz1_bootstrap"
        stage1_bin.write_text("#!/bin/sh\necho stage1\n")
        stage1_bin.chmod(0o755)
    bindir = toolchain / "usr" / "lib" / "llvm-21" / "bin"
    bindir.mkdir(parents=True)
    clang = bindir / "clang"
    clang.write_text("#!/bin/sh\necho clang\n")
    clang.chmod(0o755)
    libdir = toolchain / "usr" / "lib" / "x86_64-linux-gnu"
    libdir.mkdir(parents=True)
    (libdir / "libLLVM.so").write_bytes(b"L")
    tt.pack(rz, toolchain, tmp_path / "artifact", KEY)
    return tmp_path / "artifact"


def _sha(artifact: Path, key: str = KEY) -> str:
    return json.loads((artifact / tt.descriptor_name(key)).read_text())["sha256"]


def _resolve(cache: Path, artifact: Path, **kwargs) -> tt.Unpacked:
    kwargs.setdefault("key", KEY)
    kwargs.setdefault("cache", cache)
    kwargs.setdefault("tarball", str(artifact / tt.tarball_name(KEY)))
    kwargs.setdefault("sha256", _sha(artifact))
    return gate.resolve("unused", **kwargs)


@pytest.fixture(scope="module")
def artifact(tmp_path_factory) -> Path:
    """One packed artifact for the module; tests that alter it copy it."""
    return _toolchain(tmp_path_factory.mktemp("artifact"))


@pytest.fixture(scope="module")
def root(tmp_path_factory, artifact: Path) -> Path:
    """One unpack for every test that only needs a resolved root."""
    cache = tmp_path_factory.mktemp("cache")
    return _resolve(cache, artifact).root


def test_resolve_unpacks_once(tmp_path: Path, artifact: Path) -> None:
    sha = _sha(artifact)
    cache = tmp_path / "cache"

    first = _resolve(cache, artifact)
    assert first.created
    second = gate.resolve("unused", key=KEY, cache=cache)
    assert not second.created
    assert second.root == first.root
    assert second.sha256 == sha


def test_resolve_refuses_a_tampered_tarball(tmp_path: Path,
                                            artifact: Path) -> None:
    local = tmp_path / "artifact"
    local.mkdir()
    tarball = local / tt.tarball_name(KEY)
    shutil.copy2(artifact / tt.tarball_name(KEY), tarball)
    sha = _sha(artifact)
    tarball.write_bytes(tarball.read_bytes() + b"x")
    cache = tmp_path / "cache"
    with pytest.raises(tt.ToolchainError, match="sha256"):
        gate.resolve("unused", key=KEY, cache=cache, tarball=str(tarball),
                     sha256=sha)
    assert not (cache / KEY).exists()


def test_resolve_from_a_descriptor_beside_the_tarball(tmp_path: Path,
                                                      artifact: Path) -> None:
    """The descriptor's relative tarball name resolves beside the descriptor."""
    result = gate.resolve("unused", key=KEY, cache=tmp_path / "cache",
                          descriptor=str(artifact / tt.descriptor_name(KEY)))
    assert result.created
    assert (result.root / "rz" / "projects" / "ritz" / "ritz1" / "build"
            / "ritz1").is_file()


def test_resolve_from_a_file_url_descriptor(tmp_path: Path,
                                            artifact: Path) -> None:
    descriptor = (artifact / tt.descriptor_name(KEY)).as_uri()
    result = gate.resolve("unused", key=KEY, cache=tmp_path / "cache",
                          descriptor=descriptor)
    assert result.created


def test_resolve_from_a_descriptor_url_template(tmp_path: Path,
                                                artifact: Path) -> None:
    """RZ_TOOLCHAIN_URL is a template naming the descriptor; the tarball is
    fetched relative to it."""
    template = f"file://{artifact}/toolchain-{{key}}.json"
    result = gate.resolve("unused", key=KEY, cache=tmp_path / "cache",
                          url=template)
    assert result.created
    assert (result.root / "toolchain" / "usr" / "lib" / "llvm-21" / "bin"
            / "clang").is_file()


def test_descriptor_for_another_key_is_refused(tmp_path: Path,
                                               artifact: Path) -> None:
    with pytest.raises(gate.GateError, match="toolchain key"):
        gate.resolve("unused", key="deadbeef", cache=tmp_path / "cache",
                     descriptor=str(artifact / tt.descriptor_name(KEY)))


def test_no_artifact_is_a_setup_error(tmp_path: Path, monkeypatch) -> None:
    for name in ("RZ_TOOLCHAIN_TARBALL", "RZ_TOOLCHAIN_SHA256",
                 "RZ_TOOLCHAIN_DESCRIPTOR", "RZ_TOOLCHAIN_URL",
                 "RZ_TOOLCHAIN_PUBLISH_DIR"):
        monkeypatch.delenv(name, raising=False)
    rc = gate.main(["resolve", "--key", KEY, "--cache", str(tmp_path / "c")])
    assert rc == gate.EXIT_SETUP


def test_gate_env_puts_the_toolchain_first(root: Path) -> None:
    env = gate.gate_env(root, {"PATH": "/usr/bin"})
    first = env["PATH"].split(":")[0]
    assert first.endswith("usr/lib/llvm-21/bin")
    assert str(root) == env["RZ_TOOLCHAIN"]
    assert str(root / "toolchain/usr/lib/x86_64-linux-gnu") in env["LD_LIBRARY_PATH"]


def test_gate_env_names_the_tarballs_packed_sources(tmp_path: Path,
                                                    root: Path) -> None:
    """A /rz exported from the image sets the image's RITZ_* names."""
    # The module's root is shared read-only; this test adds directories to
    # the tree it reads, so it works on its own copy.
    own = tmp_path / "root"
    shutil.copytree(root, own, symlinks=True)
    (own / "rz" / "packages").mkdir()
    (own / "rz" / "producers" / "rllvm").mkdir(parents=True)
    env = gate.gate_env(own, {"PATH": "/usr/bin"})
    assert env["RITZ_PACKAGES"] == str(own / "rz" / "packages")
    assert env["RITZ_RLLVM"] == str(own / "rz" / "producers" / "rllvm")
    assert "RITZ_RAZM" not in env  # only what the tree actually carries


def _fake_checkout(tmp_path: Path) -> Path:
    checkout = tmp_path / "checkout"
    (checkout / "projects" / "indium" / "tools").mkdir(parents=True)
    (checkout / "rz").write_text("#!/usr/bin/env python3\n")
    script = checkout / "projects" / "indium" / "tools" / "build_os.sh"
    script.write_text(
        "#!/bin/bash\nset -eu\n"
        'compiler=$1\n'
        'test -x projects/ritz/ritz1/build/ritz1\n'
        'command -v clang >/dev/null\n'
        'test -n "$RZ_TOOLCHAIN"\n'
        'test -n "$RITZ1_MAKE"\n'
        'd=out/$compiler/debug\n'
        'mkdir -p "$d"\n'
        'printf "%s\\n" "$compiler" > "$d/MANIFEST"\n'
        'printf "%s\\n" "$RZ_TOOLCHAIN" >> "$d/MANIFEST"\n')
    return checkout


@pytest.mark.integration
def test_build_os_seeds_the_compiler_and_runs_the_os_build(
        tmp_path: Path, root: Path) -> None:
    """The tarball's compiler lands where build_pipeline looks, then
    build_os.sh runs with the tarball's clang on PATH."""
    checkout = _fake_checkout(tmp_path)
    rc = gate.build_os(root, checkout)
    assert rc == 0
    seeded = checkout / gate.SELFHOSTED_REL
    assert seeded.is_file()
    assert seeded.stat().st_mode & 0o111
    manifest = (checkout / "out" / "ritz1" / "debug" / "MANIFEST").read_text()
    assert manifest.splitlines() == ["ritz1", str(root)]
    # A second gate on the same host is still safe to seed from.
    assert gate.build_os(root, checkout) == 0


@pytest.mark.integration
def test_build_os_seeds_the_stage1_compiler_when_the_tarball_has_it(
        tmp_path: Path) -> None:
    """A tarball carrying ritz1_bootstrap seeds it too, so a
    ritz1_bootstrap-pinned entry builds from the published bytes rather than
    make."""
    root = _resolve(tmp_path / "cache",
                    _toolchain(tmp_path / "two", stage1=True)).root
    checkout = _fake_checkout(tmp_path / "co")
    assert gate.build_os(root, checkout) == 0
    stage1 = checkout / "projects/ritz/ritz1/build/ritz1_bootstrap"
    assert stage1.is_file() and stage1.stat().st_mode & 0o111


def test_build_os_dry_run_changes_nothing(tmp_path: Path, root: Path,
                                          capsys) -> None:
    checkout = _fake_checkout(tmp_path)
    rc = gate.build_os(root, checkout, dry_run=True)
    assert rc == 0
    assert not (checkout / gate.SELFHOSTED_REL).exists()
    assert not (checkout / "out").exists()
    printed = capsys.readouterr().out
    assert "build_os.sh" in printed
    assert str(root / "toolchain/usr/lib/llvm-21/bin") in printed


def test_build_os_refuses_a_compiler_the_tarball_lacks(tmp_path: Path,
                                                       root: Path) -> None:
    checkout = _fake_checkout(tmp_path)
    with pytest.raises(gate.GateError, match="ritz1"):
        gate.build_os(root, checkout, compiler="ritz1_bootstrap")


def test_missing_checkout_workspace_is_refused(tmp_path: Path,
                                               root: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(gate.GateError, match="not a workspace"):
        gate.plan_build_os(root, empty)


# --- the gate plan: a published key means no bootstrap (AGAST #5072) ------
#
# The room gate asks the plan before it starts: a toolchain artifact already
# published for the commit's toolchain key means the compiler build is
# redundant, so the bootstrap job is skipped; with nothing published the gate
# builds it (and a trusted run publishes it for the next one).


def test_plan_uses_a_published_toolchain_and_skips_bootstrap(
        tmp_path: Path, artifact: Path) -> None:
    plan = gate.plan("unused", key=KEY, cache=tmp_path / "cache",
                     tarball=str(artifact / tt.tarball_name(KEY)),
                     sha256=_sha(artifact))
    assert plan.bootstrap is False
    assert plan.key == KEY
    assert plan.toolchain is not None
    assert plan.toolchain.key == KEY
    assert (plan.toolchain.root / "rz" / "projects" / "ritz" / "ritz1"
            / "build" / "ritz1").is_file()


def test_plan_reuses_an_extraction_already_in_the_cache(
        tmp_path: Path, artifact: Path) -> None:
    """A cache hit needs no source: the plan answers from the extraction."""
    cache = tmp_path / "cache"
    first = _resolve(cache, artifact)
    plan = gate.plan("unused", key=KEY, cache=cache)  # no source configured
    assert plan.bootstrap is False
    assert plan.toolchain is not None
    assert plan.toolchain.root == first.root
    assert plan.toolchain.created is False


def test_plan_bootstraps_when_nothing_is_published(tmp_path: Path,
                                                   monkeypatch) -> None:
    for name in ("RZ_TOOLCHAIN_TARBALL", "RZ_TOOLCHAIN_SHA256",
                 "RZ_TOOLCHAIN_DESCRIPTOR", "RZ_TOOLCHAIN_URL",
                 "RZ_TOOLCHAIN_PUBLISH_DIR"):
        monkeypatch.delenv(name, raising=False)
    plan = gate.plan("unused", key=KEY, cache=tmp_path / "cache")
    assert plan.bootstrap is True
    assert plan.toolchain is None
    assert plan.key == KEY


def test_plan_cli_prints_the_decision(tmp_path: Path, artifact: Path,
                                      capsys) -> None:
    rc = gate.main(["plan", "--key", KEY, "--cache",
                    str(tmp_path / "cache"), "--tarball",
                    str(artifact / tt.tarball_name(KEY)), "--sha256",
                    _sha(artifact)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "bootstrap=0" in out and f"key={KEY}" in out


def test_plan_cli_says_bootstrap_when_unpublished(tmp_path: Path,
                                                  monkeypatch, capsys) -> None:
    for name in ("RZ_TOOLCHAIN_TARBALL", "RZ_TOOLCHAIN_SHA256",
                 "RZ_TOOLCHAIN_DESCRIPTOR", "RZ_TOOLCHAIN_URL",
                 "RZ_TOOLCHAIN_PUBLISH_DIR"):
        monkeypatch.delenv(name, raising=False)
    rc = gate.main(["plan", "--key", KEY, "--cache", str(tmp_path / "cache")])
    assert rc == 0
    assert "bootstrap=1" in capsys.readouterr().out


# --- seeding the compiler build tree, not just the binary (AGAST #5072) ----
#
# A downstream `make ritz1-bootstrap` (a prerequisite of ritzlib-tests-ritz1
# and build-all-ritz1) rebuilds the stage-1 compiler and every intermediate
# unless they are present, so a toolchain that ships only the final binary
# would not actually skip the build.  The artifact carries the whole
# projects/ritz/ritz1/build tree, and seeding it is a make no-op.


def _build_tree_artifact(tmp_path: Path) -> Path:
    """A stand-in toolchain whose rz/ carries the whole ritz1 build tree."""
    rz = tmp_path / "src" / "rz"
    toolchain = tmp_path / "src" / "toolchain"
    build = rz / "projects" / "ritz" / "ritz1" / "build"
    build.mkdir(parents=True)
    for name in ("ritz1_bootstrap", "ritz1"):
        binary = build / name
        binary.write_text("#!/bin/sh\necho built\n")
        binary.chmod(0o755)
    (build / "main.o").write_bytes(b"OBJ")
    (build / "main.ll").write_text("; ir\n")
    (build / "main_sh.o").write_bytes(b"SH")
    (build / "main.d").write_text("build/main.ll: src/main.ritz\n")
    # Stamps every .ll depends on, which sort after it (AGAST #5901).
    (build / "ritz0.hash").write_text("h\n")
    (build / "seed.stamp").write_text("ritz0 auto\n")
    bindir = toolchain / "usr" / "bin"
    bindir.mkdir(parents=True)
    (bindir / "clang").write_text("#!/bin/sh\n")
    tt.pack(rz, toolchain, tmp_path / "artifact", KEY)
    return tmp_path / "artifact"


def test_seed_installs_the_whole_build_tree(tmp_path: Path, monkeypatch) -> None:
    artifact = _build_tree_artifact(tmp_path)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    # A real tree is ~500 files and takes ~1 s to copy: let the clock move
    # between copies, as it does there.
    copy2 = gate.shutil.copy2

    def slow_copy2(src, dst, *a, **k):
        time.sleep(0.02)
        return copy2(src, dst, *a, **k)

    monkeypatch.setattr(gate.shutil, "copy2", slow_copy2)
    gate.seed("unused", key=KEY, cache=tmp_path / "cache",
              tarball=str(artifact / tt.tarball_name(KEY)),
              sha256=_sha(artifact), checkout=checkout)
    build = checkout / "projects" / "ritz" / "ritz1" / "build"
    for name in ("ritz1_bootstrap", "ritz1", "main.o", "main.ll",
                 "main_sh.o", "main.d"):
        assert (build / name).is_file(), name
    assert (build / "ritz1").stat().st_mode & 0o111
    # Newer than the checkout's sources, or make would rebuild the same bytes.
    assert (build / "main.o").stat().st_mtime >= \
        (checkout / "projects").stat().st_mtime
    # And no seeded file newer than another (AGAST #5901): every .ll depends
    # on ritz0.hash and seed.stamp, which sort after it; stamped one by one
    # as copied, they came out newer and make rebuilt all 330 modules.
    stamps = {f.stat().st_mtime_ns for f in build.iterdir() if f.is_file()}
    assert len(stamps) == 1, stamps


def test_seed_marks_the_ritz1_it_installed(tmp_path: Path) -> None:
    """check_fixed_point.sh relinks a seeded stage 2 with this host's tools
    before comparing it with stage 3: the publisher's clang and ld are not
    this host's, so the same IR links to other bytes (AGAST #6131).  The
    marker names the ritz1 seeded, so a later local rebuild is not taken for
    it."""
    artifact = _build_tree_artifact(tmp_path)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    gate.seed("unused", key=KEY, cache=tmp_path / "cache",
              tarball=str(artifact / tt.tarball_name(KEY)),
              sha256=_sha(artifact), checkout=checkout)
    build = checkout / "projects" / "ritz" / "ritz1" / "build"
    want = hashlib.sha256((build / "ritz1").read_bytes()).hexdigest()
    assert (build / gate.SEEDED_MARKER).read_text() == want + "\n"


def test_seed_falls_back_to_the_binaries_of_a_runtime_artifact(
        tmp_path: Path, artifact: Path) -> None:
    """A B3 runtime tarball ships only ritz1; seeding still puts
    the compilers where build_pipeline looks."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    gate.seed("unused", key=KEY, cache=tmp_path / "cache",
              tarball=str(artifact / tt.tarball_name(KEY)),
              sha256=_sha(artifact), checkout=checkout)
    seeded = checkout / gate.SELFHOSTED_REL
    assert seeded.is_file() and seeded.stat().st_mode & 0o111
