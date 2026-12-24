"""Who writes each object: rllvm for `.ll`, razm for `.s` (AGAST #4808), and
who links them: rld (AGAST #4812).

projects/razm/DESIGN.md "Cutover". Fake `rllvm`, `razm`, `clang` and `as`
programs stand in for the real ones (RITZ_RLLVM / RITZ_RAZM, and a PATH
entry), each logging its argv, so every rule is checked without compiling
anything:

* routing: rllvm exit 0 uses its object; exit 2 compiles the file with
  clang, same flags, after one line naming the file and construct; exit 1,
  a signal or a timeout fails the build with no fallback, and unlinks the
  partial object; rllvm runs under clang's address-space cap;
* the switches: RITZ_OBJ_PRODUCER=clang, RITZ_ASM_PRODUCER=as; UEFI goes
  to rllvm like a small-PIC module, with clang on its exit 2 (AGAST #4983);
* the keys: the producer is in cas_module_key, cas_harness_key, both
  binary provenances (razm's sha256 next to each .s), and the shim's
  `<obj>.producer` stamp, written after the object is replaced;
* the linker: link_hosted and link_freestanding_elf run rld, and
  RITZ_LINK_PRODUCER=ld runs clang (hosted) and ld.lld (freestanding) as
  before; UEFI is always lld-link; rld's sha256 is in both provenances.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG_DIR))

# Every test runs a fake tool (or `clang --version`): a process each.
pytestmark = pytest.mark.integration

HOSTED = ["-c", "-O2", "-fPIC", "-ffreestanding", "-fno-builtin"]
# A small-PIC userland module's flags (freestanding_target): what rllvm takes.
PIC = ["-c", "--target=x86_64-unknown-none", "-ffreestanding", "-fno-builtin",
       "-march=native", "-msha", "-fPIC"]
# Harland's kernel modules: rllvm's (within clang -O0's
# size and boot-speed bar), with the exit-2 clang fallback.
KERNEL = ["-c", "--target=x86_64-none-elf", "-ffreestanding", "-fno-builtin",
          "-march=native", "-msha", "-mcmodel=kernel", "-mno-red-zone"]
# A `*-uefi` bin's modules (freestanding_target): COFF, the Win64 ABI.
UEFI = ["-c", "--target=x86_64-unknown-windows-gnu", "-fshort-wchar",
        "-mno-red-zone", "-fno-stack-protector", "-ffreestanding"]

# A fake tool: logs argv (and its RLIMIT_AS) as one JSON line, then acts on
# $FAKE_<NAME>_MODE: ok (write the -o file), unsupported (exit 2 with
# rllvm's message), fail (partial object, exit 1), segv, sleep.
FAKE = textwrap.dedent("""\
    #!{python}
    import json, os, resource, signal, sys, time
    name = {name!r}
    args = sys.argv[1:]
    if args == ["--version"]:
        print(name + " version 99.fake"); sys.exit(0)
    with open({log!r}, "a") as f:
        f.write(json.dumps({{"tool": name, "args": args, "cwd": os.getcwd(),
                             "as_limit": resource.getrlimit(resource.RLIMIT_AS)[0]}}) + "\\n")
    mode = os.environ.get("FAKE_" + name.upper() + "_MODE", "ok")
    out = args[args.index("-o") + 1] if "-o" in args else None
    if mode == "ok":
        open(out, "wb").write(("obj by " + name).encode()); sys.exit(0)
    if mode == "unsupported":
        sys.stderr.write("rllvm: " + args[-3] + ":11: unsupported: type 'metadata'\\n")
        sys.exit(2)
    if mode == "fail":
        open(out, "wb").write(b"partial")
        sys.stderr.write(name + ": deliberate failure\\n"); sys.exit(1)
    if mode == "segv":
        open(out, "wb").write(b"partial")
        os.kill(os.getpid(), signal.SIGSEGV)
    if mode == "sleep":
        time.sleep(60)
    sys.exit(3)
