"""The build pipeline: compile a package's modules and link its targets.

Split out of build.py (AGAST #3632). Owns the per-module stages (discover,
emit, verify, object compile, store), the hosted / freestanding / UEFI
links, the [[lib]] archive, binary provenance, and `build_package`, which
runs a package's whole plan. build.py re-exports all of it. Which program
writes each object (rllvm, razm, clang, as) is producers.py's (AGAST #4808).
"""

import sys
import os
import hashlib
import json
import concurrent.futures
import contextlib
import re
import resource
import subprocess
import shutil
import signal
import tempfile
import textwrap
import threading
import uuid
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import bounded_run
import producers
from cache import BuildCache, ClosureStore
from compiler_names import normalize as normalize_compiler
import cas
import package_link
from manifest import (BinaryConfig, LibraryConfig, SkippedBinary, StrayTestsDirError,
                      discover_test_files, entry_function_defined_error,
                      get_build_profile, plan_binaries, wants_convenience_link)
from resolve import DependencySpec, package_import_namespaces, package_sources, parse_dependencies


ROOT = Path(__file__).parent
RITZ0 = ROOT / "ritz0" / "ritz0.py"
RITZ1_BOOTSTRAP_BIN = ROOT / "ritz1" / "build" / "ritz1_bootstrap"  # ritz1 built by ritz0
RITZ1_SELFHOSTED_BIN = ROOT / "ritz1" / "build" / "ritz1"  # ritz1 compiled by itself

# Map --compiler values to their ritz1-family binary and the make invocation
# that (re)builds it. Both binaries share the same minimal CLI.
RITZ1_FAMILY_BINS = {
    "ritz1_bootstrap": (RITZ1_BOOTSTRAP_BIN, "make -C ritz1 ritz1_bootstrap"),
    "ritz1": (RITZ1_SELFHOSTED_BIN, "make -C ritz1 bootstrap"),
}
RUNTIME_DIR = ROOT / "runtime"

# Architecture-specific runtime files
import platform
ARCH = platform.machine()  # e.g., 'x86_64'
# The one `_start` (docs/V1_ABI_CLEANUP.md): it calls
# main(argc, argv, envp) whatever shape `main` is written in.
RITZ_START = RUNTIME_DIR / f"ritz_start.{ARCH}.o"


# =============================================================================
# LLVM IR verification
# =============================================================================
#
# Set RITZ_VERIFY_IR=1 to run the LLVM verifier over every module we emit,
# immediately after emission and before clang ever sees it.
#
# The problem this solves: build.py lowers .ll via bare `clang`, so "is this
# IR valid?" was answered by whichever clang happened to be installed. Those
# answers disagreed. On commit eef15af, stage 3 of the regression gate scored
# 42 passed on a clang-21 workstation and 50 passed on the CI runner's older
# clang, and eight examples sat in regression-known-failures-ritz1.txt
# labelled "ritz1 cannot compile this" when the truth was "ritz1 emits IR that
# violates dominance and only the newer verifier objects". For example
# tier2_stdlib_16_tr:
#
#     clang linking failed: invalid LLVM IR input:
#     Instruction does not dominate all uses!
#
# A permissive verifier accepting that does not make the IR valid. It makes a
# real codegen bug invisible until the toolchain moves, whereupon it comes
# back as an unexplained CI break a long way from the commit that caused it.
#
# Pinning clang (see .github/actions/install-toolchain) makes the allowlists
# mean one thing everywhere. This makes them stop depending on the toolchain
# at all: invalid IR fails at the point of emission, naming the function,
# regardless of what clang is on PATH.
#
# Off by default so ordinary `rz build` does not pay for a verifier pass per
# module. CI turns it on for both bootstrap gate steps.
def _ir_verifier_cmd() -> Optional[List[str]]:
    """Return an argv prefix that verifies a .ll file, or None if unavailable.

    Prefers `opt -passes=verify`, which reports every violation with the
    enclosing function named. Falls back to `llvm-as`, whose parser runs the
    same verifier but stops at the first error.

    Ubuntu ships neither under an unsuffixed name outside
    /usr/lib/llvm-N/bin, so an unpinned PATH may legitimately have no
    verifier. That is a reason to warn, not to fail: developers who have not
    opted in should not be blocked, and CI pins the toolchain precisely so
    the tools are present there.
    """
    if shutil.which("opt"):
        return ["opt", "-passes=verify", "-disable-output"]
    if shutil.which("llvm-as"):
        return ["llvm-as", "-o", os.devnull]
    return None


def verify_ir(ll_path: Path, source: Path) -> Optional[str]:
    """Verify freshly emitted IR. Returns an error string, or None if OK.

    No-op unless RITZ_VERIFY_IR is set to a truthy value.
    """
    if os.environ.get("RITZ_VERIFY_IR", "") not in ("1", "true", "yes", "on"):
        return None
    if not ll_path.exists():
        return None

    cmd = _ir_verifier_cmd()
    if cmd is None:
        # Warn once per process; repeating it for all ~100 modules of a
        # bootstrap would bury the build output it is meant to draw attention
        # to.
        global _WARNED_NO_VERIFIER
        with _VERIFIER_WARNING_LOCK:
            warn, _WARNED_NO_VERIFIER = not _WARNED_NO_VERIFIER, True
        if warn:
            print("  ⚠ RITZ_VERIFY_IR set but neither `opt` nor `llvm-as` is on "
                  "PATH; IR not verified. See docs/TOOLCHAIN.md.", file=sys.stderr)
        return None

    result = bounded_run.step(cmd + [str(ll_path)], capture_output=True, text=True)
    if result.returncode == 0:
        return None
    return (f"invalid LLVM IR emitted for {source}\n"
            f"    module: {ll_path}\n"
            f"    verifier: {' '.join(cmd)}\n"
            f"{result.stderr.strip()}")


_WARNED_NO_VERIFIER = False
_VERIFIER_WARNING_LOCK = threading.Lock()

# Ritz links freestanding: no libc, direct syscalls only. A hosted clang does
# not know that. Its loop-idiom recognizer happily rewrites an ordinary byte
# loop into a call to bcmp/memcpy/memset/memmove, so code that never named a
# libc function still ends up referencing one — and the link fails with an
# undefined reference far from the loop that caused it.
#
# This is not hypothetical. Building ritz1 failed with
# `undefined reference to 'bcmp'` from monomorph.ritz, where the only source
# construct was ritzlib's hand-written memcmp comparison loop, inlined and then
# recognized by clang -O2.
#
# Worse, the same pass can rewrite ritzlib's own memcpy loop into a call to
# memcpy, turning the definition into infinite self-recursion.
#
# -ffreestanding tells clang there is no hosted library; -fno-builtin stops it
# assuming the semantics of any libc symbol we do define ourselves. The UEFI
# path already passed -ffreestanding; the Linux path never did.
#
# IMPORTANT, READ BEFORE TRUSTING THESE FLAGS:
# These flags do NOT prevent the rewrite described above, and never did. They
# are FRONTEND flags, and every site below hands clang an already-emitted .ll
# (`clang -c foo.ll`). The frontend does not run on IR input, so it never
# attaches the `nobuiltin` / "no-builtins" attributes that the IR-level passes
# actually consult. Measured on clang 21.1.8: compiling the same .ll with and
# without these flags produces byte-identical libc references. The flags fix
# the bcmp incident above only on a path that compiles from source.
#
# The real fix is that ritz0 and ritz1 now emit "no-builtins" on every
# function definition, so the property travels with the IR and holds no
# matter how clang is invoked. See
# ritz0/emitter_llvmlite.py:_add_alignstack_to_all_functions and
# ritz1/src/emitter.ritz. test_build.py::TestFreestandingIRHasNoLibcCalls
# pins both halves: that the IR stays clean, and that these flags are not the
# mechanism keeping it clean.
#
# They are retained because they are still correct and load-bearing for the
# paths that DO compile C/Ritz source (and for the UEFI target), but do not
# add them somewhere new expecting them to fix a libc-call regression on IR.
FREESTANDING_FLAGS = ["-ffreestanding", "-fno-builtin"]

# The CPU a `target_os = "harland"` binary compiles for: SSE4.2
# and POPCNT, no AVX, whatever the build host is. Harland runs on QEMU's
# Haswell-v1 under TCG and on `-cpu host` under KVM; both have it.
HARLAND_MARCH = "x86-64-v2"

# bounds for the per-source `clang -c -O2 <x>.ll` object compile.
#
# That compile is bounded, and a failure is an error: falling back to
# handing the .ll to the link step would hide a failure for a whole gate:
# under `ulimit -v` clang hit the cap on ritz1's tokens.ll, build.py swallowed
# it and reported success; without the ulimit, every gate hung or OOM'd the
# host (13+ GB clang, WSL down twice).
#
# Now the compile runs under a wall-clock timeout and an RLIMIT_AS cap, and
# any failure (non-zero exit, timeout, cap) fails the build, naming the file,
# the exit status and the stderr tail. There is no fallback. Pathological IR
# is a compiler bug to fix, not something to link around.
#
# Both bounds can be overridden from the environment. Defaults are generous:
# a healthy -O2 compile of the largest ritz1 module takes seconds and well
# under 1 GB.
CLANG_OBJ_TIMEOUT_ENV = "RITZ_CLANG_OBJ_TIMEOUT"   # seconds
CLANG_OBJ_MEM_ENV = "RITZ_CLANG_OBJ_MEM_MB"        # MiB of address space
CLANG_OBJ_TIMEOUT_DEFAULT = 300
CLANG_OBJ_MEM_MB_DEFAULT = 4096
CLANG_OBJ_STDERR_TAIL = 20  # lines of clang stderr shown on failure

# Count of failed object compiles in this process. Every failure fails the
# build, so this exists for tests and post-mortems: it must be zero for any
# build that reported success. Modules compile on several threads, so it is
# only bumped through _count_obj_failure.
CLANG_OBJ_FAILURES = 0
_OBJ_FAILURES_LOCK = threading.Lock()


def _count_obj_failure() -> None:
    global CLANG_OBJ_FAILURES
    with _OBJ_FAILURES_LOCK:
        CLANG_OBJ_FAILURES += 1


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        print(f"  ⚠ ignoring {name}={raw!r} (not an integer); using {default}",
              file=sys.stderr)
        return default
    return value if value > 0 else default


def _limit_address_space(limit_bytes: int):
    """Return a preexec_fn that caps the child's address space at `limit_bytes`."""
    # `resource` is imported at the top: this runs between fork and exec, where
    # an import could wait forever on a lock another thread held at the fork.
    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
    return apply


# a clang crash puts its cause at the top (the backend error,
# then "N. Running pass '...' on function '@f'") and then dozens of stack
# frames, so a bare tail is all frames. These lines are kept from the head.
_CLANG_CRASH_CAUSE = re.compile(
    r"error in backend|LLVM ERROR|^fatal error|Running pass|Program arguments")
CLANG_OBJ_CRASH_HEAD = 8  # most cause lines kept from before the tail


def relay_compiler_warnings(stderr: str) -> None:
    """Show a successful compile's `file:line:col: warning: ...` lines and
    the `note:` lines that go with them.

    The compile's stderr is captured and only shown on failure, so without
    this a warning (AGAST #3416: a call to another file's private fn) would
    never reach a `./rz build`. Only those lines: the rest of a successful
    compile's stderr stays quiet as before. (cas_object, the regression
    matrix's compile, doesn't relay: its programs aren't packages.)"""
    for line in (stderr or "").splitlines():
        if ": warning: " in line or ": note: " in line:
            print(line, file=sys.stderr)


def _stderr_tail(stderr: str, lines: int = CLANG_OBJ_STDERR_TAIL) -> str:
    all_lines = (stderr or "").rstrip().splitlines()
    tail = all_lines[-lines:]
    if not tail:
        return "(no stderr)"
    cause = [ln for ln in all_lines[:-lines] if _CLANG_CRASH_CAUSE.search(ln)]
    if cause:
        return "\n".join(cause[:CLANG_OBJ_CRASH_HEAD] + ["..."] + tail)
    return "\n".join(tail)


# The triple a hosted module declares: ritz0's and ritz1's default --target,
# and the runtime shim's. Every hosted `.ll` compile names it:
# with no --target clang compiles for its own default triple
# (`x86_64-pc-linux-gnu` on Ubuntu) and warns -Woverride-module on every
# module that declares another one.
HOSTED_TRIPLE = "x86_64-unknown-linux-gnu"

# The per-module object compile. Part of every artifact-store key
# (`cas_module_key`), so changing it can never return an object built with the
# old flags.
# A section a function and a data object, so a link's --gc-sections drops
# what nothing reaches.
SECTION_FLAGS = ["-ffunction-sections", "-fdata-sections"]
# The level a hosted module's object compiles at unless its [[bin]] says
# otherwise (`[bin.NAME.flags] opt-level`).
HOSTED_OPT_LEVEL = 2


def hosted_obj_flags(opt_level: int) -> List[str]:
    """A hosted module's object flags at `opt_level`. Level 0 adds no `-O`,
    which sends the object to rllvm (producers.routes_to_rllvm)."""
    level = [f"-O{opt_level}"] if opt_level > 0 else []
    return ["-c", f"--target={HOSTED_TRIPLE}", *level, "-fPIC", *FREESTANDING_FLAGS,
            *SECTION_FLAGS]


OBJ_CLANG_FLAGS = hosted_obj_flags(HOSTED_OPT_LEVEL)


def _run_bounded(cmd: List[str], timeout: int, mem_mb: int) -> Tuple[Optional[int], str, str]:
    """Run one object compile under the AGAST #1731 bounds. Returns
    (exit status or None on a timeout, a status phrase, stderr)."""
    # Own session, so a timeout kills the compiler and anything it spawned
    # (cc1 when not integrated), not just the driver.
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
        preexec_fn=_limit_address_space(mem_mb * 1024 * 1024),
    )
    try:
        _, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        _, stderr = proc.communicate()
        return None, f"timed out after {timeout}s ({CLANG_OBJ_TIMEOUT_ENV})", stderr
    if proc.returncode < 0:
        return proc.returncode, f"killed by signal {-proc.returncode}", stderr
    return proc.returncode, f"exit status {proc.returncode}", stderr


def compile_ll_to_obj(ll_path: Path, obj_path: Path, src: Path,
                      flags: Optional[List[str]] = None) -> Optional[str]:
    """Compile one .ll to an object under the AGAST #1731 bounds. Return None
    on success.

    `flags` are the target's object flags (`Target.obj_flags`), the hosted
    OBJ_CLANG_FLAGS by default. The program is chosen as DESIGN "Routing
    unsupported input" says (producers.py, AGAST #4808): an unoptimized,
    non-kernel compile (small PIC, large, the shims, and UEFI's COFF since
    AGAST #4983) goes to rllvm first, with the same flags and bounds; on its
    exit 2 (outside its subset) one line names the file and construct and
    clang compiles it. rllvm's exit 1, a signal or a timeout fails the build
    with no fallback, as does clang failing. A Harland program's -O2 goes to
    rllvm's optimizing pipeline; hosted -O2 and RITZ_OBJ_PRODUCER=clang go
    straight to clang.

    On failure, increments CLANG_OBJ_FAILURES, unlinks the partial object and
    returns a message naming the program, the file, the exit status (or
    timeout) and its stderr tail. The caller must fail the build with it.
    """
    timeout = _env_int(CLANG_OBJ_TIMEOUT_ENV, CLANG_OBJ_TIMEOUT_DEFAULT)
    mem_mb = _env_int(CLANG_OBJ_MEM_ENV, CLANG_OBJ_MEM_MB_DEFAULT)
    if flags is None:
        flags = OBJ_CLANG_FLAGS
    argv = [*flags, str(ll_path), "-o", str(obj_path)]

    def failed(tool: str, status: str, stderr: str) -> str:
        _count_obj_failure()
        obj_path.unlink(missing_ok=True)  # never link a partial object
        return (
            f"{tool} -c failed on {ll_path} (from {src}): {status}\n"
            f"  flags: {' '.join(flags)}\n"
            f"  bounds: timeout {timeout}s, address space {mem_mb} MiB "
            f"({CLANG_OBJ_MEM_ENV})\n"
            f"  stderr tail:\n" + textwrap.indent(_stderr_tail(stderr), "    ")
        )

    try:
        to_rllvm = producers.routes_to_rllvm(flags)
        rllvm = producers.tool("rllvm") if to_rllvm else None
    except producers.ProducerError as e:
        _count_obj_failure()
        obj_path.unlink(missing_ok=True)
        return f"no object producer for {ll_path} (from {src}): {e}"
    if rllvm is not None:
        code, status, stderr = _run_bounded([str(rllvm), *argv], timeout, mem_mb)
        if code == 0:
            return None
        if code != producers.RLLVM_UNSUPPORTED:
            return failed("rllvm", status, stderr)
        # Outside the subset: clang, same flags, one line saying so.
        obj_path.unlink(missing_ok=True)
        print(f"  ↪ {ll_path.name} (from {src.name}): rllvm: unsupported "
              f"{producers.unsupported_construct(stderr)}; compiled by clang",
              file=sys.stderr)

    code, status, stderr = _run_bounded(["clang", *argv], timeout, mem_mb)
    if code == 0:
        return None
    return failed("clang", status, stderr)


