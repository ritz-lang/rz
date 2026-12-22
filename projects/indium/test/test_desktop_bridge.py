#!/usr/bin/env python3
"""`make indium-desktop NET=bridge`: the desktop on a host bridge, on the LAN.

The fast pins read the Makefile's dry run and run the preflight against a
fake host, so they need no build, no guest and no root:

  * NET=bridge gives the NIC `-netdev bridge,id=net0,br=$(BRIDGE)` (br0 by
    default) through qemu-bridge-helper, and a fixed MAC read from the file
    next to the storage disk; the default stays slirp, with no MAC of its own;
  * the MAC file is made once, a locally administered unicast address, and a
    second run keeps it, so the router's DHCP hands out the same lease;
  * tools/net_bridge_check.sh runs before QEMU and refuses, saying what to
    do, a bridge that is missing or down, one bridge.conf does not allow, and
    a helper that is neither setuid nor holds cap_net_admin.

The guest side (a dnsmasq lease, then ssh in by key, a password refused) is
tools/test_desktop_bridge_boot.sh.

    python3 -m pytest projects/indium/test/test_desktop_bridge.py -q -m "not integration"
"""

from __future__ import annotations

import os
import re
import shlex
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INDIUM = REPO / "projects" / "indium"
CHECK = INDIUM / "tools" / "net_bridge_check.sh"
MAC_TOOL = INDIUM / "tools" / "desktop_mac.sh"
BOOT_TEST = INDIUM / "tools" / "test_desktop_bridge_boot.sh"

SCRUBBED = ("COMPILER", "MAKEFLAGS", "MAKELEVEL", "MFLAGS", "GPU", "AUDIO",
            "PRISM_RAM", "STORAGE_SIZE", "DESKTOP_RAM", "DESKTOP_STORAGE",
            "DESKTOP_STORAGE_SIZE", "QEMU_DISPLAY", "PRISM_STORAGE", "NETDEV",
            "NET", "BRIDGE")


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED}
    env.update(extra)
    return env


def _make_n(*args: str) -> str:
    return subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "RITZ1_MAKE=echo MAKE-RITZ1",
         "OVMF_CODE=/ovmf/OVMF_CODE.fd", "AUDIO=none", *args],
        env=_env(), check=True, capture_output=True, text=True,
        timeout=60).stdout


def _qemu_line(dry_run: str) -> str:
    joined = dry_run.replace("\\\n", " ")
    lines = [ln for ln in joined.splitlines() if "qemu-system-x86_64" in ln]
    assert len(lines) == 1, dry_run
    return lines[0]


def _after(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, w in enumerate(argv[:-1]) if w == flag]


def _desktop(tmp_path: Path, *args: str) -> tuple[str, list[str]]:
    out = _make_n("indium-desktop", f"DESKTOP_STORAGE={tmp_path / 'd.qcow2'}",
                  *args)
    return out, shlex.split(_qemu_line(out))


@pytest.mark.unit
def test_bridge_composes_the_bridge_netdev(tmp_path):
    _, argv = _desktop(tmp_path, "NET=bridge")
    assert _after(argv, "-netdev") == ["bridge,id=net0,br=br0"]


@pytest.mark.unit
def test_bridge_names_the_given_bridge(tmp_path):
    _, argv = _desktop(tmp_path, "NET=bridge", "BRIDGE=lan1")
    assert _after(argv, "-netdev") == ["bridge,id=net0,br=lan1"]


@pytest.mark.unit
def test_bridge_nic_takes_the_mac_stored_next_to_the_disk(tmp_path):
    (tmp_path / "d.qcow2.mac").write_text("02:11:22:33:44:55\n")
    _, argv = _desktop(tmp_path, "NET=bridge")
    nics = [d for d in _after(argv, "-device") if d.startswith("virtio-net-pci")]
    assert nics == ["virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
                    "rx_queue_size=1024,iommu_platform=on,mac=02:11:22:33:44:55"]


@pytest.mark.unit
def test_bridge_makes_the_mac_file_when_missing(tmp_path):
    out, _ = _desktop(tmp_path, "NET=bridge")
    assert f"tools/desktop_mac.sh > {tmp_path / 'd.qcow2'}.mac" in out


@pytest.mark.unit
def test_bridge_keeps_an_existing_mac_file(tmp_path):
    (tmp_path / "d.qcow2.mac").write_text("02:11:22:33:44:55\n")
    (tmp_path / "d.qcow2").write_text("")
    out, _ = _desktop(tmp_path, "NET=bridge")
    assert "desktop_mac.sh" not in out


