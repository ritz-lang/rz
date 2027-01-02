"""The ritz.toml / rz.toml schema is strict, live and documented (AGAST #1837).

Before this, manifests carried keys nothing read ([build] target in 36
packages, [agents], [[test]], [scripts], ...) and RITZ_TOML_SPEC.md promised
features nothing implemented, while keys that were read went undocumented.
A misspelt key was silently ignored. Now:

* every committed manifest validates against manifest.py's schema;
* every schema key names functions that read it, and each one does: so no
  committed manifest can carry a key nothing reads;
* an unknown key fails `rz build` / `build.py` as `<file>:<line>: ...`;
* docs/RITZ_TOML_SPEC.md is generated from the schema and must be current.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import textwrap
from functools import cache
from pathlib import Path

import pytest

RITZ = Path(__file__).resolve().parents[1]
REPO = RITZ.parents[1]
sys.path.insert(0, str(RITZ))
sys.path.insert(0, str(RITZ / "tools"))

import manifest
from case_table import assert_rows

pytestmark = pytest.mark.unit


def _committed_manifests() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--", "rz.toml", "*ritz.toml"],
                         cwd=REPO, capture_output=True, text=True, check=True)
    files = [REPO / f for f in out.stdout.split()
             if Path(f).name in ("ritz.toml", "rz.toml")]
    assert len(files) > 100, files  # the glob found the workspace, not nothing
    return files


def _walk(node, path: tuple[str, ...]):
    """Yield (key path, node) for every schema node with a key of its own."""
    if isinstance(node, manifest.Table):
        for k, child in node.fields.items():
            yield path + (k,), child
            yield from _walk(child, path + (k,))
        if node.self_named is not None:
            yield from _walk(node.self_named, path + ("<name>",))
    elif isinstance(node, manifest.Array):
        yield from _walk(node.item, path)
    elif isinstance(node, manifest.Map):
        yield from _walk(node.value, path + ("<key>",))


@cache
def _functions(rel: str) -> dict[str, str]:
    """Function name -> source text, for every def or fn in a file."""
    src = (REPO / rel).read_text()
    if rel.endswith(".ritz"):
        return _ritz_functions(src)
    out = {}
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(n.name, ast.get_source_segment(src, n))
    return out


def _ritz_functions(src: str) -> dict[str, str]:
    """Each fn's text without its comments: its header and the deeper lines
    under it."""
    code = re.sub(r"(?m)^\s*#.*\n", "", src)
    fn = re.compile(r"(?m)^( *)(?:pub )?fn (\w+).*\n(?:(?:\1 +.*)?\n)*")
    return {m[2]: m[0] for m in fn.finditer(code)}


# --- liveness and coverage ---------------------------------------------------

@pytest.mark.integration
def test_every_committed_manifest_validates():
    bad = []
    for f in _committed_manifests():
        try:
            manifest.load(f)
        except manifest.ManifestError as e:
            bad.append(str(e).replace(str(REPO) + "/", ""))
    assert not bad, "manifests the schema rejects:\n" + "\n".join(bad)


@pytest.mark.integration
def test_every_test_sources_dir_exists():
    """A `[test] sources` entry names a directory in its package.

    build.py skips a missing one silently (it searches each for [[test]]
    fns), so a stale entry reads as live but runs nothing: harland named
    "tests" while its tests live in test/ (AGAST #3282).
    """
    missing = []
    for f in _committed_manifests():
        test_cfg = manifest.load(f).get("test")
        if not isinstance(test_cfg, dict):
            continue
        for rel in test_cfg.get("sources", []):
            if not (f.parent / rel).is_dir():
                missing.append(f"{f.relative_to(REPO)}: [test] sources "
                               f"names '{rel}', which is not a directory")
        # And each `[test] spec` entry is one of the package's test files, so
        # every committed package's spec tier can run.
        try:
            manifest.spec_test_files(f.parent, manifest.load(f))
        except manifest.SpecTestError as e:
            missing.append(f"{f.relative_to(REPO)}: {e}")
        # And each `[test] needs` entry is a package, so its tests' build
        # of it cannot fail on a typo.
        for need in manifest.test_needs(f.parent, manifest.load(f)):
            if not (need / "ritz.toml").is_file():
                missing.append(f"{f.relative_to(REPO)}: [test] needs "
                               f"{need}, which is not a package")
    assert not missing, "\n".join(missing)


def _spec_package(tmp_path: Path, spec: str) -> tuple[Path, dict]:
    tmp_path.mkdir()
    (tmp_path / "test").mkdir()
    for name in ("a.ritz", "b.ritz"):
        (tmp_path / "test" / name).write_text("[[test]]\nfn t() -> i32\n    0\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.ritz").write_text("[[test]]\nfn t() -> i32\n    0\n")
    text = f'[package]\nname = "x"\n{spec}'
    (tmp_path / "ritz.toml").write_text(text)
    return tmp_path, manifest.load(tmp_path / "ritz.toml")


def test_test_table_spec_files_and_needs(tmp_path):
    """`[test] spec`: the listed files in discovery order, None without a
    list, and a listed file that is not a test (renamed, deleted) names it.
    `[test] needs`: each path against the package, in order; none without a
    list; a string instead of a list is refused."""
    def row(spec: str, want) -> None:
        pkg, config = _spec_package(tmp_path / str(len(list(tmp_path.iterdir()))), spec)
        if isinstance(want, str):
            with pytest.raises(manifest.SpecTestError, match=want):
                manifest.spec_test_files(pkg, config)
        else:
            got = manifest.spec_test_files(pkg, config)
            assert got == (None if want is None else [pkg / w for w in want])

    assert_rows(row, [
        ("discovery order", ('[test]\nspec = ["test/b.ritz", "src/m.ritz"]\n',
                             ["src/m.ritz", "test/b.ritz"])),
        ("no list", ("", None)),
        ("not a test", ('[test]\nspec = ["test/a.ritz", "test/renamed.ritz"]\n',
                        "test/renamed.ritz")),
    ])
    err = _error(PKG + '[test]\nspec = "test/a.ritz"\n')
    assert "'test.spec' must be a string list" in str(err)

    app = tmp_path / "app"
    app.mkdir()
    config = {"package": {"name": "app"}, "test": {"needs": ["../tool", "../lib/x"]}}
    assert manifest.test_needs(app, config) == [(tmp_path / "tool").resolve(),
                                                (tmp_path / "lib" / "x").resolve()]
    assert manifest.test_needs(app, {"package": {"name": "app"}}) == []
    err = _error(PKG + '[test]\nneeds = "../tool"\n')
    assert "'test.needs' must be a string list" in str(err)


@pytest.mark.parametrize("name", sorted(manifest.SCHEMAS))
def test_every_schema_key_is_read_by_its_named_reader(name):
    """Each key's `read_by` functions exist and mention the key literally.

    A key whose reader stops reading it (or never did) fails here, so the
    schema can only accept keys code reads, and test above holds every
    committed manifest to the schema.
    """
    problems = []
    for path, node in _walk(manifest.SCHEMAS[name], ()):
        key = path[-1]
        readers = getattr(node, "read_by", ())
        if not readers:
            problems.append(f"{'.'.join(path)}: no read_by")
        if key.startswith("<"):
            continue  # an author-chosen key: its children are checked
        for r in readers:
            rel, fn = r.split("::")
            body = _functions(rel).get(fn)
            if body is None:
                problems.append(f"{'.'.join(path)}: {r} does not exist")
            elif f'"{key}"' not in body and f"'{key}'" not in body:
                problems.append(f"{'.'.join(path)}: {r} never reads '{key}'")
    assert not problems, "\n".join(problems)


def test_spec_is_generated_from_the_schema():
    committed = (RITZ / "docs" / "RITZ_TOML_SPEC.md").read_text()
    assert committed == manifest.render_spec(), (
        "docs/RITZ_TOML_SPEC.md has drifted from manifest.py: "
        "run `make -C projects/ritz manifest-spec`")


# --- strictness, with file:line ----------------------------------------------

def _error(text: str, name: str = "ritz.toml") -> manifest.ManifestError:
    with pytest.raises(manifest.ManifestError) as ei:
        manifest.loads(textwrap.dedent(text).lstrip("\n"), Path("pkg") / name)
    return ei.value


PKG = '[package]\nname = "p"\n'


@pytest.mark.parametrize("text,line,needle", [
    # A top-level table nothing reads.
    (PKG + '\n[scripts]\nbuild = "make"\n', 4, "unknown key 'scripts' in the top level"),
    # A misspelt key in a known table.
    (PKG + 'descripton = "x"\n', 3, "unknown key 'descripton' in [package]"),
    # The second [[bin]] entry, after a multi-line array that must not be
    # mistaken for keys.
    (PKG + '[[bin]]\nname = "a"\nsources = [\n  "x = 1",\n]\n[[bin]]\nname = "b"\nmain = "m"\n',
     10, "unknown key 'main' in [bin]"),
    # [bin.NAME.linker], keyed by the entry's own name.
    (PKG + '[[bin]]\nname = "k"\n[bin.k.linker]\nscript = "l.ld"\nmap = "k.map"\n',
     7, "unknown key 'map' in [bin.k.linker]"),
    # A subsystem is a name, not a number.
    (PKG + '[[bin]]\nname = "k"\n[bin.k.linker]\nsubsystem = 2\n',
     6, "'bin.k.linker.subsystem' must be a string"),
    # Inside an inline table: reported at its key's line.
    (PKG + '[dependencies]\nfoo = { path = "../foo", srcs = ["."] }\n', 4,
     "unknown key 'srcs' in [dependencies.foo]"),
    # [[test]] is not a manifest feature (test discovery is test/ and [test]).
    (PKG + '[[test]]\nname = "t"\n', 3, "'test' must be a table"),
    # Wrong type.
    (PKG + '[build]\ntest_only = "yes"\n', 4, "'build.test_only' must be a bool"),
    # Missing required key: reported at its table.
    ('[package]\nversion = "1"\n', 1, "[package] is missing required key 'name'"),
])
def test_package_manifest_errors_name_the_line(text, line, needle):
    e = _error(text)
    assert (e.line, needle in e.message) == (line, True), str(e)
    assert str(e).startswith(f"{Path('pkg') / 'ritz.toml'}:{line}: ")


def test_a_windows_bin_names_its_subsystem_and_its_screensaver():
    ok = manifest.loads(PKG + '[[bin]]\nname = "w"\ntarget_os = "windows"\n'
                        '[bin.w.linker]\nsubsystem = "gui"\nscreensaver = "rain"\n',
                        Path("ritz.toml"))
    assert ok["bin"][0]["w"]["linker"] == {"subsystem": "gui", "screensaver": "rain"}


def test_workspace_manifest_is_strict_too():
    e = _error('[workspace]\nmembers = ["p"]\n\n[agents]\nlock_timeout_ms = 1\n', "rz.toml")
    assert (e.line, "unknown key 'agents'" in e.message) == (4, True), str(e)


def test_author_chosen_keys_are_free_but_their_values_are_not():
    ok = manifest.loads(PKG + '[dependencies]\nany-name = "../x"\n'
                        'other = { path = "../o" }\n', Path("ritz.toml"))
    assert set(ok["dependencies"]) == {"any-name", "other"}
    e = _error(PKG + '[dependencies.other]\npath = "../o"\nvers = "1"\n')
    assert "unknown key 'vers' in [dependencies.other]" in e.message


def test_only_the_two_selectable_profiles_are_accepted():
    # build.py selects `release` (--release) or `debug`; nothing reaches a
    # third, so [profile.bench] would be a table nothing reads.
    e = _error(PKG + '[profile.release]\nlto = true\n[profile.bench]\nlto = true\n')
    assert (e.line, "unknown key 'bench' in [profile]" in e.message) == (5, True), str(e)


def test_a_generate_table_is_strict_and_build_py_refuses_it(tmp_path, capsys):
    gen = PKG + '[[generate]]\nname = "g"\nbin = "b"\n'
    e = _error(gen)
    assert "[generate] is missing required key 'outputs'" in e.message
    e = _error(gen + 'outputs = "x"\n')
    assert "'generate.outputs' must be a string list" in e.message
    e = _error(gen + 'outputs = []\nrun = "x"\n')
    assert "unknown key 'run' in [generate]" in e.message

    import build_pipeline
    config = manifest.loads(gen + 'outputs = []\n', Path("ritz.toml"))
    result = build_pipeline.build_package(tmp_path, config)
    assert (result.ok, result.failed) == (False, ["p"])
    assert "build.py does not run [[generate]] programs (g)" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [], "and builds nothing"


def test_toml_syntax_errors_carry_the_line_too():
    e = _error(PKG + '[build\n')
    assert e.line == 3, str(e)


def test_rz_list_shows_the_identity_keys(monkeypatch, capsys):
    """[package] version and [workspace] name/version/description are read
    by `rz list` and nothing else: pin that they appear, since the
    literal-key check above cannot tell the two `"version"` reads apart."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("rz_cli_1837", str(REPO / "rz0"))
    rz = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("rz_cli_1837", loader))
    loader.exec_module(rz)
    monkeypatch.setattr(rz, "discover_projects", lambda: ["p"])
    monkeypatch.setattr(rz, "load_workspace_config", lambda: {"workspace": {
        "name": "wsname", "version": "9.8.7", "description": "wsdesc"}})
    monkeypatch.setattr(rz, "get_project_config", lambda p: {"package": {
        "name": "p", "version": "1.2.3", "description": "pdesc"}})
    assert rz.cmd_list(None) == 0
    out = capsys.readouterr().out
    assert "Workspace: wsname 9.8.7" in out and "wsdesc" in out, out
    assert "1.2.3" in out and "pdesc" in out, out


