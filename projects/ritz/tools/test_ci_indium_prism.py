#!/usr/bin/env python3
"""CI and the Makefile: `make -C projects/indium prism` boots into Prism
with a display and no serial console (AGAST #5115).

What the ticket asks for, and what these pin:

  * projects/indium/Makefile's `prism` target boots the translating machine
    (#5086: q35, intel-iommu, NET_DEV, so netd still starts), a real QEMU
    display (QEMU_DISPLAY overridable, never forced to `-display none`) and
    NO serial device (`-serial none`): the kernel then takes its no-COM1
    path (framebuffer console) and does no byte-at-a-time COM1 port writes,
    each a VM exit. PRISM_LOG=1 routes COM1 to a host file for debugging,
    still never to stdio.
  * the image's /bin/init is init_prism (projects/indium/user/init_prism.ritz),
    which starts the Prism session (/bin/prism_session) and does not itself
    start a shell. prism_demo and hello_gfx stay staged; hello_gfx stays a
    Tier-1 fixture in /test (AGAST #5092).
  * projects/indium/tools/test_prism_boot.sh boots the image headless and
    reads the session back from QMP screendumps
    (projects/indium/tools/prism_session.py): splash, login for harland,
    then a terminal that runs echo, then /bin/prism_demo, whose frame owns
    the screen until the next key (AGAST #5444). Its serial-file boot also
    carries `/bin/rz --version`, which init_prism runs before the session's
    first frame (AGAST #5126): the log must contain `rz 0.1.0`.
  * the boot's GOP mode is 1600x900 (AGAST #5459): QEMU advertises it in
    the VGA device's EDID, OVMF selects it before the loader, and the boot
    driver refuses a screendump under 1400x900. GOP_WIDTH/GOP_HEIGHT are
    Make variables, so a person or a test can raise the mode.
  * the gate runs that boot, with a timeout, consuming the one OS build in
    out/<compiler>/<profile>/ (AGAST #5062) and uploading its screenshot.

The paths below are spelled out so smoke-plan.sh maps a diff that touches
projects/indium/Makefile, projects/indium/user/init_prism.ritz,
projects/indium/initramfs.pkgs, projects/indium/ritz.toml,
projects/indium/tools/test_prism_boot.sh,
projects/indium/tools/prism_frame.py or
projects/indium/tools/prism_session.py to ci:test_ci_indium_prism.py.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_prism.py -q
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
PROJECTS = REPO / "projects"
INDIUM = PROJECTS / "indium"
MAKEFILE = INDIUM / "Makefile"
INIT = INDIUM / "user" / "init_prism.ritz"
BOOT_SCRIPT = INDIUM / "tools" / "test_prism_boot.sh"
FRAME_TOOL = INDIUM / "tools" / "prism_frame.py"
README = INDIUM / "README.md"
WORKFLOW = ci_local.WORKFLOW

# The translating machine's one device line (AGAST #5086), the same pins
# test_ci_indium_run.py keeps for the other hand-run targets.
NET_DEV = ("virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
           "rx_queue_size=1024,iommu_platform=on")
IOMMU = "-device intel-iommu,intremap=on,eim=on"
MACHINE = "-machine q35,kernel-irqchip=split"

# The Prism boot's GOP mode (AGAST #5459): QEMU advertises it in the VGA
# device's EDID. The loader walks the firmware's modes and sets the largest
# direct-colour one within 1920x1080 (AGAST #5304), and the session draws
# its font 1:1 at that size. The boot asks for 1600x900 and the driver
# refuses anything under 1400x900.
GOP_WIDTH = 1600
GOP_HEIGHT = 900
GOP_MIN_WIDTH = 1400
GOP_MIN_HEIGHT = 900
VIDEO_DEV = f"VGA,edid=on,xres={GOP_WIDTH},yres={GOP_HEIGHT}"

BOOT_SCRIPT_PATH = "projects/indium/tools/test_prism_boot.sh"


def _make(target: str, *, dry_run: bool = True, force: bool = False,
          extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    if force:
        cmd.append("-B")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    cmd += list(extra)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def _qemu_line(recipe: str) -> str:
    """The QEMU command in a `make -n` recipe, joined across continuations."""
    lines = recipe.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.lstrip().startswith("qemu-system-x86_64")]
    assert len(starts) == 1, f"expected one QEMU command, found {len(starts)}:\n{recipe}"
    i = starts[0]
    parts = [lines[i]]
    while parts[-1].rstrip().endswith("\\"):
        i += 1
        parts.append(lines[i])
    return " ".join(p.strip().rstrip("\\").strip() for p in parts)


# --------------------------------------------------------------------------
# The Makefile target
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_prism_target_boots_the_translating_machine_on_a_display():
    """AGAST #5115: #5086's machine (netd still starts), and QEMU's default
    display, which QEMU_DISPLAY can override."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert MACHINE in qemu, qemu
    assert IOMMU in qemu, qemu
    assert qemu.index("intel-iommu") < qemu.index("virtio-blk-pci"), qemu
    assert f"-device {NET_DEV}" in qemu, qemu
    assert "iommu_platform=on" in qemu and "disable-legacy=on" in qemu
    # The prism image, not the shell's or the BIOS one.
    assert "uefi-prism.img" in qemu, qemu
    assert "uefi-shell.img" not in qemu and "indium.iso" not in qemu, qemu
    assert "-cdrom" not in qemu, qemu
    # The GOP mode is the VGA device's EDID (AGAST #5459), not QEMU's
    # default -vga std.
    assert f"-device {VIDEO_DEV}" in qemu, qemu
    assert "-vga std" not in qemu, qemu


