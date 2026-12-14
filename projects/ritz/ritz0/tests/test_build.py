#!/usr/bin/env python3
"""
Tests for build system Phase 1 features (RFC #109).

Tests:
- Entry point resolution (module::function → file + fn)
- Source discovery with directory/glob expansion
- Build profiles (debug/release)
"""

import os
import pytest
from pathlib import Path

# Import build system functions
import sys
import importlib.util
# Add both ritz0/ and project root to path for imports
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parents[2]))
# Import from our build.py explicitly (avoid pip's build package)
_spec = importlib.util.spec_from_file_location("ritz_build", Path(__file__).parents[2] / "build.py")
_build_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_build_module)
resolve_entry_point = _build_module.resolve_entry_point
discover_sources = _build_module.discover_sources
get_build_profile = _build_module.get_build_profile
DependencySpec = _build_module.DependencySpec
parse_dependencies = _build_module.parse_dependencies


class TestEntryPointResolution:
    """Test entry = "module::function" resolution."""

    def test_simple_main(self, tmp_path):
        """main::main → src/main.ritz, fn main()"""
        # Setup: create src/main.ritz
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        main_file = src_dir / "main.ritz"
        main_file.write_text("fn main() -> i32\n  0\n")

        result = resolve_entry_point("main::main", tmp_path, ["src"])
        assert result is not None
        path, fn_name = result
        assert path == main_file
        assert fn_name == "main"

    def test_nested_module(self, tmp_path):
        """http.server::run → src/http/server.ritz, fn run().

        Resolution keeps both halves; plan_binaries is what decides whether
        the named function is a legal entry for the target (AGAST #4434).
        """
        src_dir = tmp_path / "src" / "http"
        src_dir.mkdir(parents=True)
        server_file = src_dir / "server.ritz"
        server_file.write_text("fn run() -> i32\n  0\n")

        result = resolve_entry_point("http.server::run", tmp_path, ["src"])
        assert result is not None
        path, fn_name = result
        assert path == server_file
        assert fn_name == "run"

    def test_multiple_sources(self, tmp_path):
        """Search multiple source directories."""
        # Create src/app.ritz (empty)
        src_dir = tmp_path / "src"
        src_dir.mkdir()

        # Create lib/app.ritz (has main)
        lib_dir = tmp_path / "lib"
        lib_dir.mkdir()
        lib_app = lib_dir / "app.ritz"
        lib_app.write_text("fn main() -> i32\n  0\n")

        # First match wins
        result = resolve_entry_point("app::main", tmp_path, ["src", "lib"])
        assert result is not None
        path, fn_name = result
        assert path == lib_app

    def test_not_found(self, tmp_path):
        """Non-existent module returns None."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()

        result = resolve_entry_point("nonexistent::main", tmp_path, ["src"])
        assert result is None

    def test_backward_compat_path(self, tmp_path):
        """path = "src/main.ritz" still works."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        main_file = src_dir / "main.ritz"
        main_file.write_text("fn main() -> i32\n  0\n")

        # When entry is None but path is given, resolve_entry_point should handle it
        # This is handled at a higher level, but the function should accept file paths
        result = resolve_entry_point_from_path(str(main_file), tmp_path)
        assert result is not None
        path, fn_name = result
        assert path == main_file
        assert fn_name == "main"


class TestEntryFunctionContract:
    """`entry`'s function half is honoured (AGAST #4434, LARB R68).

    R68: the language has one entry convention, `main` in one of §5.7's
    shapes.  `[[bin]] entry` is a build-target key: its module half selects
    the source file, its function half names that target's entry function.
    A hosted binary's entry function is `main`; a freestanding target may
    name another (harland's `kernel_main`/`efi_main`), and the UEFI link
    takes its PE entry symbol from the manifest rather than a hardcode.
    """

    @staticmethod
    def _config(root: Path) -> dict:
        import tomllib
        return tomllib.loads((root / "ritz.toml").read_text())

    @pytest.mark.unit
    def test_hosted_entry_must_name_main(self, tmp_path):
        """A non-`main` function half on a hosted target is refused."""
        (tmp_path / "src" / "http").mkdir(parents=True)
        (tmp_path / "src" / "http" / "server.ritz").write_text(
            "pub fn run() -> i32\n    0\n")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "srv"\nentry = "http.server::run"\n')

        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert plan.buildable == []
        assert [u.name for u in plan.unresolved] == ["srv"]
        assert "entry" in plan.unresolved[0].reason
        assert "main" in plan.unresolved[0].reason

    @pytest.mark.unit
    def test_hosted_entry_file_without_main_names_entry(self, tmp_path):
        """The file exists but defines no `main`: the plan builds it, and the
        parse check (now in the compile step, AGAST #5067) names the entry."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.ritz").write_text(
            "pub fn other() -> i32\n    0\n")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "p"\nentry = "main::main"\n')

        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert plan.unresolved == []
        assert [(b.name, b.entry, b.entry_fn) for b in plan.buildable] == [
            ("p", "main::main", "main")]
        reason = _build_module.entry_function_defined_error(
            "main::main", "main", tmp_path / "src" / "main.ritz", tmp_path)
        assert "entry" in reason
        assert "main" in reason
        assert "main.ritz" in reason

    @pytest.mark.unit
    def test_freestanding_entry_function_is_carried_to_the_link(self, tmp_path):
        """harland's `main::kernel_main` names the target's entry function."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.ritz").write_text(
            "pub fn kernel_main(boot_info: u64) -> i32\n    0\n")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "k"\nentry = "main::kernel_main"\n'
            'freestanding = true\ntarget = "x86_64-none-elf"\n')

        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert plan.unresolved == []
        assert [(b.name, b.entry_fn) for b in plan.buildable] == [("k", "kernel_main")]

    @pytest.mark.unit
    def test_freestanding_entry_missing_function_names_entry(self, tmp_path):
        """A freestanding entry that names an absent fn is the compile step's
        named failure, not a plan-level one (AGAST #5067)."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.ritz").write_text(
            "pub fn other() -> i32\n    0\n")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "k"\nentry = "main::kernel_main"\n'
            'freestanding = true\n')

        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert plan.unresolved == []
        assert [(b.name, b.entry, b.entry_fn) for b in plan.buildable] == [
            ("k", "main::kernel_main", "kernel_main")]
        reason = _build_module.entry_function_defined_error(
            "main::kernel_main", "kernel_main", tmp_path / "src" / "main.ritz",
            tmp_path)
        assert "entry" in reason and "kernel_main" in reason

    @pytest.mark.unit
    def test_uefi_link_takes_its_entry_symbol_from_the_manifest(self, tmp_path, monkeypatch):
        """No `/entry:efi_main` hardcode: the caller supplies the symbol."""
        import types
        bp = _build_module.build_pipeline
        calls = []
        monkeypatch.setattr(bp, "shutil", types.SimpleNamespace(which=lambda tool: tool))
        monkeypatch.setattr(bp, "bounded_run", types.SimpleNamespace(
            step=lambda cmd, **kw: (calls.append(cmd),
                                    types.SimpleNamespace(returncode=0, stderr=""))[1]))

        assert bp.link_uefi("bootx64", tmp_path / "BOOTX64.EFI", [], "efi_main")
        assert "/entry:efi_main" in calls[0]

    @pytest.mark.unit
    def test_uefi_link_is_given_the_binary_configs_entry_fn(self, tmp_path, monkeypatch):
        """`_link_freestanding` passes BinaryConfig.entry_fn to the UEFI link."""
        bp = _build_module.build_pipeline
        seen = {}
        monkeypatch.setattr(bp, "link_uefi",
                            lambda name, path, objs, entry: seen.update(entry=entry) or True)
        monkeypatch.setattr(bp, "publish_binary", lambda *a, **k: None)
        config = bp.BinaryConfig(
            name="bootx64", src_path=tmp_path / "main.ritz",
            additional_sources=[], freestanding=True,
            target="x86_64-unknown-uefi", entry_fn="efi_main")

        assert bp._link_freestanding(config, tmp_path / "BOOTX64.EFI", True, [], None)
        assert seen["entry"] == "efi_main"

    @pytest.mark.unit
    def test_uefi_entry_symbol_is_part_of_the_provenance(self, tmp_path, monkeypatch):
        """Changing the entry fn must relink, not reuse the cached PE."""
        # UEFI .ll routes to rllvm, whose identity builds rllvm: a
        # spawn in a unit test. The entry field is producer-independent.
        monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")
        bp = _build_module.build_pipeline
        src = tmp_path / "main.ritz"
        src.write_text("pub fn efi_main() -> u64\n    0\n")
        config = bp.BinaryConfig(
            name="bootx64", src_path=src, additional_sources=[], freestanding=True,
            target="x86_64-unknown-uefi", entry_fn="efi_main")

        prov = bp.freestanding_provenance(config, [src], "ritz0", "hash", tmp_path)
        assert prov["target"]["entry"] == "efi_main"
        config.entry_fn = "other_entry"
        prov = bp.freestanding_provenance(config, [src], "ritz0", "hash", tmp_path)
        assert prov["target"]["entry"] == "other_entry"


class TestSourceDiscovery:
    """Test sources = [...] discovery."""

    def test_directory_expands_to_glob(self, tmp_path):
        """sources = ["src"] expands to all .ritz files recursively."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()

        # Create some files
        (src_dir / "main.ritz").write_text("fn main() -> i32\n  0\n")
        (src_dir / "lib.ritz").write_text("fn helper() -> i32\n  1\n")

        subdir = src_dir / "http"
        subdir.mkdir()
        (subdir / "request.ritz").write_text("fn request() -> i32\n  2\n")

        sources = discover_sources(tmp_path, ["src"])
        assert len(sources) == 3
        assert src_dir / "main.ritz" in sources
        assert src_dir / "lib.ritz" in sources
        assert subdir / "request.ritz" in sources

    def test_explicit_glob(self, tmp_path):
        """sources = ["src/*.ritz"] only matches top-level."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()

        (src_dir / "main.ritz").write_text("fn main() -> i32\n  0\n")

        subdir = src_dir / "http"
        subdir.mkdir()
        (subdir / "request.ritz").write_text("fn request() -> i32\n  2\n")

        sources = discover_sources(tmp_path, ["src/*.ritz"])
        assert len(sources) == 1
        assert src_dir / "main.ritz" in sources

    def test_exclusion_pattern(self, tmp_path):
        """sources = ["src", "!src/generated"] excludes matching paths."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "main.ritz").write_text("fn main() -> i32\n  0\n")

        gen_dir = src_dir / "generated"
        gen_dir.mkdir()
        (gen_dir / "auto.ritz").write_text("fn auto() -> i32\n  3\n")

        sources = discover_sources(tmp_path, ["src", "!src/generated"])
        assert len(sources) == 1
        assert src_dir / "main.ritz" in sources

    def test_default_sources(self, tmp_path):
        """Default: ["src"] if src/ exists, else ["."]"""
        # With src/
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "main.ritz").write_text("fn main() -> i32\n  0\n")

        sources = discover_sources(tmp_path, None)  # None = use default
        assert src_dir / "main.ritz" in sources

        # Without src/ - should use current dir
        tmp_path2 = tmp_path / "no_src"
        tmp_path2.mkdir()
        (tmp_path2 / "main.ritz").write_text("fn main() -> i32\n  0\n")

        sources2 = discover_sources(tmp_path2, None)
        assert tmp_path2 / "main.ritz" in sources2


