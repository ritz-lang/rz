"""No tools/ test runs a package's build or test (AGAST #5098, epic #5056).

The tools/ suite is held to its own CPU-s budget (`tools_budget.toml`,
#5059).  A test that runs a package's real build/test is not a unit test and
does not belong in it: `make -C projects/<pkg> test|suite`, or `rz test <pkg>
--compiler ritz1`, costs ~7 CPU-s cached, but on a cache miss (a
ritz1/ritzlib change) it rebuilds the compiler and the package.
test_buddhafinger_isolation.py went 7 -> 137 CPU-s that way and turned every
ritz1 train's `[tools/ unit tests]` step false-red against a cap sized from
cached runs (#5098).  The package's gate is main.yml's builder-matrix job
(#4826), and a change to the package itself runs its Makefile entry from the
smoke plan (`entry:<pkg>`).

This file holds the rule down, so the next test that reaches for a package
build is caught when it is written, not by a red train.  It reads each
spawn's argv statically, resolving module-level string/Path constants, f-
strings and `Path(__file__).resolve().parents[N]`.  A dry run (`make -n`) and
an argv it cannot resolve are skipped: a build assembled from a value this
cannot see is `spawn_guard`'s job at run time (tools/conftest.py loads it,
#4092), and the compile it costs still shows in the budget.
"""

from __future__ import annotations

import ast
import pathlib
import posixpath
import shlex

import pytest

from case_table import assert_rows

TOOLS = pathlib.Path(__file__).resolve().parent
REPO = TOOLS.parents[2]

_SUBPROCESS_SPAWNS = frozenset(
    {"run", "Popen", "call", "check_call", "check_output", "getoutput",
     "getstatusoutput"})
_OS_SPAWNS = frozenset(
    {"system", "popen", "posix_spawn", "posix_spawnp", "execv", "execve",
     "execvp", "execvpe", "spawnv", "spawnve", "spawnvp", "spawnvpe"})

# `make -n` prints the recipe; -q/-t only ask or touch.  None of them builds.
_MAKE_DRY_RUN = frozenset(
    {"-n", "--dry-run", "--just-print", "--question", "-q", "--touch", "-t"})

# The compiler's own package: building it is what several tools/ tests are
# about (test_ritz1_incremental_deps.py builds ritz1 in a scratch tree, and
# the Makefile documents it as a budgeted build test).  A build of any other
# workspace package is what this rule forbids.
_COMPILER_PACKAGE = "projects/ritz"


class _Constants:
    """Evaluate the string/Path expressions a spawn's argv is written with.

    Module-level assignments and `Path(__file__)...` are the shapes tools/
    tests use (`PKG = WORKSPACE / "projects/buddhafinger"`); anything else
    evaluates to None and its spawn is left to the run-time guard.
    """

    def __init__(self, path: pathlib.Path, tree: ast.Module):
        self.path = path
        self.names: dict[str, ast.expr] = {}
        for stmt in tree.body:
            target = value = None
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target, value = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                target, value = stmt.target, stmt.value
            if isinstance(target, ast.Name):
                self.names[target.id] = value

    def eval(self, node: ast.AST, depth: int = 0):
        if depth > 12 or node is None:
            return None
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, (str, int)) else None
        if isinstance(node, ast.JoinedStr):
            out = ""
            for part in node.values:
                if isinstance(part, ast.Constant):
                    out += str(part.value)
                elif isinstance(part, ast.FormattedValue):
                    v = self.eval(part.value, depth + 1)
                    if v is None:
                        return None
                    out += str(v)
                else:
                    return None
            return out
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return str(self.path)
            if node.id in self.names:
                return self.eval(self.names[node.id], depth + 1)
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = self.eval(node.left, depth + 1), self.eval(node.right, depth + 1)
            if left is None or right is None:
                return None
            return pathlib.Path(str(left)) / str(right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "str" and node.args:
                v = self.eval(node.args[0], depth + 1)
                return None if v is None else str(v)
            if node.func.id == "Path" and node.args:
                v = self.eval(node.args[0], depth + 1)
                return None if v is None else pathlib.Path(str(v))
            return None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "resolve" and not node.args:
                v = self.eval(node.func.value, depth + 1)
                return None if v is None else pathlib.Path(str(v)).resolve()
            return None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            v = self.eval(node.value, depth + 1)
            return None if v is None else pathlib.Path(str(v)).parent
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) \
                and node.value.attr == "parents":
            base, idx = self.eval(node.value.value, depth + 1), self.eval(node.slice, depth + 1)
            if base is None or not isinstance(idx, int) or isinstance(idx, bool):
                return None
            parent = pathlib.Path(str(base)).resolve()
            for _ in range(idx + 1):
                parent = parent.parent
            return parent
        return None