@pytest.mark.integration
def test_prism_target_gop_mode_is_a_parameter_at_least_1400x900():
    """AGAST #5459: the boot asks for a 1600x900 frame, and the width and
    height are Make variables a person or a test can raise."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert f"xres={GOP_WIDTH}" in qemu and f"yres={GOP_HEIGHT}" in qemu, qemu
    assert GOP_WIDTH >= GOP_MIN_WIDTH and GOP_HEIGHT >= GOP_MIN_HEIGHT
    wide = _make("prism", extra=("GOP_WIDTH=1920", "GOP_HEIGHT=1080"))
    assert wide.returncode == 0, wide.stderr
    assert "xres=1920,yres=1080" in _qemu_line(wide.stdout)


@pytest.mark.integration
def test_prism_target_has_no_serial_console():
    """AGAST #5115: the console goes to the screen, never to COM1/stdio."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert "-serial none" in qemu, qemu
    assert "mon:stdio" not in qemu, qemu
    assert "stdio" not in qemu, qemu
    assert "-display none" not in qemu, qemu


@pytest.mark.integration
def test_prism_log_routes_serial_to_a_file_and_never_stdio():
    """AGAST #5115: PRISM_LOG=1 keeps a COM1 transcript for debugging."""
    r = _make("prism", extra=("PRISM_LOG=1",))
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert "-serial file:build/prism-serial.log" in qemu, qemu
    assert "-serial none" not in qemu, qemu
    assert "stdio" not in qemu, qemu


@pytest.mark.integration
def test_prism_image_installs_init_prism_as_bin_init():
    """AGAST #5115: the image's init config is one place, the Makefile's
    PRISM_INIT, and it is init_prism."""
    r = _make("build/prism-initramfs.tar", force=True)
    assert r.returncode == 0, r.stderr
    assert "--init init_prism" in r.stdout, r.stdout
    assert "mkinitramfs.py" in r.stdout, r.stdout
    assert "prism-initramfs.tar" in r.stdout, r.stdout


# --------------------------------------------------------------------------
# init_prism: the session, not a shell of its own; prism_demo stays in /bin
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_init_prism_starts_prism_and_never_rzsh():
    source = INIT.read_text()
    assert '"/bin/prism_session"' in source, source
    # A Harland process start goes through ritzlib.command's StrView API
    # (AGAST #4955), command(path, argv) + Child.wait(): no raw sys_spawn /
    # sys_wait at the call site, and no c"" (S-TEXT-1).
    assert "import ritzlib.command" in source, source
    assert "command(" in source and ".spawn()" in source, source
    assert ".wait()" in source, source
    assert "sys_spawn" not in source and "sys_wait" not in source, source
    assert 'c"' not in source, source
    assert "/bin/rzsh" not in source, source
    # It must not exit: init's exit powers the machine off (AGAST #2755).
    assert "stay_alive" in source, source


