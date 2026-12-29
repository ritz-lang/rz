#!/usr/bin/env python3
"""
Matrix runner: every [[test]] fn in ritz0/test/*.ritz across 3 compilers.
Run: python3 projects/ritz/tools/run_regression_matrix.py [--tests REGEX] [--compiler all|ritz0|ritz1_bootstrap|ritz1] [-v]
"""

import argparse, os, re, shutil, signal, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import exec_tmpdir  # noqa: E402
import known_failures as kf
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compiler_names import normalize as normalize_compiler  # noqa: E402

THIS_FILE = Path(__file__).resolve()
RITZ_ROOT = THIS_FILE.parent.parent          # projects/ritz
ROOT = RITZ_ROOT.parent.parent               # worktree root
RITZ_PATH_ENV = str(RITZ_ROOT)
TEST_DIR = RITZ_ROOT / "ritz0/test"
RUNTIME_O = RITZ_ROOT / "runtime/ritz_start.x86_64.o"

RITZ0 = [sys.executable, str(RITZ_ROOT / "ritz0/ritz0.py")]
RITZ1 = str(RITZ_ROOT / "ritz1/build/ritz1_bootstrap")
RITZ1_SH = str(RITZ_ROOT / "ritz1/build/ritz1")

# The ritzlib modules compiled and linked into every matrix cell. Every name
# must exist as ritzlib/<name>.ritz; a missing one is a hard error
# (resolve_ritzlib_modules), not a silent `continue`: a name like "bytes",
# which does not exist and which nothing imports, would sit here as 15 names,
# 14 links and no diagnostic. ritzlib/buf.ritz is the byte-buffer module.
#
# This is NOT ritzlib coverage. The list is what the test_issue_* repros need
# to link, a minority of the modules on disk; ritzlib_coverage_line() prints
# the real denominator on every run. Widening it is separate work.
RITZLIB_DIR = RITZ_ROOT / "ritzlib"
RITZLIB_MODULES = ["sys", "io", "str", "ascii", "fmt/digits", "stdout_buffer", "cmp",
                   "strview", "string", "hash", "siphash", "memory",
                   "gvec", "drop", "option", "result", "hashmap",
                   "span", "errno"]

# Cells that are known to fail live in known-failures/<agast>.toml at the
# workspace root, as gate = "matrix" entries keyed by (compiler, unit), and are
# classified by tools/known_failures.py, the one copy of the hard / known /
# xpass rule.  An excuse for ritz1_bootstrap never covers ritz1:
# the two disagreeing is a self-hosting bug, so each needs its own entry and,
# if the twins diverge, the passing one turns xpass and the gate goes red.
#
# Keys: "file" excuses build failures only (compile/asm/link -- they hit every
# fn at once); "file::fn" excuses one fn's runtime failure.  A file with several
# causes cites the first blocker and names the rest, so whoever fixes the first
# sees the entry go stale (xpass) or keep failing for a listed reason.
# STRICT-XPASS: an entry that starts passing fails the gate until it is
# deleted.  An allowlist that cannot go red is an allowlist nobody edits --
# two entries blamed the async framework for what was really a
# syntax migration.


def ritz1_make_jobs():
    """-j level for building ritz1: RITZ1_JOBS, else min(nproc, 8) (AGAST #1802).

    Mirrors scripts/ritz1-jobs.sh, which explains why it is a cap.  An empty,
    zero or non-numeric override falls back to the default.
    """
    raw = os.environ.get("RITZ1_JOBS", "")
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return min(8, os.cpu_count() or 1)


def rebuild_ritz1(env):
    """`make -jN -C ritz1 bootstrap`; returns make's exit code.

    A no-op when the gate already ran `make ritz1-bootstrap` -- make decides.
    """
    ritz1_dir = RITZ_ROOT / "ritz1"
    return subprocess.run(
        ["make", f"-j{ritz1_make_jobs()}", "-C", str(ritz1_dir), "bootstrap"],
        env=env, timeout=600).returncode