def _is_spawn(func: ast.expr) -> bool:
    if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
        return False
    if func.value.id == "subprocess":
        return func.attr in _SUBPROCESS_SPAWNS
    if func.value.id == "os":
        return func.attr in _OS_SPAWNS
    return False


def _argv(call: ast.Call, constants: _Constants) -> list[str] | None:
    if not call.args:
        return None
    first = call.args[0]
    if isinstance(first, (ast.List, ast.Tuple)):
        # An unresolved element ("?") is kept, not fatal: the program can be
        # after one (`[sys.executable, "build.py", ...]`), and a "?" argument
        # simply never matches a package.
        argv = ["?" if (v := constants.eval(e)) is None else str(v)
                for e in first.elts]
        # One-element form: a string command, not an argv list.
        if len(argv) == 1 and " " in argv[0]:
            return shlex.split(argv[0])
        return argv
    value = constants.eval(first)
    return shlex.split(value) if isinstance(value, str) else None


def _package_rel(target: str, workspace: pathlib.Path) -> str | None:
    """`target` as a workspace-relative path if it is a package directory."""
    path = pathlib.Path(target)
    if not path.is_absolute():
        path = pathlib.Path(workspace) / path
    try:
        rel = path.resolve().relative_to(pathlib.Path(workspace).resolve())
    except ValueError:
        return None
    return rel.as_posix() if (path / "ritz.toml").is_file() else None


def _make_directory(args: list[str]) -> str | None:
    for i, arg in enumerate(args):
        if arg in ("-C", "--directory") and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--directory="):
            return arg.partition("=")[2]
        if arg.startswith("-C") and len(arg) > 2:
            return arg[2:]
    return None


def _compiler(args: list[str]) -> str | None:
    for i, arg in enumerate(args):
        if arg == "--compiler" and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--compiler="):
            return arg.partition("=")[2]
    return None


#: Programs that build a package.  The tool is often not argv[0] (a
#: `[sys.executable, "build.py", ...]` spawn), so it is looked for near the
#: front rather than assumed.
_PROGRAMS = frozenset({"make", "rz", "build.py"})


def _program(args: list[str]) -> tuple[int, str] | None:
    for i, arg in enumerate(args[:3]):
        name = posixpath.basename(arg)
        if name in _PROGRAMS:
            return i, name
    return None


def package_build(argv: list[str], workspace: pathlib.Path,
                  cwd: str | None = None) -> str | None:
    """Why `argv` is a package build (AGAST #5098), or None.

    Flagged: `make` in a workspace package's directory (its `-C`, or the
    call's `cwd=`; not the compiler's own, not a dry run); `rz`/`build.py`
    `build|test` with `--all`, or with a compiled compiler
    (ritz1_bootstrap/ritz1), which is `rz`'s default when it names none.  A
    ritz0 build (`rz ... --compiler ritz0`, or build.py's default) is
    allowed: the Python compiler is cheap.
    """
    found = _program(argv)
    if found is None:
        return None
    index, program = found
    args = argv[index + 1:]
    if program == "make":
        if any(arg in _MAKE_DRY_RUN for arg in args):
            return None
        directory = _make_directory(args) or cwd
        rel = directory and _package_rel(directory, workspace)
        if rel and rel != _COMPILER_PACKAGE:
            return f"make in package {rel}"
        return None
    subcommand = next((a for a in args if a in ("build", "test")), None)
    if subcommand is None:
        return None
    if "--all" in args:
        return f"{program} {subcommand} --all builds the whole workspace"
    compiler = _compiler(args)
    if compiler is None and program == "rz":
        return f"rz {subcommand} with rz's default compiler (ritz1) builds a package"
    if compiler and compiler.startswith("ritz1"):
        return f"{program} {subcommand} --compiler {compiler} builds a package"
    return None