@pytest.mark.unit
def test_init_prism_runs_bin_rz_version_before_starting_prism():
    """AGAST #5126: the Prism image has no shell, so its init is the boot
    path that runs /bin/rz. It runs before Prism's first frame: QEMU is
    killed once that frame is seen, and the layer below (a COM1 file when
    one is attached) is where the gate reads the line back."""
    source = INIT.read_text()
    assert '"--version"' in source, source
    call_at = source.find("run_rz_version()")
    session_at = source.find('command("/bin/prism_session"')
    assert call_at != -1 and session_at != -1, source
    assert call_at < session_at, "rz --version must finish before prism_session starts"
    assert "stay_alive" in source, source


@pytest.mark.unit
def _prism_pkg_entry() -> list[str]:
    """initramfs.pkgs' `prism` entry fields (`#` starts a comment)."""
    for line in (INDIUM / "initramfs.pkgs").read_text().splitlines():
        fields = line.split("#", 1)[0].split()
        if fields and fields[0] == "prism":
            return fields[1:]
    raise AssertionError("prism is not in initramfs.pkgs")


def test_init_prism_is_declared_and_prism_demo_is_a_bin_tool():
    bins = {b["name"] for b in tomllib.loads((INDIUM / "ritz.toml").read_text())["bin"]}
    assert "init_prism" in bins, sorted(bins)
    # prism_session is what init_prism runs. prism_demo and hello_gfx stay
    # bins. The prism entry names hello_gfx a `test=` fixture and no `bin=`,
    # so the Tier-1 fixture hello_gfx stays in /test (AGAST #5092).
    prism_bins = {b["name"] for b in
                  tomllib.loads((PROJECTS / "prism" / "ritz.toml").read_text())["bin"]}
    assert {"prism_demo", "hello_gfx", "prism_session"} <= prism_bins, prism_bins
    entry = _prism_pkg_entry()
    assert "test=hello_gfx:hello_gfx" in entry, entry
    assert not any(f.startswith("bin=") for f in entry), entry


@pytest.mark.unit
def test_prism_boot_script_reads_the_first_frame_headless():
    text = BOOT_SCRIPT.read_text()
    assert "-serial none" in text, "the gate boot must have no COM1"
    assert "-display none" in text, "the gate boot must be headless"
    assert "init_prism" in text, text
    assert "prism_session.py" in text, text
    # The measured machine is the target's: the NIC behind the IOMMU.
    assert NET_DEV in text, "the boot script's NIC drifted from NET_DEV"
    assert IOMMU in text, text
    assert "mkinitramfs.py" in text and "harland/initramfs.tar" in text, text
    assert FRAME_TOOL.is_file()


@pytest.mark.unit
def test_prism_boot_script_asks_for_the_large_gop_mode():
    """AGAST #5459: the script boots the same machine at a VGA EDID mode of
    at least 1400x900, with the size overridable like the Makefile's, and
    requires the driver's resolution line in the result."""
    text = BOOT_SCRIPT.read_text()
    assert 'GOP_WIDTH="${GOP_WIDTH:-1600}"' in text, text
    assert 'GOP_HEIGHT="${GOP_HEIGHT:-900}"' in text, text
    assert "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" in text, text
    assert "-vga std" not in text, text
    assert "RESOLUTION" in text, text


@pytest.mark.unit
def test_boot_driver_refuses_a_frame_under_1400x900():
    """AGAST #5459: the screendump's size is the GOP mode, so the boot
    driver is where a small mode is caught."""
    ps = _prism_session()
    assert ps.MIN_WIDTH == GOP_MIN_WIDTH, ps.MIN_WIDTH
    assert ps.MIN_HEIGHT == GOP_MIN_HEIGHT, ps.MIN_HEIGHT
    assert ps.screen_is_large_enough(1600, 900)
    assert ps.screen_is_large_enough(1400, 900)
    assert not ps.screen_is_large_enough(1399, 900)
    assert not ps.screen_is_large_enough(1600, 899)