def classify(results, known):
    """One compiler's results against its excused keys, via known_failures.

    `results` maps unit -> (status, code, info); `known` is the excused keys
    (kf.known("matrix", compiler)).  Units the host CPU skipped are dropped
    first, so they are neither pass, failure nor xpass, and only units that
    RAN count, so `--tests <regex>` makes no spurious xpass.  Returns a
    known_failures.Outcome with sorted hard/xpass and a unit-sorted known
    {unit: excusing key}.
    """
    ran = {u: r[0] for u, r in results.items() if r[0] not in SKIP_STATUSES}
    o = kf.outcome(known, ran, scope=kf.matrix_scope, covers=kf.matrix_covers)
    return kf.Outcome(sorted(o.hard), dict(sorted(o.known.items())), sorted(o.xpass))


def classify_all(results, entries=None):
    """{compiler: Outcome} for every compiler in `results`, each against its
    own gate = "matrix" entries (default: the checked-in known-failures/)."""
    if entries is None:
        entries = kf.load()
    return {c: classify(r, kf.known("matrix", c, entries)) for c, r in results.items()}


def matrix_exit_code(outcomes):
    """0 only when no compiler has a hard failure or an xpass.

    This function existing at all is the fix for AGAST #1372: main() used to
    end in an unconditional `return 0`, so `make matrix-full` — the gate cited
    in nearly every commit message in this repo, and a CI step — exited 0 with
    red cells in its own printed summary.
    """
    return 0 if all(o.ok for o in outcomes.values()) else 1


# ---------------------------------------------------------------------------
# What runs
#
# Not a hardcoded list of file names run through only fns[0], the FIRST
# [[test]] fn in each file: "53/53 × 3" would mean 53 of the 560 [[test]] fns
# in ritz0/test/ had executed, the list would never grow (66 files on disk were
# never in it) and 20 fns inside its own files would never run, including the
# float_coercion assertion, which was broken.
#
# Every *.ritz file in TEST_DIR is discovered, every [[test]] fn in it is a
# separate unit ("file::fn"), and floor_violations() fails the gate if any
# [[test]] line on disk did not produce an executed unit. A list goes stale;
# a floor does not.
# ---------------------------------------------------------------------------

# Files in TEST_DIR that are not tests: no [[test]] fn and no main, so there
# is nothing to execute. Enforced by test_not_tests_entries_really_have_
# nothing_to_run — a file here that grows a test or a main must leave.
NOT_TESTS = {
    "test_tagged_prim_lib":
        "library imported by test_diff_tagged_prim_args.ritz; the matrix builds "
        "it with ritz0, so the ritz1 cells call across compilers (AGAST #1922)",
    "test_import_lib":
        "library imported by test_import_main.ritz; it is compiled and linked "
        "as part of that file's import closure",
    "test_assert_helper_lib":
        "[[test_helper]] fns imported by test_assert_operands.ritz; built with "
        "ritz0 for every cell, so ritz1 cells read call-site globals ritz0 "
        "declared (AGAST #1869)",
    "test_const_struct_member_lib":
        "`pub const` StrView imported by test_const_struct_member.ritz, whose "
        "cells read its fields across modules (AGAST #3824)",
    "test_const_private_name_lib":
        "private consts imported by test_const_private_name.ritz, which "
        "declares its own consts of the same names",
    "test_slice_into_generic_lib":
        "generic fns over `[T]` imported by test_slice_into_generic.ritz, "
        "which instantiates them with `v[a..b]` arguments",
    "test_option_unwrap_or_generic_lib":
        "a generic struct with Option- and Result-returning methods, imported "
        "by test_option_unwrap_or_generic.ritz",
    "test_impl_attrs_lib":
        "target-gated impls and methods imported by test_impl_attrs.ritz, "
        "which checks the importer sees only the target's variants",
    "test_bare_none_untyped_lib":
        "an enum with a `None` variant, imported by test_bare_none_untyped.ritz "
        "and test_bare_none_untyped_ambiguous.ritz, "
        "whose bare `None` must still be Option's",
}

# A failing file's units are run one process each, selected by a one-byte
# argv[1]: chr(SELECTOR_BASE + index). Printable ASCII from '!'.
SELECTOR_BASE = 33
MAX_FNS_PER_FILE = 126 - SELECTOR_BASE + 1

# Statuses produced before anything executes.  A file-level known-failures
# entry may only excuse these -- a runtime failure needs a per-fn entry.
BUILD_STATUSES = kf.MATRIX_BUILD_STATUSES