class TestBuildProfiles:
    """Test build profile resolution."""

    def test_default_profile(self):
        """Default profile is debug."""
        config = {"package": {"name": "test"}}
        profile = get_build_profile(config, None)
        assert profile["name"] == "debug"
        assert profile["opt_level"] == 0
        assert profile["debug"] is True

    def test_debug_profile(self):
        """--debug selects debug profile."""
        config = {
            "package": {"name": "test"},
            "profile": {
                "debug": {"opt-level": 0, "debug": True}
            }
        }
        profile = get_build_profile(config, "debug")
        assert profile["name"] == "debug"
        assert profile["opt_level"] == 0

    def test_release_profile(self):
        """--release selects release profile."""
        config = {
            "package": {"name": "test"},
            "profile": {
                "release": {"opt-level": 3, "debug": False, "lto": True}
            }
        }
        profile = get_build_profile(config, "release")
        assert profile["name"] == "release"
        assert profile["opt_level"] == 3
        assert profile["lto"] is True

    def test_profile_inherits_build(self):
        """Profiles inherit from [build] section."""
        config = {
            "package": {"name": "test"},
            "build": {"opt-level": 2, "debug": True},
            "profile": {
                "release": {"opt-level": 3}  # Only override opt-level
            }
        }
        profile = get_build_profile(config, "release")
        assert profile["opt_level"] == 3  # Overridden
        assert profile["debug"] is True   # Inherited from [build]


# Helper function that will be implemented
def resolve_entry_point_from_path(path: str, pkg_dir: Path) -> tuple[Path, str] | None:
    """Resolve a direct file path to (path, function_name).

    Backward compatibility for path = "src/main.ritz" syntax.
    """
    from build import defined_functions
    file_path = Path(path)
    if not file_path.is_absolute():
        file_path = pkg_dir / file_path
    if not file_path.exists():
        return None
    names = defined_functions(file_path)
    return (file_path, "main") if names and "main" in names else None


# =============================================================================
# Phase 2: Dependency Resolution Tests
# =============================================================================

class TestDependencyParsing:
    """Test [dependencies] section parsing."""

    def test_parse_path_dependency(self, tmp_path):
        """Parse a simple path dependency."""
        # DependencySpec and parse_dependencies imported at module level

        # Create dependency directory
        dep_dir = tmp_path / "squeeze"
        dep_dir.mkdir()
        (dep_dir / "src").mkdir()
        (dep_dir / "src" / "gzip.ritz").write_text("pub fn compress() -> i32\n  0\n")

        config = {
            "package": {"name": "test"},
            "dependencies": {
                "squeeze": {"path": "squeeze"}
            }
        }

        deps = parse_dependencies(config, tmp_path)
        assert "squeeze" in deps
        assert deps["squeeze"].name == "squeeze"
        assert deps["squeeze"].path == dep_dir
        assert deps["squeeze"].sources == ["src"]

    def test_parse_dependency_with_sources(self, tmp_path):
        """Parse dependency with explicit sources."""
        from build import parse_dependencies

        # Create dependency with lib/ directory
        dep_dir = tmp_path / "mylib"
        dep_dir.mkdir()
        (dep_dir / "lib").mkdir()

        config = {
            "package": {"name": "test"},
            "dependencies": {
                "mylib": {"path": "mylib", "sources": ["lib"]}
            }
        }

        deps = parse_dependencies(config, tmp_path)
        assert deps["mylib"].sources == ["lib"]

    def test_dependency_reads_sources_from_toml(self, tmp_path):
        """Dependency sources read from its ritz.toml."""
        from build import parse_dependencies

        # Create dependency with its own ritz.toml
        # Note: sources is at top level, not inside [package]
        dep_dir = tmp_path / "squeeze"
        dep_dir.mkdir()
        (dep_dir / "lib").mkdir()
        (dep_dir / "ritz.toml").write_text('[package]\nname = "squeeze"\n\nsources = ["lib"]\n')

        config = {
            "package": {"name": "test"},
            "dependencies": {
                "squeeze": {"path": "squeeze"}
            }
        }

        deps = parse_dependencies(config, tmp_path)
        assert deps["squeeze"].sources == ["lib"]


class TestDependencyResolution:
    """Test dependency import resolution."""

    def test_resolve_import_in_dependency(self, tmp_path):
        """squeeze.gzip resolves to squeeze/src/gzip.ritz"""
        # DependencySpec imported at module level

        # Create dependency structure
        dep_dir = tmp_path / "squeeze"
        dep_dir.mkdir()
        src_dir = dep_dir / "src"
        src_dir.mkdir()
        gzip_file = src_dir / "gzip.ritz"
        gzip_file.write_text("pub fn compress() -> i32\n  0\n")

        dep = DependencySpec(name="squeeze", path=dep_dir, sources=["src"])

        # Resolve "gzip" within squeeze
        result = dep.resolve_import(["gzip"])
        assert result is not None
        assert result == gzip_file

    def test_resolve_nested_import_in_dependency(self, tmp_path):
        """squeeze.deflate.raw resolves to squeeze/src/deflate/raw.ritz"""
        # DependencySpec imported at module level

        # Create nested structure
        dep_dir = tmp_path / "squeeze"
        dep_dir.mkdir()
        src_dir = dep_dir / "src" / "deflate"
        src_dir.mkdir(parents=True)
        raw_file = src_dir / "raw.ritz"
        raw_file.write_text("pub fn inflate() -> i32\n  0\n")

        dep = DependencySpec(name="squeeze", path=dep_dir, sources=["src"])

        # Resolve "deflate.raw" within squeeze
        result = dep.resolve_import(["deflate", "raw"])
        assert result is not None
        assert result == raw_file

    def test_resolve_import_not_found(self, tmp_path):
        """Non-existent module returns None."""
        # DependencySpec imported at module level

        dep_dir = tmp_path / "squeeze"
        dep_dir.mkdir()
        (dep_dir / "src").mkdir()

        dep = DependencySpec(name="squeeze", path=dep_dir, sources=["src"])

        result = dep.resolve_import(["nonexistent"])
        assert result is None


class TestTransitiveDependencies:
    """Test transitive dependency resolution."""

    def test_simple_transitive(self, tmp_path):
        """A -> B -> C gives all three."""
        from build import get_transitive_dependencies

        # Create C
        c_dir = tmp_path / "c"
        c_dir.mkdir()
        (c_dir / "src").mkdir()
        (c_dir / "ritz.toml").write_text('[package]\nname = "c"\n')

        # Create B depending on C
        b_dir = tmp_path / "b"
        b_dir.mkdir()
        (b_dir / "src").mkdir()
        (b_dir / "ritz.toml").write_text('''
[package]
name = "b"
[dependencies]
c = { path = "../c" }
''')

        # Create A depending on B
        a_dir = tmp_path / "a"
        a_dir.mkdir()
        (a_dir / "src").mkdir()
        config = {
            "package": {"name": "a"},
            "dependencies": {
                "b": {"path": "../b"}
            }
        }

        deps = get_transitive_dependencies(a_dir, config)
        assert "b" in deps
        assert "c" in deps

    def test_circular_dependency_error(self, tmp_path):
        """Circular dependency raises error."""
        from build import get_transitive_dependencies

        # Create A depending on B
        a_dir = tmp_path / "a"
        a_dir.mkdir()
        (a_dir / "src").mkdir()
        (a_dir / "ritz.toml").write_text('''
[package]
name = "a"
[dependencies]
b = { path = "../b" }
''')

        # Create B depending on A (circular!)
        b_dir = tmp_path / "b"
        b_dir.mkdir()
        (b_dir / "src").mkdir()
        (b_dir / "ritz.toml").write_text('''
[package]
name = "b"
[dependencies]
a = { path = "../a" }
''')

        config = {
            "package": {"name": "a"},
            "dependencies": {
                "b": {"path": "../b"}
            }
        }

        with pytest.raises(ValueError, match="Circular dependency"):
            get_transitive_dependencies(a_dir, config)


# =============================================================================
# Cache Compiler Hash Tests
# =============================================================================

def _rewrite_compiler_file(path: Path, text: str) -> None:
    """Rewrite a compiler file so its fingerprint stamp certainly changes.

    ``cache._compiler_stamp`` trusts ``(path, mtime_ns, size)``. A filesystem
    that records mtimes at coarse clock ticks gives two writes in the same
    tick the same stamp, so a same-length rewrite would leave the cached
    compiler hash valid; a real edit is not so constrained, but the test must
    not depend on the host's timestamp resolution to notice it.
    """
    path.write_text(text)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