@pytest.mark.unit
def test_prism_boot_script_requires_rz_version_in_the_serial_log():
    """AGAST #5126: the serial-file boot is the Prism image's `/bin/rz
    --version` check. It is evidence, not a timing option, so that boot
    always runs and its transcript must carry the version line."""
    text = BOOT_SCRIPT.read_text()
    assert "file:$WORK/serial.log" in text, text
    assert "rz 0.1.0" in text, text
    assert "PRISM_COMPARE_SERIAL" not in text, text


@pytest.mark.integration
def test_readme_and_help_document_make_prism():
    readme = README.read_text()
    assert "make -C projects/indium prism" in readme, readme
    assert "no serial console" in readme and "serial" in readme, readme
    assert "prism_session" in readme, readme
    help_out = _make("help", dry_run=False)
    assert help_out.returncode == 0, help_out.stderr
    assert "prism" in help_out.stdout.lower(), help_out.stdout
    assert "no serial" in help_out.stdout.lower(), help_out.stdout


# --------------------------------------------------------------------------
# Gate wiring
# --------------------------------------------------------------------------


def _steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["build-all"]["steps"]


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_gate_boots_prism_after_the_os_build_before_the_upload():
    steps = _steps()
    [prism] = _indices(steps, BOOT_SCRIPT_PATH)
    os_build = _indices(steps, "projects/indium/tools/build_os.sh")
    assert os_build and prism > max(os_build), "the boot must consume the built image"
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > prism, "the screenshot must be uploaded"


def test_gate_prism_step_is_a_real_gate_with_a_timeout():
    steps = _steps()
    [step] = [steps[i] for i in _indices(steps, BOOT_SCRIPT_PATH)]
    assert "continue-on-error" not in step
    assert "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    assert "SKIP_BUILD=1" in step["run"], step["run"]
    parsed = [s for s in ci_local.load_steps() if BOOT_SCRIPT_PATH in s.run]
    assert len(parsed) == 1 and not parsed[0].is_setup


# --------------------------------------------------------------------------
# The scrollback check in the boot driver
# --------------------------------------------------------------------------


def _prism_session():
    sys.path.insert(0, str(INDIUM / "tools"))
    import prism_session

    return prism_session


@pytest.mark.unit
def test_boot_driver_waits_for_the_last_numbered_line_and_the_prompt():
    ps = _prism_session()
    live = [f"line {n}" for n in range(178, 201)] + ["rzsh>"]
    assert ps.numbered_done(live)
    assert not ps.numbered_done(live[:-1]), "output still streaming: no prompt yet"
    assert not ps.numbered_done(["line 1", "rzsh>"])


@pytest.mark.unit
def test_boot_driver_reads_an_earlier_line_only_once_scrolled_back():
    ps = _prism_session()
    live = [f"line {n}" for n in range(178, 201)] + ["rzsh>"]
    lowest = min(ps.numbered_lines(live))
    assert ps.scrolled_back(live, lowest) is None, "the live screen is not scrollback"
    page_up = [f"line {n}" for n in range(155, 179)]
    assert ps.scrolled_back(page_up, lowest) == 155
    assert ps.scrolled_back(page_up + ["line 200"], lowest) is None


@pytest.mark.unit
def test_boot_driver_tells_a_client_frame_from_the_session_terminal():
    """The nested demo owns the frame: its grey covers the session's first
    text row. The driver fails if the session painted over it (#5444)."""
    ps = _prism_session()
    w, h = 40, 20
    grey = bytes((0x80, 0x80, 0x80)) * (w * h)
    assert ps.top_is_the_client_background(w, h, grey)
    painted = bytearray(grey)
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            i = (y * w + x) * 3
            painted[i:i + 3] = b"\x10\x20\x40"
    assert not ps.top_is_the_client_background(w, h, bytes(painted))