@pytest.mark.unit
def test_bridge_runs_the_preflight_before_qemu(tmp_path):
    out, _ = _desktop(tmp_path, "NET=bridge", "BRIDGE=lan1")
    joined = out.replace("\\\n", " ")
    check = joined.index("tools/net_bridge_check.sh lan1")
    assert check < joined.index("qemu-system-x86_64")


@pytest.mark.unit
def test_default_net_is_slirp_with_no_mac_and_no_preflight(tmp_path):
    out, argv = _desktop(tmp_path)
    assert _after(argv, "-netdev") == ["user,id=net0"]
    nics = [d for d in _after(argv, "-device") if d.startswith("virtio-net-pci")]
    assert nics == ["virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
                    "rx_queue_size=1024,iommu_platform=on"]
    assert "net_bridge_check" not in out
    assert "desktop_mac" not in out


@pytest.mark.unit
def test_an_unknown_net_is_refused(tmp_path):
    proc = subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "indium-desktop", "NET=tap",
         "OVMF_CODE=/x", "AUDIO=none", f"DESKTOP_STORAGE={tmp_path / 'd'}"],
        env=_env(), capture_output=True, text=True, timeout=60)
    assert proc.returncode != 0
    assert "NET=tap" in proc.stderr and "user" in proc.stderr \
        and "bridge" in proc.stderr


@pytest.mark.unit
def test_mac_is_locally_administered_unicast_and_varies():
    macs = {subprocess.run(["bash", str(MAC_TOOL)], check=True,
                           capture_output=True, text=True).stdout
            for _ in range(4)}
    assert len(macs) == 4
    for mac in macs:
        assert re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\n", mac), mac
        first = int(mac[:2], 16)
        assert first & 0x02, mac           # locally administered
        assert not first & 0x01, mac       # unicast


# The preflight, against a fake host: SYS_CLASS_NET, BRIDGE_CONF and
# BRIDGE_HELPER stand in for /sys/class/net, /etc/qemu/bridge.conf and
# /usr/lib/qemu/qemu-bridge-helper.

def _host(tmp_path: Path, *, bridge: bool = True, up: bool = True,
          allow: str | None = "allow br0", setuid: bool = True) -> dict[str, str]:
    net = tmp_path / "net"
    if bridge:
        (net / "br0" / "bridge").mkdir(parents=True)
        (net / "br0" / "operstate").write_text("up\n" if up else "down\n")
    else:
        net.mkdir()
    conf = tmp_path / "bridge.conf"
    if allow is not None:
        conf.write_text(f"# comment\n{allow}\n")
    helper = tmp_path / "qemu-bridge-helper"
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o4755 if setuid else 0o755)
    return _env(SYS_CLASS_NET=str(net), BRIDGE_CONF=str(conf),
                BRIDGE_HELPER=str(helper))


def _check(env: dict[str, str], bridge: str = "br0") -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(CHECK), bridge], env=env,
                          capture_output=True, text=True, timeout=30)


@pytest.mark.unit
def test_preflight_passes_a_ready_host(tmp_path):
    env = _host(tmp_path)
    if not os.stat(env["BRIDGE_HELPER"]).st_mode & stat.S_ISUID:
        pytest.skip("this filesystem drops the setuid bit")
    proc = _check(env)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.unit
def test_preflight_accepts_allow_all(tmp_path):
    env = _host(tmp_path, allow="allow all")
    if not os.stat(env["BRIDGE_HELPER"]).st_mode & stat.S_ISUID:
        pytest.skip("this filesystem drops the setuid bit")
    assert _check(env).returncode == 0


@pytest.mark.unit
def test_preflight_refuses_a_missing_bridge(tmp_path):
    proc = _check(_host(tmp_path, bridge=False))
    assert proc.returncode != 0
    assert "no bridge br0" in proc.stderr
    assert "docs/DESKTOP_BRIDGE.md" in proc.stderr


@pytest.mark.unit
def test_preflight_refuses_a_bridge_that_is_down(tmp_path):
    proc = _check(_host(tmp_path, up=False))
    assert proc.returncode != 0
    assert "br0 is down" in proc.stderr