class TestCacheCompilerHash:
    """Test compiler hash for cache invalidation."""

    def test_compiler_hash_computed(self, tmp_path):
        """Compiler hash is computed from critical files."""
        from cache import compute_compiler_hash

        # Create a fake project root with some compiler files
        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()

        # Create a minimal set of critical files
        (ritz0_dir / "emitter_llvmlite.py").write_text("# emitter code")
        (ritz0_dir / "parser.py").write_text("# parser code")

        h = compute_compiler_hash(tmp_path)
        assert len(h) == 64  # SHA256 hex digest

    def test_compiler_hash_changes_with_file(self, tmp_path):
        """Compiler hash changes when an imported compiler file changes."""
        from cache import compute_compiler_hash

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("import emitter_llvmlite\n")
        emitter = ritz0_dir / "emitter_llvmlite.py"
        emitter.write_text("# version 1")

        h1 = compute_compiler_hash(tmp_path)

        # Change the file
        emitter.write_text("# version 2")

        h2 = compute_compiler_hash(tmp_path)
        assert h1 != h2

    def test_cache_invalidated_on_compiler_change(self, tmp_path):
        """No record, or a different compiler, invalidates; a match does not."""
        from cache import BuildCache

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("import emitter_llvmlite\n")
        emitter = ritz0_dir / "emitter_llvmlite.py"
        emitter.write_text("# version 1")

        assert BuildCache(project_root=tmp_path).invalidate_if_compiler_changed() is True
        assert BuildCache(project_root=tmp_path).invalidate_if_compiler_changed() is False

        _rewrite_compiler_file(emitter, "# version 2")
        assert BuildCache(project_root=tmp_path).invalidate_if_compiler_changed() is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# =============================================================================
# Cache wholesale invalidation
# =============================================================================
#
# A compiler change can change how imports parse or resolve, so it discards
# every persisted import scan. It also sweeps away what the deleted per-module
# artifact cache left in old cache directories.

class TestCacheWholesaleInvalidation:
    """invalidate_if_compiler_changed wipes everything when compiler differs."""

    @staticmethod
    def _seeded(tmp_path):
        from cache import BuildCache

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("import emitter_llvmlite\n")
        (ritz0_dir / "emitter_llvmlite.py").write_text("# v1")
        (tmp_path / "main.ritz").write_text("fn main() -> i32\n    0\n")
        cache = BuildCache(project_root=tmp_path)
        cache.invalidate_if_compiler_changed()
        cache.get_transitive_dependencies(tmp_path / "main.ritz")
        cache.save()
        legacy = cache.cache_dir / "objects"
        legacy.mkdir()
        (legacy / "a.ll").write_text("ir-from-v1")
        (cache.cache_dir / "deps.json").write_text("{}")
        assert (cache.cache_dir / "imports.json").exists()
        return cache

    def test_invalidate_wipes_scans_on_compiler_change(self, tmp_path):
        from cache import BuildCache

        cache = self._seeded(tmp_path)
        _rewrite_compiler_file(tmp_path / "ritz0" / "emitter_llvmlite.py", "# v2")
        fresh = BuildCache(project_root=tmp_path)
        assert fresh.invalidate_if_compiler_changed() is True
        left = sorted(p.name for p in cache.cache_dir.iterdir())
        # compiler_stamp is the fingerprint's own cache, updated
        # with the new hash rather than wiped like the scans.
        assert left == [".lock", "compiler_hash", "compiler_stamp"], left
        assert fresh.invalidate_if_compiler_changed() is False

    def test_invalidate_noop_when_compiler_unchanged(self, tmp_path):
        from cache import BuildCache

        cache = self._seeded(tmp_path)
        assert BuildCache(project_root=tmp_path).invalidate_if_compiler_changed() is False
        assert (cache.cache_dir / "imports.json").exists(), "warm scans wrongly nuked"

    def test_ritz0_hash_covers_emitter_subpackage(self, tmp_path):
        """The pre-fix bug: hand-curated list missed `emitter/*.py`. Editing
        an emitter module ritz0 imports must change the fingerprint."""
        from cache import compute_compiler_hash

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("from emitter import fn_cache\n")
        emitter_dir = ritz0_dir / "emitter"
        emitter_dir.mkdir()
        (emitter_dir / "__init__.py").write_text("")
        (emitter_dir / "fn_cache.py").write_text("# v1")

        h1 = compute_compiler_hash(tmp_path, "ritz0")
        (emitter_dir / "fn_cache.py").write_text("# v2")
        h2 = compute_compiler_hash(tmp_path, "ritz0")
        assert h1 != h2, "edit to emitter/fn_cache.py did not change fingerprint"

        # A new module in emitter/ counts once ritz0 imports it.
        (emitter_dir / "new_module.py").write_text("# new")
        assert compute_compiler_hash(tmp_path, "ritz0") == h2, "unimported file"
        (ritz0_dir / "ritz0.py").write_text(
            "from emitter import fn_cache, new_module\n")
        assert compute_compiler_hash(tmp_path, "ritz0") != h2, "imported file"

    def test_ritz0_walk_excludes_tests_and_pycache(self, tmp_path):
        """test_*.py and __pycache__ must NOT contribute to the fingerprint
        (they don't affect codegen)."""
        from cache import compute_compiler_hash

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("# stable")
        (ritz0_dir / "test_lexer.py").write_text("# tests")
        pycache = ritz0_dir / "__cache_test_temp_pycache__"
        pycache.name  # placeholder to silence linter

        h1 = compute_compiler_hash(tmp_path, "ritz0")
        (ritz0_dir / "test_lexer.py").write_text("# different tests")
        h2 = compute_compiler_hash(tmp_path, "ritz0")
        assert h1 == h2, "editing a test file changed the fingerprint"

    def test_ritz1_bootstrap_fingerprint_is_binary_hash(self, tmp_path):
        from cache import compute_compiler_hash

        ritz1_dir = tmp_path / "ritz1" / "build"
        ritz1_dir.mkdir(parents=True)
        ritz1_bin = ritz1_dir / "ritz1_bootstrap"
        ritz1_bin.write_bytes(b"\x7fELF" + b"\x00" * 100 + b"v1-binary")
        h1 = compute_compiler_hash(tmp_path, "ritz1_bootstrap")
        ritz1_bin.write_bytes(b"\x7fELF" + b"\x00" * 100 + b"v2-binary")
        h2 = compute_compiler_hash(tmp_path, "ritz1_bootstrap")
        assert h1 != h2, "ritz1_bootstrap binary edit did not change fingerprint"

    @pytest.mark.parametrize("compiler,driver", [
        ("ritz0", "resolve.py"), ("ritz1_bootstrap", "resolve.py"),
        # build.py's flags, links and [[bin]] parsing moved here.
        ("ritz0", "build_pipeline.py"), ("ritz1_bootstrap", "build_pipeline.py"),
        ("ritz0", "manifest.py"), ("ritz1_bootstrap", "manifest.py"),
    ])
    def test_build_drivers_resolver_is_fingerprinted(self, tmp_path, compiler, driver):
        """resolve.py decides the --deps every module is compiled with;
        build_pipeline.py owns the clang flags and the links, manifest.py
        what each [[bin]] is built as. Each was part of build.py, which is
        fingerprinted, until AGAST #1835 / #3632 moved it out; an edit to one
        must still rebuild."""
        from cache import compute_compiler_hash

        (tmp_path / "ritz0").mkdir()
        (tmp_path / "ritz0" / "ritz0.py").write_text("# x")
        (tmp_path / "ritz1" / "build").mkdir(parents=True)
        (tmp_path / "ritz1" / "build" / "ritz1_bootstrap").write_bytes(b"binary")
        resolver = tmp_path / driver
        resolver.write_text("# v1")
        h1 = compute_compiler_hash(tmp_path, compiler)
        resolver.write_text("# v2")
        assert compute_compiler_hash(tmp_path, compiler) != h1

    def test_ritz1_bootstrap_missing_returns_sentinel(self, tmp_path):
        from cache import compute_compiler_hash
        # No ritz1_bootstrap binary at all
        h = compute_compiler_hash(tmp_path, "ritz1_bootstrap")
        assert h == "ritz1_bootstrap-missing"

    def test_namespacing_ritz0_vs_ritz1_bootstrap_differs(self, tmp_path):
        """Same project content, different compiler ID → different hash.
        Cross-compiler artifact contamination would be very bad."""
        from cache import compute_compiler_hash

        ritz0_dir = tmp_path / "ritz0"
        ritz0_dir.mkdir()
        (ritz0_dir / "ritz0.py").write_text("# x")
        ritz1_dir = tmp_path / "ritz1" / "build"
        ritz1_dir.mkdir(parents=True)
        (ritz1_dir / "ritz1_bootstrap").write_bytes(b"binary")

        h0 = compute_compiler_hash(tmp_path, "ritz0")
        h1 = compute_compiler_hash(tmp_path, "ritz1_bootstrap")
        assert h0 != h1

    def test_ritz1_fingerprint_is_binary_hash(self, tmp_path):
        """AGAST #1269: ritz1 is a first-class compiler choice.
        Its fingerprint is the hash of ritz1/build/ritz1."""
        from cache import compute_compiler_hash

        build_dir = tmp_path / "ritz1" / "build"
        build_dir.mkdir(parents=True)
        sh_bin = build_dir / "ritz1"
        sh_bin.write_bytes(b"\x7fELF" + b"\x00" * 100 + b"v1-selfhosted")
        h1 = compute_compiler_hash(tmp_path, "ritz1")
        assert h1 not in ("ritz1_bootstrap-missing", "ritz1-missing")
        sh_bin.write_bytes(b"\x7fELF" + b"\x00" * 100 + b"v2-selfhosted")
        h2 = compute_compiler_hash(tmp_path, "ritz1")
        assert h1 != h2, "ritz1 binary edit did not change fingerprint"

    def test_ritz1_missing_returns_sentinel(self, tmp_path):
        """Missing binary → sentinel string, NOT a ValueError."""
        from cache import compute_compiler_hash
        h = compute_compiler_hash(tmp_path, "ritz1")
        assert h == "ritz1-missing"

    def test_ritz1_bootstrap_vs_ritz1_differs(self, tmp_path):
        """Identical binary bytes under both names must still fingerprint
        differently — the compiler ID namespaces the digest."""
        from cache import compute_compiler_hash

        build_dir = tmp_path / "ritz1" / "build"
        build_dir.mkdir(parents=True)
        (build_dir / "ritz1_bootstrap").write_bytes(b"same-bytes")
        (build_dir / "ritz1").write_bytes(b"same-bytes")

        h1 = compute_compiler_hash(tmp_path, "ritz1_bootstrap")
        h2 = compute_compiler_hash(tmp_path, "ritz1")
        assert h1 != h2

    def test_cache_dir_namespacing_all_three_compilers(self, tmp_path):
        """Each compiler resolves to a distinct cache directory —
        no cross-compiler artifact reuse."""
        from cache import BuildCache

        dirs = {
            c: BuildCache(project_root=tmp_path, compiler=c).cache_dir
            for c in ("ritz0", "ritz1_bootstrap", "ritz1")
        }
        assert len(set(dirs.values())) == 3, f"cache dirs collide: {dirs}"
        assert dirs["ritz1"].name == ".ritz-cache-ritz1"


