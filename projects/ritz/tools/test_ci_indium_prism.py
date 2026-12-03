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
  * the image is the one Indium image `make shell` boots too
    (docs/DISTRIBUTION.md section 7): prism's boot volume links it and says
    `-- mode=prism` in harland/cmdline, and indium's /bin/init, reading that
    at /sys/boot/cmdline, takes its Prism mode
    (projects/indium/user/init_modes.ritz): it starts the Prism session
    (/bin/prism_session) and does not itself start a shell. prism_demo and
    hello_gfx stay staged; hello_gfx stays a Tier-1 fixture in /test (AGAST
    #5092).
  * projects/indium/tools/test_prism_boot.sh boots the image headless and
    reads the session back from QMP screendumps
    (projects/indium/tools/prism_session.py): splash, login for harland,
    then a terminal that runs echo, then /bin/prism_demo, whose frame owns
    the screen until the next key (AGAST #5444). Its serial-file boot also
    carries `/bin/rz --version`, which Prism mode runs before the session's
    first frame (AGAST #5126): the log must contain `rz 0.1.0`.
  * the boot's GOP mode is 1600x900 (AGAST #5459): QEMU advertises it in
    the VGA device's EDID, OVMF selects it before the loader, and the boot
    driver refuses a screendump under 1400x900. GOP_WIDTH/GOP_HEIGHT are
    Make variables, so a person or a test can raise the mode.
  * the gate runs that boot, with a timeout, consuming the one OS build in
    out/<compiler>/<profile>/ (AGAST #5062) and uploading its screenshot.

The paths below are spelled out so smoke-plan.sh maps a diff that touches
projects/indium/Makefile, projects/indium/user/init_modes.ritz,
projects/indium/tools/indium_build.py, projects/indium/ritz.toml,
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
sys.path.insert(0, str(INDIUM / "tools"))
import indium_build  # noqa: E402

MAKEFILE = INDIUM / "Makefile"
INIT = INDIUM / "user" / "init_modes.ritz"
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
    # Prism's boot volume, not the shell's or the BIOS image.
    assert "file=fat:build/boot/prism," in qemu, qemu
    assert "build/boot/shell" not in qemu and "indium.iso" not in qemu, qemu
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
def test_prism_boots_the_one_image_in_prism_mode():
    """The prism boot volume links the one Indium image, which installs no
    init of its own, and its command line chooses Prism mode."""
    r = _make("build/boot/prism", force=True)
    assert r.returncode == 0, r.stderr
    assert "ln -sfr build/indium-initramfs.tar build/boot/prism/harland/initramfs.tar" in r.stdout, r.stdout
    assert "'-- mode=prism' > build/boot/prism/harland/cmdline" in r.stdout, r.stdout
    assert "--init" not in r.stdout, r.stdout
    assert "prism-initramfs.tar" not in r.stdout, r.stdout


@pytest.mark.integration
def test_shell_and_prism_boot_one_image():
    """docs/DISTRIBUTION.md section 7.2: the two modes differ in their
    command line, never in the image."""
    shell = _make("build/boot/shell", force=True)
    prism = _make("build/boot/prism", force=True)
    assert shell.returncode == 0 and prism.returncode == 0, shell.stderr + prism.stderr
    link = "ln -sfr build/indium-initramfs.tar build/boot/{}/harland/initramfs.tar"
    assert link.format("shell") in shell.stdout, shell.stdout
    assert link.format("prism") in prism.stdout, prism.stdout
    assert "'-- mode=shell'" in shell.stdout, shell.stdout


# --------------------------------------------------------------------------
# Prism mode: the session, not a shell of its own; prism_demo stays in /bin
# --------------------------------------------------------------------------


def _prism_mode() -> str:
    """init_modes.ritz's prism_mode, from its signature to the next
    top-level item."""
    text = INIT.read_text()
    start = text.index("pub fn prism_mode()")
    end = text.find("\n# ", start)
    return text[start:end if end != -1 else len(text)]


@pytest.mark.unit
def test_init_prism_starts_prism_and_never_rzsh():
    source = _prism_mode()
    assert '"/bin/prism_session"' in source, source
    # The display server is the one process with the input device: init
    # grants its bootstrap INPUT handle after the spawn.
    module = INIT.read_text()
    assert "SYS_CAP_GRANT" in module, module
    assert "start_display_server(" in source, source
    # A Harland process start goes through ritzlib.command's StrView API
    # (AGAST #4955), command(path, argv) + Child.wait(): no raw sys_spawn /
    # sys_wait at the call site, and no c"" (S-TEXT-1).
    assert "import ritzlib.command" in module, module
    assert "command(" in module and ".spawn()" in module, module
    assert ".wait()" in module, module
    assert "sys_spawn" not in module and "sys_wait" not in module, module
    assert 'c"' not in module, module
    assert "/bin/rzsh" not in source, source
    # It must not exit: init's exit powers the machine off (AGAST #2755).
    assert "stay_alive" in source, source


@pytest.mark.unit
def test_init_prism_runs_bin_rz_version_before_starting_prism():
    """AGAST #5126: the Prism image has no shell, so its init is the boot
    path that runs /bin/rz. It runs before Prism's first frame: QEMU is
    killed once that frame is seen, and the layer below (a COM1 file when
    one is attached) is where the gate reads the line back."""
    source = _prism_mode()
    assert '"--version"' in source, source
    call_at = source.find('spawn_and_wait("/bin/rz"')
    session_at = source.find('start_display_server("/bin/prism_session")')
    assert call_at != -1 and session_at != -1, source
    assert call_at < session_at, "rz --version must finish before prism_session starts"
    assert "stay_alive" in source, source


def _image() -> dict:
    """The Indium plan's image: {path: Unit}."""
    return indium_build.make_plan(REPO).by_path()


@pytest.mark.unit
def test_init_prism_is_declared_and_prism_demo_is_a_bin_tool():
    bins = {b["name"] for b in tomllib.loads((INDIUM / "ritz.toml").read_text())["bin"]}
    assert "init_prism" in bins, sorted(bins)
    # prism_session is what init_prism runs. prism_demo and hello_gfx stay
    # bins. The Tier-1 fixture hello_gfx ships in /test, not /bin
    # (AGAST #5092).
    prism_bins = {b["name"] for b in
                  tomllib.loads((PROJECTS / "prism" / "ritz.toml").read_text())["bin"]}
    assert {"prism_demo", "hello_gfx", "prism_session"} <= prism_bins, prism_bins
    image = _image()
    assert image["/test/hello_gfx"].package == "prism", image.get("/test/hello_gfx")
    assert "/bin/hello_gfx" not in image
    assert image["/bin/prism_demo"].package == "prism"
    assert image["/bin/prism_session"].package == "prism"


@pytest.mark.unit
def test_prism_boot_script_reads_the_first_frame_headless():
    text = BOOT_SCRIPT.read_text()
    assert "-serial none" in text, "the gate boot must have no COM1"
    assert "-display none" in text, "the gate boot must be headless"
    assert 'PRISM_CMDLINE="${PRISM_CMDLINE:--- mode=prism}"' in text, text
    assert "harland/cmdline" in text, text
    assert "--init" not in text, text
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
    """AGAST #5303: the session starts `/bin/rzsh` with no `-c`, on a pty
    sized to the grid, with the console raw and the master read without
    blocking. It must not spawn a shell per line. PT6 keeps the spawn in
    session/terminal.ritz, one interactive shell per pane."""
    boot = (PROJECTS / "prism" / "src" / "boot.ritz").read_text()
    terminal = (PROJECTS / "prism" / "src" / "session" / "terminal.ritz").read_text()
    workspace = (PROJECTS / "prism" / "src" / "session" / "workspace.ritz").read_text()
    assert 'const RZSH: StrView = "/bin/rzsh"' in terminal, terminal
    assert "shell_start" in terminal and "pty_open()" in terminal, terminal
    assert "close_slave()" in terminal, terminal
    assert '"-c"' not in boot, "the session's shell is interactive, not rzsh -c"
    assert "term_enter_raw" in boot, "the console's stdin is raw"
    assert "wait_readable" in boot, "the pty master is polled, not blocked on"
    assert "fb_epoch" in boot, "a client that maps the frame owns it"
    assert "SHELL_EXIT_NOTICE" in workspace, "a shell that exits is replaced"


@pytest.mark.unit
def test_boot_script_requires_echo_before_enter_and_clear():
    text = BOOT_SCRIPT.read_text()
    assert "ECHO before Enter" in text, text
    assert "CLEAR" in text, text


@pytest.mark.unit
def test_prism_image_stages_the_numbered_fixture():
    """The boot driver runs /test/numbered to fill the scrollback."""
    assert _image()["/test/numbered"].bin == "numbered"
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
# The vkcube guest surface in the boot driver
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_boot_driver_splits_the_canvas_like_the_layout():
    """The driver's pane geometry is session/tile.ritz's: two panes and
    the gap span the canvas, either way."""
    ps = _prism_session()
    w, h = 1600, 900
    left = ps.pane_rect("columns", 0, w, h)
    right = ps.pane_rect("columns", 1, w, h)
    assert left[0] + left[2] + ps.GAP == right[0]
    assert right[0] + right[2] == w - left[0]
    top = ps.pane_rect("rows", 0, w, h)
    bottom = ps.pane_rect("rows", 1, w, h)
    assert top[1] + top[3] + ps.GAP == bottom[1]
    assert bottom[1] + bottom[3] == h - top[1]
    # The content rect is the pane inset by the tile's padding.
    x, y, cw, ch = ps.content_rect(right)
    assert (x, y) == (right[0] + ps.PAD, right[1] + ps.PAD)
    assert (cw, ch) == (right[2] - 2 * ps.PAD, right[3] - 2 * ps.PAD)


@pytest.mark.unit
def test_boot_driver_reads_the_cube_by_its_face_colours():
    """A synthetic frame: the cube's flat face colours are found inside its
    pane, and a colour outside is not the cube."""
    ps = _prism_session()
    w, h = 20, 10
    pixels = bytearray((0x1E, 0x1F, 0x22)) * (w * h)
    for y in range(3, 7):
        for x in range(12, 17):
            i = (y * w + x) * 3
            pixels[i:i + 3] = b"\xFF\x00\x00"      # the red face
    rgb = bytes(pixels)
    pane = (10, 0, 10, h)
    bounds = ps.cube_bounds(rgb, w, pane)
    # CUBE_STEP is 2, so the box is the sampled face pixels.
    assert bounds == (12, 4, 17, 7, 6), bounds
    assert ps.cube_inside(bounds, pane)
    # A face colour outside the scanned pane is not seen.
    assert ps.cube_bounds(rgb, w, (0, 0, 10, h)) is None


@pytest.mark.unit
def test_vkcube_request_is_the_same_bytes_in_rzsh_and_the_session():
    """rzsh asks the session for the guest tile with a private OSC; both
    sides spell the same request, so the trigger cannot drift (AGAST #5465)."""
    rzsh = (PROJECTS / "rzsh" / "src" / "common.ritz").read_text()
    osc = (PROJECTS / "prism" / "src" / "session" / "guest_osc.ritz").read_text()
    assert r'"\e]5465;vkcube\x07"' in rzsh, "rzsh writes the request"
    assert r'OSC_PREFIX: StrView = "\e]5465;"' in osc, "the session keys on the prefix"
    assert 'VKCUBE: StrView = "vkcube"' in osc, "the session knows the name"


# --------------------------------------------------------------------------
# The M3 chord gate: every ALT chord, read back from the screen (#5571)
# --------------------------------------------------------------------------


def _chord_frame(width: int, height: int, cols: int, rows: int) -> bytes:
    """A canvas with `cols` x `rows` tile rectangles, as the WM lays them
    out: the tile's background inside the margin, canvas in every gap."""
    ps = _prism_session()
    rgb = bytearray(bytes(ps.CANVAS) * (width * height))
    margin = min(ps.MARGIN, min(width, height) // 4)
    area_w = width - 2 * margin
    area_h = height - 2 * margin
    gap = ps.GAP

    def cuts(total: int, n: int) -> list[tuple[int, int]]:
        if n <= 0:
            return []
        usable = max(total - gap * (n - 1), n)
        base = usable // n
        extra = usable - base * n
        out = []
        start = 0
        for k in range(n):
            size = base + (1 if k < extra else 0)
            out.append((start, size))
            start += size + gap
        return out

    for sy, sh in cuts(area_h, rows):
        for sx, sw in cuts(area_w, cols):
            row = bytes(ps.TILE_BG) * sw
            for y in range(margin + sy, margin + sy + sh):
                i = (y * width + margin + sx) * 3
                rgb[i:i + sw * 3] = row
    return bytes(rgb)


@pytest.mark.unit
def test_chord_gate_sends_the_table_chords_through_the_input_device():
    """AGAST #5571: the gate drives the M3 table's chords as QEMU key
    chords, and opens four panes so every layout has a distinct picture."""
    ps = _prism_session()
    assert ps.ALT_ENTER == "alt-ret"
    assert ps.ALT_SPACE == "alt-spc"
    assert ps.ALT_TAB == "alt-tab"
    assert ps.ALT_SHIFT_TAB == "alt-shift-tab"
    assert ps.ALT_DESKTOP_1 == "alt-1"
    assert ps.ALT_DESKTOP_10 == "alt-0"
    assert ps.CHORD_PANES == 4


@pytest.mark.unit
def test_chord_gate_reads_the_tile_grid_from_the_screen():
    """The layout is read from the canvas gaps: the tile runs just inside
    the top and left margins are the columns and rows."""
    ps = _prism_session()
    w, h = 400, 200
    assert ps.layout_shape(w, h, _chord_frame(w, h, 4, 1)) == (4, 1)
    assert ps.layout_shape(w, h, _chord_frame(w, h, 1, 4)) == (1, 4)
    assert ps.layout_shape(w, h, _chord_frame(w, h, 2, 2)) == (2, 2)
    assert ps.layout_shape(w, h, _chord_frame(w, h, 1, 1)) == (1, 1)
    empty = bytes(ps.CANVAS) * (w * h)
    assert ps.layout_shape(w, h, empty) == (0, 0), "an empty workspace is not a pane"


@pytest.mark.unit
def test_chord_gate_reads_the_focused_pane_from_its_accent_rim():
    """Alt+Tab is proven by the accent rim moving and coming back."""
    ps = _prism_session()
    w, h = 400, 200
    margin = min(ps.MARGIN, min(w, h) // 4)
    rgb = bytearray(_chord_frame(w, h, 4, 1))
    assert ps.focus_span(w, h, bytes(rgb)) is None, "no accent rim, no focus"
    for x in range(margin + 120, margin + 180):
        i = (margin * w + x) * 3
        rgb[i:i + 3] = bytes(ps.ACCENT)
    assert ps.focus_span(w, h, bytes(rgb)) == (margin + 120, margin + 179)


@pytest.mark.unit
def test_chord_gate_sees_terminal_ink_but_not_an_empty_desktop():
    """A desktop with a pane carries the terminal's ink (its cursor is a
    solid block); an empty workspace does not."""
    ps = _prism_session()
    w, h = 400, 200
    empty = _chord_frame(w, h, 0, 0)
    assert not ps.has_ink(w, h, empty)
    rgb = bytearray(_chord_frame(w, h, 4, 1))
    i = (h // 2 * w + w // 2) * 3
    rgb[i:i + 3] = bytes(ps.INK)
    assert ps.has_ink(w, h, bytes(rgb))


class _RecordingQmp:
    """A QMP stand-in: records each call and answers success."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def call(self, cmd: str, **args) -> dict:
        self.calls.append((cmd, args))
        return {"return": {}}


@pytest.mark.unit
def test_chord_gate_holds_a_chord_then_repeats_it_before_release():
    """A held chord: press down, repeat the last key while still down,
    release. The gate sends exactly that through QMP, so the guest sees a
    repeat of a held grab."""
    ps = _prism_session()
    qmp = _RecordingQmp()
    ps.send_chord_events(qmp, ps.chord_press_events(ps.ALT_SPACE))
    ps.send_chord_events(qmp, ps.chord_repeat_events(ps.ALT_SPACE))
    ps.send_chord_events(qmp, ps.chord_release_events(ps.ALT_SPACE))
    assert [c[0] for c in qmp.calls] == ["input-send-event"] * 3
    press = qmp.calls[0][1]["events"]
    assert [e["data"]["key"]["data"] for e in press] == ["alt", "spc"]
    assert all(e["data"]["down"] for e in press)
    repeat = qmp.calls[1][1]["events"]
    assert len(repeat) == 1, "one repeat, of the chord's last key"
    assert repeat[0]["data"]["key"]["data"] == "spc"
    assert repeat[0]["data"]["down"]
    release = qmp.calls[2][1]["events"]
    assert [e["data"]["key"]["data"] for e in release] == ["spc", "alt"]
    assert not any(e["data"]["down"] for e in release)


@pytest.mark.unit
def test_boot_script_runs_the_chord_boot_and_reads_each_screen():
    """AGAST #5571: the QEMU gate drives the chords and fails on the
    marker each screen assertion prints, not on an exit code alone."""
    text = BOOT_SCRIPT.read_text()
    assert "--chords" in text, "the chord scenario is not driven"
    for marker in (
        "CHORD Alt+Enter opened pane 4",
        "CHORD Alt+Space -> hsplit",
        "CHORD Alt+Space -> bento",
        "CHORD Alt+Space -> full",
        "CHORD Alt+Space -> vsplit",
        "CHORD Alt+Tab focus moved",
        "CHORD Alt+Shift+Tab focus reversed",
        "CHORD Alt+0 desktop switched",
        "CHORD Alt+1 desktop restored",
        "CHORD held Alt+Space fired once",
    ):
        assert marker in text, f"the gate does not require {marker!r}"
