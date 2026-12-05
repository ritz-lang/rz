#!/usr/bin/env python3
"""The OS image in `out/<compiler>/<profile>/` (AGAST #5062).

The OS layer is built once per compiler per gate into out/<compiler>/<profile>/
with a MANIFEST, and every boot step consumes it read-only. These tests pin:

  * a MANIFEST mismatch makes a boot step refuse to run (os_out.sh);
  * each boot step's plan has no build action (main.yml's steps consume out/,
    and one step per compiler builds it);
  * building with compiler A, then B, then A again relinks nothing on the
    third build (build_os.sh's MANIFEST no-op check).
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


@pytest.mark.parametrize(
    "mutate, need",
    [
        (lambda out: None, "tree"),            # wrong --tree
        (lambda out: None, "compiler"),        # wrong --compiler
    ],
    ids=["tree", "compiler"],
)
def test_check_refuses_a_mismatched_manifest(tmp_path, mutate, need):
    out = tmp_path / "out"
    a = out / "harland.elf"
    a.parent.mkdir(parents=True)
    a.write_bytes(b"\x7fELF-a")
    _run_py(["write", str(out), "--compiler", "ritz1_bootstrap", "--profile", "debug",
             "--tree", "abc123", str(a)], cwd=tmp_path)
    mutate(out)
    tree = "other" if need == "tree" else "abc123"
    compiler = "ritz1_bootstrap" if need == "tree" else "ritz0"
    r = _run_py(["check", str(out), "--tree", tree, "--compiler", compiler],
                cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL" in r.stderr


def test_check_refuses_a_file_whose_bytes_changed(tmp_path):
    out = tmp_path / "out"
    a = out / "harland.elf"
    a.parent.mkdir(parents=True)
    a.write_bytes(b"\x7fELF-a")
    _run_py(["write", str(out), "--compiler", "ritz1_bootstrap", "--profile", "debug",
             "--tree", "abc123", str(a)], cwd=tmp_path)
    a.write_bytes(b"\x7fELF-a-tampered")
    r = _run_py(["check", str(out), "--tree", "abc123", "--compiler", "ritz1_bootstrap"],
                cwd=tmp_path)
    assert r.returncode == 1
    assert "does not match its MANIFEST sha256" in r.stderr


def test_check_with_no_manifest_fails(tmp_path):
    r = _run_py(["check", str(tmp_path / "out"), "--tree", "abc123"], cwd=tmp_path)
    assert r.returncode == 1
    assert "no MANIFEST" in r.stderr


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


def test_check_refuses_a_manifest_that_names_no_tree(tmp_path):
    """An out/ written without a source-tree key (a build where git could not
    name the tree) can't be matched to a checkout, so a boot refuses it."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "harland.elf").write_bytes(b"\x7fELF")
    _run_py(["write", str(out), "--compiler", "ritz1", "--profile", "debug",
             "--tree", "", str(out / "harland.elf")], cwd=tmp_path)
    r = _run_py(["check", str(out), "--tree", "abc123", "--compiler", "ritz1"],
                cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "names no source tree" in r.stderr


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

# A stub of indium_build.py that records its args and plants one initramfs
# ELF when asked to stage, so the OS build has something to manifest.
STAGE_STUB = """import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["STAGE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if "--build-only" in args:
    sys.exit(0)
# stage ... <bin-dir> <test-dir> (AGAST #5092): init is a /bin program.
bin_dir, test_dir = Path(args[-2]), Path(args[-1])
bin_dir.mkdir(parents=True, exist_ok=True)
test_dir.mkdir(parents=True, exist_ok=True)
(bin_dir / "init.elf").write_text("ELF-init")
(bin_dir / "init.elf.manifest.json").write_text(
    json.dumps({"compiler": os.environ.get("COMPILER", "")}))
"""


@pytest.fixture
def os_tree(tmp_path):
    """A fake repo with build_os.sh and stubs for rz and indium_build.py."""
    root = tmp_path / "repo"
    (root / "projects" / "indium" / "tools").mkdir(parents=True)
    (root / "projects" / "harland" / "tools").mkdir(parents=True)
    shutil.copy(REPO / OS_BUILD_PY, root / "projects/indium/tools/os_build.py")
    shutil.copy(REPO / BUILD_OS, root / "projects/indium/tools/build_os.sh")
    # A git HEAD, so the source-tree key is non-empty.
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "--allow-empty", "-q", "-m", "x"],
                   check=True)
    rz_log = tmp_path / "rz.log"
    stage_log = tmp_path / "stage.log"
    rz = root / "rz"
    rz.write_text(RZ_STUB)
    rz.chmod(0o755)
    (root / "projects/indium/tools/indium_build.py").write_text(STAGE_STUB)
    return {"root": root, "rz_log": rz_log, "stage_log": stage_log,
            "tmp": tmp_path}