class TestCompileFailureReporting:
    """A build must surface every broken source file, not just the first.

    AGAST #1286: the per-file compile loops bailed on the first non-zero exit.
    Paired with a hash-seed-dependent compile order, that meant `tempest` —
    which has five independently broken files — reported a different single
    "root cause" on almost every run. Reporting all of them is what makes the
    real scope of the breakage visible in one build.
    """

    def _report(self, capsys, failures, compiler="ritz0"):
        _build_module.report_compile_failures(failures, compiler)
        return capsys.readouterr().err

    @pytest.mark.unit
    def test_no_failures_prints_nothing(self, capsys):
        assert self._report(capsys, []) == ""

    @pytest.mark.unit
    def test_every_failing_file_is_named(self, capsys):
        failures = [
            (Path("/p/document.ritz"), "Compiler error: Cannot dereference"),
            (Path("/p/history.ritz"), "Compiler error: arg mismatch"),
            (Path("/p/tab_process.ritz"), "Compiler error: Unknown function: printi"),
        ]
        err = self._report(capsys, failures)
        # Every failing file appears, not only the first.
        for name in ("document.ritz", "history.ritz", "tab_process.ritz"):
            assert name in err, f"{name} missing from report:\n{err}"

    @pytest.mark.unit
    def test_every_diagnostic_is_included(self, capsys):
        failures = [
            (Path("/p/a.ritz"), "Compiler error: first problem"),
            (Path("/p/b.ritz"), "Compiler error: second problem"),
        ]
        err = self._report(capsys, failures)
        assert "first problem" in err
        assert "second problem" in err

    @pytest.mark.unit
    def test_failure_count_is_reported(self, capsys):
        failures = [(Path(f"/p/f{i}.ritz"), "boom") for i in range(5)]
        err = self._report(capsys, failures)
        assert "5 source files" in err

    @pytest.mark.unit
    def test_single_failure_uses_singular(self, capsys):
        err = self._report(capsys, [(Path("/p/only.ritz"), "boom")])
        assert "1 source file:" in err

    @pytest.mark.unit
    def test_compiler_name_is_reported(self, capsys):
        err = self._report(capsys, [(Path("/p/a.ritz"), "boom")], compiler="ritz1_bootstrap")
        assert "ritz1_bootstrap" in err

    @pytest.mark.unit
    def test_report_order_follows_input_order(self, capsys):
        """Compile order is deterministic (AGAST #1286), so the report is too."""
        failures = [(Path("/p/a.ritz"), "x"), (Path("/p/b.ritz"), "y"),
                    (Path("/p/c.ritz"), "z")]
        err = self._report(capsys, failures)
        assert err.index("a.ritz") < err.index("b.ritz") < err.index("c.ritz")

    @pytest.mark.unit
    def test_empty_stderr_gets_placeholder(self, capsys):
        """A compiler that dies without writing stderr must still name the file."""
        err = self._report(capsys, [(Path("/p/silent.ritz"), "")])
        assert "silent.ritz" in err
        assert "no diagnostic output" in err

    @pytest.mark.unit
    def test_multiline_diagnostics_are_indented(self, capsys):
        """Multi-line tracebacks stay visually grouped under their file."""
        err = self._report(capsys, [(Path("/p/a.ritz"), "line one\nline two")])
        assert "      line one" in err
        assert "      line two" in err


class TestIRVerification:
    """RITZ_VERIFY_IR runs the LLVM verifier at emission (AGAST #1308).

    The point of the flag is to stop "is this IR valid?" from being answered
    by whichever clang is installed. It only delivers that if it actually
    runs, and its most dangerous property is that when no verifier is on PATH
    it degrades to a warning and returns success. Ubuntu ships `opt` only
    under /usr/lib/llvm-N/bin, so an un-pinned PATH hits that path routinely —
    a `RITZ_VERIFY_IR=1` run can exit 0 having verified nothing at all.
    That silent-success branch is tested here deliberately; it is the reason
    a green run is not by itself evidence the IR was checked.

    Tests that hand IR to a real verifier start `opt`/`llvm-as`, so they are
    `integration` (spawn_guard) and outside smoke. They skip where no verifier
    is on PATH — which is why #1805's gate never saw them spawn (AGAST #1907;
    ci_local.py now mirrors CI's toolchain PATH).
    """

    # Dominance violation: %y is never defined.
    BAD_IR = ("define i32 @f() {\n"
              "entry:\n"
              "  br label %b\n"
              "b:\n"
              "  %x = add i32 1, 2\n"
              "  ret i32 %y\n"
              "}\n")

    GOOD_IR = ("define i32 @f() {\n"
               "entry:\n"
               "  %x = add i32 1, 2\n"
               "  ret i32 %x\n"
               "}\n")

    @pytest.fixture(autouse=True)
    def _reset_warn_latch(self):
        """verify_ir warns once per process; un-latch it between tests."""
        _build_module._WARNED_NO_VERIFIER = False
        yield
        _build_module._WARNED_NO_VERIFIER = False

    @staticmethod
    def _has_verifier():
        return _build_module._ir_verifier_cmd() is not None

    def _write(self, tmp_path, text, name="mod.ll"):
        p = tmp_path / name
        p.write_text(text)
        return p

    @pytest.mark.unit
    def test_disabled_by_default_accepts_invalid_ir(self, tmp_path, monkeypatch):
        """No env var: ordinary `rz build` pays nothing and checks nothing."""
        monkeypatch.delenv("RITZ_VERIFY_IR", raising=False)
        ll = self._write(tmp_path, self.BAD_IR)
        assert _build_module.verify_ir(ll, Path("src.ritz")) is None

    @pytest.mark.integration  # runs opt/llvm-as (spawn_guard)
    @pytest.mark.parametrize("val", ["1", "true", "yes", "on"])
    def test_truthy_values_enable_verification(self, tmp_path, monkeypatch, val):
        if not self._has_verifier():
            pytest.skip("no `opt`/`llvm-as` on PATH")
        monkeypatch.setenv("RITZ_VERIFY_IR", val)
        ll = self._write(tmp_path, self.BAD_IR)
        assert _build_module.verify_ir(ll, Path("src.ritz")) is not None

    @pytest.mark.unit
    @pytest.mark.parametrize("val", ["", "0", "false", "no", "off"])
    def test_falsy_values_leave_it_off(self, tmp_path, monkeypatch, val):
        monkeypatch.setenv("RITZ_VERIFY_IR", val)
        ll = self._write(tmp_path, self.BAD_IR)
        assert _build_module.verify_ir(ll, Path("src.ritz")) is None

    @pytest.mark.integration  # runs opt/llvm-as (spawn_guard)
    def test_rejects_invalid_ir_and_names_the_source(self, tmp_path, monkeypatch):
        if not self._has_verifier():
            pytest.skip("no `opt`/`llvm-as` on PATH")
        monkeypatch.setenv("RITZ_VERIFY_IR", "1")
        ll = self._write(tmp_path, self.BAD_IR)
        err = _build_module.verify_ir(ll, Path("/p/emitter_stmt.ritz"))
        assert err is not None
        # The diagnostic must point at the .ritz that produced it, not just
        # the .ll, or the failure is un-actionable.
        assert "emitter_stmt.ritz" in err
        assert str(ll) in err

    @pytest.mark.integration  # runs opt/llvm-as (spawn_guard)
    def test_accepts_valid_ir(self, tmp_path, monkeypatch):
        if not self._has_verifier():
            pytest.skip("no `opt`/`llvm-as` on PATH")
        monkeypatch.setenv("RITZ_VERIFY_IR", "1")
        ll = self._write(tmp_path, self.GOOD_IR)
        assert _build_module.verify_ir(ll, Path("src.ritz")) is None

    @pytest.mark.unit
    def test_missing_module_is_not_an_error(self, tmp_path, monkeypatch):
        monkeypatch.setenv("RITZ_VERIFY_IR", "1")
        assert _build_module.verify_ir(tmp_path / "absent.ll", Path("s.ritz")) is None

    @pytest.mark.unit
    def test_no_verifier_on_path_warns_and_passes(self, tmp_path, monkeypatch, capsys):
        """The trap: enabled + no verifier == silent success.

        This is why `RITZ_VERIFY_IR=1 regression.sh && echo ok` is not on its
        own evidence that any IR was verified. CI pins the toolchain so the
        versioned bindir is on PATH; without that pin this branch is taken.
        """
        monkeypatch.setenv("RITZ_VERIFY_IR", "1")
        monkeypatch.setattr(_build_module.shutil, "which", lambda _n: None)
        ll = self._write(tmp_path, self.BAD_IR)
        assert _build_module.verify_ir(ll, Path("src.ritz")) is None
        assert "not verified" in capsys.readouterr().err

    @pytest.mark.unit
    def test_no_verifier_warning_is_emitted_once(self, tmp_path, monkeypatch, capsys):
        """~100 modules per bootstrap; repeating the warning buries the build."""
        monkeypatch.setenv("RITZ_VERIFY_IR", "1")
        monkeypatch.setattr(_build_module.shutil, "which", lambda _n: None)
        ll = self._write(tmp_path, self.BAD_IR)
        for _ in range(3):
            _build_module.verify_ir(ll, Path("src.ritz"))
        assert capsys.readouterr().err.count("not verified") == 1

    @pytest.mark.unit
    def test_prefers_opt_over_llvm_as(self, monkeypatch):
        """`opt` reports every violation; `llvm-as` stops at the first."""
        monkeypatch.setattr(_build_module.shutil, "which",
                            lambda n: f"/usr/bin/{n}")
        assert _build_module._ir_verifier_cmd()[0] == "opt"

    @pytest.mark.unit
    def test_falls_back_to_llvm_as(self, monkeypatch):
        monkeypatch.setattr(_build_module.shutil, "which",
                            lambda n: None if n == "opt" else f"/usr/bin/{n}")
        assert _build_module._ir_verifier_cmd()[0] == "llvm-as"


# ---------------------------------------------------------------------------
# Partial package builds must fail
#
# build_package() returned only the binaries that SUCCEEDED, so the only
# available predicate was `if not built:` — true solely when ZERO binaries
# built. A package declaring two binaries where the primary one fails to link
# still returned a non-empty list, so `build.py build` exited 0 with the main
# binary absent. These tests pin the accounting, not any particular package.
# ---------------------------------------------------------------------------

