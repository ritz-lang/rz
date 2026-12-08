"""Application code makes no raw syscall (AGAST #6048).

A file under projects/, other than ritzlib and the archived docs, offends
when its code calls syscall0..syscall6 or __syscall0..__syscall6, or names
a `const SYS_*` declared in ritzlib/sys.ritz. Comments and string literals
do not count. Kernel names that ritzlib does not declare (SYS_LOCAL,
SYS_PAGE_BYTES, and the rest) are not raw syscall numbers.

The allowlist is today's offenders, as repo-relative paths. A new file
fails by that path. An allowlist entry whose file no longer offends fails
too, so the list only shrinks, by deleting the site and the name together.
"""

import re
from pathlib import Path

import pytest

from case_table import assert_rows

REPO = Path(__file__).resolve().parents[3]
SYS = REPO / "projects" / "ritz" / "ritzlib" / "sys.ritz"
RITZLIB = REPO / "projects" / "ritz" / "ritzlib"
ARCHIVE = REPO / "projects" / "ritz" / "docs" / "archive"

CONST_SYS = re.compile(r"^(?:pub\s+)?const\s+(SYS_[A-Za-z0-9_]+)\s*:")
CALL = re.compile(r"\b(?:__)?syscall[0-6]\b")

# Today's offenders. Adding a path fails the check. Removing one, once the
# file no longer offends, is how the list shrinks.
ALLOWLIST = (
    "projects/cryptosec/lib/random.ritz",
    "projects/dns/harland/src/confine.ritz",
    "projects/dns/harland/src/sys_mount.ritz",
    "projects/harland/libnet/src/records.ritz",
    "projects/harland/libnet/src/resolver_channel.ritz",
    "projects/harland/libnet/src/session.ritz",
    "projects/harland/system/src/netd.ritz",
    "projects/harland/tier1/src/cap_child.ritz",
    "projects/harland/tier1/src/cap_display_child.ritz",
    "projects/harland/tier1/src/cap_fs_child.ritz",
    "projects/harland/tier1/src/cap_input_child.ritz",
    "projects/harland/tier1/src/cap_ipc_child.ritz",
    "projects/harland/tier1/src/drv_refuse_test.ritz",
    "projects/harland/tier1/src/minimal_syscall.ritz",
    "projects/harland/tier1/src/readdir64_child.ritz",
    "projects/harland/tier1/src/spawn_caps_child.ritz",
    "projects/harland/tier1/src/tool_io.ritz",
    "projects/mausoleum/test/test_client.ritz",
    "projects/mausoleum/test/test_encrypted_channel.ritz",
    "projects/mausoleum/test/test_integration.ritz",
    "projects/mausoleum/test/test_multi_collection.ritz",
    "projects/mausoleum/test/test_server_async.ritz",
    "projects/nexus/test/support/live_db.ritz",
    "projects/panic-panda/src/harland.ritz",
    "projects/prism/src/backend/harland_fb.ritz",
    "projects/prism/src/demo.ritz",
    "projects/prism/src/hello_gfx.ritz",
    "projects/prism/src/session/panda_map.ritz",
    "projects/ritz/examples/tier4_applications/35_nohup/src/main.ritz",
    "projects/ritz/examples/tier5_async/51_loadtest/src/main.ritz",
    "projects/ritz/ritz0/test/test_level11.ritz",
    "projects/ritz/ritz0/test/test_level14.ritz",
    "projects/ritz/ritz0/test/test_level6.ritz",
    "projects/ritzunit/src/fuzz_isolation.ritz",
    "projects/ritzunit/src/reporter.ritz",
    "projects/ritzunit/src/runner.ritz",
    "projects/ssh/src/agent_socket.ritz",
    "projects/ssh/test/test_agent.ritz",
    "projects/zeus/lib/daemon.ritz",
    "projects/zeus/lib/futex.ritz",
    "projects/zeus/lib/limits.ritz",
    "projects/zeus/lib/main_helpers.ritz",
    "projects/zeus/lib/shm.ritz",
    "projects/zeus/lib/valet.ritz",
    "projects/zeus/lib/zeus_client.ritz",
    "projects/zeus/src/main.ritz",
)

pytestmark = pytest.mark.unit


def strip_code(src: str) -> str:
    """Source with `"` and `c"` strings, and `#` comments, removed."""
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c == '"':
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == '"' or src[i] == "\n":
                    i += 1
                    break
                i += 1
            continue
        if c == "#":
            while i < n and src[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def sys_const_names(src: str) -> set[str]:
    """Every `const SYS_*` name declared in `src`."""
    names = set()
    for line in strip_code(src).splitlines():
        m = CONST_SYS.match(line.strip())
        if m:
            names.add(m.group(1))
    return names


def name_pattern(names: set[str]) -> re.Pattern[str]:
    """One matcher for every raw `SYS_*` name in `names`."""
    if not names:
        return re.compile(r"(?!)")
    body = "|".join(re.escape(name) for name in sorted(names))
    return re.compile(r"\b(?:%s)\b" % body)


def offends(src: str, names: set[str]) -> bool:
    """True when `src`'s code calls syscallN or names one of `names`."""
    return offends_code(strip_code(src), name_pattern(names))


def offends_code(code: str, names: re.Pattern[str]) -> bool:
    return CALL.search(code) is not None or names.search(code) is not None


def offending_paths(root: Path, names: set[str]) -> set[str]:
    """Repo-relative paths under `root` whose code offends."""
    pattern = name_pattern(names)
    found = set()
    for path in root.rglob("*.ritz"):
        if RITZLIB in path.parents or ARCHIVE in path.parents:
            continue
        if offends_code(strip_code(path.read_text(encoding="utf-8")), pattern):
            found.add(path.relative_to(REPO).as_posix())
    return found


def test_application_code_names_no_new_raw_syscall():
    names = {"SYS_READ", "SYS_EXIT"}

    def row(src, want):
        assert offends(src, names) is want

    assert_rows(row, [
        ("syscall0", ("fn f()\n    syscall0(1)\n", True)),
        ("syscall6", ("fn f()\n    syscall6(1, 2, 3, 4, 5, 6, 7)\n", True)),
        ("__syscall6", ("fn f()\n    __syscall6(1, 2, 3, 4, 5, 6, 7)\n", True)),
        ("SYS_READ", ("let n: i64 = SYS_READ\n", True)),
        ("SYS_EXIT", ("let n: i64 = SYS_EXIT\n", True)),
        ("comment", ("# syscall0(SYS_READ)\n", False)),
        ("trailing-comment", ("let n = 1  # syscall6(SYS_EXIT)\n", False)),
        ("string", ('let s = "syscall0 SYS_READ"\n', False)),
        ("c-string", ('let s = c"syscall1"\n', False)),
        ("SYS_LOCAL", ("const SYS_LOCAL: i64 = 1\n", False)),
        ("SYS_PAGE_BYTES", ("let n: i64 = SYS_PAGE_BYTES\n", False)),
        ("syscall_table", ("fn syscall_table() -> i64\n    0\n", False)),
    ])
    declared = sys_const_names(SYS.read_text(encoding="utf-8"))
    assert len(declared) > 100, "ritzlib/sys.ritz lost its SYS_* table"
    found = offending_paths(REPO / "projects", declared)
    extra = sorted(found - set(ALLOWLIST))
    stale = sorted(set(ALLOWLIST) - found)
    parts = []
    if extra:
        parts.append("new raw syscall outside the allowlist: " + ", ".join(extra))
    if stale:
        parts.append("allowlist names a file that no longer offends: " + ", ".join(stale))
    assert not parts, "; ".join(parts)
