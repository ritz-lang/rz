#!/usr/bin/env python3
"""Content-addressed artifact store for compiled Ritz modules (AGAST #1808).

One store, shared by every build.py process, every test_runner process and
every worktree on the machine:

    $RITZ_CACHE_DIR            (default ~/.cache/ritz/cas)
    ├── objects/<k[:2]>/<k>.ll   LLVM IR emitted for the module
    ├── objects/<k[:2]>/<k>.o    `clang -c` of that IR
    ├── objects/<m[:2]>/<m>.keymemo  a module key or import closure, valid
    │                            while its closure's files are unchanged
    │                            (build.py closure_memo_get, AGAST #1920)
    └── meta/<k[:2]>/<k>.json    what the key was built from (debugging aid)

`k` is a sha256 over everything that determines the artifact (`module_key`):

* the compiler fingerprint (`cache.compute_codegen_hash`, AGAST #5066: the
  compiler's own codegen -- ritz0's Python tree minus the build-driver
  files, or the ritz1 binary -- never the driver files, whose edits do not
  change compiled output; the codegen flags and producer are in `flags`),
* the target (OS, machine, clang version),
* the flags (clang object flags, RITZ_VERIFY_IR, ...),
* the module's identity (its path relative to the repository, so two
  worktrees agree) and the sha256 of its source bytes,
* the sorted (identity, sha256) of every module in its transitive import
  closure.

Why it exists: before this, each worktree had its own `.ritz-cache` that was
wiped wholesale whenever the compiler changed, and test_runner ignored it and
recompiled every test file's ritzlib closure from scratch, so one gate
compiled ritzlib thousands of times. A key that names *everything* the
artifact depends on needs no invalidation at all: a change produces a
different key, old entries stay valid for whoever still has the old inputs
(another worktree, a bisect), and `gc` trims by least-recent use.

Concurrency: entries are immutable once written. A writer goes through a
private temp file and `os.replace`, so a reader sees the whole file or no
file; there is no shared index file to fight over. Compiles are single-flight
(AGAST #1911): `get_or_build` holds a per-key flock on
`objects/<k[:2]>/.<k>.lock` and re-checks the store under it, so when several
processes (or threads) miss on one key together, one compiles and the others
wait and hit. Before that, a gate compiled ~40 keys twice.

Consumers (AGAST #1894): build.py compile_binary, ritz0/test_runner's
dependency objects, tools/run_regression_matrix.py's ritzlib and dependency
objects (build.cas_object), and ritz1/Makefile's ritzlib objects through
`cas.py get-or-build SRC OUT.o`. All share build.cas_module_key, so one
compile of a module serves all of them, in every worktree.

Size: `rz cache gc` (`cas.py gc`) does three passes (AGAST #4421, #6087):

* trims least-recently-used objects to $RITZ_CACHE_MAX_BYTES (default
  DEFAULT_GC_BYTES); every ci_local gate ends with that trim. `--max-bytes`
  takes a byte count or a binary suffix (`3GiB`, `4G`, `1.5MiB`).
* evicts *age-stale* sandbox working sets that the object store never owned:
  repo copies under `<cache>/<compiler>/home/**/ritz-lang/*` (and
  `<cache>/home/**/ritz-lang/*`), plus entries in `<compiler>/tmp`, in which
  nothing was written for GC_MAX_AGE_SECONDS. A recent mtime at any depth
  means a live gate's working set: the whole tree is skipped and every skip
  is logged. Biggest win first.
  That is where the space actually goes: 7.5 G of stale clones on chungus
  against 75 M of `<compiler>/tmp` (AGAST #4421).
* evicts the compilers' sig mirrors of deleted trees (AGAST #6087): a
  `<compiler>/<path>` whose `/<path>` is no longer a directory, not written
  for GC_ORPHAN_GRACE_SECONDS, never under a per-unit mount (/tmp, /run). A
  gate's teardown drops its own trees' mirrors first (`forget-tree`); this
  catches a run killed before it. Bangerang filled its disk with ~20 G of
  them while the age pass kept the whole of `ritz-lang/gate-logs`, which
  every gate touches.

Stats: `RITZ_CAS_STATS=1` prints hits/misses/bytes for the process to stderr
at exit, and apart from them ritz0's module-interface hits/misses (a miss is
a parse, not a compile; AGAST #1916). `RITZ_CAS_STATS_LOG=<file>` appends one JSON line per process with
the same counts plus the identity of every miss and every failed build;
`python3 cas.py summary <file>` aggregates a whole gate and lists any key
compiled more than once. A build that fails (`get_or_build`'s build_fn
raises) stores nothing and is counted as `failed`, not as a miss: a module
that does not compile fails on every run, and is not a cache defect.
"""

from __future__ import annotations

import atexit
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

CAS_DIR_ENV = "RITZ_CACHE_DIR"
STATS_ENV = "RITZ_CAS_STATS"
STATS_LOG_ENV = "RITZ_CAS_STATS_LOG"
MAX_BYTES_ENV = "RITZ_CACHE_MAX_BYTES"
# Bumped when the key layout changes, so old and new layouts never collide.
KEY_SCHEMA = "ritz-cas-v1"
# The default cap for `rz cache gc` and the trim every ci_local gate ends
# with. A full gate stores well under 1 GiB of objects (one
# compiler fingerprint's worth of ritzlib, ritz1 and test closures), so 4 GiB
# keeps several compiler versions -- other worktrees, a bisect -- warm.
DEFAULT_GC_BYTES = 4 * 1024 ** 3
# A sandbox repo copy or a `<compiler>/tmp` entry in which nothing was written
# for this long is stale and goes; any other may belong to a live gate and is
# left alone.
GC_MAX_AGE_SECONDS = 24 * 60 * 60
# A sig mirror whose source directory is gone is evicted once nothing was
# written in it for this long. The grace covers a tree created between gc's
# existence check and its eviction.
GC_ORPHAN_GRACE_SECONDS = 60 * 60
# Top-level directories a unit may see privately (room and gate units run
# PrivateTmp=yes): gc cannot tell a path there is gone, so their mirrors are
# left to the age pass.
PRIVATE_MOUNT_ROOTS = frozenset({"tmp", "run", "var", "dev", "proc", "sys"})
# ArtifactStore.fetch: hits lost to a concurrent gc before giving up. Each
# retry after the first rebuilds under the key's lock, so 2 is the norm.
_FETCH_ATTEMPTS = 5


def default_max_bytes() -> int:
    """$RITZ_CACHE_MAX_BYTES, else DEFAULT_GC_BYTES."""
    try:
        return int(os.environ[MAX_BYTES_ENV])
    except (KeyError, ValueError):
        return DEFAULT_GC_BYTES