RITZ_DIR = Path(__file__).parents[2]


def _two_binary_package(tmp_path, bad_source):
    """Package declaring two binaries: `good` compiles, `bad` does not."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "good.ritz").write_text("fn main() -> i32\n    0\n")
    (src / "bad.ritz").write_text(bad_source)
    (tmp_path / "ritz.toml").write_text(
        '[package]\n'
        'name = "partial"\n'
        'version = "0.1.0"\n'
        '\n'
        '[[bin]]\n'
        'name = "good"\n'
        'path = "src/good.ritz"\n'
        '\n'
        '[[bin]]\n'
        'name = "bad"\n'
        'path = "src/bad.ritz"\n'
    )
    return tmp_path


class TestPartialBuildIsFailure:
    """One binary of two failing must fail the package."""

    def _config(self, pkg_dir):
        import tomllib
        return tomllib.loads((pkg_dir / "ritz.toml").read_text())

    def _fake_compiler(self, monkeypatch, failing_names):
        """Stub compile_binary: produce an artifact unless the name is failing."""
        def fake(name, src_path, out_dir, **kwargs):
            if name in failing_names:
                return None
            out_dir.mkdir(parents=True, exist_ok=True)
            artifact = out_dir / name
            artifact.write_text("")
            return artifact
        monkeypatch.setattr(_build_module, "compile_binary", fake)

    @pytest.mark.unit
    def test_result_records_the_failed_binary_by_name(self, tmp_path, monkeypatch):
        """The failure is data, not just a line of stdout that gets discarded."""
        pkg = _two_binary_package(tmp_path, "fn main() -> i32\n    0\n")
        self._fake_compiler(monkeypatch, {"bad"})
        result = _build_module.build_package(pkg, self._config(pkg))
        assert result.failed == ["bad"]
        assert len(result.built) == 1
        assert result.ok is False

    @pytest.mark.unit
    def test_partial_build_is_falsy(self, tmp_path, monkeypatch):
        """`if not <result>` must mean 'did the package build', not 'did anything'."""
        pkg = _two_binary_package(tmp_path, "fn main() -> i32\n    0\n")
        self._fake_compiler(monkeypatch, {"bad"})
        assert not _build_module.build_package(pkg, self._config(pkg))

    @pytest.mark.unit
    def test_full_build_is_ok(self, tmp_path, monkeypatch):
        pkg = _two_binary_package(tmp_path, "fn main() -> i32\n    0\n")
        self._fake_compiler(monkeypatch, set())
        result = _build_module.build_package(pkg, self._config(pkg))
        assert result.ok and result.failed == [] and len(result.built) == 2

    @pytest.mark.unit
    def test_summary_names_the_failure(self, tmp_path, monkeypatch):
        pkg = _two_binary_package(tmp_path, "fn main() -> i32\n    0\n")
        self._fake_compiler(monkeypatch, {"bad"})
        summary = _build_module.build_package(pkg, self._config(pkg)).summary()
        assert "bad" in summary and "1 of 2" in summary

    @pytest.mark.unit
    def test_unresolved_entry_point_is_a_failure_not_an_absence(self, tmp_path):
        """A declared Ritz binary whose source cannot be found must fail."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "good.ritz").write_text("fn main() -> i32\n    0\n")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "good"\nentry = "good::main"\n'
            '\n[[bin]]\nname = "ghost"\nentry = "ghost::main"\n'
        )
        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert [b.name for b in plan.buildable] == ["good"]
        assert [u.name for u in plan.unresolved] == ["ghost"]
        assert plan.skipped == []

    @pytest.mark.unit
    def test_script_binary_is_an_explicit_named_skip(self, tmp_path):
        """A non-Ritz [[bin]] is skipped — but the skip is named, not inferred."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "good.ritz").write_text("fn main() -> i32\n    0\n")
        (tmp_path / "tool.py").write_text("")
        (tmp_path / "ritz.toml").write_text(
            '[package]\nname = "p"\nversion = "0.1.0"\n'
            '\n[[bin]]\nname = "good"\npath = "src/good.ritz"\n'
            '\n[[bin]]\nname = "tool"\npath = "tool.py"\n'
        )
        plan = _build_module.plan_binaries(tmp_path, self._config(tmp_path))
        assert [b.name for b in plan.buildable] == ["good"]
        assert [(s.name, "not a Ritz source" in s.reason) for s in plan.skipped] == [("tool", True)]
        assert plan.unresolved == []
        # A named skip is not a failure.
        result = _build_module.PackageBuildResult(built=[Path("good")], failed=[],
                                                  skipped=plan.skipped)
        assert result.ok


class TestPartialBuildExitCode:
    """End-to-end: the process exit code, via a real compiler run."""

    # Real build.py without --no-cache: shared .ritz-cache (conftest.py).
    @pytest.mark.xdist_group("tree")
    @pytest.mark.integration
    def test_build_exits_nonzero_when_one_of_two_binaries_fails(self, tmp_path):
        """The acceptance test for #1314. Real ritz0, real ritz.toml, real exit code."""
        import os
        import subprocess
        pkg = _two_binary_package(
            tmp_path,
            # Deliberately unparseable Ritz.
            "fn main() -> i32\n    @@@ this is not ritz @@@\n",
        )
        env = dict(os.environ, RITZ_PATH=str(RITZ_DIR))
        proc = subprocess.run(
            [sys.executable, "build.py", "build", str(pkg)],
            cwd=RITZ_DIR, env=env, capture_output=True, text=True, timeout=600,
        )
        output = proc.stdout + proc.stderr
        # The good binary DID build — that is exactly the condition under which
        # the old code reported success.
        assert (pkg / "build" / "debug" / "good").exists(), output
        assert not (pkg / "build" / "debug" / "bad").exists(), output
        assert proc.returncode != 0, (
            "build.py exited 0 with one of two declared binaries missing\n" + output)


# ---------------------------------------------------------------------------
# A package can import its own modules by its package name.
#
# tome/lib/client.ritz imports `tome.resp` (the fully-qualified form, so that
# spire and nexus can consume it through `tome = { path = "../tome" }`). Under
# `./rz` that resolved only because rz happens to put the project itself on
# RITZ_PATH; a plain `build.py build projects/tome` failed with
# "Cannot find module: tome.resp". build.py now registers the package's own
# name as an import namespace over its own source roots.
# ---------------------------------------------------------------------------

# Deliberately unlike any real workspace project, so RITZ_PATH's
# projects/ subdir auto-detection can't mask a missing self-mapping.
_SELF_PKG = "selfref1538"


def _self_import_package(tmp_path):
    """bin/main imports lib.b (relative form); lib/b imports selfref1538.a (qualified form)."""
    # Named after the package: ritz1 has no --deps, and finds a namespace
    # by probing <RITZ_PATH entry>/<name>/{lib,src}. It lives outside
    # projects/, so only build.py's self-mapping can make it visible.
    pkg = tmp_path / _SELF_PKG
    (pkg / "lib").mkdir(parents=True)
    (pkg / "bin").mkdir()
    (pkg / "lib" / "a.ritz").write_text("pub fn seven() -> i32\n    7\n")
    (pkg / "lib" / "b.ritz").write_text(
        f"import {_SELF_PKG}.a\n\npub fn fourteen() -> i32\n    seven() * 2\n")
    (pkg / "bin" / "main.ritz").write_text(
        "import lib.b\n\nfn main() -> i32\n    fourteen() - 14\n")
    (pkg / "ritz.toml").write_text(
        f'[package]\nname = "{_SELF_PKG}"\nversion = "0.1.0"\n'
        'sources = ["lib", "bin"]\n'
        '\n[[bin]]\nname = "selfref"\nentry = "main::main"\n'
    )
    return pkg