def _spawn_cwd(call: ast.Call, constants: _Constants) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "cwd":
            value = constants.eval(keyword.value)
            return None if value is None else str(value)
    return None


def scan_source(source: str, path: pathlib.Path, workspace: pathlib.Path) -> list[tuple[int, str, str]]:
    """(line, command, reason) for every package build a source spawns."""
    tree = ast.parse(source, filename=str(path))
    constants = _Constants(path, tree)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_spawn(node.func):
            continue
        argv = _argv(node, constants)
        reason = package_build(argv, workspace, _spawn_cwd(node, constants)) if argv else None
        if reason:
            found.append((node.lineno, " ".join(argv), reason))
    return found


def _test_files() -> list[pathlib.Path]:
    return sorted(TOOLS.rglob("test_*.py"))


@pytest.mark.unit
def test_no_tools_test_spawns_a_package_build():
    offenders = {}
    for path in _test_files():
        hits = scan_source(path.read_text(), path, REPO)
        if hits:
            offenders[path.relative_to(REPO).as_posix()] = hits
    assert offenders == {}, (
        "a tools/ test must not run a package's build/test (AGAST #5098): on a "
        "compiler change it rebuilds the compiler and package and turns "
        "[tools/ unit tests] false-red. Move it to a gate step or the "
        "builder-matrix job, and keep a cheap static pin here.\n"
        + "\n".join(f"{name}:{line}: {cmd}  ({why})"
                    for name, hits in offenders.items()
                    for line, cmd, why in hits))


# --- the rule, on planted sources ------------------------------------------


@pytest.fixture
def workspace(tmp_path):
    """A workspace with buddhafinger (a package), the compiler (a package),
    and a non-package directory under it."""
    for rel, ritz_toml in (("projects/buddhafinger", True),
                           ("projects/ritz", True),
                           ("projects/ritz/runtime", False)):
        directory = tmp_path / rel
        directory.mkdir(parents=True)
        if ritz_toml:
            (directory / "ritz.toml").write_text(
                '[package]\nname = "x"\nversion = "0.1.0"\n')
    return tmp_path


@pytest.mark.unit
def test_a_package_make_entry_is_flagged(workspace):
    pkg = str(workspace / "projects" / "buddhafinger")
    assert package_build(["make", "-C", pkg, "suite"], workspace) == \
        "make in package projects/buddhafinger"
    assert package_build(["make", "-C", pkg, "test"], workspace)


@pytest.mark.unit
def test_a_dry_run_is_not_a_build(workspace):
    pkg = str(workspace / "projects" / "buddhafinger")
    assert package_build(["make", "-n", "-C", pkg, "test"], workspace) is None
    assert package_build(["make", "-C", pkg, "--dry-run", "suite"], workspace) is None


@pytest.mark.unit
def test_the_compilers_own_package_is_not_flagged(workspace):
    # Building the compiler is what several tools/ tests are for, and the
    # Makefile documents the budgeted one (test_ritz1_incremental_deps.py).
    compiler = str(workspace / "projects" / "ritz")
    assert package_build(["make", "-C", compiler, "ritz1_bootstrap"], workspace) is None
    # A non-package directory under it is not a package build either.
    runtime = str(workspace / "projects" / "ritz" / "runtime")
    assert package_build(["make", "-C", runtime, "all"], workspace) is None