# Not run because the host CPU cannot execute the file's instructions. Printed
# on every run; never a pass, never a failure, never makes an entry xpass.
SKIP_STATUSES = frozenset({"skip-cpu"})

# Files whose tests execute ISA extensions, keyed to /proc/cpuinfo flags. Objects
# are built with -march=native (as ritz0/test_runner.py does), so on a host
# with the flag they compile and run; on one without, they are skipped rather
# than reported as compiler failures. sha_ni is absent on many x86 hosts.
REQUIRES_CPU = {
    "test_aesni": ["aes"],
    "test_avx2": ["avx2"],
    "test_shani": ["sha_ni"],
    "test_simd": ["pclmulqdq", "sse4_1"],
}

# --target: the triple every hosted module declares (build_pipeline.HOSTED_TRIPLE);
# without it clang overrides it with its own default.
CLANG_C = ["clang", "-c", "--target=x86_64-unknown-linux-gnu", "-O2", "-march=native"]

_MARKER_RE = re.compile(r"^\s*\[\[test\]\]\s*$", re.MULTILINE)
_FN_RE = re.compile(r"^fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\)\s*(?:->\s*(\w+))?\s*$")
_MAIN_RE = re.compile(r"^(pub\s+)?fn\s+main\s*\(", re.MULTILINE)


def strip_main(src):
    lines = src.split("\n")
    out = []
    skip = False
    for line in lines:
        if skip:
            if line.strip() == "":
                continue
            if not (line.startswith(" ") or line.startswith("\t")):
                skip = False
            else:
                continue
        if re.match(r"^(pub\s+)?fn\s+main\s*\(", line):
            skip = True
            continue
        out.append(line)
    return "\n".join(out)


def cpu_flags():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("flags"):
                return set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return set()


def cpu_skip_reason(test_name, flags, requires=None):
    requires = REQUIRES_CPU if requires is None else requires
    missing = [f for f in requires.get(test_name, []) if f not in flags]
    return f"host CPU lacks {', '.join(missing)}" if missing else None


def discover_test_files(test_dir=None, not_tests=None):
    """Every *.ritz stem in test_dir except NOT_TESTS, sorted."""
    test_dir = TEST_DIR if test_dir is None else Path(test_dir)
    not_tests = NOT_TESTS if not_tests is None else not_tests
    return sorted(p.stem for p in Path(test_dir).glob("*.ritz") if p.stem not in not_tests)


def count_test_markers(src):
    """[[test]] lines, counted without the fn parser, so the floor can compare."""
    return len(_MARKER_RE.findall(src))


def find_test_fns(src):
    """[(name, return_type)] for each [[test]] fn; return_type is None for void."""
    out = []
    lines = src.split("\n")
    i = 0
    while i < len(lines):
        if _MARKER_RE.match(lines[i]):
            j = i + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            if j < len(lines):
                m = _FN_RE.match(lines[j].rstrip())
                if m:
                    out.append((m.group(1), m.group(2)))
            i = j
            continue
        i += 1
    return out


def units_for(test_name, src):
    """The executable units of one file: one per [[test]] fn, else its main."""
    fns = find_test_fns(src)
    if fns:
        return [f"{test_name}::{name}" for name, _ in fns]
    if _MAIN_RE.search(src):
        return [f"{test_name}::main"]
    return []


def selector_arg(index):
    if not 0 <= index < MAX_FNS_PER_FILE:
        raise ValueError(f"test fn index {index} exceeds MAX_FNS_PER_FILE={MAX_FNS_PER_FILE}")
    return chr(SELECTOR_BASE + index)