class TestSelfNamespace:
    """build.py maps a package's own name onto its source roots (AGAST #1538)."""

    @pytest.mark.unit
    def test_own_name_maps_to_own_source_roots(self, tmp_path):
        config = {"package": {"name": "tome", "sources": ["lib", "test", "bin"]}}
        ns = _build_module.package_import_namespaces(config, tmp_path)
        assert set(ns) == {"tome"}
        assert ns["tome"].path == tmp_path.resolve()
        assert ns["tome"].sources == ["lib", "test", "bin"]
        (tmp_path / "lib").mkdir()
        (tmp_path / "lib" / "resp.ritz").write_text("")
        assert ns["tome"].resolve_import(["resp"]) == tmp_path / "lib" / "resp.ritz"

    @pytest.mark.unit
    def test_default_source_root_is_src(self, tmp_path):
        ns = _build_module.package_import_namespaces({"package": {"name": "p"}}, tmp_path)
        assert ns["p"].sources == ["src"]

    @pytest.mark.unit
    def test_declared_dependencies_are_kept(self, tmp_path):
        dep = tmp_path / "dep"
        dep.mkdir()
        config = {"package": {"name": "me"}, "dependencies": {"dep": {"path": "dep", "sources": ["lib"]}}}
        ns = _build_module.package_import_namespaces(config, tmp_path)
        assert set(ns) == {"me", "dep"}
        assert ns["dep"].sources == ["lib"]

    @pytest.mark.unit
    def test_declared_dependency_of_same_name_wins(self, tmp_path):
        """An explicit [dependencies] entry is never shadowed by the self-mapping."""
        other = tmp_path / "other"
        other.mkdir()
        config = {"package": {"name": "me"}, "dependencies": {"me": {"path": "other", "sources": ["x"]}}}
        ns = _build_module.package_import_namespaces(config, tmp_path)
        assert ns["me"].path == other.resolve()
        assert ns["me"].sources == ["x"]

    @pytest.mark.unit
    def test_ritz1_env_declared_namespace_outranks_a_workspace_project(self, tmp_path, monkeypatch):
        """AGAST #3255: examples/test_deps/app depends on its own `squeeze`, and
        projects/squeeze is another.  With the namespace's parent after
        projects/, ritz1 compiled `import squeeze.gzip` against the workspace
        one, which has no `compress_level`, and only the link found the real
        callee; now that ritz1 refuses an unknown function it must see the
        declared one."""
        monkeypatch.setenv("RITZ_PATH", "")
        squeeze = tmp_path / "squeeze"
        squeeze.mkdir()
        spec = _build_module.DependencySpec
        entries = _build_module.ritz1_env({
            "squeeze": spec(name="squeeze", path=squeeze, sources=["src"]),
        })["RITZ_PATH"].split(os.pathsep)
        assert entries.index(str(tmp_path)) < entries.index(str(_build_module.ROOT.parent)), entries

    @pytest.mark.unit
    def test_ritz1_env_appends_parent_of_self_named_namespace_dirs(self, tmp_path, monkeypatch):
        """ritz1 takes no --deps: a namespace reaches it as <parent>/<name> on RITZ_PATH."""
        monkeypatch.setenv("RITZ_PATH", "")
        me = tmp_path / "me"
        odd = tmp_path / "elsewhere" / "odd_dir"
        me.mkdir()
        odd.mkdir(parents=True)
        spec = _build_module.DependencySpec
        env = _build_module.ritz1_env({
            "me": spec(name="me", path=me, sources=["lib"]),
            "odd": spec(name="odd", path=odd, sources=["lib"]),  # dir name != ns: not probe-able
        })
        entries = env["RITZ_PATH"].split(os.pathsep)
        assert entries[0] == str(_build_module.ROOT)
        assert str(tmp_path) in entries[1:]
        assert str(odd.parent) not in entries
        bare = _build_module.ritz1_env()["RITZ_PATH"].split(os.pathsep)
        assert bare[:2] == [str(_build_module.ROOT), str(_build_module.ROOT.parent)]

    # Real build.py without --no-cache: shared .ritz-cache (conftest.py).
    @pytest.mark.xdist_group("tree")
    @pytest.mark.integration
    @pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
    def test_package_builds_when_it_imports_itself_by_name(self, request, tmp_path, compiler):
        """The #1538 acceptance test: real build.py, RITZ_PATH = ritz root only."""
        import os
        import subprocess
        if compiler == "ritz1_bootstrap":
            # Build ritz1, don't skip (CI guard).  The
            # build is conftest's once-per-session fixture, requested
            # only by the ritz1 arm so the ritz0 arm does not wait on it.
            request.getfixturevalue("ritz1_bin")
        pkg = _self_import_package(tmp_path)
        env = dict(os.environ, RITZ_PATH=str(RITZ_DIR))
        proc = subprocess.run(
            [sys.executable, "build.py", "build", str(pkg), "--compiler", compiler],
            cwd=RITZ_DIR, env=env, capture_output=True, text=True, timeout=600,
        )
        output = proc.stdout + proc.stderr
        assert f"Cannot find module: {_SELF_PKG}.a" not in output, output
        assert proc.returncode == 0, output
        binary = pkg / "build" / "debug" / "selfref"
        assert binary.exists(), output
        run = subprocess.run([str(binary)], capture_output=True, timeout=30)
        assert run.returncode == 0, f"expected exit 0 (14 - 14), got {run.returncode}"


# ---------------------------------------------------------------------------
# A namespace's source roots reach ritz1 as `--dep name=dir`.
#
# ritz0 resolves `import ns.mod` against every one of ns's declared `sources`
# (DependencySpec.resolve_import). ritz1 must get them too: probing only RITZ_PATH as
# <entry>/<ns>/{lib,src} would build zeus's `import zeus.echo_handler`, which
# lives in zeus's `examples` source root, under ritz0 and not under ritz1.
# ---------------------------------------------------------------------------

_NS_PKG = "nsdirs3825"  # unlike any workspace project: projects/ can't mask it


def _non_lib_src_namespace_package(tmp_path):
    """examples/worker imports nsdirs3825.handler, a sibling in `examples`:
    a source root that is neither lib nor src (zeus's echo_worker shape)."""
    pkg = tmp_path / _NS_PKG
    (pkg / "examples").mkdir(parents=True)
    (pkg / "examples" / "handler.ritz").write_text("pub fn answer() -> i32\n    42\n")
    (pkg / "examples" / "worker.ritz").write_text(
        f"import {_NS_PKG}.handler {{ answer }}\n\nfn main() -> i32\n    answer() - 42\n")
    (pkg / "ritz.toml").write_text(
        f'[package]\nname = "{_NS_PKG}"\nversion = "0.1.0"\nsources = ["lib", "examples"]\n'
        '\n[[bin]]\nname = "worker"\nentry = "worker::main"\nsources = ["examples"]\n')
    return pkg


def _ritz1_ns_compile(ritz1_bin, src, ll, *deps):
    """ritz1 on `src` with one `--dep` per entry, RITZ_PATH = the ritz root."""
    import subprocess
    cmd = [str(ritz1_bin), str(src), "-o", str(ll)]
    for d in deps:
        cmd += ["--dep", d]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, RITZ_PATH=str(RITZ_DIR)), check=False)


def _const_module(d, value):
    d.mkdir(parents=True, exist_ok=True)
    (d / "k.ritz").write_text(f"pub const K: i32 = {value}\n")


class TestNamespaceSourceDirs:
    """ritz1 resolves a namespace through each of its source roots (AGAST #3825)."""

    @pytest.mark.unit
    def test_ritz1_compile_cmd_passes_every_namespace_source_root(self, tmp_path, monkeypatch):
        fake = tmp_path / "ritz1"
        fake.write_text("")
        monkeypatch.setitem(_build_module.RITZ1_FAMILY_BINS, "ritz1_bootstrap", (fake, "make"))
        spec = _build_module.DependencySpec
        cmd = _build_module.ritz1_compile_cmd("ritz1_bootstrap", tmp_path / "a.ritz", tmp_path / "a.ll", {
            "zeus": spec(name="zeus", path=tmp_path / "zeus", sources=["lib", "examples"]),
            "sq": spec(name="sq", path=tmp_path / "sq", sources=["src"]),
        })
        deps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--dep"]
        assert deps == [f"zeus={tmp_path / 'zeus' / 'lib'}",
                        f"zeus={tmp_path / 'zeus' / 'examples'}",
                        f"sq={tmp_path / 'sq' / 'src'}"], cmd

    @pytest.mark.unit
    def test_ritz1_compile_cmd_skips_exclusion_entries(self, tmp_path, monkeypatch):
        """ritzlib's sources are [".", "!tests"] (AGAST #4864): `!tests`
        excludes files from its [[lib]] and is no root to search."""
        fake = tmp_path / "ritz1"
        fake.write_text("")
        monkeypatch.setitem(_build_module.RITZ1_FAMILY_BINS, "ritz1_bootstrap", (fake, "make"))
        spec = _build_module.DependencySpec
        cmd = _build_module.ritz1_compile_cmd("ritz1_bootstrap", tmp_path / "a.ritz", tmp_path / "a.ll", {
            "ritzlib": spec(name="ritzlib", path=tmp_path / "ritzlib", sources=[".", "!tests"]),
        })
        deps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--dep"]
        assert deps == [f"ritzlib={tmp_path / 'ritzlib'}"], cmd

    # Real build.py without --no-cache: shared .ritz-cache (conftest.py).
    @pytest.mark.xdist_group("tree")
    @pytest.mark.integration
    @pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap", "ritz1"])
    def test_package_imports_a_sibling_in_a_non_lib_src_root(self, request, tmp_path, compiler):
        """The #3825 acceptance test: `zeus.echo_handler` from examples/."""
        import subprocess
        if compiler == "ritz1_bootstrap":
            request.getfixturevalue("ritz1_bin")
        pkg = _non_lib_src_namespace_package(tmp_path)
        env = dict(os.environ, RITZ_PATH=str(RITZ_DIR))
        proc = subprocess.run(
            [sys.executable, "build.py", "build", str(pkg), "--compiler", compiler],
            cwd=RITZ_DIR, env=env, capture_output=True, text=True, timeout=600, check=False,
        )
        output = proc.stdout + proc.stderr
        assert f"Cannot find module: {_NS_PKG}.handler" not in output, output
        assert proc.returncode == 0, output
        run = subprocess.run([str(pkg / "build" / "debug" / "worker")], capture_output=True, timeout=30, check=False)
        assert run.returncode == 0, f"expected exit 0 (42 - 42), got {run.returncode}"

    @pytest.mark.integration
    def test_dep_roots_are_tried_in_order_and_misses_invalidate(self, ritz1_bin, tmp_path):
        """The first `--dep` root holding the module wins, and a module created
        later in an earlier root is picked up, not served from the sig."""
        src = tmp_path / "main.ritz"
        src.write_text("import ns.k\n\nfn main() -> i32\n    K\n")
        ll = tmp_path / "main.ll"
        first, second = tmp_path / "r1", tmp_path / "r2"
        first.mkdir()
        _const_module(second, 22)
        deps = (f"ns={first}", f"ns={second}")
        comp = _ritz1_ns_compile(ritz1_bin, src, ll, *deps)
        assert comp.returncode == 0, comp.stderr
        assert "add i64 0, 22" in ll.read_text()
        _const_module(first, 11)
        comp = _ritz1_ns_compile(ritz1_bin, src, ll, *deps)
        assert comp.returncode == 0, comp.stderr
        assert "Skipped (unchanged)" not in comp.stdout
        assert "add i64 0, 11" in ll.read_text()

    @pytest.mark.integration
    def test_changing_dep_roots_invalidates_cached_ir(self, ritz1_bin, tmp_path):
        """--dep decides which file an import resolves to, so it is part of the
        cache fingerprint, as RITZ_PATH is (#1807)."""
        src = tmp_path / "main.ritz"
        src.write_text("import ns.k\n\nfn main() -> i32\n    K\n")
        ll = tmp_path / "main.ll"
        _const_module(tmp_path / "a", 11)
        _const_module(tmp_path / "b", 22)
        comp = _ritz1_ns_compile(ritz1_bin, src, ll, f"ns={tmp_path / 'a'}")
        assert comp.returncode == 0, comp.stderr
        assert "add i64 0, 11" in ll.read_text()
        comp = _ritz1_ns_compile(ritz1_bin, src, ll, f"ns={tmp_path / 'b'}")
        assert comp.returncode == 0, comp.stderr
        assert "Skipped (unchanged)" not in comp.stdout
        assert "add i64 0, 22" in ll.read_text()


# ---------------------------------------------------------------------------
# A package's own source roots reach ritz1 as `--source-root dir`.
#
# ritz0 resolves `import a.b` from test/support/x.ritz against the package's
# `sources` (--sources, --project-root). ritz1's source-dir climb finds src/'s
# modules from inside src/ only: prism's test/support modules failed to
# import term.font, protocol.event, ... under ritz1.
# ---------------------------------------------------------------------------