def _frame_with_block(w: int, h: int, row: int, col: int) -> bytes:
    """A frame of the tile background with the cursor's solid ink block
    painted at grid cell (row, col), as session/desk.ritz draws it."""
    ps = _prism_session()
    large_at, faces = ps.load_faces()
    font_w, font_h, _ = faces["LARGE" if w > large_at else "SMALL"]
    ox, oy = ps.tile_origin(w, h)
    tile_bg = bytes((0x1E, 0x1F, 0x22))
    ink = bytes(ps.INK)
    pix = bytearray(tile_bg * (w * h))
    for gy in range(font_h):
        for gx in range(font_w):
            x = ox + col * font_w + gx
            y = oy + row * font_h + gy
            i = (y * w + x) * 3
            pix[i:i + 3] = ink
    return bytes(pix)


@pytest.mark.unit
def test_boot_driver_finds_the_caret_block_at_the_prompt():
    """The terminal cursor is a solid ink cell one column past the prompt;
    the screendump reader must find it, or the boot fails on text alone."""
    ps = _prism_session()
    w, h = 640, 400
    large_at, faces = ps.load_faces()
    face = faces["LARGE" if w > large_at else "SMALL"]
    rgb = _frame_with_block(w, h, 2, len(ps.PROMPT))
    assert ps.caret_cells(w, h, rgb, face) == [(2, len(ps.PROMPT))]
    lines = ["", "", "rzsh>"]
    assert ps.caret_problem(lines, [(2, len(ps.PROMPT))]) is None
    blank = bytes((0x1E, 0x1F, 0x22)) * (w * h)
    assert ps.caret_cells(w, h, blank, face) == [], "a blank screen has no caret"
    assert ps.caret_problem(lines, []) is not None, "no caret fails"
    assert ps.caret_problem(lines, [(2, 5)]) is not None, "a caret in the wrong cell fails"
    assert ps.caret_problem(lines, [(2, 6), (3, 6)]) is not None, "two blocks fail"


@pytest.mark.unit
def test_boot_driver_asserts_echo_before_enter_and_clear():
    """AGAST #5303: the shell on the pty echoes a key before Enter, and
    `clear` leaves the screen blank but for a fresh prompt."""
    ps = _prism_session()
    assert f"{ps.ECHO_PREFIX} {ps.ECHO_REST}" == "e c h o spc h i ret"
    assert ps.echo_started(["rzsh> echo"])
    assert not ps.echo_started(["rzsh> "])
    assert ps.echo_done(["hi", "rzsh>"])
    assert ps.cleared(["rzsh>", "", ""])
    assert not ps.cleared(["rzsh>", "hi"])


@pytest.mark.unit
def test_prism_session_runs_one_interactive_shell_on_a_pty():
    """AGAST #5303: boot.ritz starts `/bin/rzsh` with no `-c`, on a pty
    sized to the grid, with the console raw and the master read without
    blocking. It must not spawn a shell per line."""
    src = (PROJECTS / "prism" / "src" / "boot.ritz").read_text()
    assert 'const RZSH: StrView = "/bin/rzsh"' in src, src
    assert '"-c"' not in src, "one interactive shell, not rzsh -c per line"
    assert "pty_open()" in src and "close_slave()" in src, src
    assert "term_enter_raw" in src, "the console's stdin is raw"
    assert "wait_readable" in src, "the pty master is polled, not blocked on"
    assert "fb_epoch" in src, "a client that maps the frame owns it"
    assert "SHELL_EXIT_NOTICE" in src, "a shell that exits is replaced"


@pytest.mark.unit
def test_boot_script_requires_echo_before_enter_and_clear():
    text = BOOT_SCRIPT.read_text()
    assert "ECHO before Enter" in text, text
    assert "CLEAR" in text, text


@pytest.mark.unit
def test_prism_image_stages_the_numbered_fixture():
    """The boot driver runs /test/numbered to fill the scrollback."""
    pkgs = (INDIUM / "initramfs.pkgs").read_text()
    assert "test=numbered" in pkgs
    bins = {b["name"] for b in tomllib.loads((INDIUM / "ritz.toml").read_text())["bin"]}
    assert "numbered" in bins
    assert _prism_session().NUMBERED.startswith("slash t e s t slash n u m b e r e d spc")