@pytest.mark.unit
def test_rz_and_build_py_verdicts(workspace):
    """A compiled compiler, `--all`, or `rz` naming no compiler (its default
    is ritz1, AGAST #5069) is a package build; a ritz0 one is cheap and is
    not.  The tool need not be argv[0]: the build.py tests spawn
    `[sys.executable, "build.py", ...]`."""
    def verdict(argv, want):
        """`want` is the reason, True for any reason, or None for no build."""
        got = package_build(argv, workspace)
        if want is True:
            assert got, argv
        else:
            assert got == want, got

    assert_rows(verdict, [
        ("ritz1", (["/ws/rz", "test", "buddhafinger", "--compiler", "ritz1"],
                   "rz test --compiler ritz1 builds a package")),
        ("ritz1_bootstrap", (["/ws/rz", "build", "ritz-lsp", "--compiler=ritz1_bootstrap"],
                             True)),
        ("rz default build", (["./rz", "build", "goliath"],
                              "rz build with rz's default compiler (ritz1) builds a package")),
        ("rz default test", (["/ws/rz", "test", "buddhafinger"], True)),
        ("rz ritz0", (["/ws/rz", "test", "projects/ritzunit/inventory",
                       "--compiler", "ritz0"], None)),
        ("build.py default", (["/usr/bin/python3", "build.py", "test", "examples/x"], None)),
        ("rz build --all", (["/ws/rz", "build", "--all"], True)),
        ("rz test --all", (["/ws/rz", "test", "--all"], True)),
        ("build.py not argv0", (["/usr/bin/python3", "build.py", "test", "--all"], True)),
        ("env rz", (["env", "/ws/rz", "test", "buddhafinger", "--compiler", "ritz1"], True)),
    ])


@pytest.mark.unit
def test_a_package_make_run_from_its_cwd_is_flagged(workspace):
    # `subprocess.run(["make", "test"], cwd=PKG)` is the same build as -C.
    pkg = str(workspace / "projects" / "buddhafinger")
    assert package_build(["make", "test"], workspace, cwd=pkg) == \
        "make in package projects/buddhafinger"
    assert package_build(["make", "-n", "test"], workspace, cwd=pkg) is None


@pytest.mark.unit
def test_scan_resolves_the_module_path_constants_tests_use(workspace):
    """`PKG = WORKSPACE / "projects/buddhafinger"` is the shape the fixed
    test used; the scan must see through it, not just literals."""
    path = workspace / "projects" / "ritz" / "tools" / "test_planted.py"
    path.parent.mkdir(parents=True)
    source = (
        "import subprocess\n"
        "from pathlib import Path\n"
        "WORKSPACE = Path(__file__).resolve().parents[3]\n"
        "PKG = WORKSPACE / 'projects' / 'buddhafinger'\n"
        "def test_x():\n"
        "    subprocess.run(['make', '-C', str(PKG), 'suite'], check=True)\n"
    )
    hits = scan_source(source, path, workspace)
    assert len(hits) == 1, hits
    line, command, reason = hits[0]
    assert line == 6 and command.endswith("suite")
    assert reason == "make in package projects/buddhafinger"


@pytest.mark.unit
def test_scan_sees_a_build_run_through_a_cwd_keyword(workspace):
    source = (
        "import subprocess\n"
        "from pathlib import Path\n"
        "PKG = Path(__file__).resolve().parents[1] / 'buddhafinger'\n"
        "def test_x():\n"
        "    subprocess.run(['make', 'test'], cwd=PKG, check=True)\n"
    )
    path = workspace / "projects" / "buddhafinger" / "test_x.py"
    hits = scan_source(source, path, workspace)
    assert [h[2] for h in hits] == ["make in package projects/buddhafinger"]


@pytest.mark.unit
def test_an_unresolvable_argv_is_left_to_the_run_time_guard(workspace):
    """A build assembled from an imported name is not guessed at; it costs
    CPU-s the budget sees, and spawn_guard names it at run time."""
    source = (
        "import subprocess, matrix\n"
        "def test_x():\n"
        "    subprocess.run(['make', '-C', str(matrix.RUNTIME_O.parent)])\n"
    )
    assert scan_source(source, workspace / "tools" / "test_y.py", workspace) == []


@pytest.mark.unit
def test_the_suite_compiles_links_and_assembles_with_the_system_tools():
    """No build in the suite builds rllvm, rld or razm. Each is a workspace
    package, built cold on first use (TOOLS_DIR): together ~400 CPU-s
    charged to whichever tools/ test first compiled a module, a cost that
    moves with those packages, not with this suite (AGAST #7524). The producers'
    own gates are their packages'; a tools/ test of the producer logic runs
    a fake tool through RITZ_RLLVM, RITZ_RLD or RITZ_RAZM."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "producers_7524", REPO / "projects" / "ritz" / "producers.py")
    producers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(producers)
    assert (producers.obj_producer(), producers.link_producer(),
            producers.asm_producer()) == ("clang", "ld", "as")