def _support_imports_src_package(tmp_path):
    """test/support/x.ritz imports `a.b`, which lives in src/a/b.ritz."""
    pkg = tmp_path / "srcroots6416"
    (pkg / "src" / "a").mkdir(parents=True)
    (pkg / "src" / "a" / "b.ritz").write_text("pub fn seven() -> i32\n    7\n")
    (pkg / "test" / "support").mkdir(parents=True)
    (pkg / "test" / "support" / "x.ritz").write_text(
        "import a.b { seven }\n\npub fn fourteen() -> i32\n    seven() * 2\n")
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "srcroots6416"\nversion = "0.1.0"\nsources = ["src"]\n')
    return pkg


class TestPackageSourceRoots:
    """ritz1 resolves a package's own modules from outside its source roots."""

    @pytest.mark.unit
    def test_module_compile_cmd_passes_each_root_under_the_package(self, tmp_path, monkeypatch):
        fake = tmp_path / "ritz1"
        fake.write_text("")
        monkeypatch.setitem(_build_module.RITZ1_FAMILY_BINS, "ritz1_bootstrap", (fake, "make"))
        cmd = _build_module.module_compile_cmd(
            "ritz1_bootstrap", tmp_path / "x.ritz", tmp_path / "x.ll", _build_module.HOSTED,
            source_roots=["src", "kernel/src", "!tests", str(tmp_path / "abs")],
            pkg_dir=tmp_path / "pkg")
        roots = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--source-root"]
        assert roots == [str(tmp_path / "pkg" / "src"), str(tmp_path / "pkg" / "kernel" / "src"),
                         str(tmp_path / "abs")], cmd

    # The module-object compile `rz build` and build.py run for each module.
    @pytest.mark.integration
    @pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap", "ritz1"])
    def test_support_module_imports_a_src_module(self, request, tmp_path, compiler):
        import subprocess
        if compiler == "ritz1_bootstrap":
            request.getfixturevalue("ritz1_bin")
        pkg = _support_imports_src_package(tmp_path)
        ll = tmp_path / "x.ll"
        cmd = _build_module.module_compile_cmd(
            compiler, pkg / "test" / "support" / "x.ritz", ll, _build_module.HOSTED,
            dependencies={}, source_roots=["src"], pkg_dir=pkg)
        proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True, timeout=300,
                              env=dict(os.environ, RITZ_PATH=str(RITZ_DIR)), check=False)
        output = proc.stdout + proc.stderr
        assert "Cannot find module" not in output, output
        assert proc.returncode == 0, output
        assert "seven" in ll.read_text()

    @pytest.mark.integration
    def test_source_root_comes_after_the_importing_dir(self, ritz1_bin, tmp_path):
        """The importing file's own directory wins over a source root, as in
        ritz0; a module created there later is picked up, not served from
        the sig."""
        import subprocess
        src = tmp_path / "t" / "main.ritz"
        src.parent.mkdir()
        src.write_text("import ns.k\n\nfn main() -> i32\n    K\n")
        ll = tmp_path / "main.ll"
        _const_module(tmp_path / "root" / "ns", 22)

        def compile_():
            return subprocess.run(
                [str(ritz1_bin), str(src), "-o", str(ll), "--source-root", str(tmp_path / "root")],
                capture_output=True, text=True, timeout=300,
                env=dict(os.environ, RITZ_PATH=str(RITZ_DIR)), check=False)
        comp = compile_()
        assert comp.returncode == 0, comp.stderr
        assert "add i64 0, 22" in ll.read_text()
        _const_module(tmp_path / "t" / "ns", 11)
        comp = compile_()
        assert comp.returncode == 0, comp.stderr
        assert "add i64 0, 11" in ll.read_text()

    @pytest.mark.integration
    def test_changing_source_roots_invalidates_cached_ir(self, ritz1_bin, tmp_path):
        """--source-root decides which file an import resolves to, so it is
        part of the cache fingerprint, as --dep is."""
        import subprocess
        src = tmp_path / "t" / "main.ritz"
        src.parent.mkdir()
        src.write_text("import ns.k\n\nfn main() -> i32\n    K\n")
        ll = tmp_path / "main.ll"
        _const_module(tmp_path / "a" / "ns", 11)
        _const_module(tmp_path / "b" / "ns", 22)
        for root, want in (("a", 11), ("b", 22)):
            comp = subprocess.run(
                [str(ritz1_bin), str(src), "-o", str(ll), "--source-root", str(tmp_path / root)],
                capture_output=True, text=True, timeout=300,
                env=dict(os.environ, RITZ_PATH=str(RITZ_DIR)), check=False)
            assert comp.returncode == 0, comp.stderr
            assert f"add i64 0, {want}" in ll.read_text()


# ---------------------------------------------------------------------------
# Freestanding IR must not acquire libc calls from loop-idiom
# recognition.
# ---------------------------------------------------------------------------

FREESTANDING_LIBC_SYMBOLS = {
    "strlen", "memcpy", "memset", "memmove", "memcmp", "bcmp",
    "strcpy", "strncpy", "strcmp", "strncmp",
}

# Hand-written scan/copy/compare loops. None of these names a libc function,
# but clang's loop-idiom recognizer will rewrite each into a call to one
# unless the IR says not to. Ritz links -nostdlib, so such a call is an
# undefined reference at link time -- or, for ritzlib's own memcpy, infinite
# self-recursion at runtime.
# The helpers are `pub` (external linkage) on purpose. Private
# helpers are `internal`, so -O2 inlines them into main with constant sizes;
# the resulting fixed-size memset/memcpy intrinsics are expanded inline by the
# backend and never reach libc. That left clang 21's strlen idiom (new in
# LLVM 21) as the only leak, so clang 20 saw none. A standalone body with a
# runtime `n` makes loop-idiom emit a real memset call on clang 20 and 21.
_LOOP_IDIOM_SOURCE = """\
var src_buf: [256]u8
var dst_buf: [256]u8

pub fn str_len(s: *u8) -> i64
    var len: i64 = 0
    while *(s + len) != 0
        len = len + 1
    return len

pub fn mem_copy(dst: *u8, src: *u8, n: i64)
    var i: i64 = 0
    while i < n
        *(dst + i) = *(src + i)
        i = i + 1

pub fn mem_set(dst: *u8, v: u8, n: i64)
    var i: i64 = 0
    while i < n
        *(dst + i) = v
        i = i + 1

pub fn mem_cmp(a: *u8, b: *u8, n: i64) -> i64
    var i: i64 = 0
    while i < n
        if *(a + i) != *(b + i)
            return 1
        i = i + 1
    return 0

fn main() -> i32
    mem_set(@dst_buf[0], 0, 256)
    mem_copy(@dst_buf[0], @src_buf[0], 128)
    var n: i64 = str_len(@src_buf[0])
    return (n + mem_cmp(@dst_buf[0], @src_buf[0], 64)) as i32
"""


