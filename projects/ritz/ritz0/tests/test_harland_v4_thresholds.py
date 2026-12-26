"""Harland kernel functions brought under the LARB v4 thresholds (AGAST #3457).

LARB review/5 (projects/larb/review/5/harland.md § F2) found seven kernel
functions over the v4 thresholds (cyclomatic complexity > 30 or nesting
depth >= 6) with no justification: keycode_to_ascii (CC 36),
dhcp_handle_packet (CC 33), elf_load and vmm_reserve_page_tables (depth 7),
kalloc, vmm_free_user_pages and vfs_find_fs (depth 6).

Six were split without changing behaviour:
  - keycode_to_ascii is a lookup in two [58]u8 tables (plain / shifted).
    The old letter loop returned 'a' + (position in QWERTY order), so KEY_Q
    gave 'a' and KEY_W 'b'; the tables give the key's own letter. Nothing
    calls keycode_to_ascii (the keyboard path hands raw events to
    userspace), so no input path changes.
  - elf_load maps each PT_LOAD segment with elf_load_segment / elf_load_page.
  - the vmm walks use one helper per page-table level; kalloc moves the
    split/unlink of the chosen block into heap_take_block; vfs_find_fs asks
    vfs_mount_is_prefix.

The seventh is gone. The kernel's DHCP client is netstack's
(projects/harland/netstack/src/dhcp.ritz, tested by its test_dhcp.ritz), and
the IPv4 host around it is net/host.ritz and net/stack.ritz
(projects/harland/test/test_net_host.ritz, test_harland_icmp_responder.py):
every function of those two is measured here in its place.

test_split_functions_under_v4_thresholds measures the six with the LARB
ritz-metrics script (no compile). The behaviour row compiles the real
keycode_to_ascii into a host program; exit codes name the failed claim.
elf_load, the vmm walks and kalloc run on every boot
(every spawn loads an ELF and frees its page tables, mmap_isolation checks the
PML4[1+] tables), so tools/test_tier1_boot.sh is their behaviour check;
vfs_find_fs runs in test_harland_fd_tables.py.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
PROJECTS = RITZ_ROOT.parent
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"
METRICS = PROJECTS / "larb" / "tools" / "ritz-metrics" / "ritz_metrics.py"

# LARB v4 thresholds: a function over either needs a finding or a justification.
MAX_CC = 30
MAX_DEPTH = 5  # depth >= 6 is over

SPLIT = {
    "keycode_to_ascii": "drivers/virtio/input.ritz",
    "elf_load": "loader/elf.ritz",
    "vmm_reserve_page_tables": "mm/vmm.ritz",
    "vmm_free_user_pages": "mm/vmm.ritz",
    "kalloc": "mm/heap.ritz",
    "vfs_find_fs": "fs/vfs.ritz",
}


def _load_metrics():
    spec = importlib.util.spec_from_file_location("ritz_metrics_3457", METRICS)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # its @dataclass looks its module up
    spec.loader.exec_module(mod)
    return mod


def test_split_functions_under_v4_thresholds():
    metrics = _load_metrics()
    over = []
    for name, rel in SPLIT.items():
        path = KERNEL_SRC / rel
        lines = path.read_text().splitlines()
        fns = [f for f in metrics.extract_functions(path, lines, "ritz") if f.name == name]
        assert len(fns) == 1, f"{rel}: expected one fn {name}, found {len(fns)}"
        f = fns[0]
        if f.complexity > MAX_CC or f.max_depth > MAX_DEPTH:
            over.append(f"{name} ({rel}:{f.line}) CC {f.complexity} depth {f.max_depth}")
    assert not over, "over the v4 thresholds (CC > 30 or depth >= 6):\n" + "\n".join(over)


def test_the_network_host_is_under_v4_thresholds():
    metrics = _load_metrics()
    over = []
    for rel in ("net/host.ritz", "net/stack.ritz"):
        path = KERNEL_SRC / rel
        fns = metrics.extract_functions(path, path.read_text().splitlines(), "ritz")
        assert fns, f"{rel}: no functions found"
        over += [f"{f.name} ({rel}:{f.line}) CC {f.complexity} depth {f.max_depth}"
                 for f in fns if f.complexity > MAX_CC or f.max_depth > MAX_DEPTH]
    assert not over, "over the v4 thresholds (CC > 30 or depth >= 6):\n" + "\n".join(over)


# --- host programs -------------------------------------------------------------


def _compile(tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    proc = run_ritz0([str(path), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _run(tmp_path, main_src, tree_sources):
    """Compile each module of the tree (own object) and main_src, link, run."""
    tree = tmp_path / "tree"
    objs = []
    for rel, text in tree_sources.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
        objs.append(str(_compile(tmp_path, tree / rel, rel[:-5].replace("/", "_"), ("--no-runtime",))))
    (tmp_path / "t.ritz").write_text(main_src)
    objs.insert(0, str(_compile(tmp_path, tmp_path / "t.ritz", "t")))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe), "-nostdlib", "-no-pie"],
                          capture_output=True, text=True)
    assert link.returncode == 0, f"link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# --- keycode_to_ascii ----------------------------------------------------------

# Linux evdev key codes -> (plain, shifted), US QWERTY. Written out by key, not
# derived from the kernel's tables, so a mistyped table entry shows up here.
US_QWERTY = {
    1: ("\x1b", "\x1b"),  # ESC
    **{2 + i: (d, s) for i, (d, s) in enumerate(zip("1234567890", "!@#$%^&*()"))},
    12: ("-", "_"), 13: ("=", "+"), 14: ("\b", "\b"), 15: ("\t", "\t"),
    **{16 + i: (c, c.upper()) for i, c in enumerate("qwertyuiop")},
    26: ("[", "{"), 27: ("]", "}"), 28: ("\n", "\n"),
    **{30 + i: (c, c.upper()) for i, c in enumerate("asdfghjkl")},
    39: (";", ":"), 40: ("'", '"'), 41: ("`", "~"), 43: ("\\", "|"),
    **{44 + i: (c, c.upper()) for i, c in enumerate("zxcvbnm")},
    51: (",", "<"), 52: (".", ">"), 53: ("/", "?"), 57: (" ", " "),
}
KEYCODES = 127  # 0..126: every code a [N]u8 table could be indexed by, and past it


def _keycode_source():
    """The real keycode_to_ascii (and the file's consts), cut out of input.ritz.

    The rest of input.ritz is the virtio driver (PCI, virtqueues, heap), none
    of which keycode_to_ascii uses.
    """
    lines = (KERNEL_SRC / "drivers" / "virtio" / "input.ritz").read_text().splitlines()
    consts = [ln for ln in lines if ln.startswith(("pub const ", "const "))]
    start = next(i for i, ln in enumerate(lines) if ln.startswith("pub fn keycode_to_ascii("))
    end = start + 1
    while end < len(lines) and (not lines[end] or lines[end][0] in " #"):
        end += 1
    return "\n".join(consts + [""] + lines[start:end]) + "\n"


@pytest.mark.integration
def test_keycode_to_ascii_is_us_qwerty(tmp_path):
    plain = [ord(US_QWERTY.get(c, ("\0", "\0"))[0]) for c in range(KEYCODES)]
    shifted = [ord(US_QWERTY.get(c, ("\0", "\0"))[1]) for c in range(KEYCODES)]
    # Exit 1+code: wrong plain char for code; 128+code: wrong shifted char.
    main = f"""\
import keymap {{ keycode_to_ascii }}

fn main() -> i32
    let plain: [{KEYCODES}]u8 = [{", ".join(map(str, plain))}]
    let shifted: [{KEYCODES}]u8 = [{", ".join(map(str, shifted))}]
    var c: i32 = 0
    while c < {KEYCODES}
        if keycode_to_ascii(c as u16, false) != plain[c]
            return 1 + c
        if keycode_to_ascii(c as u16, true) != shifted[c]
            return 128 + c
        c = c + 1
    return 0
"""
    rc = _run(tmp_path, main, {"keymap.ritz": _keycode_source()})
    assert rc == 0, (f"key code {rc - 1}: wrong plain char" if rc < 128
                     else f"key code {rc - 128}: wrong shifted char")
