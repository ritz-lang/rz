#!/usr/bin/env python3
"""`make indium-desktop`: the Prism session on a dev-desktop-sized machine.

The fast pins read the Makefile's dry run, so they need no build and no guest:

  * `make -n indium-desktop` boots `make prism`'s machine with 4 GB of RAM, the
    Venus virtio-gpu at 1920x1080 on a GL window, the HD Audio controller on
    the host's sound server, the virtio keyboard and tablet, slirp networking,
    and DESKTOP_STORAGE as its one storage disk;
  * that disk is created as a 20G qcow2 (sparse: qemu-img allocates nothing
    up front), `make shell`'s at SHELL_STORAGE_SIZE, 2G, and every other
    storage disk at STORAGE_SIZE, 512M;
  * every VM size is a `?=` variable: PRISM_RAM, SHELL_RAM, STORAGE_SIZE,
    SHELL_STORAGE_SIZE and the desktop's own are taken from the environment.

The integration test boots tools/test_desktop_storage_boot.sh (CI runs it
too): a guest on a blank 20G disk claims it, and df on /home and /var reports
its size; a 512M disk grown with `qemu-img resize` reports the new size and
keeps its files.

Run the fast pins:
    python3 -m pytest projects/indium/test/test_indium_desktop.py -q -m "not integration"
The real boot (builds the OS image unless SKIP_BUILD=1 is set):
    python3 -m pytest projects/indium/test/test_indium_desktop.py -q -m integration
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INDIUM = REPO / "projects" / "indium"
BOOT_TEST = INDIUM / "tools" / "test_desktop_storage_boot.sh"

# The make variables a caller's environment may set that would change what
# the dry run prints.
SCRUBBED = ("COMPILER", "MAKEFLAGS", "MAKELEVEL", "MFLAGS", "GPU", "AUDIO",
            "PRISM_RAM", "SHELL_RAM", "STORAGE_SIZE", "SHELL_STORAGE_SIZE",
            "DESKTOP_RAM", "DESKTOP_STORAGE", "DESKTOP_STORAGE_SIZE", "QEMU_DISPLAY",
            "PRISM_STORAGE", "SHELL_STORAGE", "NETDEV")


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED}
    env.update(extra)
    return env


def _make_n(*args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "RITZ1_MAKE=echo MAKE-RITZ1",
         "OVMF_CODE=/ovmf/OVMF_CODE.fd", *args],
        env=env if env is not None else _env(), check=True,
        capture_output=True, text=True, timeout=60).stdout


def _qemu_argv(dry_run: str) -> list[str]:
    """The QEMU argv of the one prism_qemu.sh line in a dry run."""
    words = shlex.split(dry_run.replace("\\\n", " "), comments=False)
    start = words.index("qemu-system-x86_64")
    end = words.index("-no-reboot", start)
    return words[start:end + 1]


def _after(argv: list[str], flag: str) -> list[str]:
    """Every value given to `flag` in argv, in order."""
    return [argv[i + 1] for i, w in enumerate(argv[:-1]) if w == flag]


def _desktop_argv(*args: str, env: dict[str, str] | None = None) -> list[str]:
    return _qemu_argv(_make_n("indium-desktop", "AUDIO=pa", *args, env=env))


@pytest.mark.unit
def test_desktop_has_4g_of_ram():
    assert _after(_desktop_argv(), "-m") == ["4G"]


@pytest.mark.unit
def test_desktop_boots_the_venus_gpu_on_a_gl_window():
    argv = _desktop_argv()
    devices = _after(argv, "-device")
    gpus = [d for d in devices if d.startswith("virtio-gpu")]
    assert gpus == ["virtio-gpu-gl-pci,edid=on,xres=1920,yres=1080,blob=on,"
                    "hostmem=1024M,venus=on"]
    assert _after(argv, "-vga") == ["none"]
    assert _after(argv, "-display") == ["gtk,gl=on"]


@pytest.mark.unit
def test_desktop_guest_ram_is_not_a_memfd():
    # Under Venus a memfd behind guest RAM crashes QEMU 10.2.1: the only
    # memory backend is the Panda ivshmem region.
    argv = _desktop_argv()
    backends = _after(argv, "-object")
    assert all("memfd" not in b for b in backends)
    assert all(b.startswith("memory-backend-file,id=panda-mb,") for b in backends)
    assert _after(argv, "-machine") == ["q35,kernel-irqchip=split"]


@pytest.mark.unit
def test_desktop_plays_sound_through_hda_on_the_host_server():
    argv = _desktop_argv()
    devices = _after(argv, "-device")
    assert "ich9-intel-hda,id=hda" in devices
    assert any(d.startswith("hda-output,audiodev=snd0,") for d in devices)
    assert _after(argv, "-audiodev") == ["pa,id=snd0"]


@pytest.mark.unit
def test_desktop_has_keyboard_tablet_and_slirp():
    argv = _desktop_argv()
    devices = _after(argv, "-device")
    assert "virtio-keyboard-pci,romfile=" in devices
    assert "virtio-tablet-pci" in devices
    assert _after(argv, "-netdev") == ["user,id=net0"]


@pytest.mark.unit
def test_desktop_has_one_storage_disk_its_own():
    argv = _desktop_argv()
    drives = [d for d in _after(argv, "-drive") if "id=storage" in d]
    assert drives == ["file=build/desktop-home.qcow2,format=qcow2,if=none,id=storage"]


@pytest.mark.unit
def test_desktop_disk_is_created_at_20g(tmp_path):
    disk = tmp_path / "desk.qcow2"
    out = _make_n(str(disk), f"DESKTOP_STORAGE={disk}")
    assert f'qemu-img create -f qcow2 "{disk}" 20G' in out


@pytest.mark.unit
def test_desktop_boot_creates_its_disk_at_20g(tmp_path):
    disk = tmp_path / "desk.qcow2"
    out = _make_n("indium-desktop", f"DESKTOP_STORAGE={disk}")
    assert f'qemu-img create -f qcow2 "{disk}" 20G' in out


@pytest.mark.unit
def test_desktop_dry_run_warns_of_nothing(tmp_path):
    # The sub-make's PRISM_STORAGE is DESKTOP_STORAGE: one disk, one rule.
    proc = subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "indium-desktop", "AUDIO=none",
         "OVMF_CODE=/x", f"DESKTOP_STORAGE={tmp_path / 'd.qcow2'}"],
        env=_env(), check=True, capture_output=True, text=True, timeout=60)
    assert [line for line in proc.stderr.splitlines()
            if not line.startswith("audio: ")] == []


@pytest.mark.unit
def test_shell_disk_is_created_at_2g(tmp_path):
    disk = tmp_path / "shell.qcow2"
    out = _make_n(str(disk), f"SHELL_STORAGE={disk}")
    assert f'qemu-img create -f qcow2 "{disk}" 2G' in out


@pytest.mark.unit
def test_other_storage_disks_stay_512m(tmp_path):
    disk = tmp_path / "prism.qcow2"
    out = _make_n(str(disk), f"PRISM_STORAGE={disk}")
    assert f'qemu-img create -f qcow2 "{disk}" 512M' in out


@pytest.mark.unit
def test_prism_and_shell_keep_2g():
    prism = _qemu_argv(_make_n("prism", "AUDIO=none"))
    assert _after(prism, "-m") == ["2G"]
    shell = subprocess.run(
        ["make", "-s", "-C", str(INDIUM), "print-shell-qemu", "OVMF_CODE=/x"],
        env=_env(), check=True, capture_output=True, text=True,
        timeout=60).stdout.splitlines()
    assert _after(shell, "-m") == ["2G"]


@pytest.mark.unit
@pytest.mark.parametrize("target", ["run-uefi", "debug-uefi"])
def test_uefi_runs_take_shell_ram(target):
    out = _make_n(target, env=_env(SHELL_RAM="3G"))
    qemu = [line for line in out.splitlines() if line.startswith("qemu-system")]
    assert qemu, out
    argv = shlex.split(out[out.index("qemu-system"):].replace("\\\n", " "))
    assert _after(argv, "-m") == ["3G"]


@pytest.mark.unit
def test_sizes_come_from_the_environment(tmp_path):
    env = _env(PRISM_RAM="3G", SHELL_RAM="5G", STORAGE_SIZE="1G",
               SHELL_STORAGE_SIZE="6G", DESKTOP_RAM="8G",
               DESKTOP_STORAGE_SIZE="40G")
    prism = _qemu_argv(_make_n("prism", "AUDIO=none", env=env))
    assert _after(prism, "-m") == ["3G"]
    shell = subprocess.run(
        ["make", "-s", "-C", str(INDIUM), "print-shell-qemu", "OVMF_CODE=/x"],
        env=env, check=True, capture_output=True, text=True,
        timeout=60).stdout.splitlines()
    assert _after(shell, "-m") == ["5G"]
    assert _after(_desktop_argv(env=env), "-m") == ["8G"]
    disk = tmp_path / "disk.qcow2"
    for storage, size in (("PRISM_STORAGE", "1G"), ("SHELL_STORAGE", "6G"),
                          ("DESKTOP_STORAGE", "40G")):
        assert f'"{disk}" {size}' in _make_n(str(disk), f"{storage}={disk}", env=env)


@pytest.mark.unit
def test_ci_boots_the_desktop_disk():
    workflow = (REPO / ".github" / "workflows" / "main.yml").read_text()
    assert "bash projects/indium/tools/test_desktop_storage_boot.sh" in workflow


@pytest.mark.unit
def test_the_55mb_home_write_waits_420s_until_6979_lands():
    """The /home write takes 2-3 min on goliath's write path (#6979), so it
    has its own 420 s wait, not BOOT_TIMEOUT's 180 s: a busy gate host
    pushed it past 180 s (#6972, train 8). Only the /home write takes it
    (/tmp's is RAM), TCG scales it like TIMEOUT, and its comment says when
    it goes back."""
    script = BOOT_TEST.read_text()
    lines = script.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("HOME_WRITE_TIMEOUT="))
    assert lines[at] == "HOME_WRITE_TIMEOUT=420"
    assert lines[at - 1] == ("# open #6979: 2-3 min per 55 MB on the current goliath write path; "
                             "back to 180 s when it lands")
    assert "HOME_WRITE_TIMEOUT=$((HOME_WRITE_TIMEOUT * 4))" in script
    big_writes = {ln.split("{EIGHT_CHUNKS} > ")[1].split()[0].rstrip('",'): ln
                  for ln in lines if "{EIGHT_CHUNKS} >" in ln}
    assert set(big_writes) == {"/home/big", "/tmp/big"}, big_writes
    assert big_writes["/home/big"].rstrip().endswith("None, write_wait),")
    assert "write_wait" not in big_writes["/tmp/big"]


@pytest.mark.integration
def test_a_20g_disk_is_claimed_and_df_shows_it():
    proc = subprocess.run(["bash", str(BOOT_TEST)], capture_output=True,
                          text=True, timeout=3600)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
    assert "PASS: a 21474836480-byte desktop disk holds the pool for /home and /var, " in proc.stdout


def test_desktop_starts_the_session_that_grants_windows():
    assert "quiet -- mode=prism-v2" in _make_n("indium-desktop")
    assert "quiet -- mode=prism-v2 sshd=on" in _make_n("indium-desktop", "NET=bridge")
    assert "quiet -- mode=prism-v2" not in _make_n("indium-desktop", "CMDLINE_prism=-- mode=prism")


def test_split_desktop_seeds_login_without_enabling_ssh():
    out = _make_n("indium-desktop", "NET=user")
    assert "--dir build/desktop-authd:/etc/authd" in out
    assert "--dir build/ssh-seed/keys:/etc/sshd/authorized_keys" not in out


def _granted(tmp_path, *made_with: str) -> str:
    """The bundle `make`'s desktop account ends with, from a store already
    holding it, made with `made_with`, or from none."""
    tools = REPO / "projects" / "authd" / "build" / "debug"
    build = tmp_path / "build"
    store = build / "desktop-authd"
    if made_with:
        store.mkdir(parents=True)
        subprocess.run([str(tools / "adduser"), "--store", str(store), *made_with, "harland"],
                       input="harland\n", text=True, check=True, capture_output=True, timeout=120)
        kept = (store / "accounts").read_text().split("$", 1)[1]
    subprocess.run(["make", "-C", str(INDIUM), f"BUILD_DIR={build}", "PRISM_SESSION=split",
                    "OVMF_CODE=/x", "-o", str(tools / "adduser"), "-o", str(tools / "grant"),
                    f"{build}/desktop-grants.stamp"],
                   env=_env(), check=True, capture_output=True, text=True, timeout=120)
    text = (store / "accounts").read_text()
    if made_with:
        assert text.split("$", 1)[1] == kept, "the account's password and keys are kept"
    return text.splitlines()[2].split("\t")[3]


@pytest.mark.integration
def test_the_desktop_account_may_power_off_and_run_linux(tmp_path):
    assert _granted(tmp_path) == "power,hypervisor"


@pytest.mark.integration
def test_a_desktop_account_kept_from_before_is_granted_hypervisor(tmp_path):
    assert _granted(tmp_path, "--power") == "power,hypervisor"


@pytest.mark.unit
def test_the_desktop_image_is_packed_after_the_grants():
    out = _make_n("indium-desktop", "NET=user", "-B")
    grant = 'grant" --store build/desktop-authd --power --hypervisor harland'
    assert grant in out
    assert out.index(grant) < out.index("--dir build/desktop-authd:/etc/authd")