@pytest.mark.unit
def test_boot_driver_drives_tab_completion_in_an_interactive_rzsh():
    """The shell on the pty is interactive from login; boot.ritz forwards
    the keys, so TAB reaches rzsh (AGAST #5470)."""
    ps = _prism_session()
    assert ps.TAB_COMMAND.endswith(" tab"), "the command completion ends in TAB"
    assert ps.TAB_PATH.endswith(" tab"), "the path completion ends in TAB"
    assert ps.TAB_COMMAND.startswith("e c "), "ec<TAB>"
    assert ps.TAB_PATH.startswith("c a t spc slash e t "), "cat /et<TAB>"
    assert ps.TAB_COMMAND_TEXT == "rzsh> echo"
    assert ps.TAB_PATH_TEXT == "rzsh> cat /etc/"
    source = (INDIUM / "tools" / "prism_session.py").read_text()
    assert 'phase = "tab-command"' in source
    assert 'phase = "tab-path"' in source


# --------------------------------------------------------------------------
# The Indium art (#5494): what the boot driver expects the session to draw
# --------------------------------------------------------------------------


def _prism_art():
    sys.path.insert(0, str(INDIUM / "tools"))
    import prism_art

    return prism_art


@pytest.mark.unit
def test_art_stage_at_the_boot_mode_matches_the_session():
    """The numbers prism/test/test_session.ritz pins for stage_layout at
    1600x900: the driver's copy of the arithmetic gives the same."""
    ps = _prism_session()
    pa = _prism_art()
    large_at, faces = ps.load_faces()
    font_w, font_h, _ = faces["LARGE" if GOP_WIDTH > large_at else "SMALL"]
    stage = pa.stage_layout(pa.load_consts(), 1254, 1254, GOP_WIDTH, GOP_HEIGHT, font_w, font_h)
    assert stage.cover.off_y == 383
    assert stage.bar == (400, 790, 800, 6)
    assert stage.field == (634, 824, 332, 48)


@pytest.mark.unit
def test_art_cover_samples_as_the_session_scales():
    """The doubling case prism/test/test_picture.ritz pins: black then red,
    2x1 to 4x2, sampled at pixel centres."""
    pa = _prism_art()
    pic = pa.Picture(2, 1, bytes((0, 0, 0, 0xFF, 0, 0)))
    cover = pa.Cover.new(2, 1, 4, 2)
    assert [cover.sample(pic, x, 0)[0] for x in range(4)] == [0, 0x3F, 0xBF, 0xFF]
    assert cover.sample(pic, 3, 1) == (0xFF, 0, 0)
    square = pa.Cover.new(1254, 1254, 1600, 900)
    assert (square.scaled_w(), square.scaled_h(), square.off_y) == (1600, 1600, 350)


@pytest.mark.unit
def test_art_mix_matches_the_session():
    pa = _prism_art()
    assert pa.mix((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 0) == (0x10, 0x20, 0x30)
    assert pa.mix((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 255) == (0xFF, 0xFF, 0xFF)
    assert pa.mix((0, 0, 0), (0xFF, 0, 0), 51) == (0x33, 0, 0)


@pytest.mark.unit
def test_art_ppm_decodes_a_filtered_png():
    """art_ppm.py's decoder on a 2x2 RGB PNG whose rows use the Sub and
    Paeth filters, and on its RGBA form."""
    import struct
    import zlib

    sys.path.insert(0, str(INDIUM / "tools"))
    import art_ppm

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    def png(colour: int, rows: bytes) -> bytes:
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, colour, 0, 0, 0)
        return (art_ppm.PNG_MAGIC + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    # Row 0, Sub: (10,20,30) then (+5,+5,+5). Row 1, Paeth: the pixel above
    # each, plus one.
    rgb_rows = bytes([1, 10, 20, 30, 5, 5, 5, 4, 1, 1, 1, 1, 1, 1])
    want = bytes([10, 20, 30, 15, 25, 35, 11, 21, 31, 16, 26, 36])
    assert art_ppm.decode_png(png(2, rgb_rows)) == (2, 2, want)
    rgba_rows = bytes([0, 10, 20, 30, 255, 15, 25, 35, 255,
                       0, 11, 21, 31, 0, 16, 26, 36, 0])
    assert art_ppm.decode_png(png(6, rgba_rows)) == (2, 2, want)
    with pytest.raises(ValueError):
        art_ppm.decode_png(b"GIF89a")