def build_harness(src, fns):
    """The file without its main, plus a main that runs fns[args[1]].

    A test fn's i32 result reaches the process exit status, which keeps only
    the low 8 bits — ritz_matrix_rc maps a nonzero multiple of 256 to 255 so
    it cannot read as a pass. Void test fns pass by returning (assert exits).
    """
    if len(fns) > MAX_FNS_PER_FILE:
        raise ValueError(f"{len(fns)} test fns exceeds MAX_FNS_PER_FILE")
    arms = []
    for i, (name, ret) in enumerate(fns):
        arms.append(f"    if ritz_matrix_k == {SELECTOR_BASE + i}")
        if ret == "i64":
            arms.append(f"        return ritz_matrix_rc64({name}())")
        elif ret is None:
            arms.append(f"        {name}()")
            arms.append("        return 0")
        else:
            arms.append(f"        return ritz_matrix_rc({name}())")
    return (strip_main(src) + "\n\n"
            "fn ritz_matrix_rc(r: i32) -> i32\n"
            "    if r != 0\n"
            "        if (r & 255) == 0\n"
            "            return 255\n"
            "    r\n\n"
            "fn ritz_matrix_rc64(r: i64) -> i32\n"
            "    if r == 0\n"
            "        return 0\n"
            "    let lo: i64 = r & 255\n"
            "    if lo == 0\n"
            "        return 255\n"
            "    lo as i32\n\n"
            "pub fn main(ritz_matrix_args: Span<StrView>) -> i32\n"
            "    if ritz_matrix_args.len < 2\n"
            "        return 125\n"
            "    let ritz_matrix_k: i32 = ritz_matrix_args[1].ptr[0] as i32\n"
            + "\n".join(arms) + "\n"
            "    126\n")


def floor_violations(srcs, results):
    """Reasons the run executed less than what is on disk (empty = OK).

    srcs: {file_name: source} for the files selected this run.
    results: {compiler: {unit: (status, code, info)}}.
    """
    out = []
    expected_units = []
    for name, src in sorted(srcs.items()):
        markers = count_test_markers(src)
        parsed = len(find_test_fns(src))
        if markers != parsed:
            out.append(f"{name}: {markers} [[test]] line(s) but {parsed} parsed test fn(s) — "
                       f"find_test_fns cannot read a test signature; fix the parser, "
                       f"do not let the fn drop out")
        # build_harness (and `ritz0 --test`) strip main from a
        # file with [[test]] fns, so that main is compiled by no gate. Three
        # of them hid a whole-file compile error.
        if markers and _MAIN_RE.search(src):
            out.append(f"{name}: has [[test]] fn(s) and a main, and the harness strips "
                       f"main, so no gate compiles its body — delete main, or move what "
                       f"it checks into a [[test]] fn (AGAST #4043)")
        units = units_for(name, src)
        if not units and markers == 0:
            out.append(f"{name}: no [[test]] fn and no main, so nothing runs — add a test "
                       f"or list it in NOT_TESTS with a reason")
        expected_units.extend(units)
    for compiler, res in sorted(results.items()):
        missing = [u for u in expected_units if u not in res]
        if missing:
            out.append(f"{compiler}: {len(missing)} of {len(expected_units)} unit(s) never "
                       f"ran: {', '.join(missing[:10])}{' …' if len(missing) > 10 else ''}")
    return out

def compile_with_ritz0(src_path, out_ll, env):
    cmd = RITZ0 + [str(src_path), "-o", str(out_ll), "--no-runtime",
                   "--project-root", RITZ_PATH_ENV]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)


def compile_with_ritz1(binary, src_path, out_ll, env):
    cmd = [binary, str(src_path), "-o", str(out_ll)]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)


def resolve_ritzlib_modules(modules=None, ritzlib_dir=None):
    """(sources, missing) for the named ritzlib modules, in list order.

    Defaults are resolved at call time, not bound as default arguments, so
    a test that monkeypatches RITZLIB_MODULES is honoured.
    """
    modules = RITZLIB_MODULES if modules is None else modules
    ritzlib_dir = RITZLIB_DIR if ritzlib_dir is None else Path(ritzlib_dir)
    srcs, missing = [], []
    for mod in modules:
        src = ritzlib_dir / f"{mod}.ritz"
        if src.is_file():
            srcs.append(src)
        else:
            missing.append(mod)
    return srcs, missing


def ritzlib_coverage_line(modules=None, ritzlib_dir=None):
    """Say how much of ritzlib the matrix links, so green is not over-read."""
    modules = RITZLIB_MODULES if modules is None else modules
    ritzlib_dir = RITZLIB_DIR if ritzlib_dir is None else Path(ritzlib_dir)
    on_disk = len(list(ritzlib_dir.glob("*.ritz")))
    return (f"# Linking {len(modules)} of {on_disk} ritzlib modules on disk "
            f"(RITZLIB_MODULES). A green matrix does NOT mean ritzlib is covered.")