def report_obj_failures(failures: List[str]) -> None:
    """Report every failed object compile. AGAST #1731: never silent."""
    if not failures:
        return
    n = len(failures)
    print(f"\n  ✗ object compile failed for {n} IR file{'s' if n != 1 else ''} "
          f"(no fallback; see AGAST #1731):", file=sys.stderr)
    for msg in failures:
        print(f"\n  {msg}", file=sys.stderr)

# Add ritz0 to path for import resolver (must be done before importing)
RITZ0_DIR = ROOT / "ritz0"
if str(RITZ0_DIR) not in sys.path:
    sys.path.insert(0, str(RITZ0_DIR))
import module_interface  # noqa: E402  (ritz0/, G9 interface hashes)

# Global build cache instance. It only supplies the import
# graph (resolver scans, persisted per worktree) and the compiler fingerprint;
# compiled artifacts live in the shared `cas.ArtifactStore`.
_build_cache: dict[str, BuildCache] = {}

def get_build_cache(compiler: str = "ritz0") -> BuildCache:
    """Get or create the per-compiler build cache.

    The cache stores compiler-emitted IR/bitcode/object files; mixing
    artifacts produced by ritz0 and ritz1 would silently return the wrong
    file on a hit (different IR shape, different ABI assumptions), so each
    compiler gets its own cache directory. See `BuildCache.cache_dir`.
    """
    if compiler not in _build_cache:
        _build_cache[compiler] = BuildCache(project_root=ROOT, compiler=compiler)
    return _build_cache[compiler]


def scratch_dir(cache: BuildCache) -> Path:
    """A fresh dir for one build's .ll/.o files, under `cache`'s directory.

    Not tempfile.mkdtemp(): /tmp is a tmpfs on the gate hosts, so every
    package build the ritz0 suite runs held its artifacts in RAM (AGAST
    #3906).  The cache dir is on disk, and a caller already moves it with
    RITZ_BUILD_CACHE_DIR (the suite: into the test's own dir).  The caller
    removes it, as it did the temp dir.
    """
    root = cache.cache_dir / "scratch"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=root))


def _verify_ir_enabled() -> bool:
    return os.environ.get("RITZ_VERIFY_IR", "") in ("1", "true", "yes", "on")


def _cas_module_key_material(src: Path, cache: BuildCache, compiler: str,
                             object_flags: Optional[dict]) -> Optional[tuple]:
    """(key, material) for one module compiled `--no-runtime`, memoised;
    None when it cannot be keyed (a parse error, an unidentifiable producer).

    `material` is the key's full material (AGAST #5066): the caller records it
    in the store's meta so a later miss of the same module can name its
    reason. The memo key uses the full compiler hash (resolution depends on
    the driver), while the key itself uses the codegen hash.
    """
    flags = {"compiler": compiler, "emit": "no-runtime",
             "obj": OBJ_CLANG_FLAGS if object_flags is None else object_flags,
             "verify_ir": _verify_ir_enabled()}
    # the program that writes the object (DESIGN "Cache
    # identity"), so a warm build runs the producer selected now.
    if object_flags is None:
        obj_flags = OBJ_CLANG_FLAGS
    elif isinstance(object_flags, dict):     # Target.key_flags
        obj_flags = ["-c", *object_flags.get("clang", [])]
    else:
        obj_flags = list(object_flags)
    try:
        flags["producer"] = producers.obj_identity(obj_flags)
    except producers.ProducerError:
        return None     # compiled uncached; compile_ll_to_obj reports it
    # every `rz test --all` file unit is its own process and
    # re-keyed the same ritzlib/ritzunit modules (~5 ms each: closure scan,
    # an interface-hash lookup per import, module identities).
    src = Path(src).resolve()
    memo = {"kind": "cas_module_key", "src": str(src), "flags": flags,
            "context": cache._context_key(),
            "compiler_fp": cache._get_current_compiler_hash(),
            "codegen_fp": cache._get_current_codegen_hash()}
    hit = closure_memo_get(memo)
    if hit is not None:
        return hit.get("key"), hit.get("material")
    try:
        closure = cache.get_transitive_dependencies(src)
    except Exception:
        return None
    result = _cas_key_material(src, closure, cache, compiler, flags)
    if result is not None:
        key, material = result
        closure_memo_put(memo, {"key": key, "material": material}, [src, *closure])
        return key, material
    return None


def cas_module_key(src: Path, cache: BuildCache, compiler: str,
                   object_flags: Optional[dict] = None) -> Optional[str]:
    """Artifact-store key for one module compiled `--no-runtime` (AGAST #1808).

    Covers the compiler fingerprint (the codegen hash, AGAST #5066), the
    object flags, RITZ_VERIFY_IR (a hit must not skip a verification the
    caller asked for), the module's source and every module in its transitive
    import closure, resolved by the context `cache.set_import_context` was
    given. None when the closure cannot be scanned (a parse error): the
    caller compiles uncached and the compiler reports the real error.

    `object_flags` replaces the hosted object flags for a module built
    another way (compile_freestanding_binary: its target, target_os and
    clang flags), so the two never share an entry.
    """
    result = _cas_module_key_material(src, cache, compiler, object_flags)
    return result[0] if result else None


def cas_module_material(src: Path, cache: BuildCache, compiler: str,
                        object_flags: Optional[dict] = None) -> Optional[dict]:
    """The key material for one module (AGAST #5066), memoised exactly as
    `cas_module_key` is; None when the module cannot be keyed. Callers record
    it in the store's meta so a later miss can name its reason."""
    result = _cas_module_key_material(src, cache, compiler, object_flags)
    return result[1] if result else None


# ---------------------------------------------------------------------------
# Closure memo
# ---------------------------------------------------------------------------
#
# A result computed from a module's import closure (its store key, or the
# closure itself), persisted in the artifact store as
# `objects/<m[:2]>/<m>.keymemo` so a later process skips the resolution.
# `m` digests everything the result depends on except the contents of the
# closure's files (the caller's `material`, plus what this function adds:
# the target, the key schema, the repository root and the parser/resolver
# fingerprint). The entry records the sha256 of every file of the closure
# and is used only while each still has that content. It lives under
# `objects/` so `gc` trims it by least-recent use like any artifact; reading
# it is not counted as a store hit or miss.
#
# Like the import-scan store (cache.IMPORTS_DIR) it trusts that unchanged
# files resolve their imports to the same files: a new file that shadows an
# import elsewhere on the search path is not seen. RITZ_NO_KEY_MEMO=1
# bypasses it.

KEY_MEMO_ENV = "RITZ_NO_KEY_MEMO"
KEY_MEMO_EXT = "keymemo"
KEY_MEMO_SCHEMA = "ritz-keymemo-v1"
_RESOLVER_FP: Optional[str] = None


def _resolver_fingerprint() -> str:
    """What import scanning and resolution (and interface hashes) depend on
    beyond the files themselves: ritz0's parser and resolver, cache.py."""
    global _RESOLVER_FP
    if _RESOLVER_FP is None:
        h = hashlib.sha256(module_interface.parser_fingerprint().encode())
        for f in (RITZ0_DIR / "import_resolver.py", ROOT / "cache.py"):
            h.update(f.name.encode() + b"\0" + f.read_bytes())
        _RESOLVER_FP = h.hexdigest()
    return _RESOLVER_FP


def _closure_memo_id(material: dict) -> Optional[str]:
    if os.environ.get(KEY_MEMO_ENV, "") not in ("", "0"):
        return None
    full = {"schema": KEY_MEMO_SCHEMA, "key_schema": cas.KEY_SCHEMA,
            "target": cas.target_id(), "repo": str(cas.REPO_ROOT),
            "resolver": _resolver_fingerprint(),
            "interfaces": [module_interface.enabled(), module_interface.SCHEMA],
            "material": material}
    blob = json.dumps(full, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _closure_memo_path(memo_id: str) -> Path:
    return cas.ArtifactStore().path(memo_id, KEY_MEMO_EXT)


def closure_memo_get(material: dict) -> Optional[dict]:
    """The value stored for `material` if every file it was computed from
    still has the content it had, else None."""
    memo_id = _closure_memo_id(material)
    if memo_id is None:
        return None
    path = _closure_memo_path(memo_id)
    try:
        entry = json.loads(path.read_text())
        for f, digest in entry["files"].items():
            if cas.file_sha256(Path(f)) != digest:
                return None
        value = entry["value"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None  # absent, torn, foreign, or a file is gone
    try:
        os.utime(path)  # least-recently-used order for gc
    except OSError:
        pass
    return value


def closure_memo_put(material: dict, value: dict, files) -> None:
    """Record `value` as computed from `material` and the current content of
    `files` (every file of the closure, the root included)."""
    memo_id = _closure_memo_id(material)
    if memo_id is None:
        return
    try:
        entry = {"files": {str(Path(f).resolve()): cas.file_sha256(Path(f)) for f in files},
                 "value": value}
        cas._atomic_write(_closure_memo_path(memo_id),
                          json.dumps(entry, sort_keys=True).encode())
    except OSError:
        pass  # a memo is an optimisation; never fail a build over it


# A top-level private fn, whose symbol carries its file, and a
# generic declaration, whose instance is emitted in another file's object and
# may call that fn by its symbol. A private type's methods carry its file too,
# and so do a `pub` type's that names a private type or const, and any importer
# calls them. Line-based and generous: a false match only costs a store hit.
_PRIVATE_FN_RE = re.compile(r"^(?:(?:async|const|unsafe)\s+)*fn\s+(?!main\b)\w", re.M)
_GENERIC_DECL_RE = re.compile(
    r"^\s*(?:pub\s+)?(?:fn\s+\w+\s*<|impl\s*<|struct\s+\w+\s*<|enum\s+\w+\s*<)", re.M)
_PRIVATE_TYPE_OR_CONST_RE = re.compile(r"^(?:struct|enum|type|const)\s+(?!fn\b)\w", re.M)


def _symbol_search_entries(cache: BuildCache, compiler: str) -> List[str]:
    """The import search path a `compiler` compile keyed by `cache` runs with
    (`ritz1_env`, or ritz0's inherited RITZ_PATH)."""
    if not compiler.startswith("ritz1"):
        return os.environ.get("RITZ_PATH", "").split(os.pathsep)
    namespaces = {name: DependencySpec(name=name, path=path, sources=sources)
                  for name, (path, sources) in cache._import_deps.items()}
    return ritz1_env(namespaces)["RITZ_PATH"].split(os.pathsep)


def _path_bound_modules(src: Path, closure, search_entries) -> List[str]:
    """The modules among `src` and `closure` whose symbols an object built in
    another directory, or with another import search path, would spell
    differently: each one's resolved path, then its path below the longest of
    `search_entries` holding it, which is what its symbols hash.

    A private fn's symbol hashes its file's path relative to its checkout
    (ritz0 symbol_file_key, ritz1 fn_symbol; AGAST #4626), which
    cas.module_identity's repository-relative identity already pins, or its
    `pkg/<name>/<path>` in a package (AGAST #4863), which is its identity:
    both are skipped. A file outside the repository and any package (a
    test's tmp_path fixture, another checkout) has
    identity `ext/<name>` only, so two directories' copies shared a key while
    their objects named different symbols: a harness compiled in one linked
    against the other's object and failed with an undefined `helper__<hash>`.
    Such a module's path joins the key when it has a private type or const, or a
    private fn that a generic's instance can reach from another object.
    """
    bound = []
    for p in {Path(p).resolve() for p in [src, *closure]}:
        if not cas.module_identity(p).startswith("ext/"):
            continue
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        if _PRIVATE_TYPE_OR_CONST_RE.search(text) or (
                _PRIVATE_FN_RE.search(text) and _GENERIC_DECL_RE.search(text)):
            below = cas.search_entry_key(str(p), search_entries)
            bound.append(str(p) if below is None else f"{p}:{below}")
    return sorted(bound)


def _cas_key_material(src: Path, closure, cache: BuildCache, compiler: str,
                      flags: dict) -> Optional[tuple]:
    """(key, material) for `src` built by `compiler`, its imports digested
    the way that compiler reads them. None if an import does not parse."""
    flags = dict(flags)
    bound = _path_bound_modules(src, closure, _symbol_search_entries(cache, compiler))
    if bound:
        flags["symbol_paths"] = bound
    dep_digest = None
    # G9: ritz0 reads its imports' interfaces, not their
    # sources, so its objects depend on interface hashes: a body-only edit
    # to an import keeps every importer's key. G9b: ritz1
    # strips each import to the same interface (or less) before anything
    # reads it (main.ritz strip_to_interface), so the same holds for it.
    # RITZ0_NO_INTERFACES is ritz0's switch only; ritz1 always strips.
    if compiler.startswith("ritz1") or (
            compiler == "ritz0" and module_interface.enabled()):
        flags["deps"] = module_interface.SCHEMA
        dep_digest = lambda p: module_interface.interface_hash(str(p))  # noqa: E731
    try:
        material = cas.module_key_material(
            compiler_fp=cache._get_current_codegen_hash(),
            source=Path(src),
            closure=[Path(p) for p in closure],
            flags=flags,
            dep_digest=dep_digest,
        )
    except Exception:
        # An import that does not parse has no interface: compile uncached
        # and let the compiler report the real error.
        return None
    return cas.material_digest(material), material


def _cas_key(src: Path, closure, cache: BuildCache, compiler: str,
             flags: dict) -> Optional[str]:
    """cas.module_key for `src` built by `compiler`, its imports digested the
    way that compiler reads them. None if an import does not parse."""
    result = _cas_key_material(src, closure, cache, compiler, flags)
    return result[0] if result else None


def cas_harness_key(src: Path, closure, compiler: str) -> Optional[str]:
    """Artifact-store key of a test file's `--test-table` IR (AGAST #1915).

    `src` is the file the harness compile reads (test_runner's main-stripped
    copy for ritz0, the test file itself for ritz1) and `closure` its
    transitive imports, as test_runner resolved them. Keyed like a module,
    with `emit: test-table` so it never shares an entry with the file's
    `--no-runtime` object. The -O2 object (compile_ll_to_obj) is stored, as
    for every other module (AGAST #1917; it used to be IR linked at -O0, and
    tests that passed only unoptimised hid real bugs). `artifact: o` keeps
    entries from before that change, which hold IR, from being served.
    None when an import does not parse: compile uncached.
    """
    flags = {"compiler": compiler, "emit": "test-table", "artifact": "o"}
    try:
        flags["producer"] = producers.obj_identity(OBJ_CLANG_FLAGS)   #
    except producers.ProducerError:
        return None
    return _cas_key(src, closure, get_build_cache(compiler), compiler, flags)


# BuildCache is not thread-safe; the regression matrix calls in from a pool.
_CAS_CONTEXT_LOCK = threading.Lock()


def cas_closure(src: Path, project_root: Path) -> List[str]:
    """Transitive imports of `src` (itself excluded), resolved in-process the
    way `ritz0 --project-root <project_root>` resolves them. Raises if the
    file (or an import) does not parse. Scans persist in the per-worktree
    import store, so a later process re-parses only changed files."""
    src = Path(src).resolve()
    cache = get_build_cache("ritz0")
    with _CAS_CONTEXT_LOCK:
        cache.set_import_context(project_root=project_root)
        closure = cache.get_transitive_dependencies(src)
    return sorted(p for p in closure if p != str(src))


def cas_object(src: Path, out_obj: Path, *, project_root: Path,
               env: Optional[dict] = None, timeout: int = 120) -> Optional[str]:
    """Write the ritz0 `--no-runtime` object of `src` to `out_obj`, from the
    shared store or by compiling and storing it (AGAST #1894).

    The key and the object pipeline are exactly compile_binary's (ritz0,
    verify_ir, `compile_ll_to_obj`), so an object built here is a hit for
    build.py, test_runner, the regression matrix and ritz1's Makefile alike.
    Returns None on success, else an error naming the file; on failure
    `out_obj` does not exist and nothing is stored.
    """
    src = Path(src).resolve()
    out_obj = Path(out_obj)
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    cache = get_build_cache("ritz0")
    with _CAS_CONTEXT_LOCK:
        cache.set_import_context(project_root=project_root)
        key = cas_module_key(src, cache, "ritz0")
        material = cas_module_material(src, cache, "ritz0") if key is not None else None
    # The same stem build.py's compile_modules gives it (module_stem), so
    # whichever entry point fills the store first, every fetch of this key
    # is one object: clang's STT_FILE records this `.ll` name.
    ll_path = out_obj.with_name(module_stem(src) + ".ll")

    def compile_it() -> Optional[str]:
        cmd = [sys.executable, str(RITZ0), str(src), "-o", str(ll_path), "--no-runtime",
               "--project-root", str(project_root)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"{src.name}: ritz0 timed out after {timeout}s"
        if r.returncode != 0:
            out_obj.unlink(missing_ok=True)
            return f"{src.name}: ritz0 failed: {r.stderr[-300:]}"
        error = verify_ir(ll_path, src) or compile_ll_to_obj(ll_path, out_obj, src)
        if error:
            out_obj.unlink(missing_ok=True)
        return error

    if key is None:
        return compile_it()

    def build_fn() -> dict:
        error = compile_it()
        if error:
            raise cas.BuildFailed(error)
        return {"ll": ll_path, "o": out_obj}

    # single-flight, so parallel callers missing on one key
    # compile it once between them.
    ident = cas.module_identity(src)
    meta = {"module": ident, "compiler": "ritz0"}
    if material is not None:
        meta["material"] = material
    try:
        # fetch, so a hit gc'd before the copy rebuilds.
        cas.ArtifactStore().fetch(
            key, "o", build_fn, out_obj, identity=ident, meta=meta)
    except cas.BuildFailed as e:
        return str(e)
    return None


def report_compile_failures(failures: List[Tuple[Path, str]], compiler: str) -> None:
    """Print every source file that failed to compile, not just the first.

    AGAST #1286: the per-file compile loops used to `return None` on the first
    non-zero exit, so a project with N independently-broken files only ever
    showed one of them. Combined with the nondeterministic compile order that
    task also fixed, that meant the *same* tree reported a *different* single
    root cause on every run — three distinct "root causes" were observed for
    `tempest` with zero changes in between.

    Reporting all N is what makes the difference visible: with a stable order
    you get the same first error every time, and with this you get the whole
    list, so nobody has to build N times to discover there were N problems.

    Compile failures are independent — each source is compiled from scratch in
    its own subprocess and does not consume the previous file's artifacts — so
    continuing after one failure yields real diagnostics, not cascade noise.

    Args:
        failures: `(source_path, stderr)` pairs, in compile order.
        compiler: Compiler name, for the message (e.g. `ritz0`, `ritz1`).
    """
    if not failures:
        return

    count = len(failures)
    plural = "file" if count == 1 else "files"
    print(f"\n  ✗ {compiler} failed for {count} source {plural}:", file=sys.stderr)
    for src, stderr in failures:
        detail = (stderr or "").strip() or "(no diagnostic output)"
        # Indent every line so multi-line diagnostics stay visually grouped
        # under the file they belong to.
        indented = "\n".join(f"      {line}" for line in detail.splitlines())
        print(f"\n    {src.name}:\n{indented}", file=sys.stderr)
    print(file=sys.stderr)


def ensure_runtime_object(base: Path) -> Optional[Path]:
    """Build a runtime `_start` object from its tracked `.ll` if needed, and
    return the object to link; None once a failure has been reported.

    `base` is `runtime/<shim>.o`, the object rllvm lowers. Under
    RITZ_OBJ_PRODUCER=clang (every producer build, and the back-out switch)
    the shim is lowered to `runtime/<shim>.clang.o` instead
    (`runtime_object_path`): one shared object for both made each kind of
    build rewrite the other's, and a concurrent build linked whichever
    `_start` was there last.

    The runtime objects under `runtime/` are *derived* artifacts: the `.ll`
    sources are tracked in git, the `.o` files are gitignored. Previously
    nothing built them — `runtime/Makefile` existed but no build path ever
    invoked it, so both `build.py` and `ritz1/Makefile` simply asserted the
    `.o` was already on disk and told the user to "run make in runtime/".

    That made a fresh clone unbuildable: every package with
    `link_runtime` failed, and CI (which always starts from a clean
    checkout) could never link a hosted binary. It only appeared to work
    locally because stale `.o` files lingered in developers' trees — which
    is worse than failing, because an edit to a `.ll` shim would silently
    link against a months-old object.

    A derived artifact must be a dependency, not a documented manual step.
    Compile on demand, keyed on the `.ll`'s bytes so repeat builds stay
    free: `<obj>.source` (`runtime_source_path`) holds the sha256 of the
    `.ll` the object was lowered from, the record rz's native
    ensure_runtime_shim keeps too. An mtime says nothing when a changed
    source is older than the object (a copied or restored tree), and a stale
    object carries another branch's syscall numbers into every program.

    AGAST #4808: compiled as a module's `.ll` is (compile_ll_to_obj: rllvm,
    clang on its exit 2), with the shim's flags, `-c` alone. The producer
    that wrote it is in `<obj>.producer` (`runtime_stamp_path`); a missing
    or different stamp rebuilds the shim.
    """
    ll_path = base.with_suffix(".ll")
    if not ll_path.exists():
        print(f"  ✗ Runtime source not found: {ll_path}", file=sys.stderr)
        return None

    try:
        stamp = producers.stamp_text(producers.obj_identity(RUNTIME_OBJ_FLAGS))
        obj_path = runtime_object_path(base, producers.routes_to_rllvm(RUNTIME_OBJ_FLAGS))
    except producers.ProducerError as e:
        print(f"  ✗ Failed to build runtime object {base.name}: {e}", file=sys.stderr)
        return None
    stamp_path = runtime_stamp_path(obj_path)
    source_path = runtime_source_path(obj_path)
    source = hashlib.sha256(ll_path.read_bytes()).hexdigest()

    # Up to date? Nothing to do.
    if (obj_path.exists() and _read_text(stamp_path) == stamp
            and _read_text(source_path) == source):
        return obj_path

    # Build into a private temp file and rename it into place.
    # The object is at a fixed path shared by every concurrent build (xdist
    # workers, parallel rooms' tools): written in place, a second process
    # sees an existing, newer-than-.ll, half-written object and links it.
    # rename() is atomic on one filesystem, hence the same directory.
    obj_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = obj_path.with_name(f".{obj_path.name}.{os.getpid()}.tmp")
    tmp_stamp = stamp_path.with_name(f".{stamp_path.name}.{os.getpid()}.tmp")
    tmp_source = source_path.with_name(f".{source_path.name}.{os.getpid()}.tmp")
    try:
        error = compile_ll_to_obj(ll_path, tmp_path, ll_path, runtime_obj_flags(ll_path))
        if error is not None:
            print(f"  ✗ Failed to build runtime object {obj_path.name}:\n{error}",
                  file=sys.stderr)
            return None
        os.replace(tmp_path, obj_path)
        # The records after the object: a concurrent reader at worst pairs a
        # new object with an old record and rebuilds it, never an old object
        # with a new record (DESIGN "Cache identity").
        tmp_stamp.write_text(stamp)
        os.replace(tmp_stamp, stamp_path)
        tmp_source.write_text(source)
        os.replace(tmp_source, source_path)
    finally:
        tmp_path.unlink(missing_ok=True)
        tmp_stamp.unlink(missing_ok=True)
        tmp_source.unlink(missing_ok=True)
    return obj_path


def runtime_object_path(base: Path, lowered_by_rllvm: bool) -> Path:
    """The object a shim lowered by rllvm (`base`, `runtime/<shim>.o`) or by
    clang alone (`runtime/<shim>.clang.o`) is published as."""
    if lowered_by_rllvm:
        return base
    return base.with_name(base.name.removesuffix(".o") + ".clang.o")


# The shim's object flags: `-c` alone (no -O2, no -fPIC), as `clang -c -o
# <shim>.o <shim>.ll` always compiled it. runtime_obj_flags adds the triple.
RUNTIME_OBJ_FLAGS = ["-c"]

_TRIPLE_LINE = re.compile(r'^target triple = "([^"]+)"$', re.M)


def runtime_obj_flags(ll_path: Path) -> List[str]:
    """RUNTIME_OBJ_FLAGS and `--target=` the triple the shim declares
    (AGAST #4978): the hosted shim's is HOSTED_TRIPLE, harland's
    `x86_64-unknown-none`. Without it clang compiles for its own default
    and warns -Woverride-module."""
    found = _TRIPLE_LINE.search(ll_path.read_text())
    return [*RUNTIME_OBJ_FLAGS, *([f"--target={found.group(1)}"] if found else [])]


def runtime_stamp_path(obj_path: Path) -> Path:
    """`<obj>.producer`: who wrote a runtime shim object (AGAST #4808)."""
    return obj_path.with_name(obj_path.name + ".producer")


def runtime_source_path(obj_path: Path) -> Path:
    """`<obj>.source`: the sha256 of the `.ll` a runtime shim object was
    lowered from."""
    return obj_path.with_name(obj_path.name + ".source")


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text()
    except OSError:
        return None


def _crosses_foreign_symlink(logical: Path, root: Path) -> bool:
    """True if `logical` passes through a symlink that is not an ancestor of
    `root`, i.e. this tree reaches the package through a link another tree
    may share. A symlink above ROOT (a symlinked home or ~/dev) is common to
    the whole tree and splits nothing."""
    root_ancestors = {root, *root.parents}
    for p in (logical, *logical.parents):
        if p in root_ancestors:
            return False
        if p.is_symlink():
            return True
    return False


def get_output_dir(pkg_dir: Path, profile: dict, invoked_as: Path | None = None) -> Path:
    """Get output directory for a build profile.

    Per RFC #109 §3.1:
    - Debug builds → build/debug/
    - Release builds → build/release/

    AGAST #3818: `invoked_as` is the path the package was named by, before
    symlinks were resolved. Overlay roots and worktrees that reach one
    package dir through a symlink would otherwise all link into the one
    `<pkg>/build/<profile>/<bin>`, and a caller running it right after its
    build returned could run the OTHER tree's binary. Such a build writes to
    `ROOT/build/linked/<name>-<hash of the logical path>/<profile>/` instead,
    a dir no other tree writes even if ROOT/build is itself shared.
    """
    if invoked_as is not None:
        logical = Path(os.path.abspath(invoked_as))
        if not logical.is_dir():
            logical = logical.parent     # named by its ritz.toml
        root = Path(os.path.abspath(ROOT))
        if _crosses_foreign_symlink(logical, root):
            key = hashlib.sha256(str(logical).encode()).hexdigest()[:12]
            return root / "build" / "linked" / f"{pkg_dir.name}-{key}" / profile["name"]
    return pkg_dir / "build" / profile["name"]


def invoked_package_path(name_or_path: str | None) -> Path | None:
    """The logical (symlinks unresolved) path a package was named by, for
    get_output_dir. With no name the package is the cwd, whose getcwd() is
    already resolved: take $PWD when it names the same directory."""
    if name_or_path:
        path = Path(name_or_path)
        if not path.exists():
            path = Path.cwd() / name_or_path
        return Path(os.path.abspath(path)) if path.exists() else None
    pwd = os.environ.get("PWD")
    try:
        if pwd and os.path.samefile(pwd, os.getcwd()):
            return Path(pwd)
    except OSError:
        pass
    return None


def ritz1_compile_cmd(compiler: str, src: Path, ll_path: Path,
                      namespaces: dict | None = None,
                      source_roots: list | None = None) -> Optional[list]:
    """The ritz1-family command that compiles one source to LLVM IR.

    ritz1's CLI is minimal: <input> -o <output> [-I <ritz_path>]
    [--target-os <os>] [--target <triple>] [--dep <name>=<dir>]...
    [--source-root <dir>]... It doesn't understand --no-runtime, --deps,
    --sources or --project-root; callers
    append --target-os and --target (Target.compiler_args) when they need them.
    Its default emitter is non-freestanding (no _start embedded), so the
    "--no-runtime" semantics come for free. Import resolution: ritz1 tries
    the `--dep` dirs first, then source_dir, then each `--source-root`, then
    source_dir's ancestors, then RITZ_PATH (see `ritz1_env`). `-I` points at the ritz ROOT so ritzlib/* imports resolve.

    `namespaces` (as for `ritz1_env`) become one `--dep <name>=<path>/<src>`
    per declared source root, in order: ritz0's `--deps` resolution, which
    reads a namespace's `sources`. Without it ritz1 probed only
    <ns>/{lib,src}, so zeus's `examples` root was invisible (AGAST #3825).
    A `!path` entry (ritzlib's `!tests`, AGAST #4864) excludes files from a
    [[lib]] and is no root, so it gets no `--dep`, as ritz0's resolver skips it.

    `source_roots`, the package's own source directories, become one
    `--source-root <dir>` each, in order: what ritz0 gets from `--sources`
    and `--project-root`. A module outside every root (test/support/x.ritz)
    imports one inside (`a.b` in src/a/b.ritz) only through them.

    Returns None (after saying why) if the binary is missing.
    """
    compiler = normalize_compiler(compiler)
    ritz1_bin, make_hint = RITZ1_FAMILY_BINS[compiler]
    if not ritz1_bin.exists():
        print(f"  ✗ {compiler} binary not found at {ritz1_bin}", file=sys.stderr)
        print(f"    Run: cd {ROOT} && {make_hint}", file=sys.stderr)
        return None
    cmd = [str(ritz1_bin), str(src), "-o", str(ll_path), "-I", str(ROOT)]
    for name, spec in (namespaces or {}).items():
        for source in spec.sources:
            if not source.startswith("!"):
                cmd += ["--dep", f"{name}={Path(spec.path) / source}"]
    for root in source_roots or ():
        cmd += ["--source-root", str(root)]
    return cmd


def package_root_dirs(source_roots: list[str] | None, pkg_dir: Path | None) -> list[Path]:
    """The directories `source_roots` name, `!` exclusions skipped: relative
    to `pkg_dir` when there is one, as ritz0's --project-root makes them."""
    return [Path(pkg_dir) / root if pkg_dir else Path(root)
            for root in source_roots or () if not root.startswith("!")]


def ritz1_env(namespaces: dict | None = None) -> dict:
    """Environment for a ritz1-family compile.

    ritz1 needs RITZ_PATH to resolve qualified `ritzlib.*` imports AND
    cross-project imports (`zeus.shm`, `mausoleum.client`). ROOT
    (projects/ritz) lets ritz1 find ritzlib/* and self-host modules;
    ROOT.parent (projects/) lets the subdir-probe resolver find cross-project
    imports like `zeus.shm` → `projects/zeus/lib/shm.ritz`. Any caller-provided
    RITZ_PATH (e.g. `./rz` pre-building a list of workspace roots) is kept,
    after those two. Colon-separated, gcc-style.

    `namespaces` (from `package_import_namespaces`) covers what ritz1's
    minimal CLI can't take as --deps: for each namespace whose directory is
    named after it, the directory's parent is appended, so ritz1's
    `<entry>/<pkg>/{lib,src}/...` probe finds it — including a package
    importing itself by name from outside projects/ (AGAST #1538). They go
    ahead of projects/, so a declared dependency outranks a workspace project
    of its name: examples/test_deps/app's `squeeze` is not projects/squeeze,
    and ritz1 compiled its `import squeeze.gzip` against the latter, leaving
    the calls it lacked to the link (AGAST #3255, which refuses them now).
    Every workspace package's dependencies live in projects/ already, so this
    reorders nothing for them.
    """
    env = os.environ.copy()
    entries = [str(ROOT)]
    for name, spec in (namespaces or {}).items():
        if spec.path.name == name and str(spec.path.parent) not in entries:
            entries.append(str(spec.path.parent))
    for e in [str(ROOT.parent), *env.get("RITZ_PATH", "").split(os.pathsep)]:
        if e and e not in entries:
            entries.append(e)
    env["RITZ_PATH"] = os.pathsep.join(entries)
    return env


# ---------------------------------------------------------------------------
# binary provenance.
#
# The only question the project-level fast path may ask is "was THIS binary
# produced from THESE sources by THIS compiler with THIS link profile?".
# Nothing answered that before: the fast path forgave any source whose mtime
# was `<=` the binary's (so a same-second edit, `cp -p`, `tar -x` or a git
# checkout served a stale binary), and for newer sources it consulted the
# source's own `.ritz.sig` -- which describes the SOURCE, not the binary, and
# is shared by ritz0 and ritz1 (both write it; see ritz0/ritz0.py).
#
# So each link writes `<name>.manifest.json` next to the binary, recording
# the content hash of every source it was built from (in link order), the
# compiler name and hash, the link-relevant profile keys, and the binary's
# own hash. The fast path recomputes that record and compares. mtime is not
# an input at all: sha256 over a package's sources costs milliseconds, which
# is noise next to a ritz0/ritz1 invocation.
# ---------------------------------------------------------------------------

BINARY_MANIFEST_VERSION = 1
_PROFILE_LINK_KEYS = ("opt_level", "debug", "lto")


def binary_manifest_path(bin_path: Path) -> Path:
    """`build/<profile>/<name>` -> `build/<profile>/<name>.manifest.json`."""
    return bin_path.with_name(bin_path.name + ".manifest.json")


def _sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def binary_provenance(sources: list[Path], compiler: str, compiler_hash: str, profile: dict,
                      runtime: list[Path] = ()) -> dict:
    """What a binary linked right now from `sources` would be built from.

    `runtime` lists the `_start` shim sources (`runtime/*.ll`) the link may
    pull in; they are not Ritz sources and not part of the compiler hash, so
    they are recorded separately.

    Hash the sources BEFORE compiling them: if one is edited mid-build, the
    manifest records the pre-edit content and the next build sees a
    mismatch and rebuilds. That's the safe direction. Raises OSError if a
    source is unreadable.
    """
    return {
        "version": BINARY_MANIFEST_VERSION,
        "compiler": compiler,
        "compiler_hash": compiler_hash,
        "profile": {k: profile.get(k) for k in _PROFILE_LINK_KEYS},
        "sources": [[str(Path(s).resolve()), _sha256_file(Path(s))] for s in sources],
        "runtime": [[str(Path(r).resolve()), _sha256_file(Path(r))] for r in runtime],
    }


def hosted_provenance(sources: list[Path], compiler: str, compiler_hash: str, profile: dict,
                      runtime: list[Path] = (), shared_libs: list[str] | None = None,
                      opt_level: int = HOSTED_OPT_LEVEL) -> dict:
    """binary_provenance for a hosted binary, plus its objects' `opt_level`
    when that is not HOSTED_OPT_LEVEL, the program that writes its objects
    and its shim's (AGAST #4808) and the linker (AGAST #4812), so switching either or rebuilding rllvm or rld relinks rather than
    serving the old binary. A non-empty `shared_libs` records clang and
    those `-l` names: that binary is not linked by rld. Raises OSError, or
    producers.ProducerError when rllvm, rld, or clang can't be provided."""
    record = binary_provenance(sources, compiler, compiler_hash, profile, runtime=runtime)
    if opt_level != HOSTED_OPT_LEVEL:
        record["opt_level"] = opt_level
    record["producer"] = {"objects": producers.obj_identity(hosted_obj_flags(opt_level)),
                          "runtime": producers.obj_identity(RUNTIME_OBJ_FLAGS)}
    if shared_libs:
        record["shared_libs"] = list(shared_libs)
        record["linker"] = {"clang": producers.clang_version(), "libs": list(shared_libs),
                            "symbol_scope": "local",
                            "hide": _sha256_file(ROOT / "runtime" / "hosted_hide.ver")}
    else:
        record["linker"] = producers.link_identity()
    return record


def private_output_path(path: Path) -> Path:
    """A temp name next to `path`, unique to this call.

    AGAST #1499: two builds can write one output path (worktrees or overlay
    roots that reach a package through a symlink). A fixed `<name>.tmp`
    lets one build rename the other's half-written file, or fail on a temp
    the other already renamed. Same directory, so `os.replace` is atomic.
    """
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")


def write_binary_manifest(bin_path: Path, provenance: dict,
                          binary_sha256: Optional[str] = None) -> None:
    """Record that the binary with sha256 `binary_sha256` came from
    `provenance`. Without it, hash `bin_path` as it is on disk now, which is
    only right when nothing else can write that path (see publish_binary)."""
    import json
    if binary_sha256 is None:
        binary_sha256 = _sha256_file(bin_path)
    record = dict(provenance, binary_sha256=binary_sha256)
    manifest = binary_manifest_path(bin_path)
    tmp = private_output_path(manifest)
    try:
        tmp.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, manifest)
    finally:
        tmp.unlink(missing_ok=True)


def publish_binary(built: Path, bin_path: Path, provenance: Optional[dict]) -> None:
    """Move the file this build produced (`built`, from private_output_path)
    to `bin_path` and record its provenance.

    AGAST #1499: the hash is taken from `built` before it becomes visible.
    Hashing `bin_path` afterwards would certify whatever another build wrote
    there in between as built from THIS build's sources, and every later
    cached build would serve it. With our own hash, a foreign binary at
    `bin_path` never matches the manifest, so the next build relinks.
    """
    digest = _sha256_file(built)
    os.replace(built, bin_path)
    if provenance is not None:
        write_binary_manifest(bin_path, provenance, binary_sha256=digest)


def binary_is_up_to_date(bin_path: Path, provenance: dict) -> bool:
    """True only if `bin_path`'s manifest proves it was built from `provenance`.

    Every doubt is a rebuild: missing/corrupt manifest, missing binary, a
    binary rewritten by something that did not update the manifest, or an
    unidentifiable compiler (`compute_compiler_hash` failed -> "unknown").
    """
    import json
    if provenance.get("compiler_hash") in (None, "", "unknown"):
        return False
    try:
        recorded = json.loads(binary_manifest_path(bin_path).read_text())
        if not isinstance(recorded, dict):
            return False
        if recorded.pop("binary_sha256", None) != _sha256_file(bin_path):
            return False
    except (OSError, ValueError):
        return False
    return recorded == provenance


@dataclass(frozen=True)
class Target:
    """What a module's object is compiled for (AGAST #1835).

    The per-module stages (discover, emit, verify, `clang -c`, store) are the
    same for every binary; a Target holds what differs between a hosted
    binary and a freestanding one (kernel, bootloader, UEFI app). It replaced
    compile_freestanding_binary's own copy of those stages, which had drifted:
    no compile_ll_to_obj (so no timeout or memory cap), and a return on the
    first clang failure.

    `clang_flags` are a freestanding target's object flags after `-c`;
    `target_os` selects [[target_os = "..."]] code in the compiler.
    `stack_protector` passes the compiler's --stack-protector (AGAST #2590):
    the IR gets `sspstrong`, so the binary must define `__stack_chk_guard`
    and `__stack_chk_fail`.
    `no_red_zone` passes the compiler's --no-red-zone (AGAST #4308): the IR
    gets `noredzone`. The `-mno-red-zone` in `clang_flags` is a frontend
    flag that does nothing for .ll input, so without this harland's functions
    used the red zone.  A freestanding module's `triple` also goes to the
    compiler as --target (AGAST #3488; ritz1's too, #4607): it has to know a
    kernel from a hosted program to choose a trap's stop (ritz_platform_fatal,
    not exit).
    """
    freestanding: bool = False
    clang_flags: Tuple[str, ...] = ()
    target_os: str = ""
    stack_protector: bool = False
    no_red_zone: bool = False
    # The compiler's --target, so it knows the triple:
    # the kernel's traps and asserts must reach ritz_platform_fatal, not an
    # exit syscall.
    triple: str = ""
    # A hosted target's object level; a freestanding one's is in clang_flags.
    hosted_level: int = HOSTED_OPT_LEVEL

    @property
    def obj_flags(self) -> List[str]:
        """The flags compile_ll_to_obj runs clang with."""
        if not self.freestanding:
            return hosted_obj_flags(self.hosted_level)
        return ["-c", *self.clang_flags]

    @property
    def key_flags(self) -> Optional[dict]:
        """cas_module_key's `object_flags`: None for the hosted defaults.
        Unchanged from AGAST #1896, so existing store entries stay valid;
        `stack_protector` and `no_red_zone` appear only when set, for the
        same reason. (`no_red_zone` must be in the key even though
        `-mno-red-zone` already is: entries stored before #4308 hold
        red-zone objects under the key that flag alone produces.)"""
        if not self.freestanding:
            if self.hosted_level == HOSTED_OPT_LEVEL:
                return None
            return {"hosted": True, "clang": self.obj_flags[1:]}
        flags = {"freestanding": True, "target_os": self.target_os,
                 "clang": list(self.clang_flags)}
        if self.stack_protector:
            flags["stack_protector"] = True
        if self.no_red_zone:
            flags["no_red_zone"] = True
        if self.triple:
            flags["target"] = self.triple
        return flags

    def compiler_args(self) -> List[str]:
        """Arguments the compiler (ritz0 or ritz1) takes for this target."""
        args = ["--target-os", self.target_os] if self.target_os else []
        if self.triple:
            args.extend(["--target", self.triple])
        if self.stack_protector:
            args.append("--stack-protector")
        if self.no_red_zone:
            args.append("--no-red-zone")
        return args


HOSTED = Target()


def hosted_target(opt_level: Optional[int]) -> Target:
    """The Target of a hosted [[bin]] that declares `opt_level` (None: HOSTED).
    Raises ValueError for a level outside OPT_LEVELS."""
    if opt_level is None:
        return HOSTED
    if opt_level not in OPT_LEVELS:
        raise ValueError(f"opt-level {opt_level!r} is not one of 0-3")
    return Target(hosted_level=opt_level)


def _deps_json(dependencies: Optional[dict[str, DependencySpec]]) -> str:
    return json.dumps({name: {"path": str(spec.path), "sources": spec.sources}
                       for name, spec in dependencies.items()})


def discover_modules(src_path: Path, *, project_root: Path,
                     dependencies: dict[str, DependencySpec] = None,
                     source_roots: list[str] = None) -> Optional[list[Path]]:
    """Every module `src_path` imports, transitively, imports first and
    `src_path` last (ritz0/list_deps.py, in a subprocess). None once an
    import resolution failure has been reported."""
    result = _list_deps(src_path, project_root=project_root,
                        dependencies=dependencies, source_roots=source_roots)
    if result.returncode != 0:
        print(f"  ✗ import resolution failed: {result.stderr}", file=sys.stderr)
        _REACHED.incomplete = True
        return None
    modules = _listed_modules(result.stdout)
    _REACHED.modules.update(modules)
    return modules


def _list_deps(src_path: Path, *, project_root: Path,
               dependencies: dict[str, DependencySpec] = None,
               source_roots: list[str] = None,
               env: dict = None) -> subprocess.CompletedProcess:
    """ritz0/list_deps.py on `src_path`: its import closure, one per line.

    Served from the closure store while its record holds (AGAST #4775): a
    no-op build then runs no list_deps.py at all. A miss runs it with
    `--record` and records what the closure depends on.
    """
    env = env if env is not None else os.environ
    cmd = [sys.executable, str(RITZ0_DIR / "list_deps.py"), str(src_path),
           "--project-root", str(project_root)]
    if dependencies:
        cmd.extend(["--deps", _deps_json(dependencies)])
    if source_roots:
        cmd.extend(["--sources", json.dumps(source_roots)])
    store = _closure_store()
    # Everything resolution reads besides the files the record hashes. The
    # environment carries RITZ_PATH, and whether interfaces are on.
    key = json.dumps([str(Path(src_path).resolve()), cmd[1:],
                      env.get("RITZ_PATH", ""),
                      env.get(module_interface.DISABLE_ENV, "")])
    files = store.lookup(key)
    if files is not None:
        return subprocess.CompletedProcess(
            cmd, 0, "".join(f"{f}\n" for f in files), "")
    result = bounded_run.step(cmd + ["--record"], capture_output=True,
                              text=True, env=env)
    if result.returncode != 0:
        return result
    try:
        closure = json.loads(result.stdout)
        files = closure["files"]
    except (ValueError, KeyError, TypeError):
        result.returncode = 1
        result.stderr = f"list_deps.py --record printed no closure: {result.stdout!r}"
        return result
    store.record(key, closure)
    result.stdout = "".join(f"{f}\n" for f in files)
    return result


# the closure store, created on first use (it needs ritz0's
# fingerprint). Tests swap in their own.
_CLOSURES: ClosureStore | None = None


def _closure_store() -> ClosureStore:
    """The closure store: beside ritz0's import scans, keyed by its identity."""
    global _CLOSURES
    if _CLOSURES is None:
        ritz0 = get_build_cache("ritz0")
        _CLOSURES = ClosureStore(ritz0.cache_dir, ritz0._get_current_compiler_hash())
    return _CLOSURES


def _listed_modules(stdout: str) -> list[Path]:
    return [Path(f.strip()) for f in stdout.strip().split('\n') if f.strip()]


def ritz_path_for_tests(caller_path: str) -> str:
    """RITZ_PATH for test children: this tree's ROOT first, then the
    caller's entries, deduplicated by resolved path.

    ROOT goes FIRST because import resolution is first-match-wins and a
    leaked RITZ_PATH from a parent shell may point at a *different
    worktree* — its ritzlib must not shadow this tree's when build.py is
    invoked directly (`python3 build.py test ...`, `make test`). This
    matches the ritz1 compile-step ordering ("Put ROOT first (ritzlib
    priority)") elsewhere in this file. ROOT is resolved so symlinked or
    relative spellings of the same directory don't survive as duplicates.
    """
    root_str = str(ROOT.resolve())
    caller_entries = [p for p in caller_path.split(":") if p]
    kept = [p for p in caller_entries if str(Path(p).resolve()) != root_str]
    return ":".join([root_str] + kept)


def test_env_for_files(use_cache: bool = True) -> dict:
    """Environment for `ritz0 --test` children.

    Preserve any caller-provided RITZ_PATH — the workspace `rz` CLI builds a
    per-project dependency path list and passes it down; this used to
    REPLACE it with just the ritz root, silently breaking `lib.*` imports
    from path-dependencies in tests (AGAST #1324).

    `use_cache=False` (`build.py test --no-cache`) sets test_runner's
    RITZ_NO_CAS too, so the test binaries' objects and harness are compiled,
    not served from the artifact store: the flag only reached the package
    build, and a stale store object kept failing a test link (AGAST #4626).
    """
    test_env = os.environ.copy()
    test_env["RITZ_PATH"] = ritz_path_for_tests(test_env.get("RITZ_PATH", ""))
    if not use_cache:
        test_env["RITZ_NO_CAS"] = "1"  # test_runner.NO_CAS_ENV
    return test_env


def test_reached_modules(pkg_dir: Path, config: dict, *,
                         dependencies: dict[str, DependencySpec] = None,
                         source_roots: list[str] = None) -> set[Path]:
    """Every module the package's test files import, transitively.

    `rz test` compiles these, so none is silently uncompiled: sage's lexer
    and parser are a library only its tests use (AGAST #2210). Resolved as
    `ritz0 --test` runs a test file: from pkg_dir, with the test RITZ_PATH.
    A test file whose imports do not resolve adds nothing: `rz test`
    already fails it with the reason.
    """
    try:
        tests = discover_test_files(pkg_dir, config)
    except StrayTestsDirError:
        return set()
    env = test_env_for_files()
    reached: set[Path] = set()
    for tfile in tests:
        result = _list_deps(tfile, project_root=pkg_dir, dependencies=dependencies,
                            source_roots=source_roots, env=env)
        if result.returncode == 0:
            reached.update(_listed_modules(result.stdout))
    return reached


class _ReachedModules:
    """Every module a target of the package being built reached (AGAST #2210).

    discover_modules adds each import closure and build_package the [[lib]]
    modules; build_package then reports the src/ modules missing from it.
    `incomplete` once any import resolution failed: the closure that failed
    is unknown, so nothing may then be called an orphan.
    """

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.modules: set[Path] = set()
        self.incomplete = False


_REACHED = _ReachedModules()


def _nested_package_dirs(src_dir: Path) -> list[Path]:
    """Dirs under `src_dir` holding their own ritz.toml: another package."""
    return [m.parent for m in src_dir.rglob("ritz.toml")]


def orphaned_modules(pkg_dir: Path, reached) -> list[Path]:
    """The pkg_dir/src/**/*.ritz modules no target compiled, sorted.

    `rz build` compiles only what an entry point imports, so a module
    nothing imports is never compiled and the build stays green: nexus's
    repos/, presenters/ and wiki_service could not even parse, unnoticed
    (AGAST #2210). Not orphans: `reached` (compared resolved), a module
    with a [[test]] fn (`rz test` compiles it, AGAST #3279) and a nested
    package's files.
    """
    src_dir = pkg_dir / "src"
    if not src_dir.is_dir():
        return []
    seen = {Path(p).resolve() for p in reached}
    nested = _nested_package_dirs(src_dir)
    orphans = []
    for f in sorted(src_dir.rglob("*.ritz")):
        if f.resolve() in seen or any(f.is_relative_to(d) for d in nested):
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if any(line.strip() == "[[test]]" for line in text.splitlines()):
            continue
        orphans.append(f)
    return orphans


def module_compile_cmd(compiler: str, src: Path, ll_path: Path, target: Target, *,
                       dependencies: dict[str, DependencySpec] = None,
                       source_roots: list[str] = None,
                       pkg_dir: Path = None) -> Optional[list]:
    """The command that emits `src`'s IR to `ll_path` with no runtime.
    None when the ritz1-family compiler cannot be used (already reported)."""
    if compiler.startswith("ritz1"):
        # ritz1 emits no _start by default, which is what --no-runtime asks
        # of ritz0.
        cmd = ritz1_compile_cmd(compiler, src, ll_path, dependencies,
                                package_root_dirs(source_roots, pkg_dir))
        if cmd is None:
            return None
    else:
        cmd = [sys.executable, str(RITZ0), str(src), "-o", str(ll_path), "--no-runtime"]
        # Pass dependencies if any
        if dependencies:
            cmd.extend(["--deps", _deps_json(dependencies)])
        # Pass source roots if any (for import resolution)
        if source_roots:
            cmd.extend(["--sources", json.dumps(source_roots)])
        # Pass project root (package directory) for source root resolution
        if pkg_dir:
            cmd.extend(["--project-root", str(pkg_dir)])
    return cmd + target.compiler_args()


def module_stem(src: Path) -> str:
    """The `.ll`/`.o` file stem a module gets in a build's artifact directory.

    Hashed so two `sys.ritz` cannot collide.  The hash covers
    `cas.file_anchor`'s key where the source has one -- `pkg/<name>/<path>`
    in a package, else the path below its checkout or workspace root -- so
    the name is the same in every worktree, the builder image's `git archive`
    and an installed package (AGAST #5187, as `module_identity` already is).
    It matters beyond the file name: clang records the `.ll`'s name in the
    object's STT_FILE symbol (and `ar` in an archive member name), so a name
    that followed the absolute path made the same module's object differ
    between checkouts and the store serve either (AGAST #4865, #5187).
    Outside any checkout or package the absolute path is the only unique
    key, so it is hashed as before.
    """
    resolved = Path(src).resolve()
    kind, key = cas.file_anchor(str(resolved))
    name_key = key if kind in ("pkg", "git") else str(resolved)
    return f"{resolved.stem}_{hashlib.md5(name_key.encode()).hexdigest()[:8]}"


# How many modules compile_modules compiles at once: `build.py build -j N`
# sets it; `rz` passes its own -j down to a one-package build and 1 to each
# unit of an `--all` pool, which already fills the machine.
BUILD_JOBS_ENV = "RITZ_BUILD_JOBS"


def module_jobs() -> int:
    """RITZ_BUILD_JOBS, else the CPU count."""
    return _env_int(BUILD_JOBS_ENV, os.cpu_count() or 1)


class _WorkerStderr:
    """sys.stderr while modules compile on worker threads. A worker that has
    called `capture()` has its lines kept for it, so the build prints each
    module's lines in source order, as a serial build does; any other thread
    writes straight through."""

    def __init__(self, stream):
        self.stream = stream
        self._local = threading.local()

    def capture(self) -> None:
        self._local.lines = []

    def release(self) -> str:
        lines, self._local.lines = self._local.lines, None
        return "".join(lines)

    def write(self, text: str) -> int:
        lines = getattr(self._local, "lines", None)
        if lines is None:
            return self.stream.write(text)
        lines.append(text)
        return len(text)

    def flush(self) -> None:
        if getattr(self._local, "lines", None) is None:
            self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


_WORKER_STDERR_LOCK = threading.Lock()
_WORKER_STDERR_USERS = 0


@contextlib.contextmanager
def _worker_stderr():
    """Install one `_WorkerStderr` as sys.stderr for as long as any
    compile_modules is running on workers, and yield it."""
    global _WORKER_STDERR_USERS
    with _WORKER_STDERR_LOCK:
        if _WORKER_STDERR_USERS == 0:
            sys.stderr = _WorkerStderr(sys.stderr)
        _WORKER_STDERR_USERS += 1
        proxy = sys.stderr
    try:
        yield proxy
    finally:
        with _WORKER_STDERR_LOCK:
            _WORKER_STDERR_USERS -= 1
            if _WORKER_STDERR_USERS == 0:
                sys.stderr = proxy.stream


def compile_modules(sources: list[Path], artifact_dir: Path, *, cache, store, use_cache: bool,
                    compiler: str, dependencies: dict[str, DependencySpec] = None,
                    source_roots: list[str] = None, pkg_dir: Path = None,
                    target: Target = HOSTED) -> Optional[list[Path]]:
    """Compile each source to a `target` object in `artifact_dir`, through
    the store.

    All sources are compiled with --no-runtime; a binary gets _start from the
    runtime .o at link time. Every source is attempted, so one run reports
    every broken module (AGAST #1286), whether the compiler or clang rejects
    it. `source_roots` and `pkg_dir` are passed to ritz0 as given (`pkg_dir`
    as --project-root; a freestanding build passes absolute roots and none).

    Up to `module_jobs()` modules compile at once. Each module's compile is
    its own process and reads no other module's output, so they are
    independent; what a module prints is held until the modules before it
    have printed, so the build's output is the serial build's.

    Returns the objects in source order, or None once the failures have been
    reported.
    """
    # The keys first, on this thread: the import cache behind them is not
    # thread-safe.
    modules = [_ModuleJob.plan(src, artifact_dir, cache=cache, use_cache=use_cache,
                               compiler=compiler, target=target)
               for src in sources]

    def compile_one(job):
        return job.compile(store, compiler=compiler, dependencies=dependencies,
                           source_roots=source_roots, pkg_dir=pkg_dir, target=target)

    link_files = []
    compile_failures: List[Tuple[Path, str]] = []
    obj_failures: List[str] = []  #

    def take(job, failure) -> bool:
        """File one module's outcome. False when the build cannot go on."""
        if failure is None:
            link_files.append(job.obj_path)
            return True
        kind, msg = failure
        if kind == "no-compiler":
            return False
        if kind == "obj":
            obj_failures.append(msg)
        else:
            # collect and keep going so every broken file is
            # reported, not just whichever one happened to be compiled
            # first. Checked after the loop, before linking.
            compile_failures.append((job.src, msg))
        return True

    jobs = min(module_jobs(), len(modules))
    if jobs <= 1:
        for job in modules:
            if not take(job, compile_one(job)):
                return None
    else:
        with _worker_stderr() as stderr, \
                concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            def captured(job):
                stderr.capture()
                try:
                    return compile_one(job), None, stderr.release()
                except Exception as e:  # re-raised on the calling thread
                    return None, e, stderr.release()

            futures = [pool.submit(captured, job) for job in modules]
            for job, future in zip(modules, futures):
                failure, error, printed = future.result()
                stderr.write(printed)
                if error is not None:
                    pool.shutdown(cancel_futures=True)
                    raise error
                if not take(job, failure):
                    pool.shutdown(cancel_futures=True)
                    return None

    # every source has now been attempted. If any failed,
    # report them all and stop before linking — linking a partial set of
    # objects would only produce confusing undefined-symbol errors on top
    # of the real diagnostics.
    if compile_failures or obj_failures:
        report_compile_failures(compile_failures, compiler)
        report_obj_failures(obj_failures)
        return None
    return link_files


@dataclass
class _ModuleJob:
    """One module of a compile_modules call: where its IR and object go and
    its store key (None when the store is not used)."""
    src: Path
    ll_path: Path
    obj_path: Path
    cas_key: str | None
    cas_material: dict | None

    @classmethod
    def plan(cls, src: Path, artifact_dir: Path, *, cache, use_cache: bool,
             compiler: str, target: Target) -> "_ModuleJob":
        # A stable name for this module's .ll/.o (module_stem): clang records
        # it in the object's STT_FILE symbol and `ar` the member name, so a
        # worktree, the builder image and an installed copy must name it
        # alike for their objects to be the same bytes.
        src_name = module_stem(src)
        # the shared content-addressed store. A hit is an
        # object compiled from exactly this source and import closure, by
        # this compiler, with these flags: in this worktree or any other.
        # It replaces the per-worktree .ritz-cache objects (and the
        # .bc/.ll tiers, which a hit on the .o always made unreachable).
        cas_key = (cas_module_key(src, cache, compiler, target.key_flags)
                   if use_cache else None)
        # the key's material, recorded in the store's meta so a
        # later miss of this module names why its key is new.
        cas_material = (cas_module_material(src, cache, compiler, target.key_flags)
                        if cas_key is not None else None)
        return cls(src, artifact_dir / f"{src_name}.ll", artifact_dir / f"{src_name}.o",
                   cas_key, cas_material)

    def compile(self, store, *, compiler: str, dependencies, source_roots,
                pkg_dir, target: Target) -> tuple | None:
        """Fetch or compile this module's object. None on success, else
        ("compile" | "obj" | "no-compiler", msg). Safe on a worker thread."""
        if self.cas_key is None:
            return self._emit(compiler=compiler, dependencies=dependencies,
                              source_roots=source_roots, pkg_dir=pkg_dir, target=target)

        def build_fn():
            failure = self._emit(compiler=compiler, dependencies=dependencies,
                                 source_roots=source_roots, pkg_dir=pkg_dir, target=target)
            if failure is not None:
                raise cas.BuildFailed(failure)
            return {"ll": self.ll_path, "o": self.obj_path}
        # single-flight. A hit, or a key another process (or
        # thread) is compiling right now, is copied; only a caller that
        # still misses under the key's lock compiles.
        ident = cas.module_identity(self.src)
        meta = {"module": ident, "compiler": compiler}
        if self.cas_material is not None:
            meta["material"] = self.cas_material
        if target.freestanding:
            meta["freestanding"] = target.key_flags
        try:
            # fetch, so a hit gc'd before the copy rebuilds.
            store.fetch(self.cas_key, "o", build_fn, self.obj_path, identity=ident, meta=meta)
        except cas.BuildFailed as e:
            return e.args[0]
        return None

    def _emit(self, *, compiler: str, dependencies, source_roots, pkg_dir,
              target: Target) -> tuple | None:
        """Emit, verify and `clang -c` this module into obj_path.
        None on success, else ("compile" | "obj" | "no-compiler", msg)."""
        compile_cmd = module_compile_cmd(
            compiler, self.src, self.ll_path, target, dependencies=dependencies,
            source_roots=source_roots, pkg_dir=pkg_dir)
        if compile_cmd is None:
            return ("no-compiler", "")

        env = ritz1_env(dependencies) if compiler.startswith("ritz1") else os.environ.copy()
        result = bounded_run.step(compile_cmd, capture_output=True, text=True, env=env)
        if result.returncode != 0:
            return ("compile", result.stderr)
        relay_compiler_warnings(result.stderr)

        # verify before clang, and before the .ll is cached.
        # Caching invalid IR would make the bug survive a rebuild and then
        # reappear on a machine whose clang is stricter, which is exactly
        # the failure mode this is here to kill.
        ir_error = verify_ir(self.ll_path, self.src)
        if ir_error is not None:
            return ("compile", ir_error)

        # Pre-compile freshly emitted .ll to .o.  Without
        # this, the link step pays for full IR lowering on every file
        # (cached or not).  Caching the .o means subsequent rebuilds —
        # even ones that re-invoke ritz1 — skip clang's slow path.
        #
        # there is deliberately no .bc / .ll fallback here.
        # Swallowing a failed (or capped) -O2 compile and linking the
        # .ll instead would hide the failure for a whole gate.
        obj_error = compile_ll_to_obj(self.ll_path, self.obj_path, self.src, target.obj_flags)
        if obj_error is not None:
            return ("obj", obj_error)
        return None


def rld_link(mode: list[str], out: Path, inputs: list[Path]) -> bool:
    """`rld <mode> -o out <inputs>` (projects/rld): the objects, then the
    packages' archives, which rld resolves as one group, so no
    --start-group. A failure is reported and fails the link, with no
    fallback; RITZ_LINK_PRODUCER=ld is the switch back. False once
    reported."""
    try:
        rld = producers.tool("rld")
    except producers.ProducerError as e:
        print(f"  ✗ no linker: {e}", file=sys.stderr)
        return False
    link_cmd = [str(rld), *mode, "-o", str(out), *[str(i) for i in inputs]]
    if os.environ.get("RITZ_DEBUG"):
        print(f"  [DEBUG] Full command: {' '.join(link_cmd)}")
    result = bounded_run.step(link_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ✗ rld linking failed: {result.stderr}", file=sys.stderr)
        return False
    return True


def link_producer() -> Optional[str]:
    """producers.link_producer(), or None once its error is reported."""
    try:
        return producers.link_producer()
    except producers.ProducerError as e:
        print(f"  ✗ no linker: {e}", file=sys.stderr)
        return None


_LIB_NAME = re.compile(r"[A-Za-z0-9_.+-]+\Z")


def link_hosted(bin_path: Path, runtime_obj: Path, link_files: list[Path],
                profile: dict, archives: list[Path] = (),
                shared_libs: list[str] | None = None) -> bool:
    """Link a hosted binary: the runtime `_start` object, then the module
    objects, then the packages' `archives` in one group (package_link: no
    order between them, and a member is pulled only for a symbol nothing
    before it defines), with `rld --hosted` (AGAST #4812). Under
    RITZ_LINK_PRODUCER=ld, with clang (gcc if absent) and the profile's
    options. A non-empty `shared_libs` cannot go through rld (it records no
    DT_NEEDED): clang or gcc links `-no-pie -nostdlib` plus `-l` for each
    name and the system dynamic linker. The runtime object is not PIC, so
    the binary is not PIE. False once a failure has been reported.
    The caller prints the `link <name>` stage; `bin_path` is the private
    output, whose file name is not the target's."""
    print(f"  ⚡ Linking {len(link_files)} object files...")
    if os.environ.get("RITZ_DEBUG"):
        for lf in link_files:
            print(f"    - {lf}")
    libs = list(shared_libs or [])
    producer = link_producer()
    if producer is None:
        return False
    if producer == "rld" and not libs:
        # -march, -O, -g and -flto do not change the file a link of plain
        # ELF objects writes (razm/DESIGN.md "Outputs"): rld takes none.
        return rld_link(["--hosted", "--gc-sections"], bin_path,
                        [runtime_obj, *link_files, *archives])
    # Try clang first, fall back to gcc
    if shutil.which("clang"):
        linker_name = "clang"
    elif shutil.which("gcc"):
        linker_name = "gcc"
    else:
        print("  ✗ Neither clang nor gcc found in PATH", file=sys.stderr)
        return False

    # Link: runtime.o + all objects -> binary, with profile-specific options.
    # -march=native enables CPU-specific features (SHA-NI, AES-NI, etc.) for code generation
    # -msha matches the per-object compile flag
    # Shared libs: the runtime object is built with -c and is not PIC, so
    # -pie is unsafe. --no-as-needed keeps libvulkan even if a ctor is the
    # only reason it must load. The dynamic linker runs libc constructors
    # before the Ritz _start. The version script makes this binary's symbols
    # local, so the library binds libc rather than a same-named ritzlib fn.
    if libs:
        for name in libs:
            if _LIB_NAME.fullmatch(name) is None:
                print(f"  ✗ shared library name {name!r} is not a -l name",
                      file=sys.stderr)
                return False
        hide = ROOT / "runtime" / "hosted_hide.ver"
        link_cmd = [linker_name, "-no-pie", str(runtime_obj),
                    *[str(f) for f in link_files],
                    *archive_group(archives, "-Wl,"),
                    "-o", str(bin_path), "-nostdlib", "-Wl,--no-as-needed",
                    *[f"-l{name}" for name in libs],
                    "-Wl,-dynamic-linker,/lib64/ld-linux-x86-64.so.2",
                    f"-Wl,--version-script,{hide}"]
    else:
        link_cmd = [linker_name, str(runtime_obj), *[str(f) for f in link_files],
                    *archive_group(archives, "-Wl,"),
                    "-o", str(bin_path), "-nostdlib", "-march=native", "-msha",
                    f"-O{profile.get('opt_level', 0)}"]
        if profile.get("debug", True):
            link_cmd.append("-g")
        if profile.get("lto", False):
            link_cmd.append("-flto")

    if os.environ.get("RITZ_DEBUG"):
        print(f"  [DEBUG] Link cmd: {' '.join(link_cmd[:5])}... ({len(link_files)} files)")
        print(f"  [DEBUG] Full command: {' '.join(link_cmd)}")

    result = bounded_run.step(link_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ✗ {linker_name} linking failed: {result.stderr}", file=sys.stderr)
        return False
    return True


def archive_group(archives: list[Path], prefix: str = "") -> list[str]:
    """`--start-group <archives> --end-group` (each flag `prefix`ed, `-Wl,`
    through a compiler driver), or nothing when there is no archive."""
    if not archives:
        return []
    return [f"{prefix}--start-group", *[str(a) for a in archives], f"{prefix}--end-group"]


def find_archiver() -> Optional[str]:
    """llvm-ar (any version), else ar; None when neither is on PATH."""
    return shutil.which(find_llvm_tool("llvm-ar")) or shutil.which("ar")


def write_archive(archive: Path, objects: list[Path]) -> Optional[str]:
    """`ar rcs` `objects`, in order, into a fresh `archive`. An error, or None."""
    archiver = find_archiver()
    if archiver is None:
        return "Neither llvm-ar nor ar found in PATH"
    archive.unlink(missing_ok=True)
    result = bounded_run.step([archiver, "rcs", str(archive), *[str(o) for o in objects]],
                              capture_output=True, text=True)
    if result.returncode != 0:
        return f"{archiver} failed: {result.stderr}"
    return None


def plan_packages(sources: list[Path], cache: BuildCache, compiler: str, *,
                  key_flags: Optional[dict] = None, use_cache: bool = True,
                  dependencies: dict[str, DependencySpec] = None) -> package_link.Plan:
    """package_link.plan for a build whose import context `cache` holds:
    which packages' archives this link takes, and which it compiles."""
    return package_link.plan(
        sources, key_of=lambda p: cas_module_key(p, cache, compiler, key_flags),
        compiler=compiler, compiler_fp=cache._get_current_compiler_hash(),
        key_flags=key_flags, use_cache=use_cache,
        forced=package_link.forced_source_dirs(dependencies))


def link_inputs(plan: package_link.Plan, sources: list[Path], objects: list[Path],
                artifact_dir: Path) -> Optional[list[Path]]:
    """The objects of `plan.own` (`objects` are those of `plan.compiled`
    sources, in order), after writing each refused package's scratch
    archive into `artifact_dir/<n>/` (package_link.Swap.scratch_order). None
    once a failure has been reported."""
    by_src = {Path(s).resolve(): o for s, o in zip(plan.compiled(sources), objects)}
    for i, swap in enumerate(plan.swaps):
        if swap.prebuilt:
            continue
        out = artifact_dir / f"pkg{i}" / f"lib{swap.info.name}.a"
        out.parent.mkdir(parents=True, exist_ok=True)
        error = write_archive(out, swap.scratch_order(
            {m: by_src[Path(m).resolve()] for m in swap.modules}))
        if error:
            print(f"  ✗ lib{swap.info.name}: {error}", file=sys.stderr)
            return None
        swap.scratch = out
    return [by_src[Path(s).resolve()] for s in plan.own]


def compile_package_objects(plan: package_link.Plan, all_sources: list[Path],
                            artifact_dir: Path, **compile_kw) -> Optional[list[Path]]:
    """Report each package's swap, compile what `plan` leaves to compile
    (compile_modules, `compile_kw` passed on) and return the objects the
    link takes beside `plan.archives()`. None once a failure is reported."""
    for swap in plan.swaps:
        print(swap.note())
    compiled = plan.compiled(all_sources)
    if compile_kw.get("target", HOSTED).freestanding:
        print(f"  Compiling {len(compiled)} Ritz source file(s)...")
    objects = compile_modules(compiled, artifact_dir, **compile_kw)
    if objects is None:
        return None
    return link_inputs(plan, all_sources, objects, artifact_dir)


def compile_binary(name: str, src_path: Path, out_dir: Path, additional_sources: list[Path] = None, keep_artifacts: bool = False, use_cache: bool = True, profile: dict = None, dependencies: dict[str, DependencySpec] = None, pkg_dir: Path = None, source_roots: list[str] = None, compiler: str = "ritz0", entry: str = "", entry_fn: str = "main", on_rebuild=None, shared_libs: list[str] | None = None, opt_level: Optional[int] = None) -> Path:
    """Compile Ritz source file(s) to a binary.

    Args:
        name: Name of the output binary
        src_path: Main source file (entry point with main())
        out_dir: Directory to place the binary
        additional_sources: Additional .ritz files to compile and link (deprecated, use imports)
        keep_artifacts: If True, keep .ll files in build/ for debugging
        use_cache: If True, use build cache to skip unchanged files
        profile: Build profile dict with opt_level, debug, lto settings (RFC #109)
        dependencies: RFC #109 dependency specs for namespace resolution
        pkg_dir: Package directory for project root (defaults to ROOT for standalone builds)
        source_roots: List of source directories to search for imports (e.g., ["src", "kernel/src"])
        on_rebuild: Optional zero-arg callable, invoked once just before real
            compile/link work starts. NOT invoked when the binary is proven up
            to date (AGAST #1382), so the caller can tell "rebuilt" from
            "already up to date" and never report work it did not do.
        opt_level: The [[bin]]'s declared object level (hosted_target)

    Uses separate compilation model:
    1. Discover all source files via import resolution
    2. Compile each source file to .ll (functions from current file: define, imports: declare)
    3. Convert .ll to .bc (bitcode) for faster linking (RFC #109 Phase 3)
    4. Link all .bc files together with clang/gcc

    Uses gcc for linking when clang is not available.
    """

    # Default profile if not specified
    if profile is None:
        profile = {"name": "debug", "opt_level": 0, "debug": True, "lto": False}
    bin_path = out_dir / name
    try:
        target = hosted_target(opt_level)
    except ValueError as e:
        print(f"  ✗ {name}: {e}", file=sys.stderr)
        return None

    # The build cache (namespaced per compiler) holds the import scans that
    # key each module in the CAS, and the compiler fingerprint.
    cache = get_build_cache(compiler)

    # If the compiler differs from the one the cache last recorded (ritz0
    # source edited, ritz1 binary rebuilt, etc.), drop the import scans.
    # See `BuildCache.invalidate_if_compiler_changed`.
    #
    # We also remember the verdict locally: if the compiler changed, the
    # already-linked `bin_path` is stale too (it was linked from objects
    # the previous compiler produced), so the project-level fast path below
    # must NOT return it. The fast path only re-uses `bin_path` when the
    # compiler is unchanged.
    compiler_changed = cache.invalidate_if_compiler_changed() if use_cache else False

    # compiled modules come from, and go to, the shared store.
    store = cas.ArtifactStore()

    # Pass the package directory as project root (fallback to ritz ROOT for
    # standalone builds), so ritzlib resolves the same way for every
    # dependency.
    project_root = pkg_dir if pkg_dir else ROOT
    # the per-module cache must resolve imports exactly as
    # list_deps does, or modules found via source roots / dependency
    # namespaces drop out of its import graph.
    cache.set_import_context(
        project_root=project_root,
        dependencies={n: (s.path, s.sources) for n, s in (dependencies or {}).items()},
        source_roots=source_roots,
    )
    all_sources = discover_modules(src_path, project_root=project_root,
                                   dependencies=dependencies, source_roots=source_roots)
    if all_sources is None:
        return None

    # Add any explicit additional sources (for backwards compatibility)
    if additional_sources:
        for src in additional_sources:
            if src not in all_sources:
                all_sources.insert(-1, src)  # Insert before main

    # project-level fast path. Skip emit/link entirely
    # only when the binary's manifest proves it was built from exactly the
    # current content of every transitive source, by the current compiler
    # (name + hash: editing a ritz0 codegen file or rebuilding ritz1 changes
    # it), with the current link profile. See `binary_is_up_to_date`.
    #
    # mtime is deliberately NOT consulted: `<=` forgave same-second edits and
    # older-mtime restores (cp -p, tar -x, git ops), and the `.ritz.sig`
    # next to each source answers a question about the source, not about
    # this binary. A bare `touch` still hits the fast path because content
    # is what's compared. `use_cache` gates it so debug runs always rebuild.
    # each package's prebuilt archive, or why not.
    packages_plan = plan_packages(all_sources, cache, compiler, key_flags=target.key_flags,
                                  use_cache=use_cache, dependencies=dependencies)
    try:
        provenance = hosted_provenance(
            all_sources, compiler, cache._get_current_compiler_hash(), profile,
            runtime=[ll for ll in (RITZ_START.with_suffix(".ll"),) if ll.exists()],
            shared_libs=shared_libs, opt_level=target.hosted_level)
        if packages_plan.swaps:
            provenance["archives"] = packages_plan.records()
    except (OSError, producers.ProducerError):
        provenance = None
    if (use_cache and provenance is not None and not compiler_changed
            and binary_is_up_to_date(bin_path, provenance)):
        return bin_path

    # The entry contract's parse half, once the up-to-date shortcut has
    # committed to a rebuild: a no-op build never parses, and a
    # declared entry function the source does not define still fails here.
    error = _entry_function_missing(entry, entry_fn, src_path, pkg_dir)
    if error is not None:
        print(f"  ✗ {error}", file=sys.stderr)
        return None

    # No need to delete the old manifest here: it records the binary's own
    # sha256, so a failed or interrupted link that disturbs `bin_path` can
    # never match it, and a build that fails before linking leaves the old
    # binary/manifest pair consistent.
    if on_rebuild is not None:
        on_rebuild()
    print(f"  compile {name}")

    # Use build/ directory for artifacts if keeping them, otherwise temp
    if keep_artifacts:
        artifact_dir = ROOT / "build"
        artifact_dir.mkdir(exist_ok=True)
    else:
        artifact_dir = scratch_dir(cache)

    # One entry path: the same `_start` whatever shape `main` has, built on
    # demand from its tracked .ll.
    runtime_obj = ensure_runtime_object(RITZ_START)
    if runtime_obj is None:
        return None

    try:
        link_files = compile_package_objects(
            packages_plan, all_sources, artifact_dir, cache=cache, store=store,
            use_cache=use_cache, compiler=compiler, dependencies=dependencies,
            source_roots=source_roots, pkg_dir=pkg_dir, target=target)
        if link_files is None:
            return None

        # Link to a private name, then publish it with its own hash.
        linked = private_output_path(bin_path)
        try:
            print(f"  link {name}")
            if not link_hosted(linked, runtime_obj, link_files, profile,
                               archives=packages_plan.archives(),
                               shared_libs=shared_libs):
                return None
            publish_binary(linked, bin_path, provenance)
        finally:
            linked.unlink(missing_ok=True)
        return bin_path
    finally:
        # Clean up temp directory if not keeping artifacts
        # Disable cleanup temporarily for debugging
        if os.environ.get("RITZ_KEEP_TEMP"):
            print(f"  [DEBUG] Keeping temp dir: {artifact_dir}")
        elif not keep_artifacts and artifact_dir.exists():
            shutil.rmtree(artifact_dir, ignore_errors=True)


# exit code for "every failure was a missing toolchain binary".
# The room gate runs `rz build --all`; on a machine without lld-link, harland's
# UEFI loader cannot link. Exit 1 there would read as a regression, and
# excusing it would read as a pass -- it is neither, so it gets its own code.
EXIT_SETUP = 3

# Targets in this process that failed only because a tool is absent:
# target name -> tool. build_package() moves each into its result.
_SETUP_MISSES: dict[str, str] = {}


def record_setup_miss(target: str, tool: str) -> None:
    """Mark `target`'s failure as the environment's fault (missing `tool`)."""
    _SETUP_MISSES[target] = tool


def find_llvm_tool(name: str) -> str:
    """Find LLVM tool, trying versioned names."""
    import shutil as shutil_mod
    # For lld, prefer ld.lld over the generic wrapper, fall back to GNU ld
    if name == "lld":
        if shutil_mod.which("ld.lld"):
            return "ld.lld"
        for ver in ["20", "19", "18", "17", "16", "15"]:
            if shutil_mod.which(f"ld.lld-{ver}"):
                return f"ld.lld-{ver}"
        # Fall back to GNU ld if LLD is not available
        if shutil_mod.which("ld"):
            return "ld"
    # Try unversioned first
    if shutil_mod.which(name):
        return name
    # Try common version suffixes
    for ver in ["20", "19", "18", "17", "16", "15", "14"]:
        versioned = f"{name}-{ver}"
        if shutil_mod.which(versioned):
            return versioned
    # Not found
    return name  # Will fail later with helpful error


def modules_for_target(lib: LibraryConfig, pkg_dir: Path, target: Target) -> list[Path]:
    """The modules of `lib` that compile for `target`'s OS.

    `only_for` gives a module to one target OS alone; a build for any other
    target leaves it out, as `packages.archive_modules` leaves it out of a
    freestanding archive. `pkg_dir` is what the manifest's module paths are
    relative to.
    """
    return lib.modules_for_os(pkg_dir, target.target_os or "linux")


def compile_library(lib: LibraryConfig, out_dir: Path, *, keep_artifacts: bool = False,
                    use_cache: bool = True, dependencies: dict[str, DependencySpec] = None,
                    pkg_dir: Path = None, source_roots: list[str] = None,
                    compiler: str = "ritz0", on_rebuild=None,
                    members: Optional[dict] = None,
                    target: Target = HOSTED) -> Optional[Path]:
    """Compile a [[lib]] into `out_dir/lib<name>.a`. None on failure.

    `target` decides the objects' flags, hence their keys: HOSTED by
    default, a freestanding profile's when `rz pack` archives one (AGAST
    #4867).

    The archive holds this package's modules only. A module's imports are
    compiled by whichever binary links them, so the archive's undefined
    symbols are its dependencies, as for any static library. A module the
    lib's `only_for` gives to another target OS is not part of `target`'s
    archive and is not compiled.

    `on_rebuild` is as for compile_binary (AGAST #1382): not invoked when the
    archive is proven up to date.

    `members`, a dict, is filled with `{module: {"key", "object_sha256",
    "member"}}`: its CAS key, its object's sha256 and that object's member
    name in the archive (`rz pack`'s stamps, packages.py, AGAST #4865). It
    needs every key, so the build fails when a module can't be keyed, and it
    always compiles: the up-to-date shortcut has no objects to hash.
    """
    archive = out_dir / f"lib{lib.name}.a"
    cache = get_build_cache(compiler)
    compiler_changed = cache.invalidate_if_compiler_changed() if use_cache else False
    store = cas.ArtifactStore()
    cache.set_import_context(
        project_root=pkg_dir if pkg_dir else ROOT,
        dependencies={n: (s.path, s.sources) for n, s in (dependencies or {}).items()},
        source_roots=source_roots,
    )

    # A module's store key covers its source, its import closure, the compiler
    # and the object flags, so equal keys prove equal objects. Keys go in the
    # manifest instead of file hashes because no entry point names the closure.
    # None means the module could not be scanned; the compile reports why.
    modules = modules_for_target(lib, pkg_dir if pkg_dir else ROOT, target)
    provenance = None
    if use_cache:
        flags = target.key_flags
        keys = [cas_module_key(module, cache, compiler, flags) for module in modules]
        if None not in keys:
            provenance = {
                "version": BINARY_MANIFEST_VERSION,
                "compiler": compiler,
                "compiler_hash": cache._get_current_compiler_hash(),
                "modules": [[str(m.resolve()), k] for m, k in zip(modules, keys)],
            }
    if (members is None and provenance is not None and not compiler_changed
            and binary_is_up_to_date(archive, provenance)):
        return archive

    if on_rebuild is not None:
        on_rebuild()
    print(f"  compile lib{lib.name}")

    artifact_dir = ROOT / "build" if keep_artifacts else scratch_dir(cache)
    artifact_dir.mkdir(exist_ok=True)
    try:
        objects = compile_modules(
            modules, artifact_dir, cache=cache, store=store, use_cache=use_cache,
            compiler=compiler, dependencies=dependencies, source_roots=source_roots,
            pkg_dir=pkg_dir, target=target)
        if objects is None:
            return None
        if members is not None:
            if provenance is None:
                why = (", ".join(str(m) for m, k in zip(modules, keys) if k is None)
                       if use_cache else "any module: the build cache is off")
                print(f"  ✗ lib{lib.name}: no CAS key for {why}", file=sys.stderr)
                return None
            for module, (_, key), obj in zip(modules, provenance["modules"], objects):
                members[module] = {"key": key, "object_sha256": _sha256_file(obj),
                                   "member": obj.name}

        archiver = find_archiver()
        if archiver is None:
            record_setup_miss(f"lib{lib.name}", "llvm-ar or ar")
            print("  ✗ Neither llvm-ar nor ar found in PATH", file=sys.stderr)
            return None

        # A fresh archive, then a rename: `ar r` into the old one would keep
        # the members of modules that have since been deleted.
        # A private name, so concurrent builds never share it.
        tmp_archive = private_output_path(archive)
        try:
            result = bounded_run.step(
                [archiver, "rcs", str(tmp_archive)] + [str(o) for o in objects],
                capture_output=True, text=True)
            if result.returncode != 0:
                print(f"  ✗ {archiver} failed: {result.stderr}", file=sys.stderr)
                return None
            publish_binary(tmp_archive, archive, provenance)
        finally:
            tmp_archive.unlink(missing_ok=True)
        return archive
    finally:
        if not keep_artifacts:
            shutil.rmtree(artifact_dir, ignore_errors=True)


# The triple a `*-uefi` [[bin]]'s modules compile for: the Windows x64 ABI,
# COFF objects (rllvm's, or clang's on its exit 2) for lld-link.
UEFI_TRIPLE = "x86_64-unknown-windows-gnu"


# The vendors LLVM's Triple parser knows. A triple whose second component is
# none of them names no vendor, and clang's spelling inserts `unknown`.
_TRIPLE_VENDORS = {"unknown", "pc", "apple", "scei", "sie", "fsl", "ibm",
                   "img", "mti", "nvidia", "csr", "amd", "mesa", "suse", "oe"}


def normalize_triple(triple: str) -> str:
    """`triple` as clang spells it: `x86_64-none-elf` is
    `x86_64-unknown-none-elf` (`clang --target=<t> -print-target-triple`;
    test_override_module.py holds the two to agree).

    clang compares a module's `target triple` with its normalized --target
    string, so a module declaring `x86_64-none-elf` compiled with that same
    --target still printed -Woverride-module (AGAST #4978). The compiler and
    clang are both handed this spelling."""
    parts = triple.split("-")
    if len(parts) >= 2 and parts[1] not in _TRIPLE_VENDORS:
        parts.insert(1, "unknown")
    return "-".join(parts)


# The opt-levels a profile may ask for (manifest.py's `opt-level`).
OPT_LEVELS = range(0, 4)


# The least level a Harland program compiles at: rllvm's optimizing pipeline,
# which keeps a loop's values in registers. Under QEMU's TCG an -O0 program
# pays for every value it keeps in memory (rz's build_free.HARLAND_OPT_LEVEL).
HARLAND_OPT_LEVEL = 2


def bin_opt_level(bin_config: BinaryConfig, opt_level: int) -> int:
    """The level a freestanding [[bin]]'s modules compile at: the one it
    declares, else the profile's `opt_level`. A Harland program's is at least
    HARLAND_OPT_LEVEL."""
    if bin_config.opt_level is not None:
        opt_level = bin_config.opt_level
    if bin_config.target_os == "harland":
        return max(opt_level, HARLAND_OPT_LEVEL)
    return opt_level


def is_harland_program(bin_config: BinaryConfig) -> bool:
    """A `pic` bin for Harland: it starts at the runtime's `_start` and is
    found by nothing else, so its objects carry SECTION_FLAGS and its link
    drops whatever `_start` does not reach (rz's src/gc_sections.ritz). A
    kernel, a boot image and a kernel module are found by their scripts'
    symbols and tables as well, and keep every section."""
    target = bin_config.target or "x86_64-none-elf"
    return bool(bin_config.pic) and bin_config.target_os == "harland" \
        and "uefi" not in target.lower()


def freestanding_target(bin_config: BinaryConfig, opt_level: int = 0) -> Target:
    """The Target a freestanding [[bin]] compiles its modules for at the
    profile's `opt_level`.

    Its object flags are its own (a --target triple, and `-O<n>` only above
    0, so an unoptimized build keeps its store keys), so its objects never
    share a store entry with a hosted build of the same source. The
    compiler's --target and clang's are one triple (AGAST #4978), the one
    the module then declares: any other and clang overrides it. Raises
    ValueError for a level outside OPT_LEVELS.
    """
    declared = opt_level if bin_config.opt_level is None else bin_config.opt_level
    if declared not in OPT_LEVELS:
        raise ValueError(f"opt-level {declared!r} is not one of 0-3")
    opt_level = bin_opt_level(bin_config, opt_level)
    target = bin_config.target or "x86_64-none-elf"
    if "uefi" in target.lower():
        target = UEFI_TRIPLE
        clang_flags = [
            f"--target={target}",  # Windows x64 target for COFF
            "-fshort-wchar",      # UEFI uses 16-bit wchar
            "-mno-red-zone",      # Required for UEFI
            "-fno-stack-protector",
            "-ffreestanding",
        ]
    else:
        # Harland's kernel sets CR4.OSXSAVE and XCR0 for x87/SSE (plus AVX
        # when the CPU offers it) and saves each process's state with
        # XSAVE/XRSTOR, so VEX instructions are legal for a
        # process. Compiled code still must not use them: the kernel itself
        # runs between saves, using SSE only with interrupts disabled, and a
        # process must start correctly on a CPU whose XCR0 lacks AVX. A Harland
        # binary therefore names a fixed CPU, never the build host's:
        # `-march=native -mno-avx` still emits %ymm struct copies
        # on an AVX10 host (+avx10.1-512 survives -avx), and the object's
        # store key does not say which host built it. -maes
        # lets cryptosec's AES-NI path compile; -mno-avx stays as a belt
        # over a baseline change.
        target = normalize_triple(target)
        # A bare-metal image (the Harland kernel, `-none-elf`) runs with AVX
        # off and on any host, as rz's build_free.ritz builds it: `native`
        # gives it VEX code that takes #UD under TCG's qemu64.
        harland = bin_config.target_os == "harland" or target.endswith("-none-elf")
        clang_flags = [
            f"--target={target}",
            *FREESTANDING_FLAGS,
            # Enable CPU-specific features (SHA-NI, AES-NI, etc.)
            f"-march={HARLAND_MARCH}" if harland else "-march=native",
            "-msha",  # Force SHA extensions: code using the SHA-NI
                      # intrinsics (e.g. cryptosec's test_sha_ni.ritz) must
                      # compile even where it never runs. Without this,
                      # clang refuses to lower llvm.x86.sha256rnds2 on hosts
                      # where -march=native doesn't include +sha (e.g.
                      # pre-Skylake).
        ]
        if harland:
            clang_flags.append("-maes")
            clang_flags.append("-mno-avx")
        # Add PIC flag if explicitly requested or for Linux targets
        if bin_config.pic or target.endswith("-linux"):
            clang_flags.append("-fPIC")
        # Note: -mcmodel=large is incompatible with -fPIC on x86_64. For PIC
        # code the default small model (GOT/PLT relocations) is used instead.
        if bin_config.code_model and not (bin_config.pic and bin_config.code_model == "large"):
            clang_flags.append(f"-mcmodel={bin_config.code_model}")
        if bin_config.no_red_zone:
            clang_flags.append("-mno-red-zone")
        if is_harland_program(bin_config):
            clang_flags.extend(SECTION_FLAGS)
    if opt_level > 0:
        clang_flags.append(f"-O{opt_level}")
    return Target(freestanding=True, clang_flags=tuple(clang_flags),
                  target_os=bin_config.target_os or "",
                  stack_protector=bool(bin_config.stack_protector),
                  no_red_zone=bool(bin_config.no_red_zone),
                  triple=target)


_INCBIN = re.compile(r'\.incbin\s+"([^"]+)"')


def assemble_objects(asm_files: list[Path], pkg_dir: Path,
                     artifact_dir: Path) -> Optional[list[Path]]:
    """Assemble a freestanding [[bin]]'s .s files. None once a failure has
    been reported. A missing file, or one that .incbin's a file not built
    yet (user_elf.s), is skipped with a warning.

    AGAST #4808: razm assembles them (`razm --64 -o OUT FILE.s`, the argv of
    `as --64`), or `as` under RITZ_ASM_PRODUCER=as. There is no per-file
    fallback: a razm failure fails the build (DESIGN "Routing unsupported
    input")."""
    try:
        assembler = (str(producers.tool("razm")) if producers.asm_producer() == "razm"
                     else "as")
    except producers.ProducerError as e:
        print(f"  ✗ no assembler: {e}", file=sys.stderr)
        return None
    tool_name = Path(assembler).name if assembler == "as" else "razm"
    objects = []
    print(f"  Assembling {len(asm_files)} assembly file(s)...")
    for asm_file in asm_files:
        if not asm_file.exists():
            print(f"  ⚠ Assembly file not found: {asm_file}")
            continue

        missing = next((m.group(1) for line in asm_file.read_text().split('\n')
                        if '.incbin' in line and (m := _INCBIN.search(line))
                        and not (pkg_dir / m.group(1)).exists()), None)
        if missing is not None:
            print(f"  ⚠ Skipping {asm_file.name}: missing {missing}")
            continue

        print(f"  assemble {asm_file.name}")
        obj_path = artifact_dir / f"{asm_file.stem}.o"
        # Run from pkg_dir so .incbin relative paths work
        as_cmd = [assembler, "--64", "-o", str(obj_path), str(asm_file)]
        result = bounded_run.step(as_cmd, capture_output=True, text=True, cwd=str(pkg_dir))
        if result.returncode != 0:
            obj_path.unlink(missing_ok=True)
            print(f"  ✗ {tool_name} failed for {asm_file.name}: {result.stderr}",
                  file=sys.stderr)
            return None
        objects.append(obj_path)
    return objects


def freestanding_runtime_path(bin_config: BinaryConfig) -> Path:
    """Where the _start shim of a link_runtime [[bin]] lives (built or not)."""
    # One `_start` per OS; it calls main(argc, argv, envp).
    runtime_variant = "ritz_start"
    if bin_config.target_os == "harland":
        runtime_suffix = ".harland.x86_64.o"
    else:
        runtime_suffix = ".x86_64.o"
    return RITZ0_DIR.parent / "runtime" / f"{runtime_variant}{runtime_suffix}"


def freestanding_runtime_object(bin_config: BinaryConfig) -> Optional[Path]:
    """The _start shim a link_runtime [[bin]] links first: it calls main()
    and then sys_exit(). None once a failure has been reported."""
    base = freestanding_runtime_path(bin_config)
    runtime_path = ensure_runtime_object(base)
    if runtime_path is None:
        # A freestanding/UEFI target can legitimately have no shim,
        # but link_runtime was explicitly requested — so this is fatal.
        print(f"  ✗ Could not provide runtime object: {base}", file=sys.stderr)
        return None
    print(f"  📦 Linking with runtime: {runtime_path.name}")
    return runtime_path


def link_uefi(name: str, bin_path: Path, object_files: list[Path],
              entry_symbol: str) -> bool:
    """Link a PE/COFF EFI application with lld-link. False once reported.

    `entry_symbol` is the target's `[[bin]] entry` function half (AGAST
    #4434): UEFI is the one freestanding link that owns an entry symbol on
    its command line, so it comes from the manifest, not a hardcode. The
    PE entry is that function directly; a target with no `entry` uses the
    language entry, `main`.
    """
    # Use find_llvm_tool so versioned installs (lld-link-19, ...) are
    # found — a bare which("lld-link") misses every distro package that
    # only ships the versioned name.
    lld_link = find_llvm_tool("lld-link")
    if not shutil.which(lld_link):
        # No lld-link: fail loudly rather than attempt the impossible.
        #
        # The objects we just produced are PE/COFF (compiled with
        # --target=x86_64-unknown-windows-gnu). The old fallback tried
        # to link them as an ELF shared object with `lld`, which
        # find_llvm_tool() silently degrades to GNU `ld` when LLVM's
        # linker is absent. GNU ld cannot link COFF input, so it died
        # on the Win64 ABI's mandatory SEH unwind data with:
        #
        #   dangerous relocation: R_AMD64_IMAGEBASE with __ImageBase
        #   undefined
        #
        # That is not a fixable link — it is a category error, and the
        # error text points at relocations rather than the real cause
        # (a missing tool). `__ImageBase` is supplied by lld-link
        # itself, so there is nothing to define our way out of.
        print(
            f"  ✗ Cannot link UEFI target '{name}': lld-link not found.\n"
            f"    UEFI binaries are PE/COFF and require LLVM's COFF "
            f"linker; GNU ld cannot link COFF objects.\n"
            f"    Install it with:  sudo apt install lld",
            file=sys.stderr,
        )
        record_setup_miss(name, "lld-link")
        return False

    # Direct PE/COFF linking with lld-link: a proper PE32+ with the
    # optional header UEFI expects.  `/Brepro` writes a content hash as the
    # PE header timestamp instead of the wall clock: without
    # it the same objects link to a different BOOTX64.EFI every second, so a
    # reproducible build can never compare two UEFI binaries.
    print("  📦 Linking PE/COFF with lld-link...")
    link_cmd = [lld_link, "/Brepro", "/subsystem:efi_application",
                f"/entry:{entry_symbol}", f"/out:{bin_path}",
                *[str(obj) for obj in object_files]]
    result = bounded_run.step(link_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ✗ lld-link failed: {result.stderr}", file=sys.stderr)
        return False
    return True


def link_freestanding_elf(bin_config: BinaryConfig, bin_path: Path,
                          object_files: list[Path], archives: list[Path] = ()) -> bool:
    """Link a freestanding ELF with rld (AGAST #4812), or under
    RITZ_LINK_PRODUCER=ld with ld.lld (GNU ld if absent), the packages'
    `archives` after the objects (link_hosted). False once reported."""
    mode = []
    # For PIE executables, add -pie flag and --no-dynamic-linker
    # (freestanding PIE doesn't need a dynamic linker)
    if bin_config.pic:
        mode.extend(["--pie", "--no-dynamic-linker"])
    if is_harland_program(bin_config):
        mode.append("--gc-sections")
    linker_script = bin_config.linker_script
    if linker_script:
        # Linking without the named script would still succeed, at an
        # address the kernel does not load.
        if not linker_script.is_file():
            print(f"  ✗ {bin_config.name}: linker script {linker_script} not found",
                  file=sys.stderr)
            return False
        mode.extend(["-T", str(linker_script)])
    producer = link_producer()
    if producer is None:
        return False
    if producer == "rld":
        return rld_link(mode, bin_path, [*object_files, *archives])
    link_cmd = [find_llvm_tool("lld"), *mode, "-o", str(bin_path)]
    link_cmd.extend([str(obj) for obj in object_files])
    link_cmd.extend(archive_group(archives))

    result = bounded_run.step(link_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ✗ ld.lld linking failed: {result.stderr}", file=sys.stderr)
        return False
    return True


def _file_record(path: Path) -> list:
    """[resolved path, sha256], the sha256 None if the file is absent."""
    return [str(path.resolve()), _sha256_file(path) if path.exists() else None]


def freestanding_provenance(bin_config: BinaryConfig, sources: list[Path], compiler: str,
                            compiler_hash: str, pkg_dir: Path, opt_level: int = 0) -> dict:
    """What a freestanding binary linked now would be built from (AGAST #3632).

    binary_provenance's record for its Ritz sources, plus what decides a
    freestanding binary's bytes and not a hosted one's: its target's object
    flags at `opt_level` and link choices, each .s file with what it
    .incbin's (a missing one is skipped by the build, so its absence is
    recorded too), the linker
    script, the runtime shim and, for an ELF bin, the linker (AGAST #4812;
    UEFI is lld-link's). Raises OSError if a source is unreadable, or
    producers.ProducerError.
    """
    target = bin_config.target or "x86_64-none-elf"
    is_uefi = "uefi" in target.lower()
    runtime = []
    if bin_config.link_runtime and not is_uefi:
        runtime = [freestanding_runtime_path(bin_config).with_suffix(".ll")]
    record = binary_provenance(sources, compiler, compiler_hash, {},
                               runtime=[r for r in runtime if r.exists()])
    del record["profile"]   # its opt-level is in the target's object flags
    asm = []
    asm_id = producers.asm_identity() if bin_config.asm_files else None
    for asm_file in bin_config.asm_files or []:
        incbins = []
        if asm_file.exists():
            incbins = [_file_record(pkg_dir / m.group(1))
                       for line in asm_file.read_text().split("\n")
                       if ".incbin" in line and (m := _INCBIN.search(line))]
        # the assembler's identity next to each .s, so a
        # rebuilt razm (or the switch to `as`) relinks.
        asm.append(_file_record(asm_file) + [incbins, asm_id])
    script = bin_config.linker_script
    objects = freestanding_target(bin_config, opt_level)
    target_flags = {"objects": objects.key_flags, "uefi": is_uefi,
                    "pic": bin_config.pic, "link_runtime": bin_config.link_runtime}
    if is_uefi:
        # The manifest's entry function half is the PE entry symbol, so changing it
        # must relink rather than reuse this binary.
        target_flags["entry"] = bin_config.entry_fn
    record.update(
        target=target_flags,
        asm=asm,
        producer=producers.obj_identity(objects.obj_flags),
        linker_script=_file_record(script) if script else None,
    )
    if not is_uefi:
        record["linker"] = producers.link_identity()
    return record


def _link_freestanding(bin_config: BinaryConfig, bin_path: Path, is_uefi: bool,
                       object_files: list[Path], provenance: Optional[dict],
                       archives: list[Path] = ()) -> bool:
    """Link to a private name, then publish it with its provenance (#1499).
    lld-link takes `archives` as inputs: it pulls members by symbol with
    no group needed."""
    print(f"  link {bin_config.name}")
    print(f"  ⚡ Linking {len(object_files)} object files...")
    linked = private_output_path(bin_path)
    try:
        if is_uefi:
            ok = link_uefi(bin_config.name, linked, [*object_files, *archives],
                           bin_config.entry_fn)
        else:
            ok = link_freestanding_elf(bin_config, linked, object_files, archives)
        if ok:
            publish_binary(linked, bin_path, provenance)
        return ok
    finally:
        linked.unlink(missing_ok=True)


def _add_freestanding_objects(bin_config: BinaryConfig, pkg_dir: Path, artifact_dir: Path,
                              is_uefi: bool, object_files: list) -> bool:
    """Add a freestanding bin's assembled .s objects to `object_files`, and
    its runtime object first in the link when it asks for one (never for
    UEFI). False, having printed why, if either fails to build.
    """
    if bin_config.asm_files:
        asm_objects = assemble_objects(bin_config.asm_files, pkg_dir, artifact_dir)
        if asm_objects is None:
            return False
        object_files.extend(asm_objects)
    if bin_config.link_runtime and not is_uefi:
        runtime_path = freestanding_runtime_object(bin_config)
        if runtime_path is None:
            return False
        object_files.insert(0, runtime_path)
    return True


def compile_freestanding_binary(
    bin_config: BinaryConfig,
    out_dir: Path,
    pkg_dir: Path,
    keep_artifacts: bool = False,
    use_cache: bool = True,
    profile: dict = None,
    dependencies: dict[str, DependencySpec] = None,
    source_roots: list[str] = None,
    compiler: str = "ritz0",
    on_rebuild=None,
) -> Path:
    """Compile a freestanding binary (kernel, bootloader, etc.).

    Its modules go through the same stages as compile_binary's
    (discover_modules, compile_modules), for `freestanding_target(bin_config)`
    (AGAST #1835). Unlike compile_binary(), this:
    - Links the Ritz runtime only if the bin asks for it (link_runtime)
    - Compiles objects for the bin's own target triple and flags
    - Assembles .s files
    - Links with rld using a custom linker script, or lld-link for UEFI

    Args:
        bin_config: BinaryConfig with freestanding options
        out_dir: Output directory
        pkg_dir: Package directory
        keep_artifacts: Keep .ll, .o files
        use_cache: Use build cache
        profile: Build profile: its opt_level is the objects' -O level
        dependencies: RFC #109 dependencies
        source_roots: List of source directories to search for imports
        compiler: "ritz0", "ritz1_bootstrap" or "ritz1". Never silently
            substituted (AGAST #1473): a ritz1-family build that ritz1 cannot
            honour fails with the reason instead of falling back to ritz0.
        on_rebuild: as for compile_binary: called once real work starts, not
            when the binary is proven up to date (AGAST #3632).
    """
    name = bin_config.name
    is_uefi = "uefi" in (bin_config.target or "x86_64-none-elf").lower()
    # Output binary path (ELF for kernels, EFI for UEFI)
    bin_path = out_dir / (f"{name.upper()}.EFI" if is_uefi else f"{name}.elf")

    cache = get_build_cache(compiler)
    # As in compile_binary: a changed compiler drops the import scans, and
    # a binary the old one built is not up to date.
    compiler_changed = cache.invalidate_if_compiler_changed() if use_cache else False

    # Freestanding builds name their source roots absolutely and do not
    # pass --project-root to the compiler; kept as it was before the
    # stages were shared, so the IR is unchanged.
    abs_source_roots = [str(pkg_dir / sr) for sr in source_roots] if source_roots else None

    # Step 1: Discover all Ritz source files via imports
    all_sources = discover_modules(bin_config.src_path, project_root=pkg_dir,
                                   dependencies=dependencies,
                                   source_roots=abs_source_roots)
    if all_sources is None:
        return None

    # objects come from, and go to, the shared store, as
    # compile_binary's do, keyed by this target's object flags; the
    # package stamps are keyed the same way.
    cache.set_import_context(
        project_root=pkg_dir,
        dependencies={n: (s.path, s.sources) for n, s in (dependencies or {}).items()},
        source_roots=source_roots,
    )
    opt_level = (profile or {}).get("opt_level", 0)
    try:
        target = freestanding_target(bin_config, opt_level)
    except ValueError as e:
        print(f"  ✗ {name}: {e}", file=sys.stderr)
        return None
    packages_plan = plan_packages(all_sources, cache, compiler, key_flags=target.key_flags,
                                  use_cache=use_cache, dependencies=dependencies)

    # the fast path compile_binary has, on a
    # record of everything that decides a freestanding binary's bytes.
    try:
        provenance = freestanding_provenance(bin_config, all_sources, compiler,
                                             cache._get_current_compiler_hash(), pkg_dir,
                                             opt_level)
        if packages_plan.swaps:
            provenance["archives"] = packages_plan.records()
    except (OSError, producers.ProducerError):
        provenance = None
    if (use_cache and provenance is not None and not compiler_changed
            and binary_is_up_to_date(bin_path, provenance)):
        return bin_path

    # The entry contract's parse half, once the up-to-date shortcut has
    # committed to a rebuild: a no-op build never parses, and a
    # declared entry function the source does not define still fails here.
    error = _entry_function_missing(bin_config.entry, bin_config.entry_fn,
                                    bin_config.src_path, pkg_dir)
    if error is not None:
        print(f"  ✗ {error}", file=sys.stderr)
        return None

    if on_rebuild is not None:
        on_rebuild()
    print(f"  compile {bin_config.name}")

    if keep_artifacts:
        artifact_dir = out_dir / "obj"
        artifact_dir.mkdir(exist_ok=True)
    else:
        artifact_dir = scratch_dir(cache)

    try:
        # Step 2: Compile each Ritz source to LLVM IR, then to an object,
        # through the same stages as a hosted binary, less
        # the modules a package's archive supplies.
        object_files = compile_package_objects(
            packages_plan, all_sources, artifact_dir, cache=cache,
            store=cas.ArtifactStore(), use_cache=use_cache, compiler=compiler,
            dependencies=dependencies, source_roots=abs_source_roots, pkg_dir=None,
            target=target)
        if object_files is None:
            return None

        # Step 3: the assembled .s files and the runtime shim
        if not _add_freestanding_objects(bin_config, pkg_dir, artifact_dir, is_uefi,
                                         object_files):
            return None

        # Step 4: Link
        if not _link_freestanding(bin_config, bin_path, is_uefi, object_files, provenance,
                                  packages_plan.archives()):
            return None
        return bin_path

    finally:
        # Clean up temp directory if not keeping artifacts
        if not keep_artifacts and artifact_dir.exists():
            shutil.rmtree(artifact_dir, ignore_errors=True)


@dataclass
class PackageBuildResult:
    """Outcome of building one package: what built, what did NOT, what was skipped.

    build_package() used to return only the list of binaries that succeeded, so
    `if not built:` was the only available predicate — and that is true only
    when *zero* binaries built. A package declaring two binaries where the
    primary one failed to link still returned a non-empty list and therefore
    reported success (AGAST #1314: `build.py build ../zeus` exited 0 with
    `zeus` itself absent from build/debug/).

    The predicate is not "did anything build" but "did every target we were
    asked to build produce an artifact". Skips are permitted, but only when
    explicitly named in `skipped` — never inferred from a short list.
    """
    built: list[Path]
    failed: list[str]
    skipped: list[SkippedBinary]
    # The subset of `failed` that failed only because a toolchain binary is
    # missing from this machine. Still failures -- `ok` is
    # False -- but the environment's fault, not the code's.
    setup_failed: list[str] = field(default_factory=list)
    # src/ modules no target compiled. Reported, never a
    # failure: `ok` ignores them.
    orphans: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True only when no declared target failed."""
        return not self.failed

    @property
    def setup_only(self) -> bool:
        """Failed, and every failure was a missing tool (exit EXIT_SETUP)."""
        return bool(self.failed) and set(self.failed) <= set(self.setup_failed)

    def __bool__(self) -> bool:
        # Deliberate: truth-testing the result means "did the package build?",
        # so the historical `if not built:` shape stays correct rather than
        # silently reverting to "did anything build?".
        return self.ok

    def summary(self) -> str:
        """One-line human description of the failure, for callers to print."""
        parts = [f"{len(self.failed)} of {len(self.built) + len(self.failed)} "
                 f"targets failed: {', '.join(self.failed)}"]
        if self.skipped:
            parts.append("skipped: " + ", ".join(
                f"{s.name} ({s.reason})" for s in self.skipped))
        return "; ".join(parts)


def _display_path(path: Path) -> Path:
    """`path` relative to ROOT or the cwd, for a ✓ line. Not everything is
    under ROOT (e.g. running from a subdirectory)."""
    for base in (ROOT, Path.cwd()):
        try:
            return path.relative_to(base)
        except ValueError:
            pass
    return path


@dataclass
class _PackageTally:
    """What build_package built and failed, as it goes; prints each target's
    verdict line."""
    built: list[Path] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    setup_failed: list[str] = field(default_factory=list)   # missing tool only

    def done(self, target: str, path: Path, announced: bool) -> None:
        if announced:
            print(f"\n  ✓ {_display_path(path)}")
        else:
            print(f"  = {target} up to date: {_display_path(path)}")
        self.built.append(path)

    def fail(self, target: str) -> None:
        print(f"\n  ✗ Failed to build {target}")
        self.failed.append(target)
        tool = _SETUP_MISSES.pop(target, None)
        if tool:
            print(f"  ⚠ SETUP ERROR: {target} needs {tool}, which this "
                  f"machine lacks -- not verified here, not a regression")
            self.setup_failed.append(target)


def _entry_function_missing(entry: str, entry_fn: str, src_path: Path,
                            pkg_dir: Path) -> Optional[str]:
    """Why a declared `entry` cannot name `entry_fn`, or None to proceed.

    `plan_binaries` holds only the static half of the entry contract (a hosted
    binary names `main`). Whether the entry file defines the named function is
    a parse, so it runs here, past the up-to-date shortcut (AGAST #5067): a
    no-op build never parses, and a missing entry function still fails the
    build, now in the compile step. No explicit `entry`: nothing was promised.
    """
    if not entry:
        return None
    return entry_function_defined_error(entry, entry_fn, src_path, pkg_dir)


def _build_bin_target(bin_config: BinaryConfig, pkg_dir: Path, out_dir: Path,
                      profile: dict, **common) -> tuple[Optional[Path], bool]:
    """Build one [[bin]] and print its 🔨 line. Returns (the binary or None,
    whether it was rebuilt: False when proven up to date). `common` is
    keep_artifacts, use_cache, dependencies, source_roots and compiler."""
    try:
        src_rel = bin_config.src_path.relative_to(pkg_dir)
    except ValueError:
        src_rel = bin_config.src_path

    # build.py never prints 🔨/✓ for work it
    # did not do. Either it rebuilt, and says 🔨 ... ✓, or the binary was
    # proven up to date, and it says exactly that. So the 🔨 line is deferred
    # until the compile commits to a rebuild; for a freestanding binary
    # (kernel, bootloader) too.
    if bin_config.freestanding:
        asm_count = len(bin_config.asm_files) if bin_config.asm_files else 0
        target_info = bin_config.target or "freestanding"
        hammer = f"  🔨 {bin_config.name} <- {src_rel} ({target_info}, {asm_count} asm files)"
    elif bin_config.additional_sources:
        all_srcs = [src_rel] + [s.relative_to(pkg_dir) for s in bin_config.additional_sources]
        src_display = ", ".join(str(s) for s in all_srcs)
        hammer = f"  🔨 {bin_config.name} <- [{src_display}]"
    else:
        hammer = f"  🔨 {bin_config.name} <- {src_rel}"
    announced = False

    def announce_rebuild():
        nonlocal announced
        announced = True
        print(hammer, end="")

    if bin_config.freestanding:
        bin_path = compile_freestanding_binary(
            bin_config=bin_config, out_dir=out_dir, pkg_dir=pkg_dir,
            profile=profile, on_rebuild=announce_rebuild, **common)
    else:
        bin_path = compile_binary(
            bin_config.name, bin_config.src_path, out_dir,
            additional_sources=bin_config.additional_sources, profile=profile,
            pkg_dir=pkg_dir, entry=bin_config.entry, entry_fn=bin_config.entry_fn,
            on_rebuild=announce_rebuild, shared_libs=bin_config.shared_libs,
            opt_level=bin_config.opt_level, **common)
    if not bin_path and not announced:
        # Failed before committing to a rebuild (e.g. import resolution):
        # still name the target the error belongs to.
        print(hammer, end="")
    return bin_path, announced


def _build_lib_target(lib: LibraryConfig, pkg_dir: Path, out_dir: Path,
                      **common) -> tuple[Optional[Path], bool]:
    """Build one [[lib]]; as _build_bin_target. Its 🔨 line names it
    `lib<name>`: a package's library and binary usually share a name."""
    count = len(modules_for_target(lib, pkg_dir, common.get("target", HOSTED)))
    hammer = f"  🔨 lib{lib.name} <- {count} module{'' if count == 1 else 's'}"
    announced = False

    def announce_library():
        nonlocal announced
        announced = True
        print(hammer, end="")

    archive = compile_library(lib, out_dir, pkg_dir=pkg_dir,
                              on_rebuild=announce_library, **common)
    return archive, announced


def link_convenience_binary(pkg_dir: Path, name: str, bin_path: Path) -> None:
    """Point `pkg_dir/<name>` at the profile binary.

    RFC convention: integration tests in test/*.ritz commonly fork/exec
    `./<name>` (e.g. tier1/01_hello/test uses c"./hello"), which means the
    binary has to live at pkg_dir/<name> when tests run with cwd=pkg_dir.
    Symlink avoids copying (bin_path may be large) and always reflects the
    most recent build profile.
    """
    convenience_link = pkg_dir / name
    try:
        if convenience_link.is_symlink() or convenience_link.exists():
            # Replace stale target (old committed binary OR previous
            # build's symlink pointing at a different profile)
            convenience_link.unlink()
        # Use relative target so the symlink survives directory moves
        try:
            rel_target = bin_path.relative_to(pkg_dir)
        except ValueError:
            rel_target = bin_path
        convenience_link.symlink_to(rel_target)
    except OSError as e:
        # Non-fatal: a broken convenience symlink just means tests that
        # exec `./<name>` will fail — the build itself is still good.
        print(f"  ⚠ Could not create convenience symlink {convenience_link}: {e}",
              file=sys.stderr)


def refuse_generators(config: dict) -> bool:
    """True, with the reason printed, for a package with a [[generate]].

    Only rz's own build runs those programs (projects/rz/src/generate.ritz);
    building the rest without the files they make would pass for a build.
    """
    generators = config.get("generate", [])
    if not generators:
        return False
    names = ", ".join(g["name"] for g in generators)
    print(f"  ✗ {config['package']['name']}: build.py does not run [[generate]] "
          f"programs ({names}): build it with ./rz build", file=sys.stderr)
    return True


def build_package(pkg_dir: Path, config: dict, keep_artifacts: bool = False, use_cache: bool = True, profile_name: str = None, compiler: str = "ritz0", invoked_as: Path | None = None, bins: list[str] | None = None, target_os: str | None = None) -> PackageBuildResult:
    """Build all binaries and libraries in a package.

    Args:
        pkg_dir: Package directory (where ritz.toml is)
        config: Parsed ritz.toml config
        keep_artifacts: Keep intermediate .ll files for debugging
        use_cache: Use build cache to skip unchanged files
        profile_name: Build profile ("debug", "release", or None for default)
        compiler:    "ritz0" (Python bootstrap, default) or "ritz1_bootstrap"
                     (self-hosted).  When "ritz1_bootstrap", each source is
                     compiled via the ritz1 binary instead of ritz0.py. ritz1
                     has a minimal CLI so we skip the --deps/--sources/
                     --project-root plumbing and rely on -I
                     plus the standard RITZ_PATH for import resolution.
        invoked_as:  The path the package was named by, symlinks unresolved
                     (invoked_package_path). Reached through another tree's
                     symlink, its outputs go to a per-root dir (#3818).
        bins:        Build only these [[bin]] names, in order, when given. A
                     producer build (producers.py) names the one binary it
                     publishes; a name the package does not declare buildable
                     fails the build, so a selector can never publish nothing
                     (#5094: a second rllvm bin once doubled a cold build).
        target_os:   Build only the [[bin]]s whose target_os is this, and no
                     [[lib]]s (`rz build --target-os`, the Indium stager).
    """
    pkg_name = config["package"]["name"]
    if refuse_generators(config):
        return PackageBuildResult(built=[], failed=[pkg_name], skipped=[])
    profile = get_build_profile(config, profile_name)
    out_dir = get_output_dir(pkg_dir, profile, invoked_as=invoked_as)
    # Outputs outside the package dir: it is shared with another tree, so
    # nothing of this build may be written into it.
    out_of_pkg = not out_dir.is_relative_to(pkg_dir)

    # Create output directory
    out_dir.mkdir(parents=True, exist_ok=True)

    # Parse dependencies
    dependencies = parse_dependencies(config, pkg_dir)

    if dependencies:
        print(f"📦 Building {pkg_name} ({profile['name']}) with {len(dependencies)} dependencies...")
    else:
        print(f"📦 Building {pkg_name} ({profile['name']})...")
    if out_of_pkg:
        print(f"  ↪ reached through a symlink: outputs go to {out_dir}, "
              f"not {pkg_dir / 'build'} (#3818)")

    # What the compiler resolves imports against: the declared dependencies
    # plus the package's own name. Kept separate from
    # `dependencies` so the banner above still counts only declared deps.
    namespaces = package_import_namespaces(config, pkg_dir)
    common = dict(keep_artifacts=keep_artifacts, use_cache=use_cache,
                  dependencies=namespaces, source_roots=package_sources(config),
                  compiler=compiler)

    plan = plan_binaries(pkg_dir, config)
    # A requested [[bin]] the package does not declare buildable is a failure,
    # not a quiet no-op: the caller asked for a binary it must receive.
    missing_bins: list[str] = []
    if bins:
        wanted = list(dict.fromkeys(bins))
        by_name = {b.name: b for b in plan.buildable}
        missing_bins = [name for name in wanted if name not in by_name]
        plan.buildable = [by_name[name] for name in wanted if name in by_name]
    # `--target-os OS`: that OS's [[bin]]s only, and no [[lib]]s, as the
    # native rz's BinaryPlan.keep_os (projects/rz/lib/manifest_plan.ritz).
    if target_os is not None:
        plan.buildable = [b for b in plan.buildable if b.target_os == target_os]
        plan.libraries = []
    # A target that could not even be resolved is a failure, not an absence.
    tally = _PackageTally(failed=[u.name for u in plan.unresolved])
    for name in missing_bins:
        print(f"  ✗ {name}: not a buildable [[bin]] of {pkg_name}", file=sys.stderr)
        tally.failed.append(name)
    _SETUP_MISSES.clear()   # a miss belongs to the package that recorded it
    _REACHED.reset()        # as is a reached module

    for unresolved in plan.unresolved:
        print(f"  ✗ {unresolved.name}: {unresolved.reason}", file=sys.stderr)

    for skipped in plan.skipped:
        print(f"  ⏭ {skipped.name} skipped: {skipped.reason}")

    for bin_config in plan.buildable:
        bin_path, announced = _build_bin_target(bin_config, pkg_dir, out_dir, profile, **common)
        if not bin_path:
            tally.fail(bin_config.name)
            continue
        tally.done(bin_config.name, bin_path, announced)
        # No `<pkg>/<name>` link when the outputs left the package dir: it
        # is shared, and a link there would hand this tree's binary to the
        # other's `./<name>`. None for a freestanding binary.
        if not out_of_pkg and wants_convenience_link(bin_config):
            link_convenience_binary(pkg_dir, bin_config.name, bin_path)

    for lib in plan.libraries:
        archive, announced = _build_lib_target(lib, pkg_dir, out_dir, **common)
        if archive:
            tally.done(f"lib{lib.name}", archive, announced)
        else:
            tally.fail(f"lib{lib.name}")
        # Every module under the lib's sources is reached, whatever the target:
        # `only_for` leaves one out of this archive, not out of the package.
        _REACHED.modules.update(lib.modules)

    # A filtered build deliberately skipped the other bins, so their sources
    # are not orphans and must not be reported as such.
    orphans = [] if bins or target_os is not None else report_orphans(
        pkg_dir, attempted=bool(plan.buildable or plan.libraries),
        display_path=_display_path,
        test_reached=lambda: test_reached_modules(
            pkg_dir, config, dependencies=namespaces,
            source_roots=common["source_roots"]))
    return PackageBuildResult(built=tally.built, failed=tally.failed,
                              skipped=plan.skipped, setup_failed=tally.setup_failed,
                              orphans=orphans)


def report_orphans(pkg_dir: Path, *, attempted: bool, display_path,
                   test_reached=lambda: set()) -> list[Path]:
    """Print the src/ modules this build did not compile; return them.

    A report, not a failure (AGAST #2210): the gate's `rz build --all`
    stays a verdict on what is built, and an orphan is listed on every
    build until it is wired in or deleted. Silent when nothing was
    compiled (a test-only or script-only package). `test_reached()` gives
    the modules test files import; it is called only if a candidate is
    left, so a package with no orphan resolves no test file.
    """
    if not attempted:
        return []
    if _REACHED.incomplete:
        print("  ⚠ orphan check skipped: an import resolution failed, so "
              "which src/ modules are compiled is unknown")
        return []
    orphans = orphaned_modules(pkg_dir, _REACHED.modules)
    if orphans:
        orphans = orphaned_modules(pkg_dir, _REACHED.modules | test_reached())
    if orphans:
        n = len(orphans)
        print(f"  ⚠ {n} module{'s' if n != 1 else ''} under src/ "
              f"{'are' if n != 1 else 'is'} not compiled: no target or test "
              f"imports {'them' if n != 1 else 'it'} (AGAST #2210)")
        for f in orphans:
            print(f"    - {display_path(f)}")
    return orphans