""")


def _load_build():
    spec = importlib.util.spec_from_file_location("build_producers_under_test",
                                                  PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def build():
    return _load_build()


class Fakes:
    def __init__(self, root: Path):
        self.root = root
        self.log = root / "calls.jsonl"
        self.bin = root / "bin"
        self.bin.mkdir()
        for name in ("rllvm", "razm", "clang", "as", "rld", "ld.lld"):
            self.write(name)

    def write(self, name: str, extra: str = "") -> Path:
        path = self.bin / name
        path.write_text(FAKE.format(python=sys.executable, name=name,
                                    log=str(self.log)) + extra)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def calls(self, tool: str | None = None) -> list:
        if not self.log.exists():
            return []
        rows = [json.loads(ln) for ln in self.log.read_text().splitlines()]
        return [r for r in rows if tool is None or r["tool"] == tool]


@pytest.fixture
def fakes(tmp_path, monkeypatch, build):
    import cas
    import producers
    f = Fakes(tmp_path)
    # The fake clang's `--version` is memoized in cas._TARGET: restored on
    # teardown, or a later test in this process keys its objects to it.
    monkeypatch.setattr(cas, "_TARGET", None)
    monkeypatch.setenv("PATH", f"{f.bin}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("RITZ_RLLVM", str(f.bin / "rllvm"))
    monkeypatch.setenv("RITZ_RAZM", str(f.bin / "razm"))
    monkeypatch.setenv("RITZ_RLD", str(f.bin / "rld"))
    for env in ("RITZ_OBJ_PRODUCER", "RITZ_ASM_PRODUCER", "RITZ_LINK_PRODUCER",
                "RITZ_CLANG_OBJ_TIMEOUT"):
        monkeypatch.delenv(env, raising=False)
    producers.reset_memo()
    yield f
    producers.reset_memo()


def _ll(tmp_path: Path) -> tuple[Path, Path]:
    ll = tmp_path / "m.ll"
    ll.write_text("; module\n")
    return ll, tmp_path / "m.o"


# --- routing: compile_ll_to_obj ------------------------------------------------

def test_rllvm_exit_0_uses_its_object(build, fakes, tmp_path):
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, PIC) is None
    assert obj.read_text() == "obj by rllvm"
    assert [c["args"] for c in fakes.calls()] == [[*PIC, str(ll), "-o", str(obj)]]


def test_rllvm_exit_2_falls_back_to_clang_with_same_flags(build, fakes, tmp_path,
                                                          monkeypatch, capsys):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "unsupported")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, PIC) is None
    assert obj.read_text() == "obj by clang"
    assert [c["tool"] for c in fakes.calls()] == ["rllvm", "clang"]
    assert fakes.calls("clang")[0]["args"] == [*PIC, str(ll), "-o", str(obj)]
    notice = [ln for ln in capsys.readouterr().err.splitlines() if "m.ll" in ln]
    assert len(notice) == 1, "the fallback is one line"
    assert "type 'metadata'" in notice[0] and "clang" in notice[0]


@pytest.mark.parametrize("mode, status", [
    ("fail", "exit status 1"),
    ("segv", "killed by signal 11"),
])
def test_rllvm_failure_fails_the_build_without_fallback(build, fakes, tmp_path,
                                                        monkeypatch, mode, status):
    monkeypatch.setenv("FAKE_RLLVM_MODE", mode)
    ll, obj = _ll(tmp_path)
    before = build.CLANG_OBJ_FAILURES
    error = build.compile_ll_to_obj(ll, obj, ll, PIC)
    assert error is not None and "rllvm" in error and status in error
    assert fakes.calls("clang") == [], "exit 1 or a signal never falls back"
    assert not obj.exists(), "a partial object must not survive"
    assert build.CLANG_OBJ_FAILURES == before + 1


def test_rllvm_timeout_fails_the_build(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "sleep")
    monkeypatch.setenv("RITZ_CLANG_OBJ_TIMEOUT", "1")
    ll, obj = _ll(tmp_path)
    error = build.compile_ll_to_obj(ll, obj, ll, PIC)
    assert error is not None and "rllvm" in error and "timed out after 1s" in error
    assert fakes.calls("clang") == []


def test_fallback_clang_failure_unlinks_and_names_clang(build, fakes, tmp_path,
                                                        monkeypatch):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "unsupported")
    monkeypatch.setenv("FAKE_CLANG_MODE", "fail")
    ll, obj = _ll(tmp_path)
    error = build.compile_ll_to_obj(ll, obj, ll, PIC)
    assert error is not None and error.startswith("clang -c failed")
    assert not obj.exists()


def test_rllvm_runs_under_the_address_space_cap(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_CLANG_OBJ_MEM_MB", "3000")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, PIC) is None
    assert fakes.calls("rllvm")[0]["as_limit"] == 3000 * 1024 * 1024


def test_obj_producer_clang_sends_every_file_to_clang(build, fakes, tmp_path,
                                                      monkeypatch):
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, PIC) is None
    assert [c["tool"] for c in fakes.calls()] == ["clang"]


def test_hosted_O2_stays_on_clang(build, fakes, tmp_path):
    """rllvm is v1 -O0: a hosted suite on its objects ran 20x or more slower
    (rz's call A, AGAST #4808), so the optimized compile is clang's."""
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, HOSTED) is None
    assert [c["tool"] for c in fakes.calls()] == ["clang"]
    assert build.compile_ll_to_obj(ll, obj, ll) is None, "OBJ_CLANG_FLAGS, the default"
    assert [c["tool"] for c in fakes.calls()] == ["clang", "clang"]


def test_kernel_model_goes_to_rllvm(build, fakes, tmp_path):
    """Kernel-model code is within clang -O0's size and boot-speed bar
    (AGAST #5055), so a kernel-model compile is rllvm's, with the flags clang
    gets, unchanged."""
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, KERNEL) is None
    calls = fakes.calls()
    assert [c["tool"] for c in calls] == ["rllvm"]
    assert calls[0]["args"] == [*KERNEL, str(ll), "-o", str(obj)]
    import producers
    assert set(producers.obj_identity(KERNEL)) == {"rllvm", "razm_lib", "clang"}


def test_kernel_model_exit_2_falls_back_to_clang(build, fakes, tmp_path,
                                                 monkeypatch, capsys):
    """Outside rllvm's subset, a kernel-model file still compiles with clang
    (AGAST #5055)."""
    monkeypatch.setenv("FAKE_RLLVM_MODE", "unsupported")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, KERNEL) is None
    calls = fakes.calls()
    assert [c["tool"] for c in calls] == ["rllvm", "clang"]
    assert calls[1]["args"] == calls[0]["args"]
    assert "compiled by clang" in capsys.readouterr().err


def test_uefi_goes_to_rllvm(build, fakes, tmp_path):
    """rllvm writes COFF for a UEFI module (AGAST #4983), with the flags
    clang gets, unchanged."""
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, UEFI) is None
    calls = fakes.calls()
    assert [c["tool"] for c in calls] == ["rllvm"]
    assert calls[0]["args"] == [*UEFI, str(ll), "-o", str(obj)]


def test_uefi_exit_2_falls_back_to_clang(build, fakes, tmp_path, monkeypatch,
                                         capsys):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "unsupported")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, UEFI) is None
    calls = fakes.calls()
    assert [c["tool"] for c in calls] == ["rllvm", "clang"]
    assert calls[1]["args"] == calls[0]["args"]
    assert "compiled by clang" in capsys.readouterr().err