def test_rz0_spec_sweep_runs_the_full_packages_in_full(monkeypatch, capsys):
    """rz0 `test --all --tier spec --full a,c`, as rz's package_tier: a and c
    run every test, b its spec list; a single project keeps its tier."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("rz_cli_6109", str(REPO / "rz0"))
    rz = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("rz_cli_6109", loader))
    loader.exec_module(rz)
    ran = {}
    monkeypatch.setattr(rz, "discover_projects", lambda: ["a", "b", "c"])
    monkeypatch.setattr(rz, "run_test", lambda p, a: ran.setdefault(p, a) and 0)
    monkeypatch.setattr(rz, "_resolve_or_report", lambda p: p)
    args = rz.build_parser().parse_args(
        ["test", "--all", "--tier", "spec", "--full", "a,c", "-j", "4"])
    assert rz.cmd_test(args) == 0
    assert ran == {"a": ["--compiler", "ritz1"],
                   "b": ["--compiler", "ritz1", "--tier", "spec"],
                   "c": ["--compiler", "ritz1"]}
    ran.clear()
    assert rz.cmd_test(rz.build_parser().parse_args(["test", "b", "--tier", "spec"])) == 0
    assert ran == {"b": ["--compiler", "ritz1", "--tier", "spec"]}


# --- `rz build` and build.py stop at a bad manifest -------------------------

@pytest.fixture
def workspace(tmp_path):
    """A workspace with `rz`, the real projects/ritz, and one package whose
    ritz.toml has an unknown key on line 4."""
    ws = tmp_path / "ws"
    (ws / "projects" / "bad").mkdir(parents=True)
    shutil.copy(REPO / "rz0", ws / "rz0")
    (ws / "projects" / "ritz").symlink_to(RITZ)
    (ws / "rz.toml").write_text('[workspace]\nmembers = ["projects/bad"]\n')
    (ws / "projects" / "bad" / "ritz.toml").write_text(
        '[package]\nname = "bad"\n\ncolour = "blue"\n')
    return ws


@pytest.mark.integration
@pytest.mark.parametrize("argv", [["rz0", "build", "bad"],
                                  ["projects/ritz/build.py", "build", "projects/bad"]])
def test_unknown_key_fails_the_build_with_file_and_line(workspace, argv):
    env = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
    r = subprocess.run([sys.executable, *argv], cwd=workspace, env=env,
                       capture_output=True, text=True, timeout=60, check=False)
    assert r.returncode != 0, r.stdout + r.stderr
    assert "ritz.toml:4: unknown key 'colour' in [package]" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr
