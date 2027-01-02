"""AGAST #1659: ritz1/Makefile must rebuild importers when an import changes.

`$(BUILD_DIR)/%.ll: $(SRC_DIR)/%.ritz` used to depend only on the module's own
source.  Change a struct in emitter_core.ritz and every module that imports it
kept its old .o with the old field offsets; ritz1 linked and was silently
miscompiled (#1497: 30 bogus ritz0-unit failures after a rebase).

These tests drive the *real* ritz1/Makefile against a scratch copy of ritz1/,
ritzlib/ and runtime/, with RITZ0 overridden by a fake that records which
sources it compiled and writes trivial IR (and the CAS and clang's object
step by fakes that copy one empty object).  So they check Make's dependency
graph, not the compiler.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent  # projects/ritz
IMPORT_RE = re.compile(r"^\s*(?:pub\s+)?import\s+([A-Za-z_][\w.]*)", re.M)

# Shell, not Python: every rebuild test spawns one of these
# per source file -- "every importer"/"every module" tests spawn hundreds --
# and a `python3` start is ~35ms against ~1-2ms for a shell script, which
# was most of this file's cost in the tools/ budget. Same contract as the
# python versions below had: record the source ritz0 (or the CAS) was asked
# to compile, in the shape `_make` parses, and write trivial IR to `-o`'s
# target.  Parameter expansion, not basename/dirname: those were two more
# processes per module.
FAKE_RITZ0 = textwrap.dedent(
    """\
    #!/bin/sh
    src="$1"; out=""; prev=""
    for a in "$@"; do
        [ "$prev" = "-o" ] && out="$a"
        prev="$a"
    done
    name=${src##*/}; dir=${src%/*}
    case "${dir##*/}" in
        src) echo "$name" ;;
        *)   echo "ritzlib/$name" ;;
    esac >> "${0%/*}/compiled.log"
    if [ "$name" = "main.ritz" ]; then
        printf '; fake\\ndefine i32 @main(i32 %%a, ptr %%b, ptr %%c) {\\n  ret i32 0\\n}\\n' > "$out"
    else
        printf '; fake\\n' > "$out"
    fi
    """
)

# ritzlib objects come from `cas.py get-or-build`, which always
# runs the real ritz0; this stands in for it the way FAKE_RITZ0 stands in for
# ritz0: record the source, emit a trivial object.
FAKE_CAS_OBJ = textwrap.dedent(
    """\
    #!/bin/sh
    src="$1"; out="$2"
    echo "ritzlib/${src##*/}" >> "${0%/*}/compiled.log"
    ll="${out%.*}.ll"
    printf '; fake\\n' > "$ll"
    exec cp "${0%/*}/empty.o" "$out"
    """
)

# CLANG_OBJ: the fakes' IR is one line, so every module's object is the same
# empty one, copied rather than compiled (a clang start per module was the
# next cost after the shell's).  Real IR -- main's, the runtime shims' -- is
# compiled, so ritz1_bootstrap still links.
FAKE_CLANG_OBJ = textwrap.dedent(
    """\
    #!/bin/sh
    out=""; in=""; prev=""
    for a in "$@"; do
        [ "$prev" = "-o" ] && out="$a"
        case "$a" in *.ll) in="$a" ;; esac
        prev="$a"
    done
    if [ -n "$in" ] && { IFS= read -r first && ! read -r _; } < "$in" \\
            && [ "$first" = "; fake" ]; then
        exec cp "${0%/*}/empty.o" "$out"
    fi
    exec clang --target=x86_64-unknown-linux-gnu "$@"
    """
)

# MKDEPS, once built_tree's build has run the real one for every module: the
# .d it wrote, again.  No test here edits an import line, so the real one
# would print the same text, and its interpreter start and import walk were
# most of a rebuild.
REPLAY_MKDEPS = textwrap.dedent(
    """\
    #!/bin/sh
    name=${2##*/}
    exec cat "${0%/*}/mkdeps/${name%.*}.d"
    """
)

FAKES = {"fake_ritz0.sh": FAKE_RITZ0, "fake_cas_obj.sh": FAKE_CAS_OBJ,
         "fake_clang_obj.sh": FAKE_CLANG_OBJ, "replay_mkdeps.sh": REPLAY_MKDEPS}

pytestmark = [
    pytest.mark.skipif(
        not (shutil.which("make") and shutil.which("clang") and shutil.which("ld")),
        reason="needs make, clang and ld",
    ),
    # One worker builds built_tree once: as a module fixture it was built
    # again by every xdist worker that drew one of these tests.
    pytest.mark.xdist_group("ritz1_incremental_deps"),
]


def _copy_sources(src: Path, dst: Path) -> None:
    """Copy the ritz1/, ritzlib/ and runtime/ sources of `src` into `dst`."""
    shutil.copytree(
        src / "ritz1",
        dst / "ritz1",
        ignore=shutil.ignore_patterns("build", "__pycache__"),
        # Copy links as links: a dangling build.py convenience
        # link would otherwise raise shutil.Error. Tracked links are relative
        # into ritzlib/, so they resolve inside the scratch copy.
        symlinks=True,
    )
    shutil.copytree(
        src / "ritzlib",
        dst / "ritzlib",
        ignore=shutil.ignore_patterns("*.o", "*.ll", "__pycache__"),
        symlinks=True,
    )
    (dst / "runtime").mkdir()
    for f in [src / "runtime" / "Makefile", *(src / "runtime").glob("*.ll")]:
        shutil.copy(f, dst / "runtime")


@pytest.fixture(scope="module")
def built_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A scratch projects/ritz with ritz1 fully built by the fake compiler."""
    tree = _fresh_tree(tmp_path_factory.mktemp("ritz"))
    _make(tree)
    build = tree / "ritz1" / "build"
    assert (build / "ritz1_bootstrap").exists()
    (tree / "mkdeps").mkdir()
    for d in build.glob("*.d"):
        shutil.copy(d, tree / "mkdeps")
    return tree


@pytest.fixture
def tree(built_tree: Path, tmp_path: Path) -> Path:
    """A private copy of the built tree (copy2 keeps mtimes, so it stays built)."""
    dst = tmp_path / "projects_ritz"
    shutil.copytree(built_tree, dst, symlinks=True)
    return dst


def _fake_vars(tree: Path) -> list[str]:
    """The make variables that put the fakes in place of the compilers, and
    the recorded .d files in place of mkdeps.py in a copy of built_tree."""
    replay = [f"MKDEPS={tree / 'replay_mkdeps.sh'}"] if (tree / "mkdeps").exists() else []
    return [
        *replay,
        f"RITZ0={tree / 'fake_ritz0.sh'}",
        f"CAS_OBJ={tree / 'fake_cas_obj.sh'}",
        f"CLANG_OBJ={tree / 'fake_clang_obj.sh'}",
        f"RITZ0_ID=cat {tree / 'fake_ritz0.id'}",
    ]


def _make_args(tree: Path, *extra: str) -> list[str]:
    return ["make", "-C", str(tree / "ritz1"), "ritz1_bootstrap", *_fake_vars(tree), *extra]


def _make_proc(tree: Path, *extra: str) -> subprocess.CompletedProcess:
    """Run `make -C ritz1 ritz1_bootstrap` with the fakes, plus `extra` make arguments."""
    return subprocess.run(_make_args(tree, *extra), capture_output=True, text=True)


def _make(tree: Path) -> list[str]:
    """Run `make -C ritz1 ritz1_bootstrap`; return the sources ritz0 compiled."""
    log = tree / "compiled.log"
    log.unlink(missing_ok=True)
    proc = _make_proc(tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return sorted(log.read_text().split()) if log.exists() else []


def _edit_struct(path: Path) -> None:
    """Change only a struct definition (add a field), and make it newer."""
    text = path.read_text()
    m = re.search(r"^(pub\s+)?struct\s+\w+[^\n]*\n", text, re.M)
    assert m, f"no struct in {path}"
    path.write_text(text[: m.end()] + "    zz_added_by_test: i64\n" + text[m.end() :])
    future = time.time() + 5
    os.utime(path, (future, future))


def _importers(tree: Path, module: str) -> set[str]:
    """ritz1 sources that import `module` directly or transitively."""
    srcs = {
        p.stem: IMPORT_RE.findall(p.read_text())
        for p in (tree / "ritz1" / "src").glob("*.ritz")
    }
    hit = {module}
    changed = True
    while changed:
        changed = False
        for name, imports in srcs.items():
            if name not in hit and any(i in hit for i in imports):
                hit.add(name)
                changed = True
    return {f"{n}.ritz" for n in hit if n != module}


@pytest.mark.integration
def test_noop_rebuild_compiles_nothing(tree: Path) -> None:
    assert _make(tree) == []


@pytest.mark.integration
def test_a_module_the_compiler_skips_is_not_compiled_again(tree: Path) -> None:
    """A source newer than its .ll with the same text: ritz0's cache answers
    and leaves the .ll as it was. One make settles it, not every make."""
    log = tree / "asked.log"
    skipping = tree / "skipping_ritz0.sh"
    skipping.write_text(f'#!/bin/sh\necho "$1" >> {log}\n')
    skipping.chmod(0o755)
    # main.ritz: no module imports it, so only it is asked again.
    _make_newer(tree, tree / "ritz1" / "src" / "main.ritz")
    first = _make_proc(tree, f"RITZ0={skipping}")
    assert first.returncode == 0, first.stdout + first.stderr
    assert log.read_text().split() == ["src/main.ritz"]
    log.unlink()
    second = _make_proc(tree, f"RITZ0={skipping}")
    assert second.returncode == 0, second.stdout + second.stderr
    assert not log.exists(), log.read_text()


@pytest.mark.integration
def test_struct_change_rebuilds_every_importer(tree: Path) -> None:
    _edit_struct(tree / "ritz1" / "src" / "ast.ritz")
    compiled = set(_make(tree))
    expected = _importers(tree, "ast") | {"ast.ritz"}
    assert len(expected) > 10  # ast is imported nearly everywhere
    missing = expected - compiled
    assert not missing, f"stale objects would be linked: {sorted(missing)}"
    # Precise, not "rebuild the world": a leaf nobody needs stays put.
    assert "tokens_gen.ritz" not in compiled
    assert not any(c.startswith("ritzlib/") for c in compiled)


@pytest.mark.integration
def test_transitive_import_change_rebuilds(tree: Path) -> None:
    # main does not import emitter_decl directly, only via emitter ->
    # emitter_stmt.  (Not emitter_core: main uses its names, so imports it,
    # directly.  Not emitter_stmt: it declares no struct; DeclTy lives in
    # emitter_decl.)
    main_imports = IMPORT_RE.findall((tree / "ritz1/src/main.ritz").read_text())
    assert "emitter_decl" not in main_imports and "emitter" in main_imports
    _edit_struct(tree / "ritz1" / "src" / "emitter_decl.ritz")
    assert "main.ritz" in set(_make(tree))


@pytest.mark.integration
def test_ritzlib_struct_change_rebuilds_importers(tree: Path) -> None:
    _edit_struct(tree / "ritzlib" / "gvec.ritz")
    compiled = set(_make(tree))
    assert "ritzlib/gvec.ritz" in compiled
    assert "main.ritz" in compiled  # main imports ritzlib.gvec


@pytest.mark.integration
def test_ritz0_change_rebuilds_every_module(tree: Path) -> None:
    # a .ll depended on its .ritz alone, so after a ritz0 fix an
    # incremental build linked the modules the old ritz0 compiled, bug
    # included.  ritz0's fingerprint (RITZ0_ID) is a prerequisite of each.
    # the ritzlib rules were missed -- their .o came from the
    # CAS keyed on ritz0, but make never asked it again, so those objects
    # stayed as the old ritz0 compiled them.  The stamp is their prerequisite
    # too now.
    (tree / "fake_ritz0.id").write_text("ritz0-v2\n")
    compiled = set(_make(tree))
    every = {p.name for p in (tree / "ritz1" / "src").glob("*.ritz")}
    missing = every - compiled
    assert not missing, f"compiled by the old ritz0: {sorted(missing)}"
    assert any(c.startswith("ritzlib/") for c in compiled), \
        "the ritzlib objects were not re-obtained from the CAS after a ritz0 change"
    # The same fingerprint again is a no-op: the stamp is rewritten only
    # when it changes.
    assert _make(tree) == []


@pytest.mark.integration
def test_a_ritz0_build_is_current_however_ritz0_was_chosen(tree: Path) -> None:
    # The toolchain job builds with SEED=ritz0 when nothing is published, and
    # the jobs it hands the build to run make with the default, `auto`, which
    # finds nothing either.  The seed stamp named the word and not the
    # compiler, so those jobs rebuilt what they were handed.
    log = tree / "compiled.log"
    log.unlink(missing_ok=True)
    for extra in (("SEED=ritz0",), ("SEED=auto",), ("SEED=ritz0",)):
        proc = _make_proc(tree, *extra)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert not log.exists(), (extra, log.read_text().split())


def _seeded_make(tree: Path, *extra: str) -> subprocess.CompletedProcess:
    """`make -C ritz1 <extra>` with the fakes and FAKE_SEED as the compiler
    seed-compiler.sh resolves any key to (its RZ_SEED_COMPILER source)."""
    return subprocess.run(
        ["make", "-C", str(tree / "ritz1"), *extra, *_fake_vars(tree),
         f"SEED_COMPILER_SH={tree / 'fake_seed' / 'resolve.sh'}"],
        capture_output=True, text=True,
        env={**os.environ, "RZ_SEED_COMPILER": str(tree / "fake_seed" / "ritz1"),
             "FAKE_SEED_LOG": str(tree / "seeded.log")})


def _seeded(tree: Path) -> list[str]:
    """The sources the seed compiled since the last call."""
    log = tree / "seeded.log"
    names = sorted(log.read_text().split()) if log.exists() else []
    log.unlink(missing_ok=True)
    return names


@pytest.mark.integration
def test_a_base_seeded_build_keeps_its_seed(tree: Path) -> None:
    # A gate with nothing published builds ritz1 seeded from its base's
    # ritz1 (toolchain-build.sh), which no other job's make can resolve.
    # A job's make chose ritz0 instead: it rebuilt the compiler it was
    # handed, and a partial rebuild linked ritz0 objects against the seed's,
    # whose global symbols are named differently (an undefined
    # g_compile_arena).  The build pins its seed, so every later make in
    # the tree, or in a copy of it, compiles with that one.
    seed = tree / "fake_seed" / "ritz1"
    seed.parent.mkdir()
    seed.write_text(FAKE_RITZ0.replace(
        '"${0%/*}/compiled.log"', '"${FAKE_SEED_LOG:?}"'))
    seed.chmod(0o755)
    resolve = seed.parent / "resolve.sh"
    resolve.write_text('#!/bin/sh\nprintf "%s\\n" "$RZ_SEED_COMPILER"\n')
    resolve.chmod(0o755)
    # Which compiler a module is given doesn't depend on how many there are.
    few = ("SOURCES=tokens_gen ast no_effect main", "RITZLIB_MODULES=sys gvec")
    for goal in ("ritz1_bootstrap", "pin-seed"):
        proc = _seeded_make(tree, goal, "SEED=0123abcd", *few)
        assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "main.ritz" in _seeded(tree)
    shutil.rmtree(seed.parent)  # the pin is all a job has
    job = tree.parent / "job"
    shutil.copytree(tree, job, symlinks=True)
    (job / "compiled.log").unlink(missing_ok=True)
    proc = _seeded_make(job, "ritz1_bootstrap", *few)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Seeded compiling" not in proc.stdout and "Compiling" not in proc.stdout, proc.stdout
    (job / "ritz1" / "src" / "no_effect.ritz").touch()
    proc = _seeded_make(job, "ritz1_bootstrap", *few)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "no_effect.ritz" in _seeded(job)
    assert not (job / "compiled.log").exists(), "ritz0 compiled into a seeded build"
    # An explicit SEED is a real change of seed: it drops the pin and rebuilds.
    proc = _make_proc(job, "SEED=ritz0", *few)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "main.ritz" in (job / "compiled.log").read_text().split()
    assert not (job / "ritz1" / "build" / "seed").exists()
    proc = _make_proc(job, *few)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _seeded(job) == [], "a dropped pin came back"


@pytest.mark.integration
def test_clean_removes_dep_files(tree: Path) -> None:
    subprocess.run(
        ["make", "-C", str(tree / "ritz1"), "clean"], check=True, capture_output=True
    )
    assert not list((tree / "ritz1" / "build").glob("*.d"))


# --- ritz1 is relinked only for its own inputs, and atomically --
#
# Under xdist a test exec'd ritz1/build/ritz1_bootstrap while a nested session's
# `make -C ritz1 ritz1_bootstrap` relinked it: `PermissionError: [Errno 13]`, or the file
# missing.  ld writes its output in place, so for the length of the link the
# path is a truncated, not-yet-executable file.  The relink had no reason of
# ritz1's own either: build.py rewrites runtime/ritz_start.x86_64.o whenever its
# producer stamp differs (rllvm), and ritz1 linked that shared
# object, so the first hosted build of a session made ritz1 stale.


def _identity(path: Path) -> tuple[int, int]:
    st = path.stat()
    return st.st_ino, st.st_mtime_ns


def _make_newer(tree: Path, path: Path) -> None:
    """Make `path` the one file newer than everything else in `tree`.

    The rest of the tree is aged rather than `path` dated ahead: a future
    mtime makes make warn of clock skew.
    """
    earlier = time.time() - 60
    for f in tree.rglob("*"):
        if f.is_file() and not f.is_symlink():
            os.utime(f, (earlier, earlier))
    os.utime(path)


def _link_temps(tree: Path) -> list[Path]:
    return sorted((tree / "ritz1" / "build").glob("*.tmp.*"))


@pytest.mark.integration
def test_a_rewritten_shared_runtime_object_does_not_relink_ritz1(tree: Path) -> None:
    ritz1 = tree / "ritz1" / "build" / "ritz1_bootstrap"
    shared = tree / "runtime" / "ritz_start.x86_64.o"
    shared.write_bytes(b"what build.py's rllvm wrote")
    _make_newer(tree, shared)
    before = _identity(ritz1)
    assert _make(tree) == []
    assert _identity(ritz1) == before, "ritz1 relinked for build.py's runtime object"


@pytest.mark.integration
def test_an_edited_runtime_shim_relinks_ritz1(tree: Path) -> None:
    """The converse: ritz1 still follows the shim's source."""
    ritz1 = tree / "ritz1" / "build" / "ritz1_bootstrap"
    before = _identity(ritz1)
    shim = tree / "runtime" / "ritz_start.x86_64.ll"
    shim.write_text(shim.read_text() + "; edited\n")
    _make_newer(tree, shim)
    _make(tree)
    assert _identity(ritz1) != before, "an edited runtime shim left ritz1 as it was"


@pytest.mark.integration
def test_relink_replaces_ritz1_atomically(tree: Path) -> None:
    """Until the new binary is whole, the path is the old binary, whole.

    The ld below is the real one, then a look at ritz1/build/ritz1_bootstrap before it
    returns: linked in place, the path is already the new file (and was
    missing, then not executable, while ld wrote it).
    """
    ritz1 = tree / "ritz1" / "build" / "ritz1_bootstrap"
    held = tree / "held_ritz1"  # the old binary, as an exec in flight has it
    os.link(ritz1, held)
    old_bytes = held.read_bytes()
    seen = tree / "seen"
    peeking_ld = tree / "peeking_ld"
    peeking_ld.write_text(textwrap.dedent(
        f"""\
        #!/bin/sh
        ld "$@" || exit
        if [ -x {ritz1} ] && cmp -s {ritz1} {held}; then
            echo old > {seen}
        else
            echo replaced > {seen}
        fi
        """))
    peeking_ld.chmod(0o755)
    _make_newer(tree, tree / "ritz1" / "build" / "main.o")
    proc = _make_proc(tree, f"RITZ1_LD={peeking_ld}")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert seen.read_text() == "old\n", "ritz1 was replaced while ld still ran"
    assert ritz1.stat().st_ino != held.stat().st_ino, "ritz1 was not relinked"
    assert held.read_bytes() == old_bytes
    assert os.access(ritz1, os.X_OK)
    assert _link_temps(tree) == []


@pytest.mark.integration
def test_a_failed_link_keeps_the_old_ritz1(tree: Path) -> None:
    ritz1 = tree / "ritz1" / "build" / "ritz1_bootstrap"
    old_bytes = ritz1.read_bytes()
    broken_ld = tree / "broken_ld"
    broken_ld.write_text(textwrap.dedent(
        """\
        #!/bin/sh
        # Write half an output, as a killed or failing ld leaves one.
        while [ "$1" != "-o" ]; do shift; done
        echo half > "$2"
        exit 1
        """))
    broken_ld.chmod(0o755)
    _make_newer(tree, tree / "ritz1" / "build" / "main.o")
    before = _identity(ritz1)
    proc = _make_proc(tree, f"RITZ1_LD={broken_ld}")
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert _identity(ritz1) == before and ritz1.read_bytes() == old_bytes
    assert _link_temps(tree) == []


# --- two builds of one tree at once both succeed -----------------
#
# Two xdist workers each ran `./rz build goliath`, and both rebuilt
# ritz1_bootstrap in one ritz1/build: each recipe wrote a fixed
# build/<name>.d.tmp, so one make's `mv` found the file the other had already
# moved (`mv: cannot stat 'build/tokens_gen.d.tmp'`).  A build holds the build
# directory's lock, so a second one waits, then finds the tree up to date.


def _fresh_tree(tmp_path: Path) -> Path:
    """A scratch projects/ritz with the fakes and nothing built."""
    tree = tmp_path / "projects_ritz"
    tree.mkdir()
    _copy_sources(ROOT, tree)
    for name, body in FAKES.items():
        p = tree / name
        p.write_text(body)
        p.chmod(0o755)
    (tree / "fake.ll").write_text("; fake\n")
    subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", "-c", str(tree / "fake.ll"),
                    "-o", str(tree / "empty.o")], check=True, capture_output=True)
    (tree / "fake_ritz0.id").write_text("ritz0-v1\n")
    return tree


@pytest.mark.integration
def test_concurrent_builds_in_one_tree_both_succeed(built_tree: Path, tmp_path: Path) -> None:
    tree = _fresh_tree(tmp_path)
    shutil.copytree(built_tree / "mkdeps", tree / "mkdeps")
    # Each build logs to a file: a pipe left unread while the other build is
    # waited on fills up and stalls the build writing to it.
    logs = [tmp_path / f"build{i}.log" for i in range(2)]
    builds = []
    for log in logs:
        with open(log, "w") as out:
            builds.append(subprocess.Popen(_make_args(tree, "-j4"), stdout=out,
                                           stderr=subprocess.STDOUT))
    for b, log in zip(builds, logs):
        assert b.wait(timeout=300) == 0, log.read_text()
    assert os.access(tree / "ritz1" / "build" / "ritz1_bootstrap", os.X_OK)
    # Serialised, not merely lucky: each module was compiled once, by
    # whichever build held the lock; the other found it up to date.
    compiled = (tree / "compiled.log").read_text().split()
    assert len(compiled) == len(set(compiled)), sorted(compiled)


def _holding_build_lock(tree: Path):
    """Open and exclusively lock ritz1/build/.lock, as a running build does."""
    import fcntl

    build = tree / "ritz1" / "build"
    build.mkdir(exist_ok=True)
    fd = os.open(build / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


@pytest.mark.integration
def test_a_build_waits_for_the_one_holding_the_lock(tree: Path) -> None:
    fd = _holding_build_lock(tree)
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            subprocess.run(["make", "-C", str(tree / "ritz1"), "stats"],
                           capture_output=True, timeout=3)
    finally:
        os.close(fd)


@pytest.mark.integration
def test_a_make_under_the_lock_does_not_wait_on_it(tree: Path) -> None:
    """A recipe that runs make on the build directory it already holds
    must not deadlock on its own lock."""
    fd = _holding_build_lock(tree)
    try:
        nested = subprocess.run(
            ["make", "-C", str(tree / "ritz1"), "stats"],
            capture_output=True, text=True, timeout=30,
            env={**os.environ,
                 "RITZ1_LOCKED_BUILD_DIR": str((tree / "ritz1" / "build").resolve())},
        )
    finally:
        os.close(fd)
    assert nested.returncode == 0, nested.stdout + nested.stderr


@pytest.mark.integration
def test_command_line_variables_reach_the_locked_build(tree: Path) -> None:
    """The build under the lock sees the caller's overrides (RITZ1_LD here)."""
    marker = tree / "ld_ran"
    marking_ld = tree / "marking_ld"
    marking_ld.write_text(f'#!/bin/sh\ntouch {marker}\nexec ld "$@"\n')
    marking_ld.chmod(0o755)
    _make_newer(tree, tree / "ritz1" / "build" / "main.o")
    proc = _make_proc(tree, f"RITZ1_LD={marking_ld}")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert marker.exists()


# `build.py build --all` leaves a convenience link at
# <pkg>/<bin> -> build/debug/<bin> (ritz1_bootstrap/ritz1 among ~60 others). The gate
# deletes ritz1/build/ but not the ignored link, so it dangles; a copytree that
# follows links then raised shutil.Error and all five tests above ERRORed at
# setup, which read like a regression in the commit under test.
def _scratch_src(root: Path) -> Path:
    """A minimal source tree shaped like projects/ritz for `_copy_sources`."""
    src = root / "src"
    for d in ("ritz1", "ritzlib", "runtime"):
        (src / d).mkdir(parents=True)
    (src / "runtime" / "Makefile").write_text("")
    (src / "ritzlib" / "io.ritz").write_text("")
    return src


@pytest.mark.unit
@pytest.mark.parametrize("pkg", ["ritz1", "ritzlib"])
def test_copy_sources_tolerates_dangling_link(tmp_path: Path, pkg: str) -> None:
    src = _scratch_src(tmp_path)
    (src / pkg / "dangling").symlink_to("build/debug/dangling")
    _copy_sources(src, tmp_path / "dst")
    assert (tmp_path / "dst" / pkg / "dangling").is_symlink()


@pytest.mark.unit
def test_copy_sources_keeps_tracked_links_inside_the_copy(tmp_path: Path) -> None:
    # A tracked link relative into ritzlib/ (as ritz1/bootstrap_ritzlib/*
    # were), copied as a link, resolves in the scratch tree.
    src = _scratch_src(tmp_path)
    (src / "ritz1" / "io.ritz").symlink_to("../ritzlib/io.ritz")
    _copy_sources(src, tmp_path / "dst")
    copied = tmp_path / "dst" / "ritz1" / "io.ritz"
    assert copied.is_symlink()
    assert copied.resolve() == (tmp_path / "dst" / "ritzlib" / "io.ritz").resolve()
