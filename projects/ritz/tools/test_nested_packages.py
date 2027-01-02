"""Nested packages are reachable from `rz` (AGAST #1383, #1486).

projects/ritzunit/inventory has its own ritz.toml one level below a project.
It went from compile-failed to 24 passing and no gate could see either
state, because:

(a) DISCOVERY WAS POSITIONAL. rz.toml `members` used `projects/*`, a glob
    that matches ONE level, and nested packages had to be listed by hand. A
    package nobody remembered to list was in no gate, and nothing said so.
    `members` now uses `projects/**`, so every ritz.toml under projects/ is a
    workspace project unless rz.toml *declares* it excluded. Each exclusion
    is a [workspace.exclude] entry that names the gate that does cover it.
    That turns "invisible" into "declared as excluded".

(b) ADDRESSING WAS POSITIONAL TOO. `./rz test projects/ritzunit/inventory`
    joined its argument onto projects/ and looked for
    projects/projects/ritzunit/inventory, so it said "Project not found".
    A path to a package directory now resolves to its project id.

(c) The PR plan (`rz ci plan`) mapped every change to its top-level
    directory. #1836 deleted `rz ci` as dead code, and its test with it.
"""

import importlib.machinery
import importlib.util
import re
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

RZ_PATH = Path(__file__).resolve().parents[3] / "rz0"
WORKSPACE = RZ_PATH.parent