def default_root() -> Path:
    env = os.environ.get(CAS_DIR_ENV)
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "ritz" / "cas"


# `--max-bytes` spellings. Bare numbers are bytes; K/M/G/T and KiB/MiB/GiB/TiB
# (and the KB/MB/... spelling, treated as binary too) are powers of 1024. The
# refusal in .claude/provision-room.sh prints a `rz cache gc` recipe, and a
# suffix is what people type, so the CLI accepts one.
_SIZE_UNITS = {
    "": 1, "b": 1,
    "k": 1024, "kb": 1024, "kib": 1024,
    "m": 1024 ** 2, "mb": 1024 ** 2, "mib": 1024 ** 2,
    "g": 1024 ** 3, "gb": 1024 ** 3, "gib": 1024 ** 3,
    "t": 1024 ** 4, "tb": 1024 ** 4, "tib": 1024 ** 4,
}
_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([A-Za-z]*)\s*$")


def parse_size(text: str) -> int:
    """A byte count: `3221225472`, `3GiB`, `4G`, `1.5MiB`, `0`.

    Raises ValueError naming the accepted forms. The CLI wraps that in
    argparse.ArgumentTypeError."""
    m = _SIZE_RE.match(str(text))
    unit = m.group(2).lower() if m else None
    if not m or unit not in _SIZE_UNITS:
        raise ValueError(
            f"not a byte count: {text!r} "
            f"(use bytes, or a K/M/G/T or KiB/MiB/GiB/TiB suffix, e.g. 3GiB)")
    return int(float(m.group(1)) * _SIZE_UNITS[unit])


# ============================================================================
# Key material
# ============================================================================

# A directory holding this file is a workspace root, as a checkout's `.git`
# marks one: the builder image compiles a `git archive` of the repository at
# `/src`, with no `.git`, and its objects must name a file exactly as a
# checkout does.  A private fn hashes the anchor key, so a
# seeded toolchain's objects would otherwise carry `/src/...` symbols.
WORKSPACE_MARKER = "rz.toml"


def _find_repo_root(start: Path) -> Optional[Path]:
    """Nearest ancestor holding `.git` (a dir, or a worktree's `.git` file)
    or a workspace's `rz.toml`, so the builder image's `git archive` at
    `/src` gives the same repository-relative module identities a checkout
    does (AGAST #5211)."""
    for d in [start, *start.parents]:
        if (d / ".git").exists() or (d / WORKSPACE_MARKER).exists():
            return d
    return None


# The repository this file lives in. Module identities are relative to it, so
# the same module in two worktrees gets the same key.
REPO_ROOT: Optional[Path] = _find_repo_root(Path(__file__).resolve().parent)


# A directory holding this file is a package (docs/PACKAGES.md "Identity"):
# its files are named `pkg/<package name>/<relative path>`.
PACKAGE_MARKER = "ritz-package.toml"

# `name = "<name>"` in `[package]`, on one line, as `rz lib pack` writes it.
# ritz1's diag_package_name scans for exactly this, so the two compilers
# agree on every marker; anything else names no package.
_MARKER_NAME_RE = re.compile(r'[ \t]*name[ \t]*=[ \t]*"([A-Za-z0-9_-]+)"[ \t]*(?:#.*)?')


def package_marker_name(text: str) -> str | None:
    """The package a `ritz-package.toml` names: the first `name = "…"` line
    of its `[package]` table, letters, digits, `_` and `-` only. None when
    there is none, and then the directory is not a package."""
    section = None
    for line in text.split("\n"):
        head = line.strip()
        if head.startswith("["):
            section = head
            continue
        if section == "[package]":
            m = _MARKER_NAME_RE.fullmatch(line)
            if m:
                return m.group(1)
    return None


_ANCHORS: dict[str, tuple] = {}


def file_anchor(real: str) -> tuple:
    """`(kind, key)` for the resolved file path `real`: what names it
    independently of where it sits on disk.

    Walking up from the file, the nearest directory that is a package (holds
    a `ritz-package.toml` naming one) or a checkout or workspace root (holds
    a `.git`, or a workspace's `rz.toml`): `("pkg", "pkg/<name>/<path below
    it>")` or `("git", "<path below it>")`.  In one directory the marker
    wins. Neither: `(None, real)`.

    A private fn's symbol hashes `key` (ritz0 symbol_file_key, ritz1
    diag_symbol_file_key: the same rule), so two installs of a package, two
    worktrees of a repository, or the builder image's `git archive` and a
    checkout of the same tree, name a file's private fns alike.
    """
    hit = _ANCHORS.get(real)
    if hit is None:
        hit = (None, real)
        d = os.path.dirname(real)
        while True:
            name = None
            try:
                with open(os.path.join(d, PACKAGE_MARKER), encoding="utf-8",
                          errors="replace") as f:
                    name = package_marker_name(f.read())
            except OSError:
                pass
            if name is not None:
                hit = ("pkg", f"pkg/{name}/{os.path.relpath(real, d)}")
                break
            if (os.path.lexists(os.path.join(d, ".git"))
                    or os.path.lexists(os.path.join(d, WORKSPACE_MARKER))):
                hit = ("git", os.path.relpath(real, d))
                break
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        _ANCHORS[real] = hit
    return hit


def search_entry_key(real: str, entries) -> Optional[str]:
    """The part of the resolved path `real` below the longest import
    search-path entry that holds it (`ritzlib/cstr.ritz` below `/share`),
    else None.  Each entry is taken resolved; `/` names no install and
    holds nothing, nor does an empty entry.

    The fallback of a private fn's file key for a file outside every
    package and checkout (ritz0 symbol_file_key, ritz1 diag_symbol_file_key:
    the same rule), so ritzlib installed at the Harland image's `/share` and
    at the host's `<image root>/share` names its private fns and its
    `DIFile` alike (AGAST #5803).  Not a store identity: such a file's
    absolute path and this key join the store's key
    (build_pipeline._path_bound_modules).
    """
    best = None
    for entry in entries:
        if not entry:
            continue
        root = os.path.realpath(entry)
        if root == "/" or (best is not None and len(root) <= len(best)):
            continue
        if real.startswith(root + "/") and len(real) > len(root) + 1:
            best = root
    return None if best is None else real[len(best) + 1:]


