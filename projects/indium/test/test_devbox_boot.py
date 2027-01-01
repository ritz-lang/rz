#!/usr/bin/env python3
"""The dev-box shell image boots to a working /bin (AGAST #5384).

`make -C projects/indium shell` boots the one Indium image in shell mode and,
unlike the plain shell of #4252, carries what a person at the rzsh prompt needs to
build on the guest: the Harland toolchain ELFs the Indium plan ships,
their link inputs under `/lib` (`/lib/ritz_start.o`, `/lib/linker_pie.ld`),
the whole monorepo at `/src/rz` with `/share/ritzlib` linked into it
(tools/src_layer.py), and a scratch `/home`. `/tmp` is the kernel's.

This test pins:

  * the Makefile: `make -n shell-image` packs those into the Indium image
    (the one list, DEVBOX_INITRAMFS), stages the src layer through
    tools/src_layer.py, and makes the `/home` directory;
  * tools/devbox_smoke.sh is the boot test and names the session it drives;
  * the fixture it compiles is a self-contained Hello, world!
  * the devbox-pkg fixture is a real package (ritz.toml + a ritzlib
    dependency) the guest's `rz run` builds against `/share/ritzlib`, so a
    missing or stale copy fails the build (AGAST #5258);
  * (integration) the real boot: the smoke script boots the image, the
    guest's `rz list` in `/src/rz` shows every project and src_check passes,
    the guest compiles and runs the hello fixture with its own ritz1 -> rllvm
    -> rld, then builds and runs devbox-pkg, and the serial transcript shows
    `ls /bin`, `ls /lib`, `rz --version`, `rz list`, `/home` and `/tmp`
    writes, `Hello, world!`, `package ok: 2 names, first ritz` and its
    sin/cos/sqrt line from ritzlib.math (AGAST #5640); then
    `rz new hello`, `rz build` and `rz run` take a fresh package from
    scaffold to `Hello, world!`, and `rz new greet --lib` builds a library
    (AGAST #5488).

Run the fast pins:
    python3 -m pytest projects/indium/test/test_devbox_boot.py -q -m "not integration"
The real boot (builds the image unless SKIP_BUILD=1 is set):
    python3 -m pytest projects/indium/test/test_devbox_boot.py -q -m integration
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INDIUM = REPO / "projects" / "indium"
MAKEFILE = INDIUM / "Makefile"
SMOKE = INDIUM / "tools" / "devbox_smoke.sh"
HELLO = INDIUM / "test" / "fixtures" / "hello.ritz"
DEVBOX_PKG = INDIUM / "test" / "fixtures" / "devbox-pkg"


def _make_n(target: str, *args: str) -> str:
    env = {k: v for k, v in os.environ.items()
           if k not in ("COMPILER", "MAKEFLAGS", "MAKELEVEL")}
    return subprocess.run(
        ["make", "-n", "-C", str(INDIUM), target,
         "RITZ1_MAKE=echo MAKE-RITZ1", *args],
        capture_output=True, text=True, check=True, env=env,
    ).stdout


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_shell_image_packs_the_dev_box_inputs():
    """The Indium image carries the link inputs and the src layer;
    the toolchain ELFs come from the Indium plan."""
    out = _make_n("shell-image", "RITZ1_BIN=/nonexistent/ritz1")
    for want in (
        "ritz_start.harland.x86_64.o:/lib/ritz_start.o",
        "linker_pie.ld:/lib/linker_pie.ld",
        "isr_stubs.s:/lib/isr_stubs.s",
        "isr_stubs.linux.o:/lib/isr_stubs.linux.o",
        "e1m1.wad:/share/doom/e1m1.wad",
        "--layer build/src/src.tar",
    ):
        assert want in out, f"Indium image is missing {want}:\n{out}"
    # /bin holds programs only: the link inputs and razm's reference object
    # are /lib's, where a person at the prompt does not mistake one for a
    # tool or link the kernel's isr_stubs into a program.
    for name in ("ritz_start.o", "linker_pie.ld", "isr_stubs.s", "isr_stubs.linux.o"):
        assert f":/bin/{name}" not in out, f"{name} is staged in /bin:\n{out}"
    # /src/rz and /share/ritzlib are the src layer, staged by its one owner.
    assert "src_layer.py stage" in out, out
    # /home is the storage disk's. Steven's account is a starter file of a
    # home, in the image only when the developer asks.
    assert ":/home" not in out and "/etc/skel" not in out, out
    asked = _make_n("shell-image", "RITZ1_BIN=/nonexistent/ritz1", "STEVEN_PACK_ACCOUNT=1", "STEVEN_ACCOUNT_SRC=/x/a.env")
    assert "--dir build/steven-home:/etc/skel/harland/.steven" in asked, asked


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_image_of_a_staged_os_layer_builds_no_os_code():
    """OS_LAYER=DIR packs build_os.sh's binaries, the whole image's tar, into
    the caller's BUILD_DIR (harland's laptop stick boots that tar)."""
    out = _make_n("/mine/indium-initramfs.tar", "OS_LAYER=/layer", "BUILD_DIR=/mine")
    for want in ("--bin-dir /layer/initramfs ", "--test-dir /layer/initramfs-test ",
                 "--layer /mine/src/src.tar", "--output /mine/indium-initramfs.tar.new"):
        assert want in out, f"missing {want}:\n{out}"
    for never in ("indium_build.py stage", "MAKE-RITZ1", "harland kernel", "root_pool.py", "build goliath"):
        assert never not in out, f"{never} runs:\n{out}"


def test_smoke_is_the_boot_test_and_drives_the_dev_box_session():
    assert SMOKE.is_file(), f"missing {SMOKE}"
    assert os.access(SMOKE, os.X_OK), f"{SMOKE} is not executable"
    code = SMOKE.read_text()
    for command in (
        "ls /bin",
        "rz --version",
        "rz list",
        "rz build hello",
        "rz run hello",
        "cd {WORK_TREE}/projects/prism",
        "rz build --target-os harland",
        "rz build --target-os harland --bin prism_vk",
        "cd /src/rz",
        "/test/src_check",
        "mkdir /src/rz/build",
        "fixtures/hello.ritz",
        "rllvm -c /tmp/hello.ll",
        "rld --pie --no-dynamic-linker",
        "/tmp/hello",
        "mkdir /home/devbox",
        "ls /share/ritzlib",
        "fixtures/devbox-pkg",
        "ls /lib",
        "rz new hello",
        "rz build",
        "rz run -- ritz",
        "rz new greet --lib",
    ):
        assert command in code, f"{SMOKE.name} does not drive `{command}`"


def test_hello_fixture_is_self_contained_and_prints():
    text = HELLO.read_text()
    assert "fn main() -> i32" in text, text
    assert 'print("Hello, world!\\n")' in text, text
    # Self-contained: the .ll depends on nothing but the runtime shim.
    assert "import " not in text, text


def test_rz_workspace_fixture_hello_prints_a_greeting_its_build_makes():
    """`rz build hello` / `rz run hello` build the staged fixture package
    with the guest toolchain: `words`, a Harland program of the package, makes
    the source that holds the greeting `hello` prints."""
    pkg = REPO / "projects/rz/testdata/fixtures/harland-workspace/projects/hello"
    manifest = tomllib.loads((pkg / "ritz.toml").read_text())
    assert [b["name"] for b in manifest["bin"]] == ["hello", "words"], manifest
    for program in manifest["bin"]:
        assert program["target_os"] == "harland", program
        assert program["freestanding"] and program["link_runtime"], program
    (generator,) = manifest["generate"]
    assert generator["bin"] == "words", generator
    assert generator["args"] == ["Hello, world!"], generator
    assert generator["outputs"] == ["src/greeting.ritz"], generator
    # The greeting's source is made on the guest, never shipped.
    shipped = subprocess.run(["git", "ls-files", "src"], cwd=pkg, check=True,
                             capture_output=True, text=True).stdout.split()
    assert shipped == ["src/main.ritz", "src/words.ritz"], shipped


def test_devbox_package_fixture_is_a_real_ritzlib_package():
    """The guest builds a package with a ritz.toml and a ritzlib dependency
    (AGAST #5258), not a self-contained single file."""
    manifest = (DEVBOX_PKG / "ritz.toml").read_text()
    assert "[package]" in manifest, manifest
    assert "[[bin]]" in manifest, manifest
    assert "ritzlib = { path =" in manifest, manifest
    main = (DEVBOX_PKG / "src" / "main.ritz").read_text()
    assert "import ritzlib.gvec" in main, main
    assert 'print("package ok:' in main, main
    # It is staged into the guest image, not built by the host sweep, so the
    # root workspace declares it excluded.
    workspace = (REPO / "rz.toml").read_text()
    assert '"projects/indium/test/fixtures/devbox-pkg"' in workspace, (
        "the dev-box package fixture must be a [workspace].exclude entry")


@pytest.mark.integration
def test_devbox_boot_compiles_hello_on_the_guest(tmp_path):
    """The real boot: build (or consume) the shell image and drive it."""
    logs = tmp_path / "logs"
    logs.mkdir()
    env = {**os.environ, "KEEP_WORK": str(logs)}
    r = subprocess.run(["bash", str(SMOKE)], env=env,
                       capture_output=True, text=True, timeout=2700)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: dev-box shell image boots" in r.stdout, r.stdout
    assert "FAIL" not in r.stdout, r.stdout
    log = (logs / "devbox.log").read_text(errors="replace")
    assert "KERNEL PANIC" not in log and "!!! EXCEPTION !!!" not in log
    # The transcript is the evidence: the tools are in /bin, rz answers, and
    # the guest's own compiler built and ran hello.
    assert "rz 0.1.0" in log, log[-2000:]
    assert "Projects (3):" in log and "alpha" in log and "beta" in log
    assert "hello" in log, log[-2000:]
    assert "Hello, world!" in log, log[-2000:]
    # The monorepo arrived whole: src_check hashed every file under /src/rz.
    assert "[src_check] OK " in log, log[-2000:]
    # The guest built a real package against /share/ritzlib and ran it.
    assert "package ok: 2 names, first ritz" in log, log[-2000:]
    assert "math ok: sqrt 1500000 sin 500000 cos 500000" in log, log[-2000:]
