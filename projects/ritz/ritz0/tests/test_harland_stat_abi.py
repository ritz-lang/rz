"""Harland's stat record is ritzlib.harland.abi Stat.

Linux keeps the 144-byte `struct stat` in ritzlib/sys.ritz. Harland's record
is kind, permission bits, size, dataset, ino, one modified time and the count
of the file's names, declared in
ritzlib/harland/abi.ritz and repeated in sys.ritz so `import ritzlib.sys`
still names Stat. The kernel imports the abi record and does not declare a
second Stat. These tests lock the fields: a rename, a retype or a reorder
on either side breaks the ABI, because the kernel writes the record through
a user pointer.

The behaviour (kind, size and mtime through a real boot) is tier1's
stat_test, which tools/test_tier1_boot.sh requires on /tmp and /var.

statfs's record stays Linux's fifteen i64s: kernel/src/fs/syscall.ritz
`Statfs`, which ritzlib.fs reads by index.
"""

import re
from pathlib import Path

RITZ_ROOT = Path(__file__).resolve().parents[2]
SYS = RITZ_ROOT / "ritzlib" / "sys.ritz"
ABI_STAT = RITZ_ROOT / "ritzlib" / "harland" / "stat.ritz"
FD = RITZ_ROOT / "ritzlib" / "fd.ritz"
FS = RITZ_ROOT / "ritzlib" / "fs.ritz"
KERNEL_STAT = RITZ_ROOT.parent / "harland" / "kernel" / "src" / "fs" / "stat.ritz"
KERNEL_SYSCALL = RITZ_ROOT.parent / "harland" / "kernel" / "src" / "fs" / "syscall.ritz"

HARLAND_STAT = [
    ("kind", "FileKind"),
    ("perm", "u32"),
    ("size", "u64"),
    ("dataset", "u64"),
    ("ino", "u64"),
    ("modified", "Timespec"),
    ("links", "u64"),
]

STATFS_FIELDS = [
    "fs_type", "block_size", "blocks", "free", "available", "files",
    "files_free", "fsid", "namelen", "fragment_size", "flags",
    "spare0", "spare1", "spare2", "spare3",
]

SIZES = {"i64": 8, "i32": 4}


def struct_fields(path: Path, name: str = "Stat", target: str | None = None) -> list[tuple[str, str]]:
    """`(field, type)` of `struct <name>` in `path`, in declaration order.

    `target` selects the struct whose preceding attribute is
    `[[target_os = "<target>"]]`.
    """
    lines = path.read_text().splitlines()
    for i, line in enumerate(lines):
        if not re.match(rf"(pub )?struct {name}\s*$", line):
            continue
        if target is not None:
            j = i - 1
            while j >= 0 and (not lines[j].strip() or lines[j].lstrip().startswith("#")):
                j -= 1
            attr = lines[j] if j >= 0 else ""
            if f'target_os = "{target}"' not in attr:
                continue
        fields = []
        for body in lines[i + 1:]:
            m = re.match(r"    (\w+): (\w+)", body)
            if not m:
                break
            fields.append((m.group(1), m.group(2)))
        return fields
    raise AssertionError(f"no struct {name} target={target} in {path}")


def preceding_attr(path: Path, decl: str) -> str:
    """The line before the one starting with `decl` (its attribute, if any)."""
    lines = path.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(decl):
            return lines[i - 1]
    raise AssertionError(f"no `{decl}` in {path}")


def test_linux_stat_is_144_bytes():
    """Linux keeps x86-64's struct stat, 144 bytes, and only on Linux."""
    fields = struct_fields(SYS, target="linux")
    assert [name for name, _ in fields][:4] == ["st_dev", "st_ino", "st_nlink", "st_mode"]
    offset = 0
    for name, ty in fields:
        size = SIZES[ty]
        assert offset % size == 0, f"{name} at {offset} is misaligned"
        offset += size
    assert offset == 144
    assert 'target_os = "linux"' in preceding_attr(SYS, "struct Stat")


def test_harland_stat_matches_abi():
    """sys.ritz's Harland Stat and ritzlib.harland.stat are the same fields."""
    assert struct_fields(SYS, target="harland") == HARLAND_STAT
    assert struct_fields(ABI_STAT) == HARLAND_STAT


def test_kernel_does_not_declare_stat():
    """The kernel imports the record. It does not keep a second Stat."""
    text = KERNEL_STAT.read_text()
    assert not re.search(r"^(?:pub )?struct Stat\s*$", text, re.M)
    assert "pub import ritzlib.harland.stat { Stat }" in text


def test_mirror_diff_sees_a_drifted_field(tmp_path):
    """The diff is not vacuous: a retyped field no longer matches sys."""
    drifted = tmp_path / "stat.ritz"
    drifted.write_text(ABI_STAT.read_text().replace("    size: u64", "    size: u32", 1))
    assert struct_fields(drifted) != struct_fields(SYS, target="harland")


def test_stat_and_fd_stat_are_portable():
    """fs `stat` and `Fd.stat`'s fstat still have a Harland path."""
    assert "target_os" not in preceding_attr(FS, "pub fn stat(")
    assert re.search(r'\[\[target_os = "harland"\]\]\nfn fd_fstat\(', FD.read_text())
    assert re.search(r'\[\[target_os = "harland"\]\]\nfn fs_stat_impl\(', FS.read_text())


def test_kernel_statfs_is_linux_struct_statfs():
    """Fifteen i64s in Linux x86-64's order; ritzlib.fs reads them by index."""
    fields = struct_fields(KERNEL_SYSCALL, "Statfs")
    assert [name for name, _ in fields] == STATFS_FIELDS
    assert all(ty == "i64" for _, ty in fields)


def test_statfs_mirror_diff_sees_a_drifted_field(tmp_path):
    """The list is not vacuous: a reordered field shows."""
    drifted = tmp_path / "syscall.ritz"
    drifted.write_text(
        KERNEL_SYSCALL.read_text().replace(
            "    blocks: i64\n    free: i64", "    free: i64\n    blocks: i64"
        )
    )
    assert [n for n, _ in struct_fields(drifted, "Statfs")] != STATFS_FIELDS