def test_uefi_under_the_switch_is_clang(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    ll, obj = _ll(tmp_path)
    assert build.compile_ll_to_obj(ll, obj, ll, UEFI) is None
    assert [c["tool"] for c in fakes.calls()] == ["clang"]


def test_unknown_producer_fails_the_build(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "gcc")
    ll, obj = _ll(tmp_path)
    error = build.compile_ll_to_obj(ll, obj, ll, PIC)
    assert error is not None and "RITZ_OBJ_PRODUCER" in error
    assert fakes.calls() == []


# --- assemble_objects ---------------------------------------------------------

def _asm(tmp_path: Path) -> Path:
    s = tmp_path / "boot.s"
    s.write_text(".text\n")
    return s


def test_razm_assembles_from_the_package_dir(build, fakes, tmp_path):
    s = _asm(tmp_path)
    art = tmp_path / "art"
    art.mkdir()
    assert build.assemble_objects([s], tmp_path, art) == [art / "boot.o"]
    (call,) = fakes.calls()
    assert call["tool"] == "razm"
    assert call["args"] == ["--64", "-o", str(art / "boot.o"), str(s)]
    assert call["cwd"] == str(tmp_path), ".incbin paths resolve from the package"


def test_asm_producer_as_switches_back(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_ASM_PRODUCER", "as")
    s = _asm(tmp_path)
    assert build.assemble_objects([s], tmp_path, tmp_path) == [tmp_path / "boot.o"]
    assert [c["tool"] for c in fakes.calls()] == ["as"]


def test_razm_failure_has_no_fallback(build, fakes, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_RAZM_MODE", "fail")
    s = _asm(tmp_path)
    assert build.assemble_objects([s], tmp_path, tmp_path) is None
    assert fakes.calls("as") == []
    assert "razm failed for boot.s" in capsys.readouterr().err


# --- ensure_runtime_object: routing and the stamp ------------------------------

def _shim(tmp_path: Path) -> Path:
    ll = tmp_path / "ritz_start.x86_64.ll"
    ll.write_text("; shim\n")
    return ll.with_suffix(".o")


def _stamp(obj: Path) -> Path:
    return obj.with_name(obj.name + ".producer")


def test_shim_goes_to_rllvm_and_is_stamped(build, fakes, tmp_path):
    obj = _shim(tmp_path)
    assert build.ensure_runtime_object(obj) == obj
    (call,) = fakes.calls()
    assert call["tool"] == "rllvm" and call["args"][0] == "-c"
    assert obj.read_text() == "obj by rllvm"
    import producers
    assert _stamp(obj).read_text() == producers.stamp_text(producers.obj_identity(["-c"]))
    assert build.ensure_runtime_object(obj) == obj
    assert len(fakes.calls()) == 1, "a current, stamped shim is not rebuilt"


def test_shim_exit_2_falls_back_to_clang(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "unsupported")
    obj = _shim(tmp_path)
    assert build.ensure_runtime_object(obj) == obj
    assert [c["tool"] for c in fakes.calls()] == ["rllvm", "clang"]
    assert obj.read_text() == "obj by clang"


def test_shim_rllvm_failure_publishes_nothing(build, fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_RLLVM_MODE", "fail")
    obj = _shim(tmp_path)
    assert build.ensure_runtime_object(obj) is None
    assert fakes.calls("clang") == []
    assert not obj.exists() and not _stamp(obj).exists()
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == [
        "calls.jsonl", "ritz_start.x86_64.ll"], "temp file left behind"


@pytest.mark.parametrize("stamp", [None, "{\"clang\": \"another\"}"])
def test_missing_or_different_stamp_rebuilds_the_shim(build, fakes, tmp_path, stamp):
    obj = _shim(tmp_path)
    obj.write_text("old object")
    if stamp is not None:
        _stamp(obj).write_text(stamp)
    assert build.ensure_runtime_object(obj) == obj
    assert obj.read_text() == "obj by rllvm"


def test_changed_source_rebuilds_the_shim_whatever_its_mtime(build, fakes, tmp_path):
    """The object is keyed on the `.ll`'s bytes: a source changed under an
    object that is newer than it still lowers again."""
    obj = _shim(tmp_path)
    ll = obj.with_suffix(".ll")
    assert build.ensure_runtime_object(obj) == obj
    assert obj.with_name(obj.name + ".source").read_text() == build.hashlib.sha256(b"; shim\n").hexdigest()
    ll.write_text("; the other branch's shim\n")
    older = obj.stat().st_mtime_ns - 10**9
    os.utime(ll, ns=(older, older))
    assert build.ensure_runtime_object(obj) == obj
    assert len(fakes.calls()) == 2, "the changed source was not lowered again"


def test_clang_producer_lowers_its_own_shim_beside_rllvms(build, fakes, tmp_path,
                                                         monkeypatch):
    """A producer build (RITZ_OBJ_PRODUCER=clang) and every other build of
    the tree link their own `_start`: lowered into one shared object, each
    rewrote the other's, and a build linked whichever was there last."""
    obj = _shim(tmp_path)
    assert build.ensure_runtime_object(obj) == obj
    rllvm_stamp = _stamp(obj).read_text()
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    clang_obj = tmp_path / "ritz_start.x86_64.clang.o"
    assert build.ensure_runtime_object(obj) == clang_obj
    assert clang_obj.read_text() == "obj by clang"
    assert obj.read_text() == "obj by rllvm", "the clang lowering rewrote rllvm's shim"
    assert _stamp(obj).read_text() == rllvm_stamp
    monkeypatch.delenv("RITZ_OBJ_PRODUCER")
    assert build.ensure_runtime_object(obj) == obj
    assert [c["tool"] for c in fakes.calls()] == ["rllvm", "clang"], (
        "switching back lowered rllvm's shim again")


def test_stamp_is_written_after_the_object_is_replaced(build, fakes, tmp_path,
                                                       monkeypatch):
    obj = _shim(tmp_path)
    _stamp(obj).write_text("stale")
    seen = []
    real = os.replace

    def spy(src, dst):
        if Path(dst) == obj:
            seen.append(_stamp(obj).read_text() if _stamp(obj).exists() else None)
        return real(src, dst)

    monkeypatch.setattr(build.os, "replace", spy)
    assert build.ensure_runtime_object(obj) == obj
    assert seen and seen[0] != _stamp(obj).read_text(), (
        "the new stamp existed before the new object: a reader could pair "
        "an old object with a new stamp")


# --- cache identity ------------------------------------------------------------

def test_obj_identity_names_every_producer(fakes):
    import producers
    routed = producers.obj_identity(PIC)
    assert set(routed) == {"rllvm", "razm_lib", "clang"}
    assert routed["rllvm"] == producers.sha256_file(fakes.bin / "rllvm")
    assert set(producers.obj_identity(UEFI)) == {"rllvm", "razm_lib", "clang"}
    assert set(producers.obj_identity(HOSTED)) == {"clang"}, "hosted -O2 is clang's"


def test_obj_identity_is_clang_alone_under_the_switch(fakes, monkeypatch):
    import producers
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    assert set(producers.obj_identity(PIC)) == {"clang"}


def test_obj_identity_follows_the_rllvm_binary(fakes):
    import producers
    first = producers.obj_identity(PIC)
    fakes.write("rllvm", extra="# rebuilt\n")
    producers.reset_memo()
    assert producers.obj_identity(PIC) != first


def _module(tmp_path: Path) -> Path:
    src = tmp_path / "pkg" / "m.ritz"
    src.parent.mkdir()
    src.write_text("fn f() -> i32\n    0\n")
    return src


def test_cas_module_key_changes_with_the_producer(build, fakes, tmp_path, monkeypatch):
    import producers
    monkeypatch.setenv("RITZ_NO_KEY_MEMO", "1")
    src = _module(tmp_path)
    cache = build.get_build_cache("ritz0")
    cache.set_import_context(project_root=src.parent)
    kernel = {"freestanding": True, "target_os": "", "clang": PIC[1:]}  # small PIC
    routed = build.cas_module_key(src, cache, "ritz0", kernel)
    hosted = build.cas_module_key(src, cache, "ritz0")
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    assert build.cas_module_key(src, cache, "ritz0", kernel) != routed
    assert build.cas_module_key(src, cache, "ritz0") == hosted, (
        "hosted -O2 is clang's under either setting: its entries stay valid")
    monkeypatch.delenv("RITZ_OBJ_PRODUCER")
    fakes.write("rllvm", extra="# rebuilt\n")
    producers.reset_memo()
    assert build.cas_module_key(src, cache, "ritz0", kernel) != routed


def test_cas_harness_key_names_clang(build, fakes, tmp_path, monkeypatch):
    """The harness object is hosted -O2: clang's, and the key says so."""
    import producers
    src = _module(tmp_path)
    key = build.cas_harness_key(src, [], "ritz0")
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    assert build.cas_harness_key(src, [], "ritz0") == key
    monkeypatch.setattr(producers, "clang_version", lambda: "clang version 0.0")
    assert build.cas_harness_key(src, [], "ritz0") != key


def test_hosted_provenance_records_the_producer(build, fakes, tmp_path, monkeypatch):
    src = _module(tmp_path)
    routed = build.hosted_provenance([src], "ritz0", "H", {"name": "debug"})
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    assert build.hosted_provenance([src], "ritz0", "H", {"name": "debug"}) != routed


def _freestanding_bin(build, tmp_path: Path, asm: Path):
    from manifest import BinaryConfig
    return BinaryConfig(name="k", src_path=tmp_path / "main.ritz", additional_sources=[],
                        freestanding=True, target="x86_64-none-elf", asm_files=[asm])


def test_freestanding_provenance_records_razm_next_to_each_s(build, fakes, tmp_path,
                                                             monkeypatch):
    import producers
    s = _asm(tmp_path)
    config = _freestanding_bin(build, tmp_path, s)
    record = build.freestanding_provenance(config, [], "ritz0", "H", tmp_path)
    (entry,) = record["asm"]
    assert entry[:2] == [str(s.resolve()), producers.sha256_file(s)]
    assert entry[3] == {"razm": producers.sha256_file(fakes.bin / "razm")}
    fakes.write("razm", extra="# rebuilt\n")
    producers.reset_memo()
    assert build.freestanding_provenance(config, [], "ritz0", "H", tmp_path) != record, (
        "a rebuilt razm must relink")
    monkeypatch.setenv("RITZ_ASM_PRODUCER", "as")
    record_as = build.freestanding_provenance(config, [], "ritz0", "H", tmp_path)
    assert "as" in record_as["asm"][0][3]


def test_freestanding_provenance_records_the_obj_producer(build, fakes, tmp_path,
                                                          monkeypatch):
    s = _asm(tmp_path)
    config = _freestanding_bin(build, tmp_path, s)
    routed = build.freestanding_provenance(config, [], "ritz0", "H", tmp_path)
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
    assert build.freestanding_provenance(config, [], "ritz0", "H", tmp_path) != routed


# --- the linker ------------------------------------------------------------------

def _pic_bin(build, tmp_path: Path, *, pic: bool, script: bool, target="x86_64-none-elf"):
    from manifest import BinaryConfig
    ld = tmp_path / "linker.ld"
    ld.write_text("SECTIONS { }\n")
    return BinaryConfig(name="k", src_path=tmp_path / "main.ritz", additional_sources=[],
                        freestanding=True, target=target, pic=pic,
                        linker_script=ld if script else None)


def test_link_hosted_runs_rld_hosted(build, fakes, tmp_path):
    """--gc-sections, then the runtime object, the objects and the archives
    (rld resolves them as a group). -march, -O, -g and -flto don't change
    the file, and rld takes none of them."""
    rt, a, b, lib = (tmp_path / n for n in ("rt.o", "a.o", "b.o", "libp.a"))
    out = tmp_path / "prog"
    profile = {"opt_level": 2, "debug": True, "lto": True}
    assert build.link_hosted(out, rt, [a, b], profile, archives=[lib])
    (call,) = fakes.calls("rld")
    assert call["args"] == ["--hosted", "--gc-sections", "-o", str(out), str(rt), str(a), str(b), str(lib)]
    assert fakes.calls("clang") == []


@pytest.mark.parametrize("pic, script, want", [
    (True, True, ["--pie", "--no-dynamic-linker", "-T", "{ld}"]),
    (False, True, ["-T", "{ld}"]),
    (False, False, []),
], ids=["pie", "scripted", "no-script"])
def test_link_freestanding_elf_runs_rld(build, fakes, tmp_path, pic, script, want):
    config = _pic_bin(build, tmp_path, pic=pic, script=script)
    a, lib, out = tmp_path / "a.o", tmp_path / "libp.a", tmp_path / "k.elf"
    assert build.link_freestanding_elf(config, out, [a], archives=[lib])
    (call,) = fakes.calls("rld")
    mode = [w.format(ld=tmp_path / "linker.ld") for w in want]
    assert call["args"] == [*mode, "-o", str(out), str(a), str(lib)]
    assert fakes.calls("ld.lld") == []


@pytest.mark.parametrize("producer", ["rld", "ld.lld"])
def test_a_harland_program_is_compiled_and_linked_to_collect_sections(
        build, fakes, tmp_path, monkeypatch, producer):
    """A `pic` bin for Harland: a section a function and a data object, and
    a link that drops what `_start` does not reach, whichever linker runs."""
    if producer == "ld.lld":
        monkeypatch.setenv("RITZ_LINK_PRODUCER", "ld")
    config = _pic_bin(build, tmp_path, pic=True, script=True)
    config.target_os = "harland"
    assert build.is_harland_program(config)
    flags = build.freestanding_target(config).clang_flags
    assert [f for f in flags if f.endswith("-sections")] == build.SECTION_FLAGS
    assert build.link_freestanding_elf(config, tmp_path / "p.elf", [tmp_path / "a.o"])
    (call,) = fakes.calls(producer)
    assert call["args"][:5] == ["--pie", "--no-dynamic-linker", "--gc-sections",
                                "-T", str(tmp_path / "linker.ld")]


@pytest.mark.parametrize("fields", [
    {"pic": False, "target_os": "harland"},
    {"pic": True, "target_os": ""},
    {"pic": True, "target_os": "linux", "target": "x86_64-unknown-linux-gnu"},
    {"pic": True, "target_os": "harland", "target": "x86_64-unknown-uefi"},
], ids=["kernel-module", "no-os", "linux", "uefi"])
def test_only_a_harland_program_collects_sections(build, fakes, tmp_path, fields):
    """A kernel, a kernel module, a boot image: found by their scripts'
    symbols and tables as well as their entry, so every section stays."""
    config = _pic_bin(build, tmp_path, pic=fields["pic"], script=True)
    config.target_os = fields["target_os"]
    config.target = fields.get("target", config.target)
    assert not build.is_harland_program(config)
    flags = build.freestanding_target(config).clang_flags
    assert not [f for f in flags if f.endswith("-sections")]
    if "uefi" not in config.target:
        assert build.link_freestanding_elf(config, tmp_path / "k.elf", [tmp_path / "a.o"])
        (call,) = fakes.calls("rld")
        assert "--gc-sections" not in call["args"]


def test_link_producer_ld_switches_back(build, fakes, tmp_path, monkeypatch):
    """RITZ_LINK_PRODUCER=ld: the links before rld, archives in a group."""
    monkeypatch.setenv("RITZ_LINK_PRODUCER", "ld")
    rt, a, lib = tmp_path / "rt.o", tmp_path / "a.o", tmp_path / "libp.a"
    assert build.link_hosted(tmp_path / "prog", rt, [a], {"opt_level": 0}, archives=[lib])
    config = _pic_bin(build, tmp_path, pic=True, script=True)
    assert build.link_freestanding_elf(config, tmp_path / "k.elf", [a], archives=[lib])
    assert fakes.calls("rld") == []
    (hosted,) = fakes.calls("clang")
    assert hosted["args"][:2] == [str(rt), str(a)]
    assert "-nostdlib" in hosted["args"] and "-Wl,--start-group" in hosted["args"]
    (elf,) = fakes.calls("ld.lld")
    assert elf["args"][:2] == ["--pie", "--no-dynamic-linker"]
    assert elf["args"][-3:] == ["--start-group", str(lib), "--end-group"]


@pytest.mark.parametrize("hosted", [True, False], ids=["hosted", "freestanding"])
def test_rld_failure_fails_the_link(build, fakes, tmp_path, monkeypatch, capsys, hosted):
    monkeypatch.setenv("FAKE_RLD_MODE", "fail")
    if hosted:
        ok = build.link_hosted(tmp_path / "prog", tmp_path / "rt.o", [tmp_path / "a.o"],
                               {"opt_level": 0})
    else:
        config = _pic_bin(build, tmp_path, pic=False, script=False)
        ok = build.link_freestanding_elf(config, tmp_path / "k.elf", [tmp_path / "a.o"])
    assert ok is False
    assert "rld linking failed: rld: deliberate failure" in capsys.readouterr().err
    assert fakes.calls("clang") == [] and fakes.calls("ld.lld") == [], "no fallback"


@pytest.mark.parametrize("env, value, needle", [
    ("RITZ_LINK_PRODUCER", "gold", "RITZ_LINK_PRODUCER='gold'"),
    ("RITZ_RLD", "/no/such/rld", "RITZ_RLD"),
], ids=["unknown-producer", "missing-rld"])
def test_no_linker_fails_the_link(build, fakes, tmp_path, monkeypatch, capsys, env,
                                  value, needle):
    monkeypatch.setenv(env, value)
    assert build.link_hosted(tmp_path / "prog", tmp_path / "rt.o", [tmp_path / "a.o"],
                             {"opt_level": 0}) is False
    config = _pic_bin(build, tmp_path, pic=False, script=False)
    assert build.link_freestanding_elf(config, tmp_path / "k.elf", [tmp_path / "a.o"]) is False
    assert capsys.readouterr().err.count(needle) == 2
    assert fakes.calls() == []


def test_link_identity_is_rlds_sha256(fakes, monkeypatch):
    import producers
    assert producers.link_identity() == {"rld": producers.sha256_file(fakes.bin / "rld")}
    monkeypatch.setenv("RITZ_LINK_PRODUCER", "ld")
    assert "rld" not in producers.link_identity()


def test_both_provenances_relink_for_a_rebuilt_rld(build, fakes, tmp_path, monkeypatch):
    import producers
    src = _module(tmp_path)
    config = _pic_bin(build, tmp_path, pic=True, script=True)
    hosted = build.hosted_provenance([src], "ritz0", "H", {"name": "debug"})
    elf = build.freestanding_provenance(config, [], "ritz0", "H", tmp_path)
    assert hosted["linker"] == elf["linker"] == producers.link_identity()
    fakes.write("rld", extra="# rebuilt\n")
    producers.reset_memo()
    assert build.hosted_provenance([src], "ritz0", "H", {"name": "debug"}) != hosted
    assert build.freestanding_provenance(config, [], "ritz0", "H", tmp_path) != elf
    monkeypatch.setenv("RITZ_LINK_PRODUCER", "ld")
    assert build.hosted_provenance([src], "ritz0", "H", {"name": "debug"})["linker"] == {
        "ld": "system"}


def test_uefi_stays_on_lld_link(build, fakes, tmp_path):
    """No rld in a UEFI bin's record: lld-link links it, so a rebuilt rld
    does not relink it."""
    import producers
    config = _pic_bin(build, tmp_path, pic=False, script=False,
                      target="x86_64-unknown-uefi")
    record = build.freestanding_provenance(config, [], "ritz0", "H", tmp_path)
    assert "linker" not in record
    fakes.write("lld-link")
    build.link_uefi("boot", tmp_path / "BOOT.EFI", [tmp_path / "a.o"], "efi_main")
    lld = fakes.calls("lld-link")
    assert fakes.calls("rld") == [] and len(lld) == 1
    # the PE header timestamp is a content hash, not the clock,
    # or two links of the same objects are never byte-identical.
    assert "/Brepro" in lld[0]["args"], lld[0]["args"]
    assert producers.link_identity() == {"rld": producers.sha256_file(fakes.bin / "rld")}


def test_tools_are_built_with_the_system_linker(fakes, tmp_path, monkeypatch):
    """rld, rllvm and razm are linked by ld, never by rld: rld can't link
    itself, and a tool's build must not wait on another's lock."""
    import producers
    seen = {}

    def run(cmd, **kw):
        seen.update(kw["env"])
        raise producers.ProducerError("stop")
    monkeypatch.setattr(producers, "TOOLS_DIR", tmp_path / "tools")
    monkeypatch.setattr(producers, "tool_compiler", lambda: "ritz0")
    monkeypatch.setattr(producers.subprocess, "run", run)
    with pytest.raises(producers.ProducerError):
        producers._build("rld", tmp_path / "tools" / "rld")
    assert seen["RITZ_LINK_PRODUCER"] == "ld"
    assert seen["RITZ_OBJ_PRODUCER"] == "clang" and seen["RITZ_ASM_PRODUCER"] == "as"


# --- the on-demand tool ---------------------------------------------------------

def _path_cli(*args, **env):
    import subprocess
    return subprocess.run([sys.executable, str(PKG_DIR / "producers.py"), "path", *args],
                          env={**os.environ, **env}, capture_output=True, text=True,
                          timeout=60)


def test_tool_override_must_be_executable_and_path_prints_the_tool(fakes, tmp_path,
                                                                    monkeypatch):
    import producers
    monkeypatch.setenv("RITZ_RLLVM", str(tmp_path / "missing"))
    with pytest.raises(producers.ProducerError, match="RITZ_RLLVM"):
        producers.tool("rllvm")
    # `producers.py path NAME`: prints the tool, refuses a non-tool, and
    # reports the same refusal as exit 1.
    r = _path_cli("razm")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{fakes.bin / 'razm'}\n"
    r = _path_cli("clang")
    assert r.returncode == 2
    assert "rllvm, razm or rld" in r.stderr
    r = _path_cli("rld", RITZ_RLD=str(tmp_path / "absent"))
    assert r.returncode == 1
    assert "not an executable file" in r.stderr


def test_tool_copy_is_current_only_while_its_sources_are(tmp_path, monkeypatch):
    import producers
    producers.reset_memo()
    monkeypatch.setattr(producers, "tool_compiler", lambda: "ritz0")
    monkeypatch.setattr(producers, "_compiler_hash", lambda compiler: "H")
    src = tmp_path / "a.ritz"
    src.write_text("fn a() -> i32\n    0\n")
    binary = tmp_path / "rllvm"
    binary.write_bytes(b"\x7fELF")
    manifest = binary.with_name("rllvm.manifest.json")

    def record(**over):
        rec = {"compiler": "ritz0", "compiler_hash": "H",
               "binary_sha256": producers.sha256_file(binary),
               "sources": [[str(src), producers.sha256_file(src)]], "runtime": []}
        rec.update(over)
        manifest.write_text(json.dumps(rec))

    record()
    assert producers.is_current(binary)
    record(compiler_hash="other")
    assert not producers.is_current(binary), "a changed ritz0 rebuilds"
    record(compiler="ritz1_bootstrap")
    assert not producers.is_current(binary)
    record()
    src.write_text("fn a() -> i32\n    1\n")
    assert not producers.is_current(binary), "an edited source rebuilds"
    record()
    binary.write_bytes(b"\x7fELF other")
    assert not producers.is_current(binary), "a foreign binary rebuilds"
    manifest.unlink()
    assert not producers.is_current(binary)


@pytest.mark.parametrize("llvmlite, built, want", [
    (True, ["ritz1_bootstrap", "ritz1"], "ritz0"),
    (False, ["ritz1_bootstrap", "ritz1"], "ritz1"),
    (False, ["ritz1_bootstrap"], "ritz1_bootstrap"),
    (False, [], None),
])
def test_tool_compiler_is_ritz0_else_a_built_ritz1(tmp_path, monkeypatch, llvmlite, built,
                                                   want):
    """The builder image ships ritz1 and no llvmlite: rllvm and
    razm are built by what can run there."""
    import importlib.util
    import producers
    producers.reset_memo()
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: (real("json") if llvmlite else None)
                        if name == "llvmlite" else real(name, *a))
    monkeypatch.setattr(producers, "ROOT", tmp_path)
    (tmp_path / "ritz1" / "build").mkdir(parents=True)
    for c in built:
        (tmp_path / "ritz1" / "build" / c).write_bytes(b"\x7fELF")
    try:
        if want is None:
            with pytest.raises(producers.ProducerError, match="llvmlite"):
                producers.tool_compiler()
        else:
            assert producers.tool_compiler() == want
    finally:
        producers.reset_memo()