@pytest.mark.unit
@pytest.mark.parametrize("allow", [None, "allow br1", "#allow br0"])
def test_preflight_refuses_a_bridge_conf_without_it(tmp_path, allow):
    proc = _check(_host(tmp_path, allow=allow))
    assert proc.returncode != 0
    assert "allow br0" in proc.stderr and "bridge.conf" in proc.stderr


@pytest.mark.unit
def test_preflight_refuses_a_helper_without_privilege(tmp_path):
    proc = _check(_host(tmp_path, setuid=False))
    assert proc.returncode != 0
    assert "chmod u+s" in proc.stderr


@pytest.mark.unit
def test_the_doc_says_which_hosts_it_works_on():
    doc = (INDIUM / "docs" / "DESKTOP_BRIDGE.md").read_text()
    for word in ("netplan", "Wi-Fi", "WSL", "bangerang", "omegalisk",
                 "authorized_keys", "bridge.conf"):
        assert word in doc, word


@pytest.mark.integration
def test_a_dnsmasq_lease_then_ssh_in_by_key_and_no_password():
    proc = subprocess.run(["bash", str(BOOT_TEST)], capture_output=True,
                          text=True, timeout=3600)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
    assert "PASS: leased" in proc.stdout


def _var(name: str, *args: str) -> str:
    """The value of the Makefile variable `name` with `args` given."""
    return subprocess.run(
        ["make", "-s", "-C", str(INDIUM), "--eval",
         f"print-var-for-test: ; @echo '$({name})'", "print-var-for-test",
         "OVMF_CODE=/x", *args],
        env=_env(), check=True, capture_output=True, text=True,
        timeout=60).stdout.strip()


@pytest.mark.unit
def test_bridge_boots_prism_with_sshd_on():
    assert _var("CMDLINE_prism", "NET=bridge") == "quiet -- mode=prism sshd=on"
    assert _var("CMDLINE_prism") == "quiet -- mode=prism"


@pytest.mark.unit
def test_bridge_image_carries_the_account_and_the_key():
    extras = _var("SSH_SEED_FILES", "NET=bridge").split()
    assert extras == ["--dir", "build/ssh-seed/authd:/etc/authd",
                      "--dir", "build/ssh-seed/keys:/etc/sshd/authorized_keys"]
    assert _var("SSH_SEED_FILES") == ""


@pytest.mark.unit
def test_bridge_seed_adds_harland_and_the_key(tmp_path):
    key = tmp_path / "k.pub"
    key.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIK me\n")
    out = _make_n("build/ssh-seed.stamp", "NET=bridge", f"SSH_PUBKEY={key}", "-B")
    assert 'adduser" --store build/ssh-seed/authd --hypervisor harland' in out
    assert f'"{key}" > build/ssh-seed/keys/harland' in out
    assert "rz build" not in out, "the Makefile names authd's adduser, never builds it"


@pytest.mark.unit
def test_bridge_seed_names_a_missing_adduser(tmp_path):
    key = tmp_path / "k.pub"
    key.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIK me\n")
    build = tmp_path / "build"
    proc = subprocess.run(
        ["make", "-C", str(INDIUM), f"BUILD_DIR={build}",
         f"{build}/ssh-seed.stamp", "NET=bridge", f"SSH_PUBKEY={key}",
         f"SSH_ADDUSER={tmp_path}/no-adduser", "OVMF_CODE=/x"],
        env=_env(), capture_output=True, text=True, timeout=60)
    assert proc.returncode != 0
    assert "build the authd package first, or set SSH_ADDUSER" in proc.stderr
    assert f"{tmp_path}/no-adduser" in proc.stderr


@pytest.mark.unit
def test_bridge_refuses_a_key_that_is_not_ed25519(tmp_path):
    key = tmp_path / "k.pub"
    key.write_text("ssh-rsa AAAAB3NzaC1yc2E me\n")
    build = tmp_path / "build"
    proc = subprocess.run(
        ["make", "-C", str(INDIUM), f"BUILD_DIR={build}",
         f"{build}/ssh-seed.stamp", "NET=bridge", f"SSH_PUBKEY={key}",
         "OVMF_CODE=/x"],
        env=_env(), capture_output=True, text=True, timeout=60)
    assert proc.returncode != 0
    assert "an ssh-ed25519 public key" in proc.stderr


@pytest.mark.unit
def test_ci_boots_the_bridged_desktop():
    workflow = (REPO / ".github" / "workflows" / "main.yml").read_text()
    assert "bash projects/indium/tools/test_desktop_bridge_boot.sh" in workflow