@pytest.fixture(scope="module")
def rz():
    spec = importlib.util.spec_from_loader(
        "rz_1383", importlib.machinery.SourceFileLoader("rz_1383", str(RZ_PATH))
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _toml_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


@pytest.fixture
def fake_ws(rz, monkeypatch, tmp_path):
    """A throwaway workspace: rz.toml with `members` (+ optional exclude
    table) and a ritz.toml per package directory."""

    def make(members, packages, exclude=None):
        body = "[workspace]\nmembers = [\n"
        body += "".join(f"    {_toml_str(m)},\n" for m in members) + "]\n"
        if exclude is not None:
            body += "\n[workspace.exclude]\n"
            body += "".join(f"{_toml_str(k)} = {_toml_str(v)}\n"
                            for k, v in exclude.items())
        (tmp_path / "rz.toml").write_text(body)
        (tmp_path / "projects").mkdir(exist_ok=True)
        for rel in packages:
            d = tmp_path / rel
            d.mkdir(parents=True, exist_ok=True)
            (d / "ritz.toml").write_text(f'[package]\nname = "{d.name}"\n')
        monkeypatch.setattr(rz, "WORKSPACE_ROOT", tmp_path)
        monkeypatch.setattr(rz, "PROJECTS_DIR", tmp_path / "projects")
        return tmp_path

    return make


# --------------------------------------------------------------------------
# (a) discovery walks, and exclusions are declared
# --------------------------------------------------------------------------

@pytest.mark.unit
class TestRecursiveMembers:
    def test_double_star_reaches_any_depth(self, rz, fake_ws):
        fake_ws(["projects/**"],
                ["projects/a", "projects/a/inner", "projects/b/x/y"])
        assert rz.discover_projects() == ["a", "a/inner", "b/x/y"]

    def test_single_star_is_still_one_level(self, rz, fake_ws):
        # `*` keeps its meaning; only `**` recurses.
        fake_ws(["projects/*"], ["projects/a", "projects/a/inner"])
        assert rz.discover_projects() == ["a"]

    def test_exclusion_removes_the_directory_and_everything_below(self, rz, fake_ws):
        fake_ws(["projects/**"],
                ["projects/a", "projects/a/examples/e1", "projects/a/examples/e2",
                 "projects/b"],
                exclude={"projects/a/examples": "covered by regression.sh"})
        assert rz.discover_projects() == ["a", "b"]

    def test_exclusion_is_by_path_component_not_string_prefix(self, rz, fake_ws):
        # Excluding projects/a/ex must not swallow projects/a/examples.
        fake_ws(["projects/**"],
                ["projects/a/ex", "projects/a/examples"],
                exclude={"projects/a/ex": "covered elsewhere"})
        assert rz.discover_projects() == ["a/examples"]

    def test_exclusion_matching_no_package_is_an_error(self, rz, fake_ws):
        # A stale exclusion is a rotted allowlist: if the package moves, the
        # exclusion must not silently keep excusing nothing.
        fake_ws(["projects/**"], ["projects/a"],
                exclude={"projects/gone": "covered elsewhere"})
        with pytest.raises(SystemExit) as exc:
            rz.discover_projects()
        assert "projects/gone" in str(exc.value)

    @pytest.mark.parametrize("reason", ["", "   "])
    def test_exclusion_without_a_reason_is_an_error(self, rz, fake_ws, reason):
        fake_ws(["projects/**"], ["projects/a", "projects/a/b"],
                exclude={"projects/a/b": reason})
        with pytest.raises(SystemExit) as exc:
            rz.discover_projects()
        assert "projects/a/b" in str(exc.value)

    def test_exclusion_reason_must_be_a_string(self, rz, fake_ws, tmp_path):
        root = fake_ws(["projects/**"], ["projects/a", "projects/a/b"])
        (root / "rz.toml").write_text(
            '[workspace]\nmembers = ["projects/**"]\n'
            '[workspace.exclude]\n"projects/a/b" = 3\n')
        # The manifest schema rejects it at load, with file:line.
        with pytest.raises((SystemExit, rz.manifest.ManifestError)):
            rz.discover_projects()

    def test_no_exclude_table_is_fine(self, rz, fake_ws):
        fake_ws(["projects/**"], ["projects/a"])
        assert rz.discover_projects() == ["a"]

    def test_build_output_trees_are_not_packages(self, rz, fake_ws):
        # `build.py test` plants build/linked/<name>-<hash>/cwd-<profile>/
        # with a symlink to the package's ritz.toml. A worker doing that while
        # another compared two discover_projects() calls made
        # test_builder_matrix flaky, and `rz test --all` swept the stale tree
        # as a phantom package.
        root = fake_ws(["projects/**"], ["projects/a"])
        cwd = root / "projects/a/build/linked/x-0/cwd-debug"
        cwd.mkdir(parents=True)
        (cwd / "ritz.toml").symlink_to(root / "projects/a/ritz.toml")
        plain = root / "projects/a/build/debug/y"
        plain.mkdir(parents=True)
        (plain / "ritz.toml").write_text('[package]\nname = "y"\n')
        assert rz.discover_projects() == ["a"]

    def test_build_is_matched_by_path_component(self, rz, fake_ws):
        # Only a directory named exactly `build` is output; `builder` and
        # `rebuild` are package names like any other.
        fake_ws(["projects/**"], ["projects/builder", "projects/a/rebuild"])
        assert rz.discover_projects() == ["a/rebuild", "builder"]

    def test_member_pattern_matching_only_build_output_is_an_error(self, rz, fake_ws):
        # A member whose only hits are build output has vanished, as far as
        # the gate is concerned: same rule as a pattern matching nothing.
        root = fake_ws(["projects/*"], ["projects/a"])
        (root / "rz.toml").write_text(
            '[workspace]\nmembers = ["projects/*", "projects/a/build/*"]\n')
        out = root / "projects/a/build/debug"
        out.mkdir(parents=True)
        (out / "ritz.toml").write_text('[package]\nname = "debug"\n')
        with pytest.raises(SystemExit) as exc:
            rz.discover_projects()
        assert "projects/a/build/*" in str(exc.value)


@pytest.mark.unit
class TestRealWorkspace:
    """The acceptance facts, against the real rz.toml."""

    def test_inventory_is_a_workspace_project(self, rz):
        assert "ritzunit/inventory" in rz.discover_projects()

    @pytest.mark.parametrize("pkg", [
        "ritz/ritzlib/tests",          # now by walk instead of by name
        "larb/tools/ritz-stats",
    ])
    def test_other_nested_packages_are_projects(self, rz, pkg):
        assert pkg in rz.discover_projects()

    def test_spire_httplib_fork_stays_deleted(self, rz):
        # this was an ungated copy of projects/http. spire depends on
        # projects/http directly, so a second tree can only drift.
        assert "spire/httplib" not in rz.discover_projects()

    def test_known_failing_entries_name_real_projects(self, rz):
        # Strict-xpass only fires for a project that ran, so an excuse for a
        # deleted package is silently ignored and would outlive it forever.
        found = set(rz.discover_projects())
        stale = sorted(set(rz.known_failing_from_config()) - found)
        assert stale == []

    def test_examples_are_left_to_regression_sh(self, rz):
        assert not [p for p in rz.discover_projects()
                    if p.startswith("ritz/examples/")]

    def test_archive_is_not_a_project(self, rz):
        assert not [p for p in rz.discover_projects()
                    if p.startswith("ritz/docs/archive/")]

    def test_rz_parity_runs_small_packages_the_sweep_tests(self, rz):
        """rz's test.sh runs each of these suites under rz0 and again under rz
        to compare the two runners. A package outside the sweep would have
        its only gate there, and a big one costs its whole suite twice."""
        text = (rz.WORKSPACE_ROOT / "projects/rz/test.sh").read_text()
        m = re.search(r"^REAL_PACKAGES=\((.*)\)$", text, re.M)
        assert m, "rz test.sh names no REAL_PACKAGES"
        packages = m.group(1).split()
        assert packages
        assert set(packages) <= set(rz.discover_projects())
        files = {p: len(list((rz.PROJECTS_DIR / p / "test").glob("test_*.ritz")))
                 for p in packages}
        assert all(0 < n <= 10 for n in files.values()), files

    def test_every_package_is_discovered_or_declared_excluded(self, rz):
        # The floor from the ticket: no ritz.toml under projects/ may be in
        # neither set. Walk independently of rz so a bug in rz's walk shows.
        found = set(rz.discover_projects())
        excluded = rz.workspace_exclusions()
        projects = WORKSPACE / "projects"
        orphans = []
        for manifest in projects.rglob("ritz.toml"):
            pkg = manifest.parent
            pid = pkg.relative_to(projects).as_posix()
            rel = pkg.relative_to(WORKSPACE)
            if "build" in rel.parts:
                continue  # build output, never a package
            covered = any(rel == Path(e) or Path(e) in rel.parents
                          for e in excluded)
            if pid not in found and not covered:
                orphans.append(pid)
        assert orphans == []

    # manifests rotted unnoticed because nothing reads these tables
    # (tooling.md F8) and a [dependencies] path that does not exist
    # is only a stderr warning. tempest pointed at ../ritz/ritzunit and
    # inventory used [deps] with a path one level short, for months.
    @staticmethod
    def _manifests(rz):
        for pid in sorted(rz.discover_projects()):
            pkg = WORKSPACE / "projects" / pid
            if not pkg.is_dir():
                pkg = WORKSPACE / pid
            yield pid, pkg, tomllib.loads((pkg / "ritz.toml").read_text())

    def test_no_manifest_uses_an_unread_dependency_table(self, rz):
        unread = {"deps", "dev-dependencies"}
        bad = [(pid, sorted(unread & set(cfg))) for pid, _, cfg in self._manifests(rz)
               if unread & set(cfg)]
        assert bad == []

    def test_every_dependency_path_exists(self, rz):
        missing = [(pid, name) for pid, pkg, cfg in self._manifests(rz)
                   for name, spec in cfg.get("dependencies", {}).items()
                   if isinstance(spec, dict) and not (pkg / spec.get("path", "\0")).exists()]
        assert missing == []

    def test_ritzunit_is_declared_only_where_imported(self, rz):
        # Every test binary links the runner already (ritz0 test_runner.py);
        # declaring it does nothing, so a declaration is a false claim
        # unless the package imports ritzunit.<module> itself.
        unused = []
        for pid, pkg, cfg in self._manifests(rz):
            if pid == "ritzunit" or "ritzunit" not in cfg.get("dependencies", {}):
                continue
            text = "\n".join(p.read_text(errors="ignore") for p in pkg.rglob("*.ritz")
                             if "build" not in p.relative_to(pkg).parts)
            if not re.search(r"^import ritzunit\b", text, re.MULTILINE):
                unused.append(pid)
        assert unused == []

    def test_ritz_lsp_declares_ritzlib(self, rz):
        cfg = {pid: cfg for pid, _, cfg in self._manifests(rz)}["ritz-lsp"]
        assert "ritzlib" in cfg.get("dependencies", {})

    def test_harland_boot_exclusion_is_true(self, rz):
        # Excluded because the parent builds it. Pin that claim so the
        # exclusion cannot outlive it.
        import tomllib
        cfg = tomllib.loads((WORKSPACE / "projects/harland/ritz.toml").read_text())
        bins = cfg.get("bin", [])
        assert any("boot/src" in b.get("sources", []) for b in bins)
        assert "projects/harland/boot" in rz.workspace_exclusions()


# --------------------------------------------------------------------------
# (b) a package can be addressed by its path
# --------------------------------------------------------------------------

@pytest.mark.unit
class TestResolveProject:
    @pytest.mark.parametrize("arg", [
        "ritzunit/inventory",
        "projects/ritzunit/inventory",
        "./projects/ritzunit/inventory",
        "projects/ritzunit/inventory/",
        str(WORKSPACE / "projects/ritzunit/inventory"),
    ])
    def test_spellings_resolve_to_the_project_id(self, rz, arg):
        assert rz.resolve_project(arg) == "ritzunit/inventory"

    def test_bare_top_level_name_is_unchanged(self, rz):
        assert rz.resolve_project("ritz") == "ritz"

    def test_cwd_relative_path(self, rz, monkeypatch):
        monkeypatch.chdir(WORKSPACE / "projects" / "ritzunit")
        assert rz.resolve_project("inventory") == "ritzunit/inventory"
        assert rz.resolve_project(".") == "ritzunit"

    def test_bench_member_by_path(self, rz):
        assert (rz.resolve_project("bench/regressions/2026-05-04/s2_module_init")
                == "../bench/regressions/2026-05-04/s2_module_init")

    @pytest.mark.parametrize("arg", ["no-such-project", "projects/ritzunit/test"])
    def test_non_package_is_none(self, rz, arg):
        # projects/ritzunit/test exists but has no ritz.toml.
        assert rz.resolve_project(arg) is None

    def test_cmd_test_runs_build_py_on_the_package(self, rz, monkeypatch):
        seen = []
        monkeypatch.setattr(rz.subprocess, "run",
                            lambda cmd, **kw: seen.append(cmd) or
                            SimpleNamespace(returncode=0))
        args = SimpleNamespace(project="projects/ritzunit/inventory",
                               all=False, compiler="ritz0")
        assert rz.cmd_test(args) == 0
        target = Path(seen[0][3]).resolve()
        assert target == (WORKSPACE / "projects/ritzunit/inventory").resolve()

    def test_cmd_build_rejects_unknown_with_exit_1(self, rz, capsys):
        args = SimpleNamespace(projects=["projects/nope"], all=False,
                               compiler="ritz0", release=False)
        assert rz.cmd_build(args) == 1
        assert "not found" in capsys.readouterr().err

    def test_cmd_build_many_spawns_one_build_py(self, rz, monkeypatch):
        """`rz build a b` runs one build.py child for all packages (AGAST #5067)."""
        seen = []
        monkeypatch.setattr(rz.subprocess, "run",
                            lambda cmd, **kw: seen.append(cmd) or
                            SimpleNamespace(returncode=0))
        args = SimpleNamespace(projects=["projects/harland", "projects/goliath"],
                               all=False, compiler="ritz0", release=False)
        assert rz.cmd_build(args) == 0
        assert len(seen) == 1
        cmd = seen[0]
        assert cmd[2] == "build"
        dirs = {Path(c).resolve() for c in cmd[3:-2]}  # between build and --compiler
        assert dirs == {(WORKSPACE / "projects" / "harland").resolve(),
                        (WORKSPACE / "projects" / "goliath").resolve()}


@pytest.mark.integration
def test_cli_tests_inventory_by_path(tmp_path):
    """The ticket's command, which printed "Project not found".

    The compiler is named because the tools job builds none (AGAST #5069
    made ritz1 the default); this case is about resolving a package path.
    """
    r = subprocess.run(
        [str(RZ_PATH), "test", "--compiler", "ritz0",
         "projects/ritzunit/inventory"],
        cwd=WORKSPACE, capture_output=True, text=True, timeout=600)
    assert "not found" not in r.stderr
    assert r.returncode == 0, r.stdout + r.stderr