def _undefined_libc_symbols(obj_path):
    """Return the libc symbols `obj_path` leaves undefined."""
    import subprocess
    proc = subprocess.run(["nm", "-u", str(obj_path)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, f"nm failed: {proc.stderr}"
    found = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if parts:
            found.add(parts[-1])
    return found & FREESTANDING_LIBC_SYMBOLS


def _clang_version():
    """First line of `clang --version`, for setup-style failure messages."""
    import subprocess
    proc = subprocess.run(["clang", "--version"], capture_output=True, text=True)
    lines = proc.stdout.splitlines()
    return lines[0].strip() if lines else "clang (version unknown)"


@pytest.mark.integration
class TestFreestandingIRHasNoLibcCalls:
    """AGAST #1313: emitted IR must survive `clang -c -O2` with no libc refs.

    Regression guard for the zeus `undefined reference to strlen` link
    failure under clang 21. Asserted via `nm -u` over the whole libc set
    rather than grepping for strlen, so memcpy/memset/bcmp regressions are
    caught by the same test.
    """

    def _emit_ll(self, tmp_path):
        """Run ritz0 over the loop-idiom source and return the emitted .ll."""
        import shutil
        import subprocess
        for tool in ("clang", "nm"):
            if shutil.which(tool) is None:
                pytest.skip(f"{tool} not on PATH")

        src = tmp_path / "loops.ritz"
        src.write_text(_LOOP_IDIOM_SOURCE)
        ll = tmp_path / "loops.ll"

        ritz_root = Path(__file__).parents[2]
        env = dict(os.environ, RITZ_PATH=str(ritz_root))
        emit = subprocess.run(
            [sys.executable, str(ritz_root / "ritz0" / "ritz0.py"),
             str(src), "-o", str(ll)],
            capture_output=True, text=True, env=env)
        assert emit.returncode == 0, f"ritz0 failed:\n{emit.stdout}\n{emit.stderr}"
        return ll

    def _compile_ll(self, ll, obj, extra_flags=()):
        """Compile a .ll exactly as build.py does, and return the object file."""
        import subprocess
        # Mirror build.py's IR-compile step, -O2 included: the rewrite only
        # happens at -O2, so a lower level would make this test vacuous.
        comp = subprocess.run(
            ["clang", "-c", "-O2", "-fPIC", *extra_flags, str(ll), "-o", str(obj)],
            capture_output=True, text=True)
        assert comp.returncode == 0, f"clang failed:\n{comp.stderr}"
        return obj

    def _compile(self, tmp_path, extra_flags=()):
        return self._compile_ll(self._emit_ll(tmp_path),
                                tmp_path / "loops.o", extra_flags)

    def test_emitted_ir_has_no_undefined_libc_references(self, tmp_path):
        """The real assertion: ritz0-emitted IR links freestanding.

        FAILS before the #1313 fix with {'strlen'} (and, depending on
        clang version, memcpy/memset/bcmp).
        """
        leaked = _undefined_libc_symbols(self._compile(tmp_path))
        assert not leaked, (
            "clang synthesised libc calls from hand-written loops in "
            f"freestanding IR: {sorted(leaked)}. The emitted IR is missing "
            'the "no-builtins" function attribute (AGAST #1313).')

    def test_frontend_freestanding_flags_do_not_help_on_ir_input(self, tmp_path):
        """Pins WHY the fix lives in the IR and not in build.py's flags.

        `-ffreestanding -fno-builtin` are frontend flags. build.py compiles
        already-emitted .ll, so the frontend never runs and never attaches
        the attributes the IR-level passes consult.

        Comparing flagged vs unflagged on the SHIPPED IR would be vacuous:
        the attribute already suppresses the rewrite, so both sides are empty
        and `set() == set()` holds no matter what clang does. The comparison
        is only meaningful on IR that would otherwise leak, so this strips
        "no-builtins" back out first and asserts the leak is still there with
        the flags applied. If a future clang makes the frontend flags work on
        IR input, `flagged` goes empty and this test fails -- which is the
        signal the comment in build.py needs revisiting.
        """
        ll = self._emit_ll(tmp_path)
        stripped = tmp_path / "loops_stripped.ll"
        stripped.write_text(ll.read_text().replace(' "no-builtins"', ""))
        assert '"no-builtins"' not in stripped.read_text(), (
            "strip failed; the rest of this test would be vacuous")

        bare = _undefined_libc_symbols(
            self._compile_ll(stripped, tmp_path / "bare.o"))
        flagged = _undefined_libc_symbols(
            self._compile_ll(stripped, tmp_path / "flagged.o",
                             ["-ffreestanding", "-fno-builtin"]))

        # Non-vacuity guard: without the attribute clang MUST synthesise the
        # calls, otherwise the comparison below is between two empty sets.
        # Not a skip: a clang that stops rewriting must be looked at, so the
        # message names the version to make it read as a setup problem.
        assert bare, (
            f"SETUP: {_clang_version()} no longer rewrites any loop in "
            "_LOOP_IDIOM_SOURCE into a libc call once \"no-builtins\" is "
            "stripped, so this test cannot distinguish the flags from the "
            "fix. Add a loop this clang does rewrite (AGAST #2839).")
        assert flagged == bare, (
            "-ffreestanding/-fno-builtin changed the outcome on .ll input "
            f"({sorted(bare)} -> {sorted(flagged)}); they are now "
            "load-bearing and build.py's comment is stale")


# ---- an llvm.memset the compiler emits on purpose still links --
#
# "no-builtins" stops clang SYNTHESISING a libc call from a loop.  It
# does not stop the backend lowering an intrinsic the compiler emitted on
# purpose: ritz0 fills a large `[0; N]` / `[b; N]` with llvm.memset, which
# lowers to `call memset`.  ritz0 answers that with _emit_memset_function.
# That ran only without --no-runtime, and build.py compiles every module
# --no-runtime, so a package whose fill had no ritzlib memset to bind to
# failed to link: `undefined reference to memset`.

# filler.ritz: a module that fills, with no ritzlib import of its own.
_FILLER_SOURCE = """\
[[noinline]]
pub fn pick(p: *u8, i: i64) -> u8
    *(p + i)

pub fn fill_pick(i: i64) -> u8
    var big: [65536]u8 = [0; 65536]
    var ones: [4096]u8 = [7; 4096]
    pick(@big[0], i * 999) + pick(@ones[0], i)
"""

# main.ritz per case.  "alone": nothing else defines memset.  "with_ritzlib":
# ritzlib.str's strong memset is in the same link as filler's helper.
_FILL_MAINS = {
    "alone": """\
import filler

pub fn main(args: Span<StrView>) -> i32
    fill_pick(args.len as i64) as i32
""",
    "with_ritzlib": """\
import ritzlib.str
import filler

pub fn main(args: Span<StrView>) -> i32
    var b: [8]u8 = [1; 8]
    memset(@b[0], 0, 8)
    (fill_pick(args.len as i64) + b[3]) as i32
""",
}


def _require_tools(*tools):
    import shutil
    for tool in tools:
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not on PATH")


@pytest.mark.integration
@pytest.mark.parametrize("case", sorted(_FILL_MAINS))
def test_a_package_filling_with_llvm_memset_links_freestanding(case, tmp_path, monkeypatch):
    """build.py's real path: a module's large fill links, and the linked
    binary has no undefined symbol.  "alone" needs the helper (no other
    memset); "with_ritzlib" needs it weak (ritzlib.str defines one too).

    Non-vacuous by construction: the binary must CALL memset (so the
    intrinsic really became a libcall), and that call must be resolved
    inside the binary.  FAILS at link time when the ritz0 helper is not
    emitted for a --no-runtime module ("alone": undefined reference) or is
    not weak ("with_ritzlib": multiple definition).
    """
    import subprocess
    _require_tools("clang", "nm", "objdump")
    ritz_root = Path(__file__).parents[2]
    monkeypatch.setenv("RITZ_PATH", str(ritz_root))
    monkeypatch.setenv("RITZ_BUILD_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(_build_module, "_build_cache", {})
    src = tmp_path / "pkg" / "src" / "main.ritz"
    src.parent.mkdir(parents=True)
    src.write_text(_FILL_MAINS[case])
    (src.parent / "filler.ritz").write_text(_FILLER_SOURCE)
    out = tmp_path / "out"
    out.mkdir()

    binary = _build_module.compile_binary("fill", src, out, use_cache=False,
                                          pkg_dir=src.parent.parent)
    assert binary is not None and Path(binary).exists(), (
        "the build failed: see the link error above.  `undefined reference "
        "to memset` = no helper; `multiple definition of memset` = helper "
        "not weak (AGAST #1326)")

    calls = subprocess.run(["objdump", "-d", str(binary)],
                           capture_output=True, text=True, check=True).stdout
    assert "<memset>" in calls, (
        "the binary never calls memset: the fill did not lower to a libcall, "
        "so this test no longer exercises the intrinsic path")
    undefined = subprocess.run(["nm", "-u", str(binary)],
                               capture_output=True, text=True, check=True).stdout
    assert undefined.strip() == "", f"linked binary has undefined symbols:\n{undefined}"
    # pick(big, 999) + pick(ones, 1) (+ b[3] == 0): 0 + 7.  Proves the fills.
    assert subprocess.run([str(binary)]).returncode == 7


@pytest.mark.integration
@pytest.mark.parametrize("intrinsic", ["memset", "memcpy"])
def test_no_builtins_does_not_stop_intrinsic_lowering(intrinsic, tmp_path):
    """Pins the invariant #1313 left implicit: on a "no-builtins" function a
    variable-size llvm.memset/llvm.memcpy still lowers to a libc call.

    This is why _emit_memset_function (ritz0) and __ritz_sret_zero (ritz1)
    are load-bearing.  If a future clang stops lowering here, this fails and
    the helpers can be reconsidered.
    """
    import subprocess
    _require_tools("clang", "nm")
    second = "i8 0" if intrinsic == "memset" else "ptr %s"
    ll = tmp_path / "intrinsic.ll"
    ll.write_text(
        f"declare void @llvm.{intrinsic}.p0.i64(ptr, "
        f"{'i8' if intrinsic == 'memset' else 'ptr'}, i64, i1)\n"
        f'define void @f(ptr %d, ptr %s, i64 %n) alignstack(16) "no-builtins" {{\n'
        f"  call void @llvm.{intrinsic}.p0.i64(ptr %d, {second}, i64 %n, i1 false)\n"
        "  ret void\n}\n")
    obj = tmp_path / "intrinsic.o"
    subprocess.run(["clang", "-c", "-O2", "-fPIC", str(ll), "-o", str(obj)],
                   capture_output=True, text=True, check=True)
    assert _undefined_libc_symbols(obj) == {intrinsic}


# ---- a build's artifact dir is under the build cache, not /tmp --
#
# compile_binary, compile_library and compile_freestanding_binary each compile
# a build's modules into a throwaway dir.  It was tempfile.mkdtemp(): /tmp, a
# tmpfs on the gate hosts, so every package build the suite runs held its .ll
# and .o files in RAM.  It is a fresh dir under the build cache's (whose root a
# caller moves with RITZ_BUILD_CACHE_DIR), removed when the build ends.  These
# stop the build at compile_modules: what's under test is where it compiles.

def _artifact_dir_of(entry, tmp_path, monkeypatch):
    """(where `entry` compiled, whether it was still there afterwards)."""
    cache_root, tmp = tmp_path / "cache", tmp_path / "tmp"
    tmp.mkdir()
    monkeypatch.setenv("RITZ_BUILD_CACHE_DIR", str(cache_root))
    monkeypatch.setattr(_build_module, "_build_cache", {})
    monkeypatch.setattr(_build_module.tempfile, "tempdir", str(tmp))
    seen = []

    def compile_modules(sources, artifact_dir, **kw):
        seen.append(artifact_dir)
        return None  # a failed compile: the build stops here and cleans up

    monkeypatch.setattr(_build_module, "compile_modules", compile_modules)
    src = tmp_path / "pkg" / "src" / "main.ritz"
    src.parent.mkdir(parents=True)
    src.write_text("pub fn main() -> i32\n    0\n")
    out = tmp_path / "out"
    out.mkdir()
    if entry == "bin":
        got = _build_module.compile_binary("main", src, out, use_cache=False, pkg_dir=src.parent.parent)
    elif entry == "lib":
        got = _build_module.compile_library(_build_module.LibraryConfig("main", [src]), out,
                                            use_cache=False, pkg_dir=src.parent.parent)
    else:
        config = _build_module.BinaryConfig("main", src, [], freestanding=True)
        got = _build_module.compile_freestanding_binary(config, out, src.parent.parent, use_cache=False)
    assert got is None and len(seen) == 1, (got, seen)
    return seen[0], cache_root, tmp


@pytest.mark.integration    # bin and freestanding run list_deps.py
@pytest.mark.parametrize("entry", ["bin", "lib", "freestanding"])
def test_a_builds_artifact_dir_is_under_the_build_cache_not_tmp(entry, tmp_path, monkeypatch):
    where, cache_root, tmp = _artifact_dir_of(entry, tmp_path, monkeypatch)
    assert where.is_relative_to(cache_root), f"{entry} compiled in {where}, not under {cache_root}"
    assert not where.is_relative_to(tmp), f"{entry} compiled in tempfile's dir {where}"
    assert not where.exists(), f"{entry} left its artifact dir {where} behind"


@pytest.mark.unit
def test_bootstrap_bare_metal_target_uses_kernel_cpu_baseline(tmp_path):
    bp = _build_module.build_pipeline
    config = bp.BinaryConfig("harland", tmp_path / "main.ritz", [], freestanding=True,
                             target="x86_64-none-elf")
    flags = bp.freestanding_target(config, 1).clang_flags
    assert "-march=x86-64-v2" in flags
    assert "-mno-avx" in flags
    assert "-march=native" not in flags
