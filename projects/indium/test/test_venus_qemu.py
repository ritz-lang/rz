#!/usr/bin/env python3
"""Every Venus machine runs on a QEMU that honours the guest's PAT.

On an Intel CPU with self-snoop, KVM maps guest memory WB whatever the
guest's PAT says unless the VMM clears KVM_X86_QUIRK_IGNORE_GUEST_PAT. A
guest's WC or UC map of a Venus blob in NVIDIA's unsnooped host-visible
memory then reads stale lines. QEMU 11 clears it for
`-accel kvm,honor-guest-pat=on`; tools/venus_qemu/build.sh builds the gate's
QEMU 10.2.1 with that switch backported, and tools/venus_qemu.sh hands it, and the accelerator value, to
test_prism_boot.sh's Venus stages.

The unit tests run the scripts' own shell on a stand-in QEMU that records
its argv. The integration test asks the built QEMU and the host's
KVM to start a machine with the guest's PAT honoured.

Run with:
    python3 -m pytest projects/indium/test/test_venus_qemu.py -q
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects" / "indium" / "tools"
VENUS_QEMU_SH = TOOLS / "venus_qemu.sh"
BUILD_SH = TOOLS / "venus_qemu" / "build.sh"
PATCH = TOOLS / "venus_qemu" / "honor-guest-pat.patch"
BOOT_SCRIPT = TOOLS / "test_prism_boot.sh"
BASH = shutil.which("bash") or "/bin/bash"
HONOURED = "kvm,honor-guest-pat=on"
VENUS_DEV = "virtio-gpu-gl-pci,blob=on,venus=on"
HDA = "hda-output,audiodev=snd0,bus=hda.0,use-timer=off"

# A stand-in QEMU: appends its argv, one line per run, to $FAKE_LOG, says
# $FAKE_ERR on stderr and exits $FAKE_RC.
FAKE_QEMU = """#!/usr/bin/env bash
printf '%s\\n' "$(basename "$0") $*" >> "$FAKE_LOG"
[ -z "${FAKE_ERR:-}" ] || echo "$FAKE_ERR" >&2
exit "${FAKE_RC:-0}"
"""


def _fake(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAKE_QEMU)
    path.chmod(0o755)
    return path


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("VENUS_QEMU", "VENUS_QEMU_PREFIX", "ACCEL", "FAKE_RC", "FAKE_ERR")}
    env.update(VENUS_QEMU_PREFIX=str(tmp_path / "prefix"), FAKE_LOG=str(tmp_path / "argv.log"))
    env.update(extra)
    return env


def _runs(tmp_path: Path) -> list[str]:
    log = tmp_path / "argv.log"
    return log.read_text().splitlines() if log.exists() else []


def _setup(tmp_path: Path, accel: str, **extra: str) -> subprocess.CompletedProcess:
    script = (f'ACCEL={accel}; ACCEL_ARGS=(-accel {accel} -cpu host); . "{VENUS_QEMU_SH}"; '
              'venus_qemu_setup || exit 1; '
              'echo "VENUS_QEMU=$VENUS_QEMU"; echo "VENUS_ACCEL_ARGS=${VENUS_ACCEL_ARGS[*]}"')
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                          env=_env(tmp_path, **extra), timeout=60)


def _built(tmp_path: Path) -> Path:
    return _fake(tmp_path / "prefix" / "bin" / "qemu-system-x86_64")


@pytest.mark.unit
def test_build_path_is_the_built_binary_or_nothing(tmp_path):
    env = _env(tmp_path)
    r = subprocess.run([BASH, str(BUILD_SH), "--path"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and r.stdout == "", (r.stdout, r.stderr)
    qemu = _built(tmp_path)
    r = subprocess.run([BASH, str(BUILD_SH), "--path"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout == f"{qemu}\n", (r.stdout, r.stderr)


@pytest.mark.unit
def test_build_pins_the_gates_qemu_and_patches_in_honor_guest_pat():
    """The Venus QEMU is the release every other boot runs (the distro's
    10.2.1), checked against a pinned digest, with the honor-guest-pat
    switch upstream added in 11.0 (5dacb3b8fa) and nothing else."""
    text = BUILD_SH.read_text()
    assert re.search(r"^VERSION=10\.2\.1$", text, re.M), "the distro QEMU's release"
    assert re.search(r"^SOURCE_SHA256=[0-9a-f]{64}$", text, re.M)
    assert "sha256sum -c" in text and 'patch -p1 --quiet < "$PATCH"' in text
    patch = PATCH.read_text()
    assert "5dacb3b8fab99f8b4ed52b8d0334ff4547a01ab5" in patch
    files = re.findall(r"^\+\+\+ b/(\S+)$", patch, re.M)
    assert files == ["accel/kvm/kvm-all.c", "include/system/kvm_int.h", "target/i386/kvm/kvm.c"], files
    assert '"honor-guest-pat"' in patch and "KVM_X86_QUIRK_IGNORE_GUEST_PAT" in patch


@pytest.mark.unit
def test_a_new_patch_is_a_new_build(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "VENUS_QEMU_PREFIX"}
    env["XDG_CACHE_HOME"] = str(tmp_path)
    digest = subprocess.run(["sha256sum", str(PATCH)], capture_output=True, text=True).stdout[:12]
    qemu = _fake(tmp_path / "rz" / f"venus-qemu-10.2.1-{digest}" / "bin" / "qemu-system-x86_64")
    r = subprocess.run([BASH, str(BUILD_SH), "--path"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout == f"{qemu}\n", (r.stdout, r.stderr)


@pytest.mark.unit
def test_setup_without_a_build_names_the_build_script(tmp_path):
    r = _setup(tmp_path, "kvm")
    assert r.returncode == 1, r.stdout
    assert "venus_qemu/build.sh" in r.stderr, r.stderr


@pytest.mark.unit
def test_setup_under_kvm_honours_guest_pat_once_qemu_starts_with_it(tmp_path):
    qemu = _built(tmp_path)
    r = _setup(tmp_path, "kvm")
    assert r.returncode == 0, r.stderr
    assert f"VENUS_QEMU={qemu}" in r.stdout, r.stdout
    assert f"VENUS_ACCEL_ARGS=-accel {HONOURED} -cpu host" in r.stdout, r.stdout
    assert _runs(tmp_path) == [
        f"qemu-system-x86_64 -accel {HONOURED} -machine none -display none -nodefaults -monitor stdio"]


@pytest.mark.unit
def test_setup_refuses_a_kvm_that_cannot_honour_guest_pat(tmp_path):
    _built(tmp_path)
    why = "KVM does not support disabling ignore-guest-PAT quirk"
    r = _setup(tmp_path, "kvm", FAKE_RC="1", FAKE_ERR=why)
    assert r.returncode == 1, r.stdout
    assert why in r.stderr, r.stderr


@pytest.mark.unit
def test_setup_under_tcg_keeps_tcg_and_starts_nothing(tmp_path):
    qemu = _built(tmp_path)
    r = _setup(tmp_path, "tcg")
    assert r.returncode == 0, r.stderr
    assert f"VENUS_QEMU={qemu}" in r.stdout, r.stdout
    assert "VENUS_ACCEL_ARGS=-accel tcg -cpu host" in r.stdout, r.stdout
    assert _runs(tmp_path) == []


@pytest.mark.unit
def test_setup_takes_venus_qemu_from_the_environment(tmp_path):
    _built(tmp_path)
    mine = _fake(tmp_path / "mine" / "my-qemu")
    r = _setup(tmp_path, "tcg", VENUS_QEMU=str(mine))
    assert r.returncode == 0 and f"VENUS_QEMU={mine}" in r.stdout, (r.stdout, r.stderr)
    r = _setup(tmp_path, "tcg", VENUS_QEMU=str(tmp_path / "absent"))
    assert r.returncode == 1 and "VENUS_QEMU" in r.stderr, r.stderr


def _function(text: str, name: str) -> str:
    start = text.index(f"\n{name}() {{\n") + 1
    return text[start:text.index("\n}\n", start) + 3]


def _block(text: str, first: str, last: str) -> str:
    start = text.index(first)
    return text[start:text.index(last, start) + len(last)]


@pytest.mark.unit
def test_boot_script_runs_every_venus_machine_on_the_venus_qemu(tmp_path):
    """boot() starts the Venus QEMU, with the guest's PAT honoured, for any
    scenario on the Venus machine, and the system QEMU for any other. Its
    cmdline goes on the ESP the machine boots: the Venus machine's is
    VULKAN_ESP, and a boot with a serial transcript has `log-input`, by
    whose lines the splash keys are judged."""
    text = BOOT_SCRIPT.read_text()
    drive = _block(text, "ESP_DRIVE=", "\n")
    venus = (_function(text, "on_volume") + "\n"
             + _block(text, 'on_volume "$VULKAN_ESP"', 'qemu_venus=("${ON_VOLUME[@]}")\n'))
    boot = _function(text, "boot")
    qemu = _fake(tmp_path / "venus" / "venus-qemu")
    _fake(tmp_path / "system" / "qemu-system-x86_64")
    script = f"""
