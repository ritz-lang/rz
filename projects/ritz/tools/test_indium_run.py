#!/usr/bin/env python3
"""indium-run, the QEMU launcher a release ships (AGAST #6489).

projects/indium/dist/indium-run boots a release disk with a data disk that
keeps /home and /var. Its machine is the Makefile's: `indium-run --dry-run`
prints the QEMU argv a word a line, and `make print-release-qemu` the
Makefile's, built from the words `make shell` and `make prism` share (the
translating machine, NET_DEV, HD Audio, the virtio GPU, keyboard and
tablet, COM1). These tests pin the two word for word, the boot line it gives
the disk to `make print-release-cmdline`, and its firmware paths and ESP
offset to the files they come from. make's side is read from its dry run
(`make -n`), which runs nothing in the package. Then they run it against
stand-in `qemu-system-x86_64` and `qemu-img` binaries: the data disk is made
once and reused, `--reset` remakes it, a .img.zst is unpacked once, the
release disk boots under a snapshot unless the boot volume is edited, and an
edited copy carries the boot line and the answer file and is gone when QEMU
exits.

The boot itself, through indium-run with an answer file, a reboot and /home
and /var surviving it, is projects/indium/tools/test_indium_run_boot.sh.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_run.py -q
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402
import shellcheck_tool  # noqa: E402

ROOT = HERE.parents[2]
INDIUM = ROOT / "projects" / "indium"
RUN = INDIUM / "dist" / "indium-run"
INSTALL = INDIUM / "docs" / "INSTALL.md"
sys.path.insert(0, str(INDIUM / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "inventory"))

import esp_image  # noqa: E402
import mkec2disk  # noqa: E402

# Every test spawns indium-run, make or shellcheck.
pytestmark = pytest.mark.integration

RELEASE_LINE = "quiet first-boot -- mode=prism-v2"
SERIAL_LINE = "-- mode=login sshd=on setup=account"

# A stand-in QEMU: lists two audio drivers, records its argv and keeps a
# copy of a boot disk it was given writable (an edited copy).
FAKE_QEMU = r"""#!/bin/sh
if [ "${1:-}" = -audiodev ]; then printf 'none\npa\n'; exit 0; fi
printf '%s\n' "$@" > "$CAPTURE/argv"
for w in "$@"; do
    case $w in file=*,id=boot) f=${w#file=}; cp "${f%%,format=*}" "$CAPTURE/boot.img" ;; esac
done
"""
# A stand-in qemu-img: `create -q -f qcow2 PATH SIZE` writes PATH.
FAKE_QEMU_IMG = r"""#!/bin/sh
echo "$*" >> "$CAPTURE/qemu-img"
printf 'disk %s\n' "$6" > "$5"
"""


def make(target: str, *args: str) -> str:
    """What `make TARGET ARGS` prints, read from its dry run: a print target's
    recipe is one `for a in WORDS; do echo "$a"; done` or `echo 'LINE'`, and
    `make -n` expands it without running anything in the package."""
    r = subprocess.run(["make", "-n", "-s", "--no-print-directory", "-C", str(INDIUM), target,
                        *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    (recipe,) = r.stdout.splitlines()
    words = re.fullmatch(r'for a in (.*); do echo "\$a"; done', recipe)
    if words:
        return "".join(f"{w}\n" for w in words.group(1).split())
    line = re.fullmatch(r"echo '(.*)'", recipe)
    assert line, recipe
    return line.group(1) + "\n"


def make_host(tmp_path: Path):
    """A home, stand-in QEMU tools ahead of the real PATH, an OVMF file and a
    release disk holding the release's boot line."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, text in (("qemu-system-x86_64", FAKE_QEMU), ("qemu-img", FAKE_QEMU_IMG)):
        (fake / name).write_text(text)
        (fake / name).chmod(0o755)
    capture = tmp_path / "capture"
    capture.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"ovmf")
    stand = tmp_path / "stand"
    stand.mkdir()
    for name, data in (("BOOTX64.EFI", b"MZ" + b"e" * 3000), ("kernel.elf", b"\x7fELF" + b"k" * 9000),
                       ("initramfs.tar", b"t" * 10240)):
        (stand / name).write_bytes(data)
    rel = tmp_path / "rel"
    rel.mkdir()
    img = rel / "indium-1.0.0-x86_64.img"
    mkec2disk.build_release(img, stand / "BOOTX64.EFI", stand / "kernel.elf",
                            stand / "initramfs.tar", RELEASE_LINE, "1.0.0")
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(home), "CAPTURE": str(capture),
           "XDG_RUNTIME_DIR": str(tmp_path / "run"), "ACCEL": "kvm"}

    class Host:
        pass

    h = Host()
    h.tmp, h.capture, h.home, h.ovmf, h.img, h.env = tmp_path, capture, home, ovmf, img, env
    h.data = home / ".local" / "share" / "indium" / "data.qcow2"

    def run(*args: str, ok: bool = True, **env: str) -> subprocess.CompletedProcess:
        r = subprocess.run([str(RUN), "--ovmf", str(ovmf), *args], capture_output=True,
                           text=True, env={**h.env, **env})
        if ok:
            assert r.returncode == 0, r.stderr
        return r

    h.run = run
    return h