_BUILD = None
_BUILD_LOCK = threading.Lock()


def build_module():
    """build.py, imported once by path. It owns the artifact-store key and the
    object pipeline (AGAST #1894), so the matrix's ritzlib and dependency
    objects are the same store entries build.py, test_runner and ritz1's
    Makefile use: a warm machine compiles no ritzlib here at all."""
    global _BUILD
    with _BUILD_LOCK:
        if _BUILD is None:
            import importlib.util
            # Appended, not prepended, and loaded by path: see
            # ritz0/test_runner.py _build_module for why.
            if str(RITZ_ROOT) not in sys.path:
                sys.path.append(str(RITZ_ROOT))
            spec = importlib.util.spec_from_file_location("ritz_build_py", RITZ_ROOT / "build.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _BUILD = mod
        return _BUILD


def build_ritzlib_objs(tmpdir, env, jobs=None):
    """(objs, None) or (None, error): the baseline ritzlib objects, fetched
    from the shared store or compiled into it, in parallel, copied to tmpdir."""
    srcs, missing = resolve_ritzlib_modules()
    if missing:
        return None, (f"RITZLIB_MODULES names module(s) with no source file in "
                      f"{RITZLIB_DIR}: {', '.join(missing)}. Write the module "
                      f"or delete the name, and say which in the commit.")
    build = build_module()
    objs = [Path(tmpdir) / f"ritzlib_{src.stem}.o" for src in srcs]
    with ThreadPoolExecutor(max_workers=jobs or min(8, os.cpu_count() or 1)) as pool:
        errs = list(pool.map(
            lambda so: build.cas_object(so[0], so[1], project_root=RITZ_ROOT, env=env),
            zip(srcs, objs)))
    for src, err in zip(srcs, errs):
        if err:
            return None, f"ritzlib {src.stem}: {err}"
    return [str(o) for o in objs], None


class DepObjects:
    """ritz0-compiled objects for a test file's import closure, built once.

    RITZLIB_MODULES is the baseline linked into every cell. A file importing
    anything else (ritzlib.box, ritzlib.uring, a sibling like test_import_lib)
    would otherwise link-fail for a reason that is not a compiler bug, so its
    transitive closure (build.cas_closure) is compiled and linked on top.
    """

    def __init__(self, tmpdir, env, baseline_srcs, baseline_objs):
        self.tmpdir = Path(tmpdir)
        self.env = env
        self.baseline = {str(Path(s).resolve()) for s in baseline_srcs}
        self.baseline_objs = list(baseline_objs)
        self._objs = {}
        self._closures = {}
        self._lock = threading.Lock()
        self._key_locks = {}
        self.cpu_flags = cpu_flags()

    def closure(self, src_path):
        """Absolute paths of src_path's imports (excluding itself), or raise.

        Resolved once per file, in-process (build.cas_closure), and memoised:
        every compiler column asks for the same file's closure, which used to
        be one list_deps.py subprocess per (file, compiler) -- 375 for 125
        files (AGAST #1894)."""
        key = str(Path(src_path).resolve())
        with self._lock:
            if key in self._closures:
                res = self._closures[key]
            else:
                res = None
        if res is None:
            try:
                res = (build_module().cas_closure(Path(key), RITZ_ROOT), None)
            except Exception as e:  # a parse error in the file or an import
                res = (None, f"import resolution failed: {e}")
            with self._lock:
                res = self._closures.setdefault(key, res)
        if res[1] is not None:
            raise RuntimeError(res[1])
        return list(res[0])

    def obj_for(self, dep):
        """Object for one dependency source; (obj, None) or (None, error).

        From the shared store when it has it (AGAST #1894), else compiled and
        stored; copied into this run's tmpdir either way."""
        key = str(Path(dep).resolve())
        with self._lock:
            if key in self._objs:
                return self._objs[key]
            klock = self._key_locks.setdefault(key, threading.Lock())
        with klock:
            with self._lock:
                if key in self._objs:
                    return self._objs[key]
            tag = f"dep_{abs(hash(key)) & 0xFFFFFFFF:08x}_{Path(dep).stem}"
            o = self.tmpdir / f"{tag}.o"
            err = build_module().cas_object(Path(key), o, project_root=RITZ_ROOT, env=self.env)
            res = (str(o), None) if err is None else (None, f"{Path(dep).name}: {err}")
            with self._lock:
                self._objs[key] = res
            return res

    def baseline_archive(self):
        """The baseline objects as one static archive, built once.

        Linked as an archive, not as loose objects, so ld pulls in a module
        only to resolve a symbol nothing else defines. Loose objects made
        test_cstring -- which defines its own strlen, as a test file may --
        link-fail against ritzlib/str.o on a symbol it never asked for.
        """
        with self._lock:
            if getattr(self, "_archive", None):
                return self._archive
            a = self.tmpdir / "ritzlib_baseline.a"
            subprocess.run(["ar", "rcs", str(a)] + self.baseline_objs,
                           check=True, capture_output=True, timeout=60)
            self._archive = str(a)
            return self._archive

    def link_objs(self, closure):
        """(objs, None) or (None, error): the closure's non-baseline objects.

        The baseline itself is linked separately, as baseline_archive().
        """
        objs = []
        for dep in closure:
            if str(Path(dep).resolve()) in self.baseline:
                continue
            o, err = self.obj_for(dep)
            if err:
                return None, err
            objs.append(o)
        return objs, None


def cell_link_cmd(exe, obj, objs, baseline_archive):
    """The ld command for one matrix cell.

    No libc. ritzlib is linked as an archive, and an archive member is pulled
    in only for a symbol that is still undefined. A `-lc` ahead of it (there
    from the first matrix, bb167ee, until AGAST #1983) resolved malloc,
    realloc, free, memcpy and friends from glibc first, so every cell
    silently tested glibc's allocator instead of ritzlib.memory. That hid a
    real ritzlib bug (mmap failure checked as == -1) and made probes of the
    ritzlib block header read glibc's chunk header instead. build.py links
    without libc too.
    """
    return (["ld", "-dynamic-linker", "/lib64/ld-linux-x86-64.so.2",
             "-o", str(exe), str(RUNTIME_O), str(obj)] + list(objs)
            + [str(baseline_archive)])


def run_file(test_name, compiler_name, compiler_bin, deps, env, tmpdir):
    """{unit: (status, code, info)} for every unit of one file under one compiler.

    The file is compiled once into a harness that dispatches on argv[1]; each
    test fn then runs in its own process, so one fn's crash or failure is
    attributed to that fn and cannot hide its siblings.
    """
    src_path = TEST_DIR / f"{test_name}.ritz"
    src = src_path.read_text()
    units = units_for(test_name, src)
    if not units:
        return {test_name: ("no-test-fn", 0, f"no [[test]] fn and no main in {test_name}")}
    fns = find_test_fns(src)

    def all_units(status, code, info):
        return {u: (status, code, info) for u in units}

    work = Path(tmpdir) / compiler_name / test_name
    work.mkdir(parents=True, exist_ok=True)
    skip = cpu_skip_reason(test_name, deps.cpu_flags)
    if skip:
        return all_units("skip-cpu", 0, skip)
    try:
        closure = deps.closure(src_path)
    except RuntimeError:
        # ritz0's import resolver could not parse the file. Link only the
        # baseline and let the compiler under test report its own diagnostic,
        # so the cell says what that compiler thinks, not what the import scan does.
        closure = []
    # Sibling modules (import test_import_lib) must resolve from the wrapper's
    # directory too, for compilers that read their declarations.
    for dep in closure:
        if Path(dep).resolve().parent == TEST_DIR.resolve():
            shutil.copy(dep, work / Path(dep).name)
    objs, err = deps.link_objs(closure)
    if err:
        return all_units("deps-fail", 1, err)

    harness = build_harness(src, fns) if fns else src
    wrap = work / f"{test_name}.ritz"
    wrap.write_text(harness)

    out_ll = work / f"{test_name}.ll"
    try:
        if compiler_name == "ritz0":
            r = compile_with_ritz0(wrap, out_ll, env)
        else:
            r = compile_with_ritz1(compiler_bin, wrap, out_ll, env)
    except subprocess.TimeoutExpired:
        return all_units("compile-fail", 124, "compiler timeout")
    if r.returncode != 0:
        return all_units("compile-fail", r.returncode, r.stderr[-400:])

    obj = work / f"{test_name}.o"
    r = subprocess.run(CLANG_C + [str(out_ll), "-o", str(obj)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return all_units("asm-fail", r.returncode, r.stderr[-400:])

    exe = work / f"{test_name}.exe"
    r = subprocess.run(cell_link_cmd(exe, obj, objs, deps.baseline_archive()), capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return all_units("link-fail", r.returncode, r.stderr[-400:])

    out = {}
    for i, unit in enumerate(units):
        argv = [str(exe), selector_arg(i)] if fns else [str(exe)]
        out[unit] = run_exe(argv)
    return out


def run_exe(argv):
    try:
        r = subprocess.run(argv, capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        return ("timeout", 124, "timeout")
    code = r.returncode
    if code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"SIG{-code}"
        return ("signal", code, name)
    if code == 0:
        return ("pass", 0, "")
    err = r.stderr.decode("utf-8", errors="replace").strip()
    if code in (125, 126):
        # 126 is the harness's fall-through: no arm matched the selector. With
        # a correct harness that means the selected fn let control escape --
        # in practice undefined behaviour the optimiser turned into a
        # fall-through (seen: ritz1 loading a global array through null).
        return ("harness", code, f"harness fell through (selector unmatched or UB in test fn) {err[:200]}")
    return ("bad-exit", code, err[:300])


COMPILER_NAMES = ("ritz0", "ritz1_bootstrap", "ritz1")


def parse_compilers(spec):
    """`all`, one compiler, or a comma list (`ritz0,ritz1_bootstrap`) -> names, in
    COMPILER_NAMES order whatever order they were given in.

    The list form lets `make smoke` (AGAST #1803) run both compilers in one
    process, so the ritzlib objects are built once instead of once per run.
    """
    if spec == "all":
        return list(COMPILER_NAMES)
    names = [normalize_compiler(n.strip()) for n in spec.split(",") if n.strip()]
    bad = [n for n in names if n not in COMPILER_NAMES]
    if bad or not names:
        raise ValueError(f"unknown compiler(s) {bad or spec!r}; "
                         f"choose from all, {', '.join(COMPILER_NAMES)} or a comma list")
    return [c for c in COMPILER_NAMES if c in names]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default=".*",
                    help="regex over file names (e.g. test_issue_) to select files")
    ap.add_argument("--compiler", default="all",
                    help="all, ritz0, ritz1_bootstrap, ritz1, or a comma list")
    ap.add_argument("--jobs", "-j", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--verbose", "-v", action="store_true")
    ap.add_argument("--rebuild", action="store_true",
                    help="Rebuild ritz1_bootstrap and ritz1 before running. "
                         "Use after editing ritz1 source so the self-hosted "
                         "binary reflects the changes too.")
    args = ap.parse_args()

    # Before env is copied: the executables built under the temp dir are run from there: a noexec /tmp
    # (bangerang's CIS policy) would fail every one with EACCES.
    try:
        exec_tmpdir.ensure_exec_tmpdir(out=sys.stdout)
    except exec_tmpdir.SetupError as e:
        print(f"SETUP ERROR: {e}")
        return exec_tmpdir.EXIT_SETUP
    # In os.environ too: closures are resolved in-process (build.cas_closure).
    os.environ["RITZ_PATH"] = RITZ_PATH_ENV
    env = os.environ.copy()

    if args.rebuild:
        print("# Rebuilding ritz1_bootstrap + ritz1...", flush=True)
        rc = rebuild_ritz1(env)
        if rc != 0:
            print(f"FATAL: make bootstrap failed (rc={rc})")
            return 3

    try:
        selected = parse_compilers(args.compiler)
    except ValueError as e:
        ap.error(str(e))
    binaries = {"ritz0": None, "ritz1_bootstrap": RITZ1, "ritz1": RITZ1_SH}
    compilers = [(c, binaries[c]) for c in selected]

    test_re = re.compile(args.tests)
    tests = [t for t in discover_test_files() if test_re.search(t)]
    srcs = {t: (TEST_DIR / f"{t}.ritz").read_text() for t in tests}

    with tempfile.TemporaryDirectory(prefix="matrix_") as tmpdir:
        print(ritzlib_coverage_line(), flush=True)
        n_units = sum(len(units_for(t, s)) for t, s in srcs.items())
        print(f"# {len(tests)} test files, {n_units} units "
              f"({sum(count_test_markers(s) for s in srcs.values())} [[test]] fns) "
              f"× {len(compilers)} compiler(s), -j{args.jobs}", flush=True)
        print(f"# Fetching ritzlib objects from {build_module().cas.default_root()} ...",
              flush=True)
        ritzlib_objs, err = build_ritzlib_objs(tmpdir, env, jobs=max(1, args.jobs))
        if err:
            print(f"FATAL: {err}")
            return 2
        baseline_srcs, _ = resolve_ritzlib_modules()
        deps = DepObjects(tmpdir, env, baseline_srcs, ritzlib_objs)

        results = {c: {} for c, _ in compilers}
        jobs = [(t, c, b) for t in tests for c, b in compilers]
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futs = {pool.submit(run_file, t, c, b, deps, env, tmpdir): (t, c) for t, c, b in jobs}
            done = {}
            for fut in as_completed(futs):
                done[futs[fut]] = fut.result()
        for test_name in tests:
            for cname, _ in compilers:
                file_res = done[(test_name, cname)]
                results[cname].update(file_res)
                bad = {u: r for u, r in file_res.items() if r[0] != "pass"}
                tag = "OK" if not bad else "FAIL"
                suffix = f" {len(file_res) - len(bad)}/{len(file_res)}"
                if bad:
                    statuses = sorted({r[0] for r in bad.values()})
                    suffix += f" [{', '.join(statuses)}]"
                print(f"  {cname:20s} {test_name:45s} {tag}{suffix}", flush=True)

        print("\n=== Summary (test fns passed / run) ===")
        for cname, _ in compilers:
            passed = sum(1 for r in results[cname].values() if r[0] == "pass")
            skipped = sum(1 for r in results[cname].values() if r[0] in SKIP_STATUSES)
            total = len(results[cname])
            note = f"  ({skipped} skipped: host CPU, see REQUIRES_CPU)" if skipped else ""
            print(f"  {cname:20s} {passed}/{total}{note}")

        print("\n=== Failures by compiler ===")
        for cname, _ in compilers:
            fails = [(t, r) for t, r in results[cname].items() if r[0] != "pass"]
            if not fails:
                continue
            print(f"\n-- {cname} ({len(fails)} failures) --")
            for t, (status, code, info) in sorted(fails):
                detail = info if args.verbose else info[:120]
                print(f"  {t}: {status} (code={code}) {detail}".replace("\n", " ⏎ "))

        # Classify, report, and let the outcome reach the exit
        # code. Plus the floor: what ran must cover what is on
        # disk, or the gate is red no matter how green the cells are.
        entries = kf.load()
        outcomes = classify_all({cname: results[cname] for cname, _ in compilers}, entries)
        floor = floor_violations(srcs, results)
        print("\n=== Gate ===")
        for cname, o in outcomes.items():
            if o.hard:
                by_file = {}
                for u in o.hard:
                    by_file.setdefault(u.partition("::")[0], []).append(u)
                print(f"  ✗ {cname}: {len(o.hard)} unexpected failure(s) in {len(by_file)} file(s):")
                for f, us in sorted(by_file.items()):
                    st = sorted({results[cname][u][0] for u in us})
                    print(f"      {f}: {len(us)} fn [{', '.join(st)}]")
            es = kf.entries_for("matrix", cname, entries)
            excused = {}
            for u, key in o.known.items():
                excused.setdefault(key, []).append(u)
            for key, us in sorted(excused.items()):
                print(f"  ⚠ {cname}: {key} ({len(us)} fn) — {es[key].cite}")
            for t in o.xpass:
                print(f"  ✗ {cname}: {t} is listed in known-failures/{es[t].agast}.toml but "
                      f"no longer fails that way — delete or narrow that entry")
        for v in floor:
            print(f"  ✗ floor: {v}")
        rc = matrix_exit_code(outcomes)
        if floor:
            rc = 1
        print("  ✓ matrix gate green" if rc == 0 else "  💥 matrix gate FAILED")

    return rc


if __name__ == "__main__":
    sys.exit(main())
