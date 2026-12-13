#!/usr/bin/env python3
"""The boot splash's host tools: indium's build-time scaler and harland's
screendump check.

projects/indium/tools/splash_art.py writes the splash the UEFI loader paints,
one pre-decoded `.xrgb` per size in harland boot_abi/src/splash.ritz's
SPLASH_FILES; projects/harland/tools/splash_screen.py repeats the loader's
choice and placement to say what the screen must show, for
tools/test_splash_boot.sh. These pin both against the loader's table and the
placement rule boot_abi/test/test_splash.ritz pins for the loader itself.

Run with:
    python3 -m pytest projects/ritz/tools/test_splash_tools.py -q
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
SPLASH_SCRIPT = "projects/harland/tools/test_splash_boot.sh"
FBCON_SCRIPT = "projects/harland/tools/test_fbcon_boot.sh"
sys.path.insert(0, str(REPO / "projects" / "harland" / "tools"))
sys.path.insert(0, str(REPO / "projects" / "indium" / "tools"))

import splash_art  # noqa: E402
import splash_screen  # noqa: E402
from prism_art import Picture  # noqa: E402


def table_and_file_format_are_the_loaders(tmp_path, monkeypatch):
    files = splash_screen.splash_files()
    heights = [h for h, _ in files]
    assert heights == sorted(heights, reverse=True) and len(set(heights)) == len(heights), "tallest first"
    assert all(name == f"splash-{h}.xrgb" for h, name in files), "named by height"
    assert splash_screen.letterbox() == (0, 0, 0), "a black letterbox"
    art = splash_screen.Art(2, 1, bytes((0x11, 0x22, 0x33, 0x44, 0x55, 0x66)))
    data = splash_screen.xrgb_bytes(art)
    assert data[:12] == b"XRGB" + (2).to_bytes(4, "little") + (1).to_bytes(4, "little"), "header"
    assert data[12:16] == (0x00112233).to_bytes(4, "little"), "a little-endian 0x00RRGGBB word"
    assert splash_screen.read_xrgb(data) == art, "round trip"
    with pytest.raises(ValueError):
        splash_screen.read_xrgb(data[:-1])


def scaler_averages_areas_at_each_size(tmp_path, monkeypatch):
    for src, dst in [(4, 2), (3, 2), (1254, 1080), (1254, 480), (7, 7)]:
        taps = splash_art.box_taps(src, dst)
        assert len(taps) == dst, (src, dst)
        assert all(sum(w for _, w in tap) == splash_art.WEIGHT_ONE for tap in taps), (src, dst)
        assert taps[0][0][0] == 0 and taps[-1][-1][0] == src - 1, (src, dst)
    assert splash_art.box_taps(4, 2) == [[(0, 32768), (1, 32768)], [(2, 32768), (3, 32768)]]
    with pytest.raises(ValueError):
        splash_art.box_taps(2, 3)
    flat = Picture(5, 3, bytes((10, 200, 33)) * 15)
    assert splash_art.scale(flat, 2, 1).rgb == bytes((10, 200, 33)) * 2, "flat stays flat"
    stripes = Picture(4, 1, bytes((0, 0, 0, 255, 255, 255)) * 2)
    assert splash_art.scale(stripes, 2, 1).rgb == bytes((128, 128, 128)) * 2, "black and white average"
    assert splash_art.scaled_width(1254, 1254, 1080) == 1080, "square"
    assert splash_art.scaled_width(1600, 900, 480) == 853, "16:9, rounded"
    assert splash_art.scaled_width(1, 1000, 1) == 1, "at least one pixel"
    art = Picture(12, 8, bytes(i % 256 for i in range(12 * 8 * 3)))
    monkeypatch.setattr(splash_art.prism_art, "load_picture", lambda _: art)
    monkeypatch.setattr(splash_art, "splash_files", lambda: [(8, "a.xrgb"), (4, "b.xrgb")])
    paths = splash_art.write_sizes(Path("unused.png"), tmp_path)
    assert [p.name for p in paths] == ["a.xrgb", "b.xrgb"], "one file per size"
    big = splash_screen.read_xrgb((tmp_path / "a.xrgb").read_bytes())
    small = splash_screen.read_xrgb((tmp_path / "b.xrgb").read_bytes())
    assert (big.width, big.height, big.rgb) == (12, 8, art.rgb), "full size is the art"
    assert (small.width, small.height) == (6, 4), "half size keeps the aspect"


def screen_check_chooses_and_places_as_the_loader(tmp_path, monkeypatch):
    monkeypatch.setattr(splash_screen, "splash_files", lambda: [(6, "a.xrgb"), (4, "b.xrgb"), (2, "c.xrgb")])
    for h, name in [(6, "a.xrgb"), (4, "b.xrgb"), (2, "c.xrgb")]:
        (tmp_path / name).write_bytes(splash_screen.xrgb_bytes(splash_screen.pattern(h)))
    assert splash_screen.choose(tmp_path, 8, 6).height == 6, "the tallest that fits"
    assert splash_screen.choose(tmp_path, 8, 5).height == 4, "too tall"
    assert splash_screen.choose(tmp_path, 5, 8).height == 4, "too wide: a portrait screen"
    assert splash_screen.choose(tmp_path, 1, 1) is None, "none fits"
    (tmp_path / "b.xrgb").unlink()
    assert splash_screen.choose(tmp_path, 8, 5).height == 2, "a missing size is skipped"
    # As boot_abi/test/test_splash.ritz: (5 - 2) / 2 = 1, (3 - 2) / 2 = 0.
    screen = splash_screen.expected_screen(splash_screen.Art(2, 2, bytes(range(1, 13))), 5, 3)
    px = lambda x, y: screen[(y * 5 + x) * 3 : (y * 5 + x) * 3 + 3]  # noqa: E731
    assert px(1, 0) == bytes((1, 2, 3)) and px(2, 1) == bytes((10, 11, 12)), "centred"
    assert px(0, 0) == bytes(3) and px(3, 0) == bytes(3) and px(1, 2) == bytes(3), "letterboxed"
    p6, p4 = splash_screen.pattern(6), splash_screen.pattern(4)
    assert p6.rgb[:3] != p6.rgb[3:6] and p6.rgb[:3] != p6.rgb[18:21], "pixels differ"
    assert p6.rgb[:3] != p4.rgb[:3], "sizes differ"


HOST_TOOL_CHECKS = [
    table_and_file_format_are_the_loaders,
    scaler_averages_areas_at_each_size,
    screen_check_chooses_and_places_as_the_loader,
]


@pytest.mark.unit
def test_the_host_tools_agree_with_the_loader(tmp_path, monkeypatch):
    """Each check runs in its own directory under its own patches."""
    def check(fn):
        d = tmp_path / fn.__name__
        d.mkdir()
        with monkeypatch.context() as mp:
            fn(d, mp)

    assert_rows(check, [(fn.__name__, (fn,)) for fn in HOST_TOOL_CHECKS])


def _build_all() -> list[dict]:
    return yaml.safe_load(ci_local.WORKFLOW.read_text())["jobs"]["build-all"]["steps"]


@pytest.mark.integration
def test_the_splash_boot_gates_ci_and_its_watch_needs_qemu(tmp_path):
    steps = _build_all()
    [at] = [i for i, s in enumerate(steps) if SPLASH_SCRIPT in str(s.get("run", ""))]
    [fbcon] = [i for i, s in enumerate(steps) if FBCON_SCRIPT in str(s.get("run", ""))]
    step = steps[at]
    assert at > fbcon, "after the fbcon boot"
    assert "continue-on-error" not in step and "|| true" not in step["run"], "a real gate"
    assert step.get("timeout-minutes") and "boot-logs" in step["run"], "bounded, logs kept"
    text = (REPO / SPLASH_SCRIPT).read_text()
    assert '"quiet -- mode=shell"' in text and "panic-test" in text, "both boots"
    [pack] = re.findall(r"mkinitramfs\.py(?:\\\n|[^\n])*", text)
    assert "--init" not in pack, "the default init, its mode from the cmdline"
    rc = splash_screen.main([
        "watch", "--qmp", str(tmp_path / "q.sock"), "--shots", str(tmp_path),
        "--serial", str(tmp_path / "serial.log"), "--splash", str(tmp_path),
        "--init", "x", "--after", "y", "--timeout", "1", "--", str(tmp_path / "no-qemu"),
    ])
    assert rc == splash_screen.EXIT_SETUP, "no QEMU is a SETUP ERROR"
