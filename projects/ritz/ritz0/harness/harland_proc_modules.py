"""What the harnesses of Harland's process code share.

proc/table.ritz imports its contexts, pids and locks, which import more; a
harness that copies modules into a tree, or compiles them one by one, asks
proc_modules() for the whole set instead of keeping a list of its own.
"""

import re
from pathlib import Path

RITZ_ROOT = Path(__file__).resolve().parents[2]
HARLAND = RITZ_ROOT.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"

# The harland packages the kernel imports by name.
PACKAGES = ("boot_abi", "driver_abi")

# The ritzlib modules whose functions the table calls out of line: the rest
# of what it imports is generic, and compiled where it is used.
RITZLIB = ("ritzlib.memory", "ritzlib.str")

# A test's exit: both halves at once, since a host program has no kernel
# stack to leave. As harland/test/support/proc_exit.ritz's.
EXIT_CURRENT = """
fn exit_current(code: i64) -> i32
    let slot: i32 = proc_current_slot()
    let begun: i32 = proc_exit_begin(code)
    if begun == 0
        proc_exit_finish(slot)
    begun
"""


def module_path(mod):
    """The source of dotted module `mod`: ritzlib's, a package's (PACKAGES)
    or the kernel's."""
    rel = mod.replace(".", "/") + ".ritz"
    if mod.startswith("ritzlib."):
        return RITZ_ROOT / rel
    package, _, inner = rel.partition("/")
    if package in PACKAGES:
        return HARLAND / package / "src" / inner
    return KERNEL_SRC / rel


def proc_modules(*roots):
    """proc.table and `roots`, every module they import, directly or not, and
    RITZLIB: dotted names, each once."""
    found = []
    todo = ["proc.table", *roots]
    while todo:
        mod = todo.pop()
        if mod in found:
            continue
        found.append(mod)
        imports = re.findall(r"^(?:pub )?import ([\w.]+)", module_path(mod).read_text(), re.M)
        todo += [m for m in imports if not m.startswith("ritzlib.")]
    return [*found, *RITZLIB]


def copy_modules(tree, modules):
    """Copy `modules` into `tree`, where a host program's imports find them.
    Yields each one's object name and source; ritzlib's stay where they are."""
    for mod in modules:
        src = module_path(mod)
        if not mod.startswith("ritzlib."):
            dst = tree / (mod.replace(".", "/") + ".ritz")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(src.read_text())
            src = dst
        yield mod.replace(".", "_"), src


def bsp_exit():
    """process.ritz's exit_process for a process with rows the BSP keeps, as
    one text without comments: exit_bsp_rows' body in place of its call."""
    text = (KERNEL_SRC / "syscall" / "runtime" / "process.ritz").read_text()
    code = "\n".join(line.split("#", 1)[0].rstrip() for line in text.splitlines())
    call = "exit_bsp_rows(me, pml4, code)\n"
    whole, rows = (re.search(rf"^fn {name}\(.*\n((?:[ \t]+.*\n|\n)+)", code, re.M).group(1)
                   for name in ("exit_process", "exit_bsp_rows"))
    assert whole.count(call) == 1, whole
    return whole.replace(call, rows)