@pytest.fixture
def host(tmp_path):
    return make_host(tmp_path)


def rows_of(cases, arg=lambda name: ()):
    """Each case as a table row named after it, called with arg(its name)."""
    assert_rows(lambda name, case: case(*arg(name)),
                [(case.__name__, (case.__name__, case)) for case in cases])


def indium_run_is_shellcheck_clean():
    r = subprocess.run([shellcheck_tool.shellcheck(), "-s", "sh", str(RUN)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert RUN.read_text().startswith("#!/bin/sh\n")
    assert os.access(RUN, os.X_OK)


def dry_run_is_the_makefiles_release_machine(host):
    """Each mode's argv and boot line, from indium-run and from make, agree."""
    copy = f"{host.data}.boot.img"

    def check(args, env, make_vars, disk, line):
        r = host.run("--dry-run", "--data", str(host.data), *args, str(host.img), **env)
        got = r.stdout.splitlines()
        want = make("print-release-qemu", f"OVMF_CODE={host.ovmf}", f"RELEASE_DATA={host.data}",
                    f"RELEASE_DISK={disk}", *make_vars, *(f"{k}={v}" for k, v in env.items())
                    ).splitlines()
        assert got == want
        said = re.findall(r"^indium-run: boot line: (.*)$", r.stderr, re.M)
        make_line = make("print-release-cmdline", *make_vars).strip()
        if line is None:
            assert said == [] and make_line == RELEASE_LINE
        else:
            assert said == [line]
            assert make_line == line.replace("the release's, with ", RELEASE_LINE + " ")
        assert not host.data.exists() and not Path(copy).exists(), "a dry run made a file"

    assert_rows(check, [
        ("display", ([], {"ACCEL": "kvm", "AUDIO": "none"}, [], host.img, None)),
        ("display-tcg-ssh", (["--ssh-port", "2200", "--mem", "2G", "--cpus", "2"],
                             {"ACCEL": "tcg", "AUDIO": "pa"},
                             ["RELEASE_SSH_PORT=2200", "RELEASE_RAM=2G", "RELEASE_CPUS=2",
                              "RELEASE_SNAPSHOT=0"], copy, "the release's, with sshd=on")),
        ("serial", (["--serial"], {"ACCEL": "kvm", "AUDIO": "none"},
                    ["RELEASE_SERIAL=1", "RELEASE_SSH_PORT=2222", "RELEASE_SNAPSHOT=0"],
                    copy, SERIAL_LINE)),
        ("answers", (["--answers", str(host.ovmf)], {"ACCEL": "kvm", "AUDIO": "none"},
                     ["RELEASE_SNAPSHOT=0"], copy, None)),
    ])


def firmware_paths_and_esp_offset_are_the_sources():
    """OVMF is searched where the Makefile looks first; the answer file and
    the boot line are written at the ESP esp_image.py lays out."""
    text = RUN.read_text()
    run_paths = re.search(r'^OVMF_PATHS="([^"]*)"$', text, re.M).group(1).split()
    makefile = (INDIUM / "Makefile").read_text()
    make_paths = re.search(r"^OVMF_CODE := \$\(shell for p in (.*?); do", makefile, re.M).group(1).split()
    assert run_paths[:len(make_paths)] == make_paths
    offset = int(re.search(r"^ESP_OFFSET=(\d+)$", text, re.M).group(1))
    assert offset == esp_image.PART_START * esp_image.SECTOR
    serial = re.search(r'^SERIAL_LINE="([^"]*)"$', text, re.M).group(1)
    assert serial == make("print-release-cmdline", "RELEASE_SERIAL=1").strip() == SERIAL_LINE


def the_data_disk_is_made_once_and_reset_on_request(host):
    host.run(str(host.img))
    assert host.data.read_text() == "disk 16G\n"
    argv = (host.capture / "argv").read_text().splitlines()
    assert f"file={host.img},format=raw,if=none,id=boot,snapshot=on" in argv
    assert f"file={host.data},format=qcow2,if=none,id=storage" in argv
    assert "-audiodev" in argv and argv[argv.index("-audiodev") + 1] == "none,id=snd0"
    host.data.write_text("kept\n")
    host.run(str(host.img))
    assert host.data.read_text() == "kept\n"
    assert len((host.capture / "qemu-img").read_text().splitlines()) == 1
    # A boot copy a killed run left behind goes with the disk it was for.
    stale = Path(f"{host.data}.boot.img")
    stale.write_text("left by a killed run\n")
    r = host.run("--reset", "--data-size", "8G", str(host.img))
    assert host.data.read_text() == "disk 8G\n" and not stale.exists()
    assert "the next boot is a first boot" in r.stderr
    # PULSE_SERVER: a pa server the fake QEMU was built for.
    host.run(str(host.img), PULSE_SERVER="unix:/nowhere")
    argv = (host.capture / "argv").read_text().splitlines()
    assert argv[argv.index("-audiodev") + 1] == "pa,id=snd0"


def test_indium_run_agrees_with_its_sources():
    """shellcheck, the Makefile, esp_image.py and INSTALL.md."""
    rows_of([indium_run_is_shellcheck_clean, firmware_paths_and_esp_offset_are_the_sources,
             install_md_documents_every_option])


def test_indium_run_on_a_host(tmp_path):
    """Each row on a host of its own: no data disk another row made."""
    rows_of([dry_run_is_the_makefiles_release_machine,
             the_data_disk_is_made_once_and_reset_on_request, refusals_name_the_problem],
            lambda name: (make_host(tmp_path / name),))


@pytest.mark.skipif(shutil.which("zstd") is None, reason="zstd is not installed")
def test_a_packed_image_is_unpacked_once_beside_it(host):
    packed = Path(f"{host.img}.zst")
    subprocess.run(["zstd", "-q", str(host.img), "-o", str(packed)], check=True)
    disk = host.img.read_bytes()
    host.img.unlink()
    r = host.run(str(packed))
    assert "unpacking" in r.stderr and host.img.read_bytes() == disk
    argv = (host.capture / "argv").read_text()
    assert f"file={host.img},format=raw,if=none,id=boot,snapshot=on" in argv
    r = host.run(str(packed))
    assert "unpacking" not in r.stderr
    # No image named: the newest beside indium-run or in the directory it runs in.
    r = subprocess.run([str(RUN), "--ovmf", str(host.ovmf)], capture_output=True, text=True,
                       env=host.env, cwd=host.img.parent)
    assert r.returncode == 0, r.stderr
    assert f"file={host.img}," in (host.capture / "argv").read_text()


@pytest.mark.skipif(shutil.which("mcopy") is None, reason="mtools is not installed")
def test_an_edited_boot_volume_is_a_copy_gone_after_the_run(host):
    """--serial and --answers boot a writable copy holding the serial line and
    the answer file; the release disk is untouched and the copy is deleted."""
    answers = host.tmp / "answers"
    answers.write_text("hostname = lab1\nuser = ada\npassword = adapassword7\n")
    shipped = host.img.read_bytes()

    def check(args, line, setup):
        (host.capture / "boot.img").unlink(missing_ok=True)
        host.run(*args, str(host.img))
        files = {k.lower(): v for k, v in esp_image.read_files(host.capture / "boot.img").items()}
        assert files["harland/cmdline"] == f"{line}\n".encode()
        assert files.get("harland/setup") == setup
        assert host.img.read_bytes() == shipped
        assert not Path(f"{host.data}.boot.img").exists()
        argv = (host.capture / "argv").read_text().splitlines()
        assert f"file={host.data}.boot.img,format=raw,if=none,id=boot" in argv

    assert_rows(check, [
        ("serial+answers", (["--serial", "--answers", str(answers)], SERIAL_LINE,
                            answers.read_bytes())),
        ("ssh", (["--ssh-port", "2201"], f"{RELEASE_LINE} sshd=on", None)),
        ("answers", (["--answers", str(answers)], RELEASE_LINE, answers.read_bytes())),
    ])


def refusals_name_the_problem(host):
    def check(args, want):
        r = host.run(*args, ok=False)
        assert r.returncode == 1 and want in r.stderr, r.stderr
        assert not host.data.exists()

    assert_rows(check, [
        ("unknown", (["--bogus", str(host.img)], "unknown option --bogus")),
        ("no image", ([str(host.tmp / "nope.img")], "no such image")),
        ("two images", ([str(host.img), str(host.img)], "one image only")),
        ("port", (["--ssh-port", "70000", str(host.img)], "is not a port")),
        ("cpus", (["--cpus", "four", str(host.img)], "--cpus takes a number")),
        ("answers", (["--answers", str(host.tmp / "none"), str(host.img)], "no answer file")),
        ("ovmf", (["--ovmf", str(host.tmp / "no.fd"), str(host.img)], "no OVMF firmware")),
    ])
    # ACCEL takes its own environment.
    r = host.run(str(host.img), ok=False, ACCEL="xen")
    assert r.returncode == 1 and "ACCEL=kvm or ACCEL=tcg" in r.stderr


def install_md_documents_every_option():
    """INSTALL.md, shipped beside indium-run, names each of its options, and
    what the ticket asks it to cover."""
    usage = subprocess.run([str(RUN), "--help"], capture_output=True, text=True, check=True).stdout
    options = sorted(set(re.findall(r"^\s+(--[a-z-]+)", usage, re.M)))
    assert len(options) >= 10, options
    text = INSTALL.read_text()
    assert [o for o in options if f"`{o}" not in text] == []
    for topic in ("sha256sum", "SHA256SUMS.sig", "XDG_DATA_HOME", "--reset", "Upgrading",
                  "qemu-img snapshot", "EC2", "FIRST_BOOT.md"):
        assert topic in text, topic