def _build_os(root: Path, tmp: Path, rz_log: Path, stage_log: Path,
              compiler: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, RZ_LOG=str(rz_log), STAGE_LOG=str(stage_log),
               REPO=str(root), COMPILER=compiler)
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


def test_build_os_takes_the_tree_key_from_os_tree_without_git(os_tree):
    """The builder image has no git and its mounted checkout's .git may point
    outside the mount, so `rz-builder os` hands the key in as OS_TREE."""
    root, tmp, rz_log, stage_log = (os_tree["root"], os_tree["tmp"],
                                    os_tree["rz_log"], os_tree["stage_log"])
    shutil.rmtree(root / ".git")
    key = "f" * 40
    env = dict(os.environ, RZ_LOG=str(rz_log), STAGE_LOG=str(stage_log),
               REPO=str(root), COMPILER="ritz0", OS_TREE=key)
    r = subprocess.run(["/bin/bash", str(root / BUILD_OS), "ritz0"],
                       capture_output=True, text=True, cwd=root, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    record = json.loads((root / "out/ritz0/debug/MANIFEST").read_text())
    assert record["source_tree"] == key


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
    shutil.copy(REPO / OS_OUT, tools / "os_out.sh")
    (root / "projects/ritz/tools").mkdir(parents=True)
    shutil.copy(REPO / "projects/ritz/tools/sock_dir.sh",
                root / "projects/ritz/tools/sock_dir.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    (tools / "check_no_red_zone.py").write_text("import sys\nsys.exit(0)\n")
    (root / "projects/indium/tools").mkdir(parents=True)
    shutil.copy(REPO / OS_BUILD_PY, root / "projects/indium/tools/os_build.py")
    for name in ("indium_build.py", "phase.py"):
        shutil.copy(REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name)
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
    out = root / "out" / "ritz1_bootstrap" / "debug"
    (out / "initramfs").mkdir(parents=True)
    for f in ("harland.elf", "BOOTX64.EFI"):
        (out / f).write_bytes(b"\x7fELF")
    (out / "initramfs" / "init.elf").write_bytes(b"\x7fELF")
    head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                   text=True).strip()
    (out / "MANIFEST").write_text(json.dumps({
        "version": 1, "compiler": "ritz1_bootstrap", "profile": "debug",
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
    for job in ("build-all", "selfhosted-os"):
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
    """The OS is built once per compiler, before the boots consume it."""
    steps = _steps("selfhosted-os")
    for compiler in ("ritz1_bootstrap", "ritz1"):
        builds = [s for s in steps
                  if (run := str(s.get("run", ""))) and BUILD_OS in run
                  and run.split()[-1] == compiler]
        assert len(builds) == 1, [
            (s.get("name"), s.get("run")) for s in steps
            if BUILD_OS in str(s.get("run", ""))]


def test_build_all_builds_one_os_image_naming_no_compiler():
    """build-all builds the image its boots feed on once, and names no
    compiler: RZ_OS_COMPILER picks it, ritz1_bootstrap unless ci_local.py
    finds the diff may reach the compiler and names ritz0."""
    builds = [str(s.get("run", "")) for s in _steps("build-all")
              if BUILD_OS in str(s.get("run", ""))]
    assert builds == [f"bash {BUILD_OS}"], builds


def test_os_build_steps_come_before_the_boots():
    steps = _steps("selfhosted-os")
    first_build = min(i for i, s in enumerate(steps) if BUILD_OS in str(s.get("run", "")))
    boots = [i for i, s in enumerate(steps)
             if "projects/harland/tools/" in str(s.get("run", ""))
             and "test_" in str(s.get("run", ""))]
    assert boots and all(i > first_build for i in boots)
