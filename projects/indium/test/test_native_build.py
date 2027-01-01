#!/usr/bin/env python3
"""tools/native_build.py: what the guest is asked to build, how its answers
are read, and what is taken back. No guest and no build: the storage pool is
a directory behind a stand-in for goliath2.

    python3 -m pytest projects/indium/test/test_native_build.py -q
"""

from __future__ import annotations

import argparse
import dataclasses
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/indium/tools"))
import indium_build  # noqa: E402
import native_build  # noqa: E402
from native_build import BuildError, Console, Target  # noqa: E402

pytestmark = pytest.mark.unit

BASE = '[indium]\ntier = "base"\n'
HARLAND_BIN = '[[bin]]\nname = "{0}"\npath = "src/{0}.ritz"\ntarget_os = "harland"\n'
# goliath2's `ls DISK` and `cat DISK PATH`, over a directory.
GOLIATH2 = """#!/bin/sh
case $1 in
ls) cd "$2" && find . -type f | sed 's/^\\.//' ;;
cat) cat "$2$3" ;;
esac
"""


def package(root: Path, name: str, manifest: str) -> None:
    d = root / "projects" / name
    d.mkdir(parents=True)
    (d / "ritz.toml").write_text(f'[package]\nname = "{name}"\nversion = "0.1.0"\n{manifest}')


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A base package, one with a base bin and another, one outside the base,
    a library, and one with nothing for Harland."""
    root = tmp_path / "tree"
    (root / "projects").mkdir(parents=True)
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    package(root, "shell", HARLAND_BIN.format("shell") + BASE)
    package(root, "tools", HARLAND_BIN.format("cat") + '[bin.cat.indium]\ntier = "base"\n'
            + HARLAND_BIN.format("seq"))
    package(root, "game", HARLAND_BIN.format("game"))
    package(root, "codec", '[[lib]]\nname = "codec"\n')
    package(root, "server", '[[bin]]\nname = "server"\npath = "src/main.ritz"\n')
    return root


@pytest.fixture
def pool(tmp_path: Path) -> argparse.Namespace:
    """run()'s arguments, over a storage pool that is a directory."""
    goliath2 = tmp_path / "goliath2"
    goliath2.write_text(GOLIATH2)
    goliath2.chmod(0o755)
    args = argparse.Namespace(goliath2=goliath2, storage=tmp_path / "storage",
                              bin_dir=tmp_path / "bin", loader_dir=tmp_path / "boot",
                              kernel=tmp_path / "boot" / "kernel.elf")
    for d in (args.storage, args.bin_dir, args.loader_dir):
        d.mkdir()
    for name in ("kernel.elf", "BOOTX64.EFI", "HWINV.EFI"):
        (args.loader_dir / name).write_text(name)
    return args


