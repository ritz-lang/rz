"""Every QEMU boot names its audio backend, so no boot log carries ALSA noise.

With no audio backend, QEMU probes the host's (pipewire, then ALSA) the first
time a sound device starts: an HD Audio codec at realize, the PC speaker on
the guest's first port 0x61 write.  On a headless gate host each probe fails
and prints a dozen `ALSA lib ... cannot find card '0'` and `pw.conf ... can't
load config client.conf` lines into the boot's log, burying the real failure.
`-audio none` makes `none` the default backend, and a device given its own
`-audiodev` (test_hda_boot.sh's wav capture) still uses that.

The static half reads every launch in the tree; the live half boots a real
QEMU with a codec and checks its stderr.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
QEMU = "qemu-system-x86_64"

# Lines that name the binary without booting anything: a capability query
# (`-device help`, `--version`), the KVM probe (`-machine none` realizes no
# device), a `command -v` check or `for tool in` loop, or a hint echoed to
# the user.
NOT_A_BOOT = re.compile(
    r"\bhelp\b|--version|-machine none|command -v|\bfor \w+ in\b|^\s*echo\b|^\s*#")

# What the host's audio stack prints when QEMU probes it and finds nothing.
AUDIO_NOISE = re.compile(r"^ALSA lib |\balsa: |\bpw\.conf\b|\bpipewire\b|\bpulseaudio\b",
                         re.IGNORECASE | re.MULTILINE)


def _sources():
    """The tracked shell scripts, Makefiles and Python files that may launch QEMU."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.sh", "*Makefile", "*.mk", "*.py"],
        cwd=REPO, capture_output=True, check=True,
    ).stdout.decode()
    for rel in filter(None, out.split("\0")):
        name = Path(rel).name
        if name.startswith("test_") and name.endswith(".py"):
            continue  # pytest harnesses fake the binary; they boot nothing
        path = REPO / rel
        if path.is_file():
            yield rel, path.read_text(errors="replace")


def _launches_without_audio(sources):
    """`file:line` for each line of SOURCES that starts QEMU with no audio backend."""
    bad = []
    for rel, text in sources:
        for n, line in enumerate(text.splitlines(), 1):
            if QEMU not in line or NOT_A_BOOT.search(line):
                continue
            if "-audio none" not in line:
                bad.append(f"{rel}:{n}: {line.strip()}")
    return bad


@pytest.mark.integration
def test_every_qemu_launch_names_an_audio_backend():
    bad = _launches_without_audio(_sources())
    assert not bad, (
        "QEMU launched with no audio backend probes ALSA/pipewire and spams "
        "the boot log; add `-audio none` after the binary name:\n  "
        + "\n  ".join(bad)
    )


def test_guard_sees_a_launch_without_audio():
    """The scan flags a bare launch and passes over probes and queries."""
    files = {
        "boot.sh": f'timeout 9 {QEMU} -m 2G \\\n  -serial file:x\n',
        "probe.sh": f"printf 'quit\\n' | {QEMU} -accel kvm -machine none\n"
                    f"{QEMU} -device help | grep -q xhci\n",
    }
    assert _launches_without_audio(files.items()) == [f"boot.sh:1: timeout 9 {QEMU} -m 2G \\"]


@pytest.mark.parametrize("text,noisy", [
    ("ALSA lib confmisc.c:855:(parse_card) cannot find card '0'", True),
    ("[E][06:47:33] pw.conf | can't load config client.conf", True),
    ("alsa: Could not initialize DAC", True),
    ("harland: boot ok\nPASS", False),
])
def test_noise_pattern(text, noisy):
    assert bool(AUDIO_NOISE.search(text)) is noisy


@pytest.mark.integration
@pytest.mark.skipif(shutil.which(QEMU) is None, reason=f"no {QEMU} on PATH")
def test_audio_none_keeps_a_codec_boot_quiet():
    """A real QEMU with an HD Audio codec realized prints no audio-stack lines."""
    proc = subprocess.run(
        [QEMU, "-audio", "none", "-machine", "q35", "-accel", "tcg",
         "-display", "none", "-serial", "none", "-S", "-monitor", "stdio",
         "-device", "ich9-intel-hda,id=hda", "-device", "hda-duplex,bus=hda.0"],
        input=b"quit\n", capture_output=True, timeout=60,
    )
    stderr = proc.stderr.decode(errors="replace")
    assert proc.returncode == 0, stderr
    assert not AUDIO_NOISE.search(stderr), stderr