set -euo pipefail
ACCEL=kvm VENUS_QEMU={qemu}
ACCEL_ARGS=(-accel kvm -cpu host) VENUS_ACCEL_ARGS=(-accel {HONOURED} -cpu host)
WORK={tmp_path}/work SOCK_DIR={tmp_path}/socks VULKAN_ESP={tmp_path}/vulkan-esp TIMEOUT=1 VULKAN_SWEEP_S=1
VENUS_RENDER_NODE=/dev/dri/renderD129 PRISM_CMDLINE=x SCRIPT_DIR={tmp_path}
mkdir -p "$WORK/esp/harland" "$VULKAN_ESP/harland"
volume_words() {{ echo "$2" > "$1/harland/cmdline"; }}
{drive}
machine_head=("${{ACCEL_ARGS[@]}}" -smp 4)
VENUS_VIDEO=(-device {VENUS_DEV})
machine_tail=(-device "{HDA}" -drive "$ESP_DRIVE")
qemu_machine=("${{machine_head[@]}}" -device virtio-gpu-pci "${{machine_tail[@]}}")
{venus}
python3() {{ while [ "$1" != -- ]; do shift; done; shift; "$@"; }}
{boot}
boot plain none
cat "$WORK/esp/harland/cmdline"
boot sweep "file:$WORK/sweep.log" vulkan
cat "$WORK/esp/harland/cmdline" "$VULKAN_ESP/harland/cmdline"
"""
    r = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                       env={**_env(tmp_path), "PATH": f"{tmp_path}/system:{os.environ['PATH']}"},
                       timeout=60)
    assert r.returncode == 0, r.stderr
    plain, sweep = _runs(tmp_path)
    assert r.stdout.splitlines() == ["x", "x", "log-input x"], r.stdout
    assert plain.startswith("qemu-system-x86_64 -audio none -accel kvm -cpu host "), plain
    assert f"-device {HDA}" in plain, plain
    assert sweep.startswith(f"venus-qemu -audio none -accel {HONOURED} -cpu host "), sweep
    assert sweep.count("-accel ") == 1 and sweep.count("-cpu ") == 1, sweep
    assert f"-device {HDA} " in sweep, sweep
    assert f"-device {VENUS_DEV}" in sweep and f"file={tmp_path}/vulkan-esp.img," in sweep, sweep


@pytest.mark.unit
@pytest.mark.skipif(not os.access("/dev/udmabuf", os.W_OK), reason="a Venus stage needs /dev/udmabuf")
def test_boot_script_refuses_a_venus_stage_without_the_venus_qemu(tmp_path):
    """A Venus stage is a setup error, before any build or boot, when there
    is no QEMU that honours the guest's PAT. /dev/null stands in for the
    render node, which setup only checks for read and write, and a stand-in
    for the system QEMU, which it only looks up."""
    system = _fake(tmp_path / "system" / "qemu-system-x86_64").parent
    env = _env(tmp_path, PATH=f"{system}:{os.environ['PATH']}", ACCEL="tcg", PRISM_STAGES="vulkan",
               VENUS_RENDER_NODE="/dev/null", VENUS_VK_DRIVER="*")
    r = subprocess.run([BASH, str(BOOT_SCRIPT)], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 3, (r.returncode, r.stdout, r.stderr)
    assert "venus_qemu/build.sh" in r.stderr and "SETUP ERROR" in r.stderr, r.stderr


@pytest.mark.unit
def test_boot_script_starts_no_venus_machine_on_the_system_qemu():
    """A launch line that names the Venus machine names the Venus QEMU."""
    lines = [ln for ln in BOOT_SCRIPT.read_text().splitlines()
             if "qemu_venus[@]" in ln and "qemu-system-x86_64" in ln]
    assert lines == [], lines
    assert re.search(r'"\$VENUS_QEMU" -audio none "\$\{qemu_venus\[@\]\}"', BOOT_SCRIPT.read_text())


@pytest.mark.integration
@pytest.mark.skipif(subprocess.run([BASH, str(BUILD_SH), "--path"], capture_output=True).returncode != 0,
                    reason="venus_qemu/build.sh has not built the Venus QEMU")
@pytest.mark.skipif(not os.access("/dev/kvm", os.R_OK | os.W_OK), reason="no /dev/kvm")
def test_host_kvm_starts_the_built_qemu_with_guest_pat_honoured():
    env = {k: v for k, v in os.environ.items() if k != "VENUS_QEMU"}
    r = subprocess.run([BASH, "-c", f'ACCEL=kvm; ACCEL_ARGS=(-accel kvm -cpu host); . "{VENUS_QEMU_SH}"; '
                        'venus_qemu_setup && echo "${VENUS_ACCEL_ARGS[1]}"'],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and r.stdout.strip() == HONOURED, r.stderr