def linked(args: argparse.Namespace, package: str, name: str, data: bytes,
           compiler: str = "ritz1") -> None:
    """`data` as the program the guest linked, with its build record."""
    out = Path(f"{args.storage}{native_build.WORK_TREE}/projects/{package}/build/debug/{name}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    Path(f"{out}.manifest.json").write_text(json.dumps({"compiler": compiler, "sources": [name]}))


def console(*lines: tuple[float, str]) -> Console:
    c = Console(io.StringIO())
    for at, text in lines:
        c.line(text, at)
    return c


# --- what the guest builds -------------------------------------------------

def test_targets_are_what_the_base_tier_leaves(tree: Path):
    got = native_build.targets(tree, indium_build.make_plan(tree))
    assert got == [Target("projects/codec"), Target("projects/game"),
                   Target("projects/tools", ("seq",))]


def test_every_program_of_the_image_is_base_or_a_target():
    plan = indium_build.make_plan(REPO)
    todo = {t.package: t.bins for t in native_build.targets(REPO, plan)}
    for unit in plan.units:
        where = f"projects/{unit.package}"
        if unit.tier == indium_build.BASE_TIER:
            assert where not in todo or unit.bin not in (todo[where] or (unit.bin,)), unit
        else:
            assert where in todo and unit.bin in (todo[where] or (unit.bin,)), unit


def test_script_records_the_status_of_every_step():
    script = native_build.guest_script([Target("projects/a"), Target("projects/b", ("x", "y"))])
    lines = script.splitlines()
    for name, command in (("checkout", "cp -r /src/rz /var/native-build/rz"),
                          ("projects/a", "/bin/rz build projects/a"),
                          ("projects/b", "/bin/rz build projects/b --bin x,y")):
        at = lines.index(command)
        assert lines[at - 1] == f"echo '[native] begin {name}'"
        assert lines[at + 1:at + 4] == ["status=$?",
                                        f'echo "{name} $status" >> /var/native-build/results',
                                        f'echo "[native] end {name} $status"']


def test_script_drops_the_last_runs_tree_and_results_first():
    lines = native_build.guest_script([]).splitlines()
    assert lines[1] == "rm -rf /var/native-build/rz /var/native-build/results"


# --- what it answers -------------------------------------------------------

def test_results_are_the_status_by_step():
    assert native_build.read_results("checkout 0\nprojects/a 1\n\nprojects/b\nprojects/c half\n") == {
        "checkout": 0, "projects/a": 1}


def test_console_times_each_step_and_sums_the_cache():
    c = console((0.5, "    Usable memory: 1000 MB"),
                (1.0, "[native] begin projects/a"), (2.0, "  ♻ 3 of 5 module object(s) from the shared cache"),
                (3.5, "[native] end projects/a 0"),
                (4.0, "[native] begin projects/b"), (4.5, "  ♻ 7 of 7 module object(s) from the shared cache"),
                (5.0, "[native] end projects/b 0"),
                (6.0, "[exit] free pages low water 51200"))
    assert c.took == {"projects/a": 2.5, "projects/b": 1.0}
    assert (c.cached, c.modules) == (10, 12)
    assert c.peak_mib() == 800


def test_peak_is_unknown_without_the_kernels_two_figures():
    assert console((0.5, "    Usable memory: 1000 MB")).peak_mib() == 0


def test_failures_name_the_first_error_and_the_unfinished():
    c = console((1.0, "[native] begin projects/a"), (1.1, "compiling a"),
                (1.2, "a.ritz:3: Error: no such name"), (1.3, "a.ritz:9: error: another"),
                (1.4, "[native] end projects/a 1"),
                (2.0, "[native] begin projects/b"), (2.1, "killed"),
                (2.2, "[native] end projects/b 139"))
    todo = [Target(f"projects/{n}") for n in "abcd"]
    results = {"checkout": 0, "projects/a": 1, "projects/b": 139, "projects/d": 0}
    assert native_build.failures(todo, results, c) == [
        "projects/a: exit 1: a.ritz:3: Error: no such name",
        "projects/b: exit 139: killed",
        "projects/c: the guest never finished it"]


def test_a_failed_checkout_is_a_failure():
    assert native_build.failures([], {"checkout": 1}, console()) == [
        "checkout: exit 1: no output"]


# --- the boot --------------------------------------------------------------

@pytest.mark.parametrize("guest, why", [
    ("exit 3", "QEMU exited 3"),
    ("echo 'KERNEL PANIC: x'", "the guest crashed: KERNEL PANIC: x"),
    ("echo '[native] begin projects/a'; exec sleep 60",
     "the guest did not power off within 1s, at projects/a"),
])
def test_a_bad_boot_says_why(guest: str, why: str):
    with pytest.raises(BuildError) as e:
        native_build.boot(["sh", "-c", guest, "qemu"], console(), 1)
    assert str(e.value) == why


def test_a_good_boot_returns_with_its_console_read():
    c = console()
    native_build.boot(["sh", "-c", "echo '[native] begin a'; echo '[native] end a 0'", "qemu"],
                      c, 30)
    assert list(c.took) == ["a"]


def test_the_boot_volume_runs_the_script(tmp_path: Path, monkeypatch):
    seen = {}

    def esp_image(argv, **_):
        esp = Path(argv[argv.index("--dir") + 1])
        seen["cmdline"] = (esp / "harland/cmdline").read_text()
        with tarfile.open(esp / "harland/initramfs.tar") as tar:
            seen["script"] = tar.extractfile("./boot/etc/native-build.rzsh").read()

    monkeypatch.setattr(native_build.subprocess, "run", esp_image)
    monkeypatch.setattr(native_build.root_pool, "cmdline", lambda pool, tail: f"root {tail}")
    for name in ("BOOTX64.EFI", "kernel", "pool"):
        (tmp_path / name).write_text(name)
    with tarfile.open(tmp_path / "boot.tar", "w", format=tarfile.USTAR_FORMAT):
        pass
    args = argparse.Namespace(loader_dir=tmp_path, kernel=tmp_path / "kernel",
                              boot_tar=tmp_path / "boot.tar", pool=tmp_path / "pool",
                              volume=tmp_path / "volumes" / "native")
    native_build.boot_volume(tmp_path, args, "echo hello\n")
    assert seen == {"cmdline": "root -- run=/bin/rzsh /boot/etc/native-build.rzsh\n",
                    "script": b"echo hello\n"}
    assert (tmp_path / "volumes/native.goliath").resolve() == tmp_path / "pool"


# --- what is taken back ----------------------------------------------------

def test_export_takes_base_programs_from_the_host_and_the_rest_from_the_guest(
        tree: Path, pool, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(indium_build.elf_strip, "strip", lambda data: b"stripped " + data)
    for name in ("shell", "cat"):
        (pool.bin_dir / f"{name}.elf").write_text(f"host {name}")
        (pool.bin_dir / f"{name}.elf.manifest.json").write_text("{}")
    linked(pool, "tools", "seq", b"guest seq")
    linked(pool, "tools", "cat", b"guest cat")
    linked(pool, "game", "game.elf", b"guest game")
    new = tmp_path / "new"
    assert native_build.export(indium_build.make_plan(tree), pool, new) == 2
    got = {p.name: p.read_bytes() for p in (new / "initramfs").glob("*.elf")}
    assert got == {"shell.elf": b"host shell", "cat.elf": b"host cat",
                   "seq.elf": b"stripped guest seq", "game.elf": b"stripped guest game"}
    record = json.loads((new / "initramfs/game.elf.manifest.json").read_text())
    assert record == {"compiler": "ritz1", "sources": ["game.elf"]}
    assert sorted(p.name for p in new.iterdir()) == [
        "BOOTX64.EFI", "HWINV.EFI", "harland.elf", "initramfs", "initramfs-test"]


def test_export_names_every_program_the_guest_did_not_link(tree: Path, pool, tmp_path: Path):
    for name in ("shell", "cat"):
        (pool.bin_dir / f"{name}.elf").write_text("")
        (pool.bin_dir / f"{name}.elf.manifest.json").write_text("{}")
    with pytest.raises(BuildError) as e:
        native_build.export(indium_build.make_plan(tree), pool, tmp_path / "new")
    assert str(e.value) == "game built no game\ntools built no seq"


def test_export_refuses_a_program_another_compiler_built(tree: Path, pool, tmp_path: Path,
                                                         monkeypatch):
    monkeypatch.setattr(indium_build.elf_strip, "strip", lambda data: data)
    linked(pool, "game", "game", b"", compiler="ritz0")
    plan = indium_build.make_plan(tree)
    game = dataclasses.replace(plan, units=tuple(u for u in plan.units if u.bin == "game"))
    with pytest.raises(BuildError, match="^game: game is damaged or not ritz1's$"):
        native_build.export(game, pool, tmp_path / "new")


def test_a_file_the_pool_lacks_is_named(pool):
    with pytest.raises(BuildError, match="^/var/x is not in the storage pool: "):
        native_build.pool_read(pool.goliath2, pool.storage, "/var/x")


# --- the command -----------------------------------------------------------

def test_without_kvm_it_is_a_setup_error(capsys):
    argv = ["run"]
    for name in ("storage", "volume", "bin-dir", "boot-tar", "pool", "kernel", "loader-dir",
                 "goliath2"):
        argv += [f"--{name}", "/nonexistent"]
    assert native_build.main([*argv, "--", "qemu", "-accel", "tcg"]) == native_build.EXIT_SETUP
    assert "SETUP ERROR: no KVM" in capsys.readouterr().err


def test_make_native_build_gives_the_job_its_arguments():
    out = subprocess.run(["make", "-n", "-C", str(REPO / "projects/indium"), "native-build"],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    job = out.stdout[out.stdout.index("native_build.py run"):]
    for want in ("--storage", "--volume", "--bin-dir", "--boot-tar", "--pool", "--kernel",
                 "--loader-dir", "--goliath2", "--out", " -- qemu-system-x86_64"):
        assert want in job, want
