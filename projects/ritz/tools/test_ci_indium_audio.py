#!/usr/bin/env python3
"""`make shell` and `make prism` play sound on the host (AGAST #6142).

What these pin:

  * both machines carry QEMU's ICH9 HD Audio controller and its
    hda-output codec on audiodev snd0, the device Harland's kernel HDA
    driver claims and /bin/jamz plays through;
  * the hand-run boots give snd0 the host's sound server, which
    projects/indium/tools/qemu_audio.sh picks: pipewire, then pa, then alsa,
    each only when QEMU has the driver and the host is serving it, else
    none. AUDIO=<backend> overrides the probe (AUDIO=none silences the
    guest), and the choice is printed when make starts;
  * the gate's boots of the same machines stay silent: print-shell-qemu
    (devbox_smoke.sh, rdb_smoke.sh) says `-audiodev none` whatever AUDIO
    is, and projects/indium/tools/test_prism_boot.sh's machine carries the
    same HDA devices on a `none` audiodev, so the Prism window is still the
    machine the gate boots (test_ci_indium_prism.py compares the two);
  * the gate's dev-box boot of the shell machine
    (projects/indium/tools/devbox_smoke.sh) runs jamz on an MP3 and checks it
    plays to its end and the machine is still up after it, so the driver is
    proved on the machine a person boots;
  * every one of those machines, and harland's HDA boot test, takes its
    HD Audio devices from projects/harland/tools/hda_qemu.sh: one
    definition, with the codec's use-timer=off.

The paths are spelled out so smoke-plan.sh maps a diff that touches
projects/indium/Makefile, projects/indium/tools/qemu_audio.sh,
projects/indium/tools/devbox_smoke.sh,
projects/indium/tools/test_prism_boot.sh, projects/harland/tools/hda_qemu.sh
or projects/harland/tools/test_hda_boot.sh to ci:test_ci_indium_audio.py.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_audio.py -q
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import tempfile
import subprocess
from pathlib import Path

import pytest

# Every test runs make, bash or a fake QEMU.
pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[3]
INDIUM = REPO / "projects" / "indium"
SELECTOR = INDIUM / "tools" / "qemu_audio.sh"
PRISM_BOOT_SCRIPT = INDIUM / "tools" / "test_prism_boot.sh"
DEVBOX_SCRIPT = INDIUM / "tools" / "devbox_smoke.sh"

HDA_CONTROLLER = "ich9-intel-hda,id=hda"
# use-timer=off: QEMU's timer mode starves a real-time backend (hda_qemu.sh).
HDA_CODEC = "hda-output,audiodev=snd0,bus=hda.0,use-timer=off"
HDA_DEFINITION = REPO / "projects" / "harland" / "tools" / "hda_qemu.sh"
HDA_BOOT_SCRIPT = REPO / "projects" / "harland" / "tools" / "test_hda_boot.sh"
INTERACTIVE_TARGETS = ("shell", "prism")


def _make(target: str, *, dry_run: bool = True,
          extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    cmd += list(extra)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def _qemu_line(recipe: str) -> str:
    """The QEMU command in a `make -n` recipe, joined across continuations."""
    lines = recipe.splitlines()
    starts = [i for i, ln in enumerate(lines) if "qemu-system-x86_64" in ln]
    assert len(starts) == 1, f"expected one QEMU command, found {len(starts)}:\n{recipe}"
    i = starts[0]
    parts = [lines[i]]
    while parts[-1].rstrip().endswith("\\"):
        i += 1
        parts.append(lines[i])
    return " ".join(p.strip().rstrip("\\").strip() for p in parts)


def _audiodevs(qemu: str) -> list[str]:
    return re.findall(r"-audiodev (\S+)", qemu)


# --------------------------------------------------------------------------
# The Makefile's machines. One test per rule, each a table (the tools/ suite
# has a test cap, docs/TESTING.md).
# --------------------------------------------------------------------------


def test_interactive_boots_play_hda_through_the_audio_backend():
    for target in INTERACTIVE_TARGETS:
        for audio in ("pa", "none"):
            r = _make(target, extra=(f"AUDIO={audio}",))
            assert r.returncode == 0, (target, audio, r.stderr)
            qemu = _qemu_line(r.stdout)
            assert f"-device {HDA_CONTROLLER}" in qemu, qemu
            assert f"-device {HDA_CODEC}" in qemu, qemu
            # Behind the IOMMU, like every other PCI device on the machine.
            assert qemu.index("intel-iommu") < qemu.index("ich9-intel-hda"), qemu
            assert _audiodevs(qemu) == [f"{audio},id=snd0"], (target, qemu)
            assert f"audio: {audio} " in r.stderr, (target, r.stderr)


def test_the_gate_boots_the_same_hda_silently():
    r = _make("print-shell-qemu", dry_run=False, extra=("AUDIO=pa",))
    assert r.returncode == 0, r.stderr
    argv = r.stdout.splitlines()
    assert HDA_CONTROLLER in argv and HDA_CODEC in argv, argv
    assert argv.count("-audiodev") == 1, argv
    assert argv[argv.index("-audiodev") + 1] == "none,id=snd0", argv

    text = PRISM_BOOT_SCRIPT.read_text()
    assert '"${machine_tail[@]}")' in text[text.index("qemu_machine=("):], "the shared machine's tail"
    start = text.index("machine_tail=(")
    block = text[start:text.index("\n)", start)]
    for word in ('"${hda_devices[@]}"', '-audiodev "none,id=snd0"'):
        assert word in block, (word, block)
    assert "harland/tools/hda_qemu.sh\" snd0)" in text, "the Prism boot takes its HDA from hda_qemu.sh"

    session = DEVBOX_SCRIPT.read_text()
    session = session[session.index("DEVBOX_SESSION = ["):]
    assert '(f"jamz {JAMZ_SONG}", ' in session, "devbox_smoke.sh's session no longer runs jamz"
    assert 'contains("[1/1] l3_48k_320  0:00")' in session, "jamz names the track it plays"
    assert 'only("jamz-left-it-up")' in session, "jamz must leave the machine up"

    # One HD Audio definition serves every machine, the HDA boot test's too.
    out = subprocess.run(["bash", str(HDA_DEFINITION), "snd0"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == ["-device", HDA_CONTROLLER, "-device", HDA_CODEC]
    poll = subprocess.run(["bash", str(HDA_DEFINITION), "a", "msi=off"], capture_output=True, text=True)
    assert poll.stdout.splitlines()[1] == f"{HDA_CONTROLLER},msi=off", poll.stdout
    assert "hda-output,audiodev=a,bus=hda.0,use-timer=off" in poll.stdout.splitlines()
    assert subprocess.run(["bash", str(HDA_DEFINITION)], capture_output=True).returncode == 2
    makefile = (INDIUM / "Makefile").read_text()
    assert "HDA_DEVICES := $(shell bash $(CURDIR)/../harland/tools/hda_qemu.sh snd0)" in makefile
    boot = HDA_BOOT_SCRIPT.read_text()
    assert 'bash "$SCRIPT_DIR/hda_qemu.sh" a "$controller_opts"' in boot
    assert '"${hda_devices[@]}"' in boot
    assert "hda-output" not in boot.replace("QEMU's hda-output codec", ""), "no second codec line"


# --------------------------------------------------------------------------
# qemu_audio.sh, the host probe
# --------------------------------------------------------------------------


def _unix_socket(path: Path) -> socket.socket:
    path.parent.mkdir(parents=True, exist_ok=True)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(str(path))
    return s


# (QEMU's drivers, the host's servers, the AUDIO argument, the pick). The
# servers are what the probe looks at: the pipewire and pulse sockets,
# $PULSE_SERVER, an ALSA playback device.
ALL = {"pipewire", "pulse", "alsa"}
PROBE_CASES = [
    ("none pa pipewire alsa", ALL, "", "pipewire"),
    ("none pa alsa", ALL, "", "pa"),
    ("none pa pipewire alsa", {"pulse", "alsa"}, "", "pa"),
    ("none pa pipewire alsa", {"pulse_server"}, "", "pa"),
    ("none pa pipewire alsa", {"alsa"}, "", "alsa"),
    ("none pa pipewire alsa", set(), "", "none"),
    ("none wav", ALL, "", "none"),
    ("none pa pipewire alsa", ALL, "wav", "wav"),
    (None, ALL, "", "none"),
]


def _probe(tmp_path: Path, drivers: str | None, servers: set[str],
           audio: str) -> subprocess.CompletedProcess:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True)
    if drivers is not None:
        qemu = fake_bin / "fake-qemu"
        lines = "\n".join(drivers.split())
        qemu.write_text(f"#!/bin/sh\nprintf 'Available audio drivers:\\n{lines}\\n'\n")
        qemu.chmod(0o755)
    # AF_UNIX paths stop at 108 bytes, which pytest's tmp_path can pass.
    runtime = Path(tempfile.mkdtemp(prefix="audio", dir="/tmp"))
    snd = tmp_path / "snd"
    snd.mkdir()
    held = []
    if "pipewire" in servers:
        held.append(_unix_socket(runtime / "pipewire-0"))
    if "pulse" in servers:
        held.append(_unix_socket(runtime / "pulse" / "native"))
    if "alsa" in servers:
        (snd / "pcmC0D0p").touch()
    env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime),
           "QEMU_AUDIO_SND_DIR": str(snd)}
    if "pulse_server" in servers:
        env["PULSE_SERVER"] = "unix:/mnt/wslg/PulseServer"
    argv = ["bash", str(SELECTOR), "fake-qemu"] + ([audio] if audio else [])
    try:
        return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30)
    finally:
        for s in held:
            s.close()
        shutil.rmtree(runtime)


def test_probe_picks_the_first_backend_qemu_has_and_the_host_serves(tmp_path):
    for n, (drivers, servers, audio, want) in enumerate(PROBE_CASES):
        r = _probe(tmp_path / str(n), drivers, servers, audio)
        case = (drivers, sorted(servers), audio, r.stdout, r.stderr)
        assert r.returncode == 0, case
        assert r.stdout == f"{want}\n", case
        assert r.stderr.startswith(f"audio: {want} "), case


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", *os.sys.argv[1:]]))
