#!/usr/bin/env python3
"""The OS image in `out/<compiler>/<profile>/` (AGAST #5062).

The OS layer is built once per compiler per gate into out/<compiler>/<profile>/
with a MANIFEST, and every boot step consumes it read-only. These tests pin:

  * a MANIFEST mismatch makes a boot step refuse to run (os_out.sh);
  * the source-tree key names the working tree, so an uncommitted edit is
    rebuilt rather than answered with its commit's image;
  * each boot step's plan has no build action (main.yml's steps consume out/,
    and one step per compiler builds it);
  * building with compiler A, then B, then A again relinks nothing on the
    third build (build_os.sh's MANIFEST no-op check);
  * out/'s kernel is stamped with the Indium version (indium_version.py),
    the MANIFEST records that version, and a new version (a new tag)
    rebuilds rather than reuse an image stamped with the old one.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

# Every test here runs os_build.py / build_os.sh / a boot script as a child
# process (or parses the workflow), so the whole module is integration.
pytestmark = pytest.mark.integration

REPO = ci_local.REPO_ROOT
OS_BUILD_PY = "projects/indium/tools/os_build.py"
BUILD_OS = "projects/indium/tools/build_os.sh"
OS_OUT = "projects/harland/tools/os_out.sh"
BOOT_SCRIPT = "projects/harland/tools/test_tier1_boot.sh"


# --------------------------------------------------------------------------
# os_build.py: the MANIFEST round trip and its refusal
# --------------------------------------------------------------------------


def _run_py(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO / OS_BUILD_PY), *args],
        capture_output=True, text=True, cwd=cwd,
    )


def test_write_then_check_round_trips(tmp_path):
    out = tmp_path / "out"
    a = out / "harland.elf"
    a.parent.mkdir(parents=True)
    a.write_bytes(b"\x7fELF-a")
    b = out / "BOOTX64.EFI"
    b.write_bytes(b"\x7fELF-b")

    r = _run_py(["write", str(out), "--compiler", "ritz1_bootstrap", "--profile", "debug",
                 "--tree", "abc123", str(a), str(b)], cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    record = json.loads((out / "MANIFEST").read_text())
    assert record["compiler"] == "ritz1_bootstrap" and record["profile"] == "debug"
    assert record["source_tree"] == "abc123"
    # Paths are recorded relative to out/, so check can resolve them.
    assert sorted(record["files"]) == ["BOOTX64.EFI", "harland.elf"]

    assert _run_py(["check", str(out), "--tree", "abc123", "--compiler", "ritz1_bootstrap"],
                   cwd=tmp_path).returncode == 0


# Each refusal: the MANIFEST's tree, the out/ file to tamper with (or None),
# the check's --tree and --compiler, and what the refusal must say. A table
# of rows in one test, not a matrix (tools_budget.toml caps the suite).
REFUSALS = [
    ("abc123", None, "other", "ritz1_bootstrap", "but this checkout is other"),
    ("abc123", None, "abc123", "ritz0", "not ritz0"),
    ("abc123", "harland.elf", "abc123", "ritz1_bootstrap", "does not match its MANIFEST sha256"),
    ("", None, "abc123", "ritz1_bootstrap", "names no source tree"),
    # Two edits of one commit: both dirty digests are named, so the refusal
    # never reads "built from tree X but this checkout is X".
    ("f" * 40 + "-dirty-0123456789abcdef", None, "f" * 40 + "-dirty-fedcba9876543210",
     "ritz1_bootstrap", "ffffffffffff-dirty-0123456789abcdef but this checkout is "
                        "ffffffffffff-dirty-fedcba9876543210"),
]


def test_check_refuses_an_image_that_is_not_this_tree(tmp_path):
    for i, (built, tamper, tree, compiler, says) in enumerate(REFUSALS):
        out = tmp_path / f"out{i}"
        out.mkdir()
        (out / "harland.elf").write_bytes(b"\x7fELF-a")
        _run_py(["write", str(out), "--compiler", "ritz1_bootstrap", "--profile", "debug",
                 "--tree", built, str(out / "harland.elf")], cwd=tmp_path)
        if tamper:
            (out / tamper).write_bytes(b"\x7fELF-a-tampered")
        r = _run_py(["check", str(out), "--tree", tree, "--compiler", compiler],
                    cwd=tmp_path)
        assert r.returncode == 1 and says in r.stderr, (i, r.stdout + r.stderr)
    r = _run_py(["check", str(tmp_path / "none"), "--tree", "abc123"], cwd=tmp_path)
    assert r.returncode == 1 and "no MANIFEST" in r.stderr, r.stderr


def test_write_records_the_compiler_binary_sha256(tmp_path):
    """The MANIFEST names the compiler by its bytes, not only its name: the
    builder image's ritz1 and a host's are both `ritz1` (AGAST #5070)."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "harland.elf").write_bytes(b"\x7fELF")
    compiler = tmp_path / "ritz1"
    compiler.write_bytes(b"the compiler")
    r = _run_py(["write", str(out), "--compiler", "ritz1", "--profile", "debug",
                 "--tree", "abc123", "--compiler-bin", str(compiler),
                 str(out / "harland.elf")], cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    record = json.loads((out / "MANIFEST").read_text())
    assert record["compiler_sha256"] == hashlib.sha256(b"the compiler").hexdigest()


def _out_dir(tmp_path, name, *, elf: bytes, provenance: str,
             extra: str | None = None) -> Path:
    out = tmp_path / name
    (out / "initramfs").mkdir(parents=True)
    files = [out / "harland.elf", out / "initramfs/init.elf",
             out / "initramfs/init.elf.manifest.json"]
    files[0].write_bytes(b"kernel")
    files[1].write_bytes(elf)
    files[2].write_text(provenance)
    if extra:
        files.append(out / extra)
        files[-1].write_bytes(b"x")
    r = _run_py(["write", str(out), "--compiler", "ritz1", "--profile", "debug",
                 "--tree", "abc123", *map(str, files)], cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    return out


@pytest.mark.parametrize(
    "elf, extra, same",
    [(b"init", None, True), (b"init-other", None, False), (b"init", "initramfs/x.elf", False)],
    ids=["same-bytes", "an-elf-differs", "a-file-only-in-one"],
)
def test_same_compares_the_payload_and_not_the_provenance(tmp_path, elf, extra, same):
    """An image build equals a host build when every kernel, loader and
    initramfs byte matches. Each ELF's .manifest.json records where and with
    which clang build it was made, so it always differs and is not compared."""
    host = _out_dir(tmp_path, "host", elf=b"init", provenance='{"clang": "host"}')
    image = _out_dir(tmp_path, "image", elf=elf, provenance='{"clang": "image"}', extra=extra)
    r = _run_py(["same", str(host), str(image)], cwd=tmp_path)
    assert (r.returncode == 0) == same, r.stdout + r.stderr


# --------------------------------------------------------------------------
# os_build.py tree: the key names the working tree, not just the commit
# --------------------------------------------------------------------------


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def git_tree(tmp_path):
    """A committed repo with one tracked source and an ignored build dir."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / ".gitignore").write_text("build/\n")
    (root / "kernel.ritz").write_text("fn main() -> i32\n    0\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "x")
    return root


def _tree_key(root: Path) -> str:
    r = _run_py(["tree", str(root)], cwd=root)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


def test_tree_key_names_the_working_tree(git_tree):
    """A boot of a dirty tree must not accept the image of its last commit
    (profile_doom.sh would measure HEAD, not the edit)."""
    head = _git(git_tree, "rev-parse", "HEAD")
    assert _tree_key(git_tree) == head
    (git_tree / "build").mkdir()
    (git_tree / "build" / "harland.elf").write_bytes(b"\x7fELF")
    assert _tree_key(git_tree) == head, "build output is not source"

    src = git_tree / "kernel.ritz"
    src.write_text("fn main() -> i32\n    1\n")
    edit_1 = _tree_key(git_tree)
    src.write_text("fn main() -> i32\n    2\n")
    edit_2 = _tree_key(git_tree)
    assert edit_1.startswith(head + "-dirty-"), "the key names the commit it is based on"
    assert len({head, edit_1, edit_2}) == 3
    assert _tree_key(git_tree) == edit_2, "an unchanged dirty tree keeps its key"
    _git(git_tree, "add", "kernel.ritz")
    assert _tree_key(git_tree) == edit_2, "a staged edit is the same tree"
    _git(git_tree, "reset", "-q")
    src.write_text("fn main() -> i32\n    0\n")
    assert _tree_key(git_tree) == head

    new = git_tree / "new.ritz"
    new.write_text("a\n")
    new_a = _tree_key(git_tree)
    new.write_text("b\n")
    assert len({head, new_a, _tree_key(git_tree)}) == 3, "a new source is in the key"


def test_check_reads_the_key_of_the_checkout_it_is_given(git_tree, tmp_path):
    """`check --tree-of ROOT` is `check --tree "$(os_build.py tree ROOT)"` in
    one process, and a ROOT git can't read is a refusal, not no key."""
    out = tmp_path / "out"
    out.mkdir()

    def check() -> subprocess.CompletedProcess:
        return _run_py(["check", str(out), "--tree-of", str(git_tree)], cwd=tmp_path)

    record = {"version": 1, "compiler": "ritz1", "source_tree": _tree_key(git_tree), "files": {}}
    (out / "MANIFEST").write_text(json.dumps(record))
    assert check().returncode == 0, check().stderr
    (git_tree / "kernel.ritz").write_text("fn main() -> i32\n    1\n")
    r = check()
    assert r.returncode == 1 and "but this checkout is" in r.stderr, r.stderr
    (git_tree / ".git" / "index").write_bytes(b"not an index")
    r = check()
    assert r.returncode == 1 and "no source-tree key for" in r.stderr, r.stderr


# --------------------------------------------------------------------------
# build_os.sh: A -> B -> A relinks nothing on the third build
# --------------------------------------------------------------------------

# A stub `rz` that records every `build harland --compiler X` call and plants
# the kernel/loader ELFs the OS build copies out.
RZ_STUB = """#!/usr/bin/env bash
echo "$@" >> "$RZ_LOG"
mkdir -p "$REPO/projects/harland/build/debug"
printf 'ELF-%s' "${@: -1}" > "$REPO/projects/harland/build/debug/harland.elf"
printf 'EFI-%s' "${@: -1}" > "$REPO/projects/harland/build/debug/BOOTX64.EFI"
printf 'EFI-%s' "${@: -1}" > "$REPO/projects/harland/build/debug/HWINV.EFI"
"""

# A stub of indium_build.py that records its args, has `rz` build each --with
# package, and plants one initramfs ELF when asked to stage, so the OS build
# has something to manifest.
STAGE_STUB = """import json, os, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["STAGE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if "--build-only" in args:
    for flag, name in zip(args, args[1:]):
        if flag == "--with":
            subprocess.run([os.environ["REPO"] + "/rz", "build", name, "--compiler",
                            os.environ["COMPILER"]], check=True)
    sys.exit(0)
# stage ... <bin-dir> <test-dir> (AGAST #5092): init is a /bin program.
bin_dir, test_dir = Path(args[-2]), Path(args[-1])
bin_dir.mkdir(parents=True, exist_ok=True)
test_dir.mkdir(parents=True, exist_ok=True)
(bin_dir / "init.elf").write_text("ELF-init")
(bin_dir / "init.elf.manifest.json").write_text(
    json.dumps({"compiler": os.environ.get("COMPILER", "")}))
"""


# A stub of indium_version.py: `version` prints INDIUM_VERSION (else a dev
# version) and `stamp-kernel SRC DEST` copies SRC to DEST with the version
# appended, logging each call with the INDIUM_VERSION it saw.
VERSION_STUB = """import os, shutil, sys
args = sys.argv[1:]
v = os.environ.get("INDIUM_VERSION", "1.0.0-dev+0123456789ab")
with open(os.environ["VERSION_LOG"], "a") as log:
    log.write(" ".join(args[:1]) + " " + os.environ.get("INDIUM_VERSION", "-") + "\\n")
if args[0] == "version":
    print(v)
elif args[0] == "stamp-kernel":
    data = open(args[1], "rb").read()
    open(args[2], "wb").write(data + b"+stamped " + v.encode())
else:
    sys.exit(2)
"""


# harland/tools/check_no_avx.py: logs the binaries it was handed to
# $AVX_LOG and exits $AVX_EXIT (0: the image is clean).
NO_AVX_STUB = """import os, sys
with open(os.environ["AVX_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("AVX_EXIT", "0")))
"""


@pytest.fixture
def os_tree(tmp_path):
    """A fake repo with build_os.sh and stubs for rz and indium_build.py."""
    root = tmp_path / "repo"
    (root / "projects" / "indium" / "tools").mkdir(parents=True)
    (root / "projects" / "harland" / "tools").mkdir(parents=True)
    shutil.copy(REPO / OS_BUILD_PY, root / "projects/indium/tools/os_build.py")
    shutil.copy(REPO / BUILD_OS, root / "projects/indium/tools/build_os.sh")
    rz_log = tmp_path / "rz.log"
    stage_log = tmp_path / "stage.log"
    rz = root / "rz"
    rz.write_text(RZ_STUB)
    rz.chmod(0o755)
    (root / "projects/indium/tools/indium_build.py").write_text(STAGE_STUB)
    (root / "projects/indium/tools/indium_version.py").write_text(VERSION_STUB)
    (root / "projects/harland/tools/check_no_avx.py").write_text(NO_AVX_STUB)
    (root / "projects/harland/tools/check_call_paths.py").write_text("import sys\nsys.exit(0)\n")
    (root / "projects/harland/tools/check_ring0_simd.py").write_text("import sys\nsys.exit(0)\n")
    # A clean git HEAD, so the source-tree key is non-empty and the build's
    # own output (ignored, as in the real tree) does not dirty it.
    (root / ".gitignore").write_text("build/\nout/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "x")
    return {"root": root, "rz_log": rz_log, "stage_log": stage_log,
            "tmp": tmp_path}


def _build_os(root: Path, tmp: Path, rz_log: Path, stage_log: Path,
              compiler: str, **extra: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "INDIUM_VERSION"}
    env.update(RZ_LOG=str(rz_log), STAGE_LOG=str(stage_log), REPO=str(root),
               COMPILER=compiler, VERSION_LOG=str(tmp / "version.log"),
               AVX_LOG=str(tmp / "avx.log"), **extra)
    return subprocess.run(
        ["/bin/bash", str(root / BUILD_OS), compiler],
        capture_output=True, text=True, cwd=root, env=env,
    )


@pytest.mark.integration
def test_compiler_a_then_b_then_a_relinks_nothing_on_the_third_build(os_tree):
    """The ticket's third test: ritz0 -> ritz1_bootstrap -> ritz0 leaves the third
    build a no-op because each compiler has its own out/ dir, keyed by the
    MANIFEST's source-tree key."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])

    r0 = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert r0.returncode == 0, r0.stdout + r0.stderr
    assert "OS build complete: ritz0" in r0.stdout

    r1 = _build_os(root, tmp, rz_log, stage_log, "ritz1_bootstrap")
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert "OS build complete: ritz1_bootstrap" in r1.stdout

    # ritz0 again: nothing to do, and `rz build` must not run again.
    before = len(rz_log.read_text().splitlines())
    r0b = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert r0b.returncode == 0, r0b.stdout + r0b.stderr
    assert "OS build up to date: ritz0" in r0b.stdout
    assert len(rz_log.read_text().splitlines()) == before, (
        f"the third build relinked (rz build ran again):\n{rz_log.read_text()}"
    )


def test_build_os_builds_the_working_tree(os_tree):
    """An edit is built, not answered with the image of the last commit; and
    a tree that moves under the build leaves no key naming what was built,
    so the build fails rather than write a MANIFEST."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    manifest = root / "out/ritz0/debug/MANIFEST"
    assert _build_os(root, tmp, rz_log, stage_log, "ritz0").returncode == 0
    (root / "projects/harland/tools/kernel.ritz").write_text("edited\n")
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert "OS build complete: ritz0" in r.stdout, r.stdout + r.stderr
    assert rz_log.read_text().count("build harland --compiler ritz0") == 2
    assert json.loads(manifest.read_text())["source_tree"] == _tree_key(root)
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert "OS build up to date: ritz0" in r.stdout, r.stdout + r.stderr

    manifest.unlink()
    (root / "rz").write_text(RZ_STUB + 'echo moved > "$REPO/stray.ritz"\n')
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert r.returncode == 1 and "changed during the build" in r.stdout, r.stdout + r.stderr
    assert not manifest.exists()


def test_build_os_stamps_its_kernel_and_keys_the_image_on_the_version(os_tree):
    """out/'s kernel is a stamped copy; the MANIFEST records the version, a
    check that names another refuses it, and a new version (a tag on the
    commit already built: the tree key is unchanged) rebuilds."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    out = root / "out/ritz0/debug"
    assert (out / "harland.elf").read_bytes() == b"ELF-ritz0+stamped 1.0.0-dev+0123456789ab"
    assert (root / "projects/harland/build/debug/harland.elf").read_bytes() == b"ELF-ritz0", (
        "the build's own kernel is left unstamped")
    assert json.loads((out / "MANIFEST").read_text())["image_version"] == "1.0.0-dev+0123456789ab"

    tree = _tree_key(root)
    r = _run_py(["check", str(out), "--tree", tree, "--image-version", "1.0.0"], cwd=tmp)
    assert r.returncode == 1 and "stamped 1.0.0-dev+0123456789ab" in r.stderr, r.stderr
    r = _run_py(["check", str(out), "--tree", tree], cwd=tmp)
    assert r.returncode == 0, "a consumer that names no version takes any"

    r = _build_os(root, tmp, rz_log, stage_log, "ritz0")
    assert "OS build up to date: ritz0" in r.stdout, r.stdout + r.stderr
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0", INDIUM_VERSION="1.0.0")
    assert "OS build complete: ritz0" in r.stdout, r.stdout + r.stderr
    assert (out / "harland.elf").read_bytes() == b"ELF-ritz0+stamped 1.0.0"


def test_build_os_takes_the_tree_key_from_os_tree_without_git(os_tree):
    """The builder image has no git and its mounted checkout's .git may point
    outside the mount, so `rz-builder os` hands the key in as OS_TREE."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    shutil.rmtree(root / ".git")
    key = "f" * 40
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0", OS_TREE=key)
    assert r.returncode == 0, r.stdout + r.stderr
    record = json.loads((root / "out/ritz0/debug/MANIFEST").read_text())
    assert record["source_tree"] == key
    # No git, so no tag to read: the version names the commit and no
    # release, unless the caller passes INDIUM_VERSION.
    assert record["image_version"] == "0.0.0-untagged+ffffffffffff"
    r = _build_os(root, tmp, rz_log, stage_log, "ritz0", OS_TREE=key,
                  INDIUM_VERSION="1.0.0")
    assert json.loads((root / "out/ritz0/debug/MANIFEST").read_text())["image_version"] == "1.0.0"


def test_build_os_records_the_ritz1_binary_it_built_with(os_tree):
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    ritz1 = root / "projects/ritz/ritz1/build/ritz1"
    ritz1.parent.mkdir(parents=True)
    ritz1.write_bytes(b"ritz1 bytes")
    r = _build_os(root, tmp, rz_log, stage_log, "ritz1")
    assert r.returncode == 0, r.stdout + r.stderr
    record = json.loads((root / "out/ritz1/debug/MANIFEST").read_text())
    assert record["compiler"] == "ritz1"
    assert record["compiler_sha256"] == hashlib.sha256(b"ritz1 bytes").hexdigest()


def test_build_os_refuses_an_image_with_avx_code(os_tree):
    """Every staged binary the kernel side runs goes through check_no_avx.py;
    a refusal fails the build before the MANIFEST, so the image is never
    taken as up to date and no boot consumes it."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    out = root / "out/ritz1/debug"
    r = _build_os(root, tmp, rz_log, stage_log, "ritz1", AVX_EXIT="1")
    assert r.returncode == 1 and "the ritz1 image holds AVX code" in r.stdout, r.stdout + r.stderr
    assert not (out / "MANIFEST").exists()
    staged = [str(out / name) for name in ("harland.elf", "BOOTX64.EFI", "HWINV.EFI")]
    assert (tmp / "avx.log").read_text().split() == staged

    r = _build_os(root, tmp, rz_log, stage_log, "ritz1")
    assert r.returncode == 0 and "OS build complete: ritz1" in r.stdout, r.stdout + r.stderr


@pytest.mark.integration
def test_each_compiler_gets_its_own_out_dir(os_tree):
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    _build_os(root, tmp, rz_log, stage_log, "ritz0")
    _build_os(root, tmp, rz_log, stage_log, "ritz1_bootstrap")
    assert (root / "out" / "ritz0" / "debug" / "MANIFEST").is_file()
    assert (root / "out" / "ritz1_bootstrap" / "debug" / "MANIFEST").is_file()
    m0 = json.loads((root / "out/ritz0/debug/MANIFEST").read_text())
    m1 = json.loads((root / "out/ritz1_bootstrap/debug/MANIFEST").read_text())
    assert m0["compiler"] == "ritz0" and m1["compiler"] == "ritz1_bootstrap"


# --------------------------------------------------------------------------
# The boot step refuses an out/ whose MANIFEST does not match the tree
# --------------------------------------------------------------------------

QEMU_STUB = """#!/usr/bin/env bash
echo "ran" > "$QEMU_RAN"
sleep 1
"""
QEMU_IMG_STUB = "#!/usr/bin/env bash\n: > \"${@: -1}\"\n"
MKINITRAMFS_STUB = """import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
"""


@pytest.fixture
def boot_tree(tmp_path):
    """A fake repo whose boot script consumes out/ (stub QEMU)."""
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / BOOT_SCRIPT, tools / "test_tier1_boot.sh")
    shutil.copy(REPO / "projects/harland/tools/guest_fit.sh", tools / "guest_fit.sh")
    shutil.copy(REPO / OS_OUT, tools / "os_out.sh")
    (root / "projects/ritz/tools").mkdir(parents=True)
    shutil.copy(REPO / "projects/ritz/tools/sock_dir.sh",
                root / "projects/ritz/tools/sock_dir.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    (tools / "check_no_red_zone.py").write_text("import sys\nsys.exit(0)\n")
    (root / "projects/indium/tools").mkdir(parents=True)
    shutil.copy(REPO / OS_BUILD_PY, root / "projects/indium/tools/os_build.py")
    for name in ("elf_strip.py", "indium_build.py", "indium_version.py", "package_pool.py", "src_layer.py",
                 "phase.py"):
        shutil.copy(REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name)
    (root / "projects/ritz/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/ritz/tools/job_sizing.py", root / "projects/ritz/tools")
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n[[bin]]\nname = "init"\ntarget_os = "harland"\n')
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "--allow-empty", "-q", "-m", "x"],
                   check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (tmp_path / "OVMF_CODE.fd").write_bytes(b"")
    # The OS image: present, but its MANIFEST names a different tree.
    out = root / "out" / "ritz1" / "debug"
    (out / "initramfs").mkdir(parents=True)
    for f in ("harland.elf", "BOOTX64.EFI"):
        (out / f).write_bytes(b"\x7fELF")
    (out / "initramfs" / "init.elf").write_bytes(b"\x7fELF")
    head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                   text=True).strip()
    (out / "MANIFEST").write_text(json.dumps({
        "version": 1, "compiler": "ritz1", "profile": "debug",
        "source_tree": "0" * 40,  # not this checkout
        "files": {"harland.elf": "x"},
    }))
    return {"root": root, "script": tools / "test_tier1_boot.sh",
            "stubs": stubs, "tmp": tmp_path, "head": head}


def _boot(boot_tree, *, skip_build="1", env_extra=None):
    stubs = boot_tree["stubs"]
    for name, body in (("qemu-system-x86_64", QEMU_STUB),
                       ("qemu-img", QEMU_IMG_STUB)):
        p = stubs / name
        p.write_text(body)
        p.chmod(0o755)
    env = {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(boot_tree["tmp"]),
        "SKIP_BUILD": skip_build,
        "BOOT_TIMEOUT": "3",
        "OVMF_CODE": str(boot_tree["tmp"] / "OVMF_CODE.fd"),
        "QEMU_RAN": str(boot_tree["tmp"] / "qemu.ran"),
        "POWEROFF_WAIT": "1",
        **(env_extra or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(boot_tree["script"]), "native"],
        env=env, capture_output=True, text=True, timeout=60,
    )


@pytest.mark.integration
def test_manifest_mismatch_makes_a_boot_refuse_to_run(boot_tree):
    """A boot consumes out/ read-only: a MANIFEST whose source tree is not
    this checkout must stop the boot before QEMU runs."""
    r = _boot(boot_tree)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refusing to boot a stale OS build" in r.stdout + r.stderr
    assert not (boot_tree["tmp"] / "qemu.ran").exists(), (
        "the boot ran QEMU against an out/ whose MANIFEST did not match"
    )


# --------------------------------------------------------------------------
# main.yml: one OS build step per compiler; boot steps have no build action
# --------------------------------------------------------------------------

BOOT_SCRIPTS = ("test_tier1_boot.sh",)


def _steps(job: str) -> list[dict]:
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    return spec["jobs"][job]["steps"]


def test_each_boot_step_has_no_build_action():
    """Every boot step consumes out/ read-only: SKIP_BUILD=1 and no rz build
    or stager build in its run block."""
    offenders = []
    for job in ("build-all", "ritz0-os"):
        for s in _steps(job):
            run = str(s.get("run", ""))
            if "projects/harland/tools/" not in run or ".sh" not in run:
                continue
            if "test_" not in run:
                continue
            if "SKIP_BUILD=1" not in run:
                offenders.append(f"{job}/{s.get('name')}: missing SKIP_BUILD=1")
            for banned in ("./rz build", "rz build", "indium_build.py stage",
                           "build_os.sh"):
                if banned in run:
                    offenders.append(f"{job}/{s.get('name')}: boots must not "
                                     f"run {banned!r}")
    assert not offenders, "\n".join(offenders)


def test_one_os_build_step_per_compiler():
    """The OS is built once per compiler, before the boots consume it:
    ritz1's in build-all (the default, named by nothing), ritz0's in
    ritz0-os."""
    runs = [str(s.get("run", "")) for job in ("build-all", "ritz0-os")
            for s in _steps(job) if BUILD_OS in str(s.get("run", ""))]
    assert sorted(runs) == [f"bash {BUILD_OS}", f"bash {BUILD_OS} ritz0"], runs


def test_build_all_builds_one_os_image_naming_no_compiler():
    """build-all builds the image its boots feed on once, and names no
    compiler: build_os.sh's default, ritz1."""
    builds = [str(s.get("run", "")) for s in _steps("build-all")
              if BUILD_OS in str(s.get("run", ""))]
    assert builds == [f"bash {BUILD_OS}"], builds


def test_os_build_steps_come_before_the_boots():
    steps = _steps("ritz0-os")
    first_build = min(i for i, s in enumerate(steps) if BUILD_OS in str(s.get("run", "")))
    boots = [i for i, s in enumerate(steps)
             if "projects/harland/tools/" in str(s.get("run", ""))
             and "test_" in str(s.get("run", ""))]
    assert boots and all(i > first_build for i in boots)