def module_identity(path: Path, repo_root: Optional[Path] = None) -> str:
    """Worktree-independent name of a module.

    In a package (file_anchor, AGAST #4863): `pkg/<name>/<path in it>`,
    wherever the package is installed. Else inside the repository: its
    repo-relative path. Outside it (a test's scratch copy of a helper, a
    tmp_path fixture): just the file name. The path reaches the IR through
    DWARF `DIFile` and through private fns' symbols (AGAST #1858), which hash
    file_anchor's key, so they agree across worktrees (AGAST #4626) and
    installs. Outside a checkout or package they hash the absolute path:
    build_pipeline._path_bound_modules adds that path to the key where an
    object's symbols can depend on it.
    """
    root = repo_root if repo_root is not None else REPO_ROOT
    p = Path(path).resolve()
    kind, key = file_anchor(str(p))
    if kind == "pkg":
        return key
    if root is not None:
        try:
            return p.relative_to(root).as_posix()
        except ValueError:
            pass
    return "ext/" + p.name


_FILE_HASHES: Dict[tuple, str] = {}

# A file whose mtime is this close to "now" (or in the future) is "racy", as
# git calls it: a same-size rewrite inside the filesystem's mtime granularity
# keeps the same (size, mtime_ns), so its memo key cannot tell the two
# contents apart. Coarse clocks are real: on WSL2 kernel 6.6, 1987 of 2000
# back-to-back writes shared an mtime_ns. Two seconds covers
# FAT's 2 s stamps and any jiffy-based clock with room to spare.
RACY_MTIME_WINDOW_NS = 2 * 10**9


def file_sha256(path: Path) -> str:
    """sha256 of a file, memoised per (path, size, mtime_ns) for the process.

    Racy files (mtime within RACY_MTIME_WINDOW_NS of now) are hashed every
    time and never stored, so a rewrite in the same mtime tick cannot be
    answered with the old digest. Once the file ages it is memoised as usual.
    """
    p = Path(path)
    st = p.stat()
    memo_key = (str(p), st.st_size, st.st_mtime_ns)
    racy = time.time_ns() - st.st_mtime_ns < RACY_MTIME_WINDOW_NS
    digest = None if racy else _FILE_HASHES.get(memo_key)
    if digest is None:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        digest = h.hexdigest()
        if not racy:
            _FILE_HASHES[memo_key] = digest
    return digest


_TARGET: Optional[str] = None

# Seconds `clang --version` may take before target_id() gives up on it.
CLANG_VERSION_TIMEOUT: float = 30


# Where target_id remembers clang's version line, under the clang binary's
# path, size and mtime: a build after the bootstrap runs no clang to learn
# it. The native rz reads and writes the same file.
CLANG_VERSION_MEMO: Path = Path(os.path.abspath(__file__)).parent / "build" / "clang-version"


def _clang_identity(path: str) -> Optional[str]:
    """`<path> <size> <mtime s> <mtime ns>` of the clang at `path`."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{path} {st.st_size} {st.st_mtime_ns // 10**9} {st.st_mtime_ns % 10**9}"


def _remembered_version(identity: str) -> Optional[str]:
    try:
        key, line = CLANG_VERSION_MEMO.read_text().split("\n")[:2]
    except (OSError, ValueError):
        return None
    return line if key == identity and line else None


def _remember_version(identity: str, line: str) -> None:
    try:
        CLANG_VERSION_MEMO.parent.mkdir(parents=True, exist_ok=True)
        tmp = CLANG_VERSION_MEMO.with_name(f".{CLANG_VERSION_MEMO.name}.{os.getpid()}.tmp")
        tmp.write_text(f"{identity}\n{line}\n")
        os.replace(tmp, CLANG_VERSION_MEMO)
    except OSError:
        pass


def _probe_clang_version(path: str) -> Optional[str]:
    """The first line of `<path> --version`, or None when it does not run."""
    # Popen, not subprocess.run: tests that spy on subprocess.run count
    # clang invocations, and a version probe is not a compile or a link.
    try:
        with subprocess.Popen([path, "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as proc:
            try:
                out, _ = proc.communicate(timeout=CLANG_VERSION_TIMEOUT)
            except subprocess.TimeoutExpired:
                # Kill it here: Popen.__exit__ wait()s with no bound, so a
                # hung clang would otherwise outlive the timeout
                # Not communicate() again: a grandchild may still
                # hold the pipe open.
                proc.kill()
                raise
    except (OSError, subprocess.SubprocessError):
        return None
    return out.splitlines()[0].strip() if out else "clang-unknown"


def target_id() -> str:
    """OS, machine and clang version: what `clang -c` output depends on."""
    global _TARGET
    if _TARGET is None:
        clang = "clang-missing"
        path = shutil.which("clang")
        identity = _clang_identity(path) if path else None
        if identity is not None:
            remembered = _remembered_version(identity)
            if remembered is not None:
                clang = remembered
            else:
                probed = _probe_clang_version(path)
                if probed is not None:
                    clang = probed
                    _remember_version(identity, probed)
        _TARGET = f"{sys.platform}/{platform.machine()}/{clang}"
    return _TARGET


def module_key_material(
    *,
    compiler_fp: str,
    source: Path,
    closure: Iterable[Path],
    flags: Dict[str, object],
    target: Optional[str] = None,
    repo_root: Optional[Path] = None,
    dep_digest: Optional[Callable[[Path], str]] = None,
) -> dict:
    """The material `module_key` digests. See the module docstring.

    Split out (AGAST #5066) so a caller can record it next to the key and a
    later miss can name *why* the key is new by diffing against the last
    build of the same module.
    """
    src = Path(source).resolve()
    digest = dep_digest if dep_digest is not None else file_sha256
    deps = sorted(
        (module_identity(d, repo_root), digest(d))
        for d in {Path(d).resolve() for d in closure}
        if d != src
    )
    return {
        "schema": KEY_SCHEMA,
        "compiler": compiler_fp,
        "target": target if target is not None else target_id(),
        "flags": flags,
        "module": [module_identity(src, repo_root), file_sha256(src)],
        "imports": deps,
    }


def material_digest(material: dict) -> str:
    """The store key of one compiled module: sha256 of its material."""
    blob = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def module_key(
    *,
    compiler_fp: str,
    source: Path,
    closure: Iterable[Path],
    flags: Dict[str, object],
    target: Optional[str] = None,
    repo_root: Optional[Path] = None,
    dep_digest: Optional[Callable[[Path], str]] = None,
) -> str:
    """The store key of one compiled module. See the module docstring.

    `closure` is the module's transitive imports; the module itself may be
    in it and is skipped. `dep_digest` names each import's content; the
    default is its source sha256. A compiler that reads only its imports'
    interfaces passes the interface hash (G9, AGAST #1810), so a body-only
    edit to an import does not change the key. The caller must put which
    digest it used into `flags`.
    """
    return material_digest(module_key_material(
        compiler_fp=compiler_fp, source=source, closure=closure, flags=flags,
        target=target, repo_root=repo_root, dep_digest=dep_digest))


# ============================================================================
# Store
# ============================================================================

class Stats:
    def __init__(self) -> None:
        self.hits = 0
        self.misses = 0
        self.bytes_written = 0
        # [key, ext, identity, store root, reason]. `reason` is
        # "new" (first compile in this store), "source", "compiler", "flags"
        # or "target": what changed since the store's last build of the module.
        self.missed: List[List[str]] = []
        # Builds whose build_fn raised: nothing stored, so not a miss (a miss
        # is a compile whose result the next run hits). A module that does
        # not compile fails on every run; on an unchanged tree these are the
        # only "misses" a warm run would report.
        self.failed: List[List[str]] = []  # [key, ext, identity, store root]
        # ritz0 module interfaces (module_interface.py), apart from compiled
        # modules: a miss is a parse, not a compile.
        self.iface_hits = 0
        self.iface_misses = 0

    def as_dict(self) -> dict:
        return {"pid": os.getpid(), "argv0": Path(sys.argv[0]).name if sys.argv else "",
                "hits": self.hits, "misses": self.misses,
                "bytes_written": self.bytes_written, "missed": self.missed,
                "failed": self.failed,
                "iface_hits": self.iface_hits, "iface_misses": self.iface_misses}


STATS = Stats()


def _report_stats() -> None:
    if (STATS.hits == 0 and STATS.misses == 0 and not STATS.failed
            and STATS.iface_hits == 0 and STATS.iface_misses == 0):
        return
    if os.environ.get(STATS_ENV, "") not in ("", "0"):
        print(f"[ritz-cas] {Path(sys.argv[0]).name if sys.argv else '?'}: "
              f"hits={STATS.hits} misses={STATS.misses} failed={len(STATS.failed)} "
              f"bytes_written={STATS.bytes_written} iface_hits={STATS.iface_hits} "
              f"iface_misses={STATS.iface_misses}", file=sys.stderr)
    log = os.environ.get(STATS_LOG_ENV)
    if log:
        line = json.dumps(STATS.as_dict()) + "\n"
        try:
            with open(log, "a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.write(line)
        except OSError:
            pass


atexit.register(_report_stats)


def _atomic_copy(src: Path, dst: Path) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return dst.stat().st_size


def _atomic_write(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class BuildFailed(Exception):
    """A `get_or_build` build_fn's way to report a compile error: nothing is
    stored, the lock is released, and the caller gets the message back."""


# The edge-counter slot an instrumented unit (`--fuzz-counters` or
# `--fuzz-table`) reads at every block entry. No store key is an
# instrumented build's: the fuzz runner compiles those uncached. So an
# object with this symbol is a compiler serving instrumented IR for a plain
# request, and linking it fails on `__ritz_edges_*` or ships the counters.
# The driver's accessors (`__ritz_edges_install`, ...) are not markers:
# ritzunit's fuzz_coverage names them in a plain build. Only a symbol counts,
# never bytes elsewhere: ritz1's emitter holds the name in string literals.
_EDGE_SLOT = b"__ritz_edges_cells"
_IR_EDGE_SLOT = re.compile(rb"^@" + _EDGE_SLOT + rb" = ", re.M)
_ELF_MAGIC = b"\x7fELF"
_SHT_SYMTAB = 2


def _elf_symbol_names(content: bytes) -> bytes:
    """The string table of a little-endian ELF64 object's symbol table, or
    b"" when there is none or the header does not parse."""
    if content[4:6] != b"\x02\x01":          # ELFCLASS64, ELFDATA2LSB
        return b""
    try:
        shoff, = struct.unpack_from("<Q", content, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", content, 0x3A)
        for i in range(shnum):
            sh = shoff + i * shentsize
            sh_type, = struct.unpack_from("<I", content, sh + 4)
            if sh_type != _SHT_SYMTAB:
                continue
            link, = struct.unpack_from("<I", content, sh + 40)
            strtab = shoff + link * shentsize
            off, size = struct.unpack_from("<QQ", content, strtab + 24)
            return content[off:off + size]
    except struct.error:
        pass
    return b""


def instrumentation_marker(content: bytes) -> str:
    """The edge-counter symbol `content` (an ELF object or LLVM IR) defines
    or refers to, or "" when it is uninstrumented."""
    if content.startswith(_ELF_MAGIC):
        if b"\0" + _EDGE_SLOT + b"\0" in _elf_symbol_names(content):
            return _EDGE_SLOT.decode()
        return ""
    return _EDGE_SLOT.decode() if _IR_EDGE_SLOT.search(content) else ""


def _file_marker(path: Path) -> str:
    try:
        return instrumentation_marker(Path(path).read_bytes())
    except OSError:
        return ""


class ArtifactStore:
    """Immutable key -> file store. See the module docstring."""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = Path(root) if root is not None else default_root()

    def path(self, key: str, ext: str) -> Path:
        return self.root / "objects" / key[:2] / f"{key}.{ext}"

    def meta_path(self, key: str) -> Path:
        return self.root / "meta" / key[:2] / f"{key}.json"

    def _module_index_path(self, identity: str) -> Path:
        """The last material recorded for one module identity (AGAST #5066)."""
        h = hashlib.sha256(identity.encode()).hexdigest()
        return self.root / "meta" / "by_module" / h[:2] / f"{h}.json"

    def _record_module_build(self, module: str, meta: dict) -> None:
        """Best-effort: remember `module`'s latest material for `classify_miss`."""
        material = meta.get("material")
        if not isinstance(material, dict):
            return
        try:
            _atomic_write(self._module_index_path(module),
                          json.dumps({"material": material}, sort_keys=True).encode())
        except OSError:
            pass  # an index is a diagnostic; never fail a build over it

    def classify_miss(self, identity: str, meta: dict) -> str:
        """Why this module's key is new, against the store's last build of it.

        Diff `meta["material"]` (the key material the caller records next to
        the key, AGAST #5066) against the store's per-module index. Best
        effort: no record (a fresh store, a gc'd entry) answers "new", and a
        caller that recorded no material answers "".
        """
        cur = meta.get("material") if isinstance(meta, dict) else None
        if not isinstance(cur, dict):
            return ""
        try:
            prev = json.loads(self._module_index_path(identity).read_text())
        except (OSError, ValueError, AttributeError):
            return "new"
        pm = prev.get("material")
        if not isinstance(pm, dict):
            return "new"
        if pm.get("compiler") != cur.get("compiler"):
            return "compiler"
        if pm.get("module") != cur.get("module") or pm.get("imports") != cur.get("imports"):
            return "source"
        if pm.get("flags") != cur.get("flags"):
            return "flags"
        if pm.get("target") != cur.get("target"):
            return "target"
        return "other"

    def get(self, key: str, ext: str) -> Optional[Path]:
        """The stored artifact, or None. Counts a hit or a miss."""
        p = self.path(key, ext)
        if p.is_file():
            return self._hit(p)
        STATS.misses += 1
        return None

    def put(self, key: str, ext: str, src: Path, identity: str = "",
            reason: str = "") -> Path:
        """Store a copy of `src` under (key, ext), atomically."""
        dst = self.path(key, ext)
        STATS.bytes_written += _atomic_copy(Path(src), dst)
        if identity:
            # The store root too: test sessions use private stores, and one
            # compile per store is not a double compile.
            STATS.missed.append([key, ext, identity, str(self.root), reason])
        return dst

    def put_meta(self, key: str, meta: dict) -> None:
        _atomic_write(self.meta_path(key), json.dumps(meta, indent=1, sort_keys=True).encode())
        module = meta.get("module") if isinstance(meta, dict) else None
        if module:
            self._record_module_build(module, meta)

    def lock_path(self, key: str) -> Path:
        """The per-key single-flight lock (AGAST #1911). A dotfile next to the
        objects, so gc (which skips dotfiles) never counts or removes it."""
        return self.root / "objects" / key[:2] / f".{key}.lock"

    def get_or_build(self, key: str, ext: str,
                     build_fn: Callable[[], Dict[str, Path]], *,
                     identity: str = "", meta: Optional[dict] = None) -> tuple:
        """(stored path of (key, ext), built): the artifact, built at most once
        machine-wide however many processes and threads miss on it together.

        A hit returns at once. On a miss, take an exclusive flock on
        `lock_path(key)` and look again: whoever held the lock may just have
        stored it (a hit; `build_fn` is not called). Only a caller that still
        misses while holding the lock runs `build_fn()`, which returns the
        files to store as {ext: path} and must include `ext`; they are stored,
        with `meta`, before the lock is released. An exception from `build_fn`
        propagates, stores nothing and releases the lock, so the next waiter
        builds (and reports the same error) itself.

        `built` tells the caller whether its own `build_fn` produced the files
        (so they are already where it wanted them) or it must copy the stored
        artifact.
        """
        p = self.path(key, ext)
        if p.is_file() and not self._evict_instrumented(p):
            return self._hit(p), False
        lock = self.lock_path(key)
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                if p.is_file() and not self._evict_instrumented(p):
                    # Somebody built it while we waited for the lock.
                    return self._hit(p), False
                try:
                    files = build_fn()
                except BaseException:
                    STATS.failed.append([key, ext, identity, str(self.root)])
                    raise
                STATS.misses += 1
                if ext not in files:
                    raise ValueError(f"build_fn for {key[:12]} produced {sorted(files)}, not {ext!r}")
                marker = _file_marker(files[ext])
                if marker:
                    STATS.failed.append([key, ext, identity, str(self.root)])
                    raise BuildFailed(
                        f"{identity or key[:12]}: the compiler returned an edge-instrumented "
                        f"object ({marker}) for an uninstrumented build; not stored. "
                        "A compiler cache is serving --fuzz-counters output (AGAST #5796).")
                reason = self.classify_miss(identity, meta) if meta is not None else ""
                for e in files:
                    self.put(key, e, files[e], identity=identity if e == ext else "",
                             reason=reason if e == ext else "")
                if meta is not None:
                    self.put_meta(key, meta)
                # Unlinked while held, and only once the entry exists: anyone
                # still waiting on this inode re-checks and hits; anyone who
                # opens a fresh lock file after this re-checks and hits too.
                # A failed build leaves the file for the next builder.
                try:
                    lock.unlink()
                except OSError:
                    pass
                return p, True
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def fetch(self, key: str, ext: str, build_fn: Callable[[], Dict[str, Path]],
              dest: Path, *, identity: str = "", meta: Optional[dict] = None) -> bool:
        """`get_or_build`, then copy a hit out to `dest`. Returns `built`.

        `build_fn` must write its `ext` output to `dest` itself, as build.py's
        do. A hit is not locked against gc: another gate's `gc()` may unlink
        the object between the hit and the copy (AGAST #2794). That object is
        gone from the store, so it is treated as the miss it now is: go round
        again, and `get_or_build` rebuilds it under the key's lock.
        """
        for _ in range(_FETCH_ATTEMPTS):
            stored, built = self.get_or_build(key, ext, build_fn, identity=identity, meta=meta)
            if built:
                return True
            try:
                shutil.copyfile(stored, dest)
                return False
            except FileNotFoundError:
                if not Path(dest).parent.is_dir():
                    raise  # the destination is missing, not the stored object
        raise FileNotFoundError(f"{key[:12]}.{ext} vanished from {self.root} "
                                f"{_FETCH_ATTEMPTS} times between hit and copy")

    def _evict_instrumented(self, p: Path) -> bool:
        """Remove `p` if it is edge-instrumented (see instrumentation_marker),
        so the caller rebuilds it as a miss. True when it was removed."""
        marker = _file_marker(p)
        if not marker:
            return False
        print(f"  ⚠ cas: evicting {p.name}: edge-instrumented ({marker}) under a "
              "plain key (AGAST #5796)", file=sys.stderr)
        try:
            p.unlink()
        except FileNotFoundError:
            pass
        return True

    def _hit(self, p: Path) -> Path:
        STATS.hits += 1
        try:
            os.utime(p)  # least-recently-used order for gc
        except OSError:
            pass
        return p

    def gc(self, max_bytes: int, *,
           max_age_seconds: float = GC_MAX_AGE_SECONDS,
           log: Optional[Callable[[str], None]] = None) -> tuple:
        """Free space from the store and from stale sandbox working sets.

        Returns (files removed, bytes freed).

        Object pass: least-recently-used entries go until the store fits
        `max_bytes`; it never removes everything just because it can, only
        the oldest files beyond the cap.

        Age pass (AGAST #4421): sandbox repo copies under
        `<cache>/<compiler>/home/**/ritz-lang/*` (and `<cache>/home/**/...`)
        and entries in `<compiler>/tmp` in which nothing was written for
        `max_age_seconds` are evicted, biggest first. Any other is a live
        gate's working set: it is skipped, never touched, and `log` receives
        the reason.

        Orphan pass (AGAST #6087): sig mirrors of deleted trees; see
        `orphan_mirrors`.
        """
        removed, freed = self._gc_objects(max_bytes)
        # Before the orphan pass, whose removals move the mtime of the
        # directories they are in: a stale copy would look just written.
        r, f = self._gc_stale_workdirs(max_age_seconds=max_age_seconds, log=log)
        removed, freed = removed + r, freed + f
        r, f = self._gc_orphan_mirrors(log=log)
        return removed + r, freed + f

    def _gc_orphan_mirrors(self, *, log: Callable[[str], None] | None) -> tuple:
        """Evict sig mirrors whose source directory no longer exists and
        not written for GC_ORPHAN_GRACE_SECONDS; see `orphan_mirrors`.

        Only the host's store does: the sig root comes from the environment,
        so a private store (a test's) has no mirrors of its own."""
        if os.path.realpath(self.root) != os.path.realpath(default_root()):
            return 0, 0
        now = time.time()
        removed = freed = 0
        for p in orphan_mirrors(exclude=self.root):
            age = _recent_write_age(p, now, GC_ORPHAN_GRACE_SECONDS)
            if age is not None:
                _emit(log, f"[ritz-cas] gc: skip orphan mirror {p}: "
                          f"written {_fmt_age(age)} ago, inside the "
                          f"{_fmt_age(GC_ORPHAN_GRACE_SECONDS)} grace")
                continue
            files, size = _evict(p, "orphan mirror", now,
                                 GC_ORPHAN_GRACE_SECONDS, log)
            removed += files
            freed += size
        return removed, freed

    def _gc_objects(self, max_bytes: int) -> tuple:
        """The CAS-only pass: LRU trim of `objects/` to `max_bytes`."""
        files = []
        total = 0
        objects = self.root / "objects"
        if not objects.is_dir():
            return 0, 0
        for p in objects.rglob("*"):
            if not p.is_file() or p.name.startswith("."):
                continue
            try:
                st = p.stat()
            except FileNotFoundError:
                continue  # a concurrent gc removed it after is_file()
            files.append((st.st_mtime, st.st_size, p))
            total += st.st_size
        files.sort()
        removed = freed = 0
        for _mtime, size, p in files:
            if total <= max_bytes:
                break
            try:
                p.unlink()
            except OSError:
                continue
            key = p.name.split(".", 1)[0]
            if not any(self.path(key, e).exists() for e in ("ll", "o")):
                try:
                    self.meta_path(key).unlink()
                except OSError:
                    pass
            total -= size
            freed += size
            removed += 1
        return removed, freed

    def _sandbox_copies(self) -> Iterable[Path]:
        """Sandbox repo copies: children of every `ritz-lang` dir under a
        sandbox home. Handles both `<cache>/<compiler>/home/...` (starbux,
        chungus) and `<cache>/home/...` (the layout the ticket describes).

        A bounded walk that stops at each `ritz-lang`: descending into a repo
        copy would stat a hundred thousand files just to find nothing. Scratch
        trees under a sandbox `tmp` are not repo copies and are never entered
        past the depth cap.
        """
        parent = self.root.parent
        homes: List[Path] = []
        direct = parent / "home"
        if direct.is_dir():
            homes.append(direct)
        try:
            children = sorted(parent.iterdir())
        except OSError:
            children = []
        for c in children:
            home = c / "home"
            if c.is_dir() and home.is_dir():
                homes.append(home)
        seen = set()
        for home in homes:
            base = len(home.parts)
            for dirpath, dirnames, _files in os.walk(home, onerror=lambda e: None):
                d = Path(dirpath)
                if d.name == "ritz-lang":
                    for name in sorted(dirnames):
                        p = d / name
                        if p.is_symlink() or p in seen:
                            continue
                        seen.add(p)
                        yield p
                    dirnames[:] = []  # a repo copy is the boundary
                elif len(d.parts) - base >= 5:
                    dirnames[:] = []

    def _compiler_tmp_entries(self) -> Iterable[Path]:
        """Entries in `<compiler>/tmp`, where a compiler's cache dir is one
        holding a sandbox `home` (ritz0, ritz1_bootstrap, ritz1, ...)."""
        parent = self.root.parent
        try:
            children = sorted(parent.iterdir())
        except OSError:
            return
        for c in children:
            if not c.is_dir() or not (c / "home").is_dir():
                continue
            tmp = c / "tmp"
            if not tmp.is_dir():
                continue
            try:
                entries = sorted(tmp.iterdir())
            except OSError:
                continue
            yield from entries

    def _gc_stale_workdirs(self, *, max_age_seconds: float,
                           log: Optional[Callable[[str], None]]) -> tuple:
        """Age pass: evict stale sandbox repo copies and `<compiler>/tmp`
        entries, biggest win first. A recent write anywhere in one means a
        live gate is using it: skip, log, never touch."""
        now = time.time()
        candidates = [(p, "sandbox repo copy") for p in self._sandbox_copies()]
        candidates += [(p, "tmp entry") for p in self._compiler_tmp_entries()]
        stale = []
        seen = set()
        for p, kind in candidates:
            if p in seen:
                continue
            seen.add(p)
            if self._skip_live(p, kind, now, max_age_seconds, log):
                continue
            stale.append((_tree_usage(p)[1], p, kind))
        stale.sort(key=lambda t: t[0], reverse=True)
        removed = freed = 0
        for _size, p, kind in stale:
            # Sizing and evicting the others took time: a run may have started.
            if self._skip_live(p, kind, now, max_age_seconds, log):
                continue
            files, size = _evict(p, kind, now, max_age_seconds, log)
            removed += files
            freed += size
        return removed, freed

    @staticmethod
    def _skip_live(p: Path, kind: str, now: float, max_age_seconds: float,
                   log: Callable[[str], None] | None) -> bool:
        """True, and logged, when something in `p` was written recently."""
        age = _recent_write_age(p, now, max_age_seconds)
        if age is None:
            return False
        _emit(log, f"[ritz-cas] gc: skip {kind} {p}: written {_fmt_age(age)} "
                  f"ago, within {_fmt_age(max_age_seconds)} -- a live gate's "
                  f"working set")
        return True


# ============================================================================
# CLI
# ============================================================================

def _emit(log: Optional[Callable[[str], None]], message: str) -> None:
    if log is not None:
        log(message)


def _recent_write_age(path: Path, now: float, max_age: float) -> float | None:
    """The age of a write to `path` or anything under it, at most `max_age`
    seconds before `now`; None when there is none.

    A write moves the mtime of the file and of its own directory, never of
    the directories above, so `path`'s mtime alone says nothing about a run
    working deeper down. The walk stops at the first recent entry."""
    def entries():
        yield path
        if os.path.islink(path):
            return  # os.walk would follow it
        for dirpath, dirnames, filenames in os.walk(path, onerror=lambda e: None):
            for name in dirnames + filenames:
                yield os.path.join(dirpath, name)

    for p in entries():
        try:
            age = now - os.lstat(p).st_mtime
        except OSError:
            continue
        if age <= max_age:
            return max(age, 0.0)
    return None


class _WrittenDuringEviction(Exception):
    """An entry of a tree being evicted was written since it was judged stale."""


def _evict(path: Path, kind: str, now: float, max_age: float,
           log: Callable[[str], None] | None) -> tuple:
    """Remove a stale tree (or file) entry by entry, each only if it is itself
    not written for `max_age` seconds: a run that starts using the tree
    meanwhile keeps every file it writes, which `shutil.rmtree` would take.
    An rmdir refuses a directory that gained an entry.

    Returns (files removed, bytes freed), what went before a stop included."""
    removed = freed = 0

    def remove(p: str) -> None:
        nonlocal removed, freed
        try:
            # Taken before the entries go: removing them moves a dir's mtime.
            st = os.lstat(p)
            if now - st.st_mtime <= max_age:
                raise _WrittenDuringEviction(f"{p} was just written")
            if stat.S_ISDIR(st.st_mode):
                for name in sorted(os.listdir(p)):
                    remove(os.path.join(p, name))
                os.rmdir(p)
            else:
                os.unlink(p)
                removed += 1
                freed += st.st_size
        except FileNotFoundError:
            pass  # a concurrent gc or forget-tree took it

    try:
        remove(str(path))
    except (OSError, _WrittenDuringEviction) as exc:
        _emit(log, f"[ritz-cas] gc: skip {kind} {path}: {exc} "
                  f"({removed} stale files already removed)")
    else:
        _emit(log, f"[ritz-cas] gc: evict {kind} {path} "
                  f"({freed} bytes, {removed} files)")
    return removed, freed


def _tree_usage(path: Path) -> tuple:
    """(files, apparent bytes) under `path`, without following symlinks;
    `path` itself when it is not a directory.

    Apparent size (st_size), like the object pass: a sparse file counts its
    full logical length, which is what it costs in a full checkout and what
    the acceptance ticket measures."""
    if path.is_symlink() or not path.is_dir():
        try:
            return 1, path.lstat().st_size
        except OSError:
            return 0, 0
    files = 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path, onerror=lambda e: None):
        for name in filenames:
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            files += 1
            total += st.st_size
    return files, total


# ============================================================================
# Sig mirrors
# ============================================================================
#
# ritz0 and ritz1 keep one sig per source at
# `<sig root>/<compiler>/<realpath of source>.sig` (ritz0/emitter/fn_cache.py,
# ritz1/src/fn_cache.ritz), so every tree that is compiled leaves a mirror of
# itself in every compiler's namespace, and a deleted tree's mirror is dead
# weight. Teardowns drop theirs with `forget_tree`; gc evicts the rest.

def sig_root() -> Path:
    """The compilers' sig root: the chain of fn_cache.sig_cache_root."""
    explicit = os.environ.get("RITZ_CACHE_DIR")
    if explicit:
        return Path(explicit)
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "ritz"
    home = os.environ.get("HOME")
    if home:
        return Path(home) / ".cache" / "ritz"
    return Path("/tmp/ritz-cache")


def _namespaces(exclude: Path | None) -> list[Path]:
    """The compiler namespaces under the sig root (ritz0, ritz1, a renamed
    ritz1 binary's), minus the artifact store when it lives there."""
    root = sig_root()
    skip = Path(os.path.realpath(exclude)) if exclude is not None else None
    # $RITZ_CACHE_DIR is both roots: the store's own directories sit beside
    # the namespaces.
    own = {"objects", "meta"} if skip == Path(os.path.realpath(root)) else set()
    try:
        children = sorted(root.iterdir())
    except OSError:
        return []
    return [c for c in children
            if c.is_dir() and not c.is_symlink() and c.name not in own
            and Path(os.path.realpath(c)) != skip]


def _source_dir_gone(real: Path) -> bool:
    """True when `real` is certainly not a directory; an unreadable path
    (EACCES) is not proof of anything."""
    try:
        return not stat.S_ISDIR(os.stat(real).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


def orphan_mirrors(exclude: Path | None = None) -> Iterable[Path]:
    """Mirror directories whose source directory is gone, outermost only.

    Only mirrors of a real, shared top-level directory are walked: a
    `<compiler>/<top>` with no `/<top>` (exe-id, the store's objects) is not
    a mirror, and one under PRIVATE_MOUNT_ROOTS may be another unit's live
    path. The walk descends only where the source still exists.
    """
    for ns in _namespaces(exclude if exclude is not None else default_root()):
        try:
            tops = sorted(ns.iterdir())
        except OSError:
            continue
        for top in tops:
            if (top.name in PRIVATE_MOUNT_ROOTS or top.is_symlink()
                    or not top.is_dir() or _source_dir_gone(Path("/") / top.name)):
                continue
            stack = [top]
            while stack:
                d = stack.pop()
                try:
                    kids = sorted(k for k in d.iterdir()
                                  if k.is_dir() and not k.is_symlink())
                except OSError:
                    continue
                for k in kids:
                    if _source_dir_gone(Path("/") / k.relative_to(ns)):
                        yield k
                    else:
                        stack.append(k)


def forget_tree(tree: Path, *, log: Callable[[str], None] | None = None) -> tuple:
    """Remove `tree`'s mirror from every compiler namespace: the teardown of
    a gate tree or checkout. Works before or after the tree is deleted.

    Returns (files removed, bytes freed). Refuses a relative path, `/` and a
    top-level directory, whose mirror is every tree's.
    """
    if not Path(tree).is_absolute():
        raise ValueError(f"forget_tree: {tree} is not an absolute path")
    rel = Path(os.path.realpath(tree)).relative_to("/")
    if len(rel.parts) < 2:
        raise ValueError(f"forget_tree: refusing {tree}: it holds every tree's mirror")
    removed = freed = 0
    for ns in _namespaces(default_root()):
        m = ns / rel
        if m.is_symlink() or not m.is_dir():
            continue
        files, size = _tree_usage(m)
        shutil.rmtree(m, ignore_errors=True)
        if m.exists():
            _emit(log, f"[ritz-cas] forget-tree: cannot remove {m}")
            continue
        removed += files
        freed += size
        _emit(log, f"[ritz-cas] forget-tree: removed {m} ({size} bytes, {files} files)")
    return removed, freed


def _fmt_age(seconds: float) -> str:
    if seconds >= 86400:
        return f"{seconds / 86400:.1f}d"
    if seconds >= 3600:
        return f"{seconds / 3600:.1f}h"
    return f"{seconds:.0f}s"

def summarise(log: Path) -> dict:
    """Aggregate a RITZ_CAS_STATS_LOG over a whole gate."""
    hits = misses = written = procs = iface_hits = iface_misses = 0
    seen: Dict[tuple, List[str]] = {}
    failed: Dict[str, str] = {}
    reasons: Dict[str, int] = {}
    for line in Path(log).read_text().splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        procs += 1
        hits += rec.get("hits", 0)
        misses += rec.get("misses", 0)
        written += rec.get("bytes_written", 0)
        iface_hits += rec.get("iface_hits", 0)
        iface_misses += rec.get("iface_misses", 0)
        for entry in rec.get("missed", []):
            # An older record carries no store root, and an older one
            # no reason.
            key, ext, ident = entry[0], entry[1], entry[2]
            root = entry[3] if len(entry) > 3 else ""
            reason = entry[4] if len(entry) > 4 else ""
            seen.setdefault((key, ext, root), []).append(ident)
            if reason:
                reasons[reason] = reasons.get(reason, 0) + 1
        for key, ext, ident, *_root in rec.get("failed", []):
            failed[f"{key[:12]}.{ext}"] = ident
    # Per store: a key compiled once in each of two stores (a pytest
    # session's private store and the user's) was compiled once per store.
    dup = {f"{k[:12]}.{e}" + (f" in {r}" if r else ""): ids[0]
           for (k, e, r), ids in seen.items() if len(ids) > 1}
    return {"processes": procs, "hits": hits, "misses": misses,
            "bytes_written": written, "compiled": len(seen),
            "compiled_more_than_once": dup, "failed_builds": failed,
            "iface_hits": iface_hits, "iface_misses": iface_misses,
            "miss_reasons": reasons}


def format_summary(res: dict) -> List[str]:
    """The gate's `[ritz-cas]` lines for a `summarise` result."""
    lines = [f"[ritz-cas] gate: processes={res['processes']} hits={res['hits']} "
             f"misses={res['misses']} compiled={res['compiled']} "
             f"failed={len(res['failed_builds'])} bytes_written={res['bytes_written']}"
             f" interfaces: hits={res.get('iface_hits', 0)}"
             f" misses={res.get('iface_misses', 0)}"]
    reasons = res.get("miss_reasons") or {}
    if reasons:
        lines.append("  miss reasons: " + " ".join(
            f"{r}={n}" for r, n in sorted(reasons.items())))
    lines += [f"  compiled more than once: {ident} ({k})"
              for k, ident in sorted(res["compiled_more_than_once"].items())]
    lines += [f"  failed to build: {ident} ({k})"
              for k, ident in sorted(res["failed_builds"].items(), key=lambda kv: kv[1])]
    return lines


def _build_module():
    """build.py, loaded by path. It owns the key and the object pipeline; this
    file stays a plain store that build.py imports, not the other way round."""
    import importlib.util
    pkg_dir = Path(__file__).resolve().parent
    if str(pkg_dir) not in sys.path:
        sys.path.append(str(pkg_dir))
    spec = importlib.util.spec_from_file_location("ritz_build_py", pkg_dir / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def get_or_build(src: Path, out: Path, project_root: Path) -> int:
    """`cas.py get-or-build`: the ritz1 Makefile's ritzlib rule (AGAST #1894).

    Same key and pipeline as build.py's, so the ritz1 build and the gate share
    ritzlib objects across worktrees.
    """
    err = _build_module().cas_object(src, out, project_root=project_root)
    if err:
        print(f"cas.py get-or-build: {err}", file=sys.stderr)
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    def _size_arg(text: str) -> int:
        try:
            return parse_size(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc))

    ap = argparse.ArgumentParser(description="Ritz content-addressed artifact store")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("path", help="print the store directory")
    g = sub.add_parser(
        "gc", help="trim the store to a cap and evict stale sandbox working sets",
        description="Three passes: LRU-trim objects to --max-bytes, evict "
                    "sandbox repo copies and <compiler>/tmp entries not written "
                    f"for {GC_MAX_AGE_SECONDS // 86400} day(s), biggest first. A "
                    "recent mtime anywhere in one means a live gate: it is "
                    "skipped, never touched. Then evict the compilers' sig "
                    "mirrors of deleted trees.")
    g.add_argument("--max-bytes", type=_size_arg, default=None,
                   help="cap in bytes; K/M/G/T or KiB/MiB/GiB/TiB suffixes are "
                        f"accepted (e.g. 3GiB). Default ${MAX_BYTES_ENV}, else "
                        f"{DEFAULT_GC_BYTES} (4 GiB)")
    b = sub.add_parser("get-or-build", help="ritz0 --no-runtime object of SRC, via the store")
    b.add_argument("src")
    b.add_argument("out")
    b.add_argument("--project-root", default=str(Path(__file__).resolve().parent))
    f = sub.add_parser(
        "forget-tree", help="drop a tree's sig mirrors from every compiler's namespace",
        description="Remove <sig root>/<compiler>/<realpath of TREE> for every "
                    "compiler: what a deleted gate tree or checkout leaves behind.")
    f.add_argument("trees", nargs="+", metavar="TREE")
    s = sub.add_parser("summary", help="aggregate a RITZ_CAS_STATS_LOG file")
    s.add_argument("log")
    args = ap.parse_args(argv)
    store = ArtifactStore()
    if args.cmd == "path":
        print(store.root)
    elif args.cmd == "gc":
        cap = args.max_bytes if args.max_bytes is not None else default_max_bytes()
        removed, freed = store.gc(cap, log=print)
        print(f"removed {removed} files, freed {freed} bytes from {store.root}")
    elif args.cmd == "forget-tree":
        removed = freed = 0
        for tree in args.trees:
            r, f = forget_tree(Path(tree).absolute())
            removed, freed = removed + r, freed + f
        print(f"forgot {len(args.trees)} tree(s): removed {removed} files, "
              f"freed {freed} bytes from {sig_root()}")
    elif args.cmd == "get-or-build":
        return get_or_build(Path(args.src), Path(args.out), Path(args.project_root))
    elif args.cmd == "summary":
        print("\n".join(format_summary(summarise(Path(args.log)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
