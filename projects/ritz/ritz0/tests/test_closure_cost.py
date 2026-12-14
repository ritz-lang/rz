"""What a closure query costs: collect_closure (list_deps.py, and rz's
closure reference) on a large closure.

Deckard's main resolves ~150 files.  The type-twin and variant passes
re-resolve every import of every closure file (~37k calls for ~1.2k
distinct imports), each a dozen stat/realpath probes, so
ImportResolver._resolve_import_path answers each (import, importing
directory) once per resolver: a repeat probes nothing and gives the same
file and the same recorded misses.  And a closure is files, misses and
configs, not the merged items, so collect_closure skips the passes that
only rewrite those items.
"""

from pathlib import Path

import pytest


def _tree(tmp_path: Path) -> Path:
    """src/main.ritz and src/lib/a.ritz both import `util`; src/util.ritz
    and src/lib/util.ritz both exist, so the importing directory decides."""
    src = tmp_path / "src"
    (src / "lib").mkdir(parents=True)
    for rel in ("main.ritz", "lib/a.ritz", "lib/b.ritz", "util.ritz", "lib/util.ritz"):
        (src / rel).write_text("")
    return src


def _resolver(tmp_path: Path):
    from import_resolver import ImportResolver
    return ImportResolver(str(tmp_path), use_cache=False, source_roots=["src"])


@pytest.mark.unit
def test_a_repeated_import_probes_nothing(tmp_path, monkeypatch):
    src = _tree(tmp_path)
    resolver = _resolver(tmp_path)
    first = resolver._resolve_import_path(["nowhere"], str(src / "lib" / "a.ritz"))
    misses = set(resolver.missed_candidates)
    probes = []
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p, *a, **k: probes.append(p) or real_exists(p, *a, **k))
    # Another file of the same directory: the same question.
    again = resolver._resolve_import_path(["nowhere"], str(src / "lib" / "b.ritz"))
    assert probes == []
    assert again == first is None
    assert resolver.missed_candidates == misses


@pytest.mark.unit
def test_the_importing_directory_still_decides(tmp_path):
    src = _tree(tmp_path)
    resolver = _resolver(tmp_path)
    from_lib = resolver._resolve_import_path(["util"], str(src / "lib" / "a.ritz"))
    from_src = resolver._resolve_import_path(["util"], str(src / "main.ritz"))
    assert from_lib == str((src / "lib" / "util.ritz").resolve())
    assert from_src == str((src / "util.ritz").resolve())


# Two enums declare `Red`, so the variant pass has work in a compile.
_ENUMS = {
    "main.ritz": "import paint\nimport light\n\nfn main() -> i32\n    0\n",
    "paint.ritz": "pub enum Paint\n    Red\n    Blue\n",
    "light.ritz": "pub enum Light\n    Red\n    Green\n",
}


@pytest.mark.unit
def test_collect_closure_skips_the_merged_items_rewrites(tmp_path, monkeypatch):
    import import_resolver
    for name, text in _ENUMS.items():
        (tmp_path / name).write_text(text)
    calls = []
    for rewrite in ("_qualify_seen_variants", "_keep_one_fn"):
        real = getattr(import_resolver.ImportResolver, rewrite)
        monkeypatch.setattr(import_resolver.ImportResolver, rewrite,
                            lambda self, *a, _n=rewrite, _f=real: calls.append(_n) or _f(self, *a))
    closure = import_resolver.collect_closure(str(tmp_path / "main.ritz"),
                                              project_root=str(tmp_path))
    assert calls == []
    assert [Path(f).name for f in closure["files"]] == ["light.ritz", "paint.ritz", "main.ritz"]
    # A compile still runs them.
    from module_interface import parse_source
    main = tmp_path / "main.ritz"
    resolver = import_resolver.ImportResolver(str(tmp_path), use_cache=False)
    resolver.resolve(parse_source(main.read_text(), str(main)), str(main))
    assert calls == ["_qualify_seen_variants", "_keep_one_fn"]


# Two private `Tag`s: twins no file sees both of, so a compile renames them.
# `seen.ritz` and `also.ritz` give the twin pass more files to ask.
_TWINS = {
    "main.ritz": "import a\nimport b\nimport seen\n\nfn main() -> i32\n    0\n",
    "a.ritz": "import also\n\nstruct Tag\n    x: i32\n\npub fn fa() -> i32\n    0\n",
    "b.ritz": "import also\n\nstruct Tag\n    y: i64\n\npub fn fb() -> i32\n    0\n",
    "seen.ritz": "import also\n\npub fn fs() -> i32\n    0\n",
    "also.ritz": "pub fn fo() -> i32\n    0\n",
}


def _write(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    return tmp_path / "main.ritz"


@pytest.mark.unit
def test_collect_closure_renames_no_type_twin(tmp_path, monkeypatch):
    import import_resolver
    main = _write(tmp_path, _TWINS)
    renamed = []
    real = import_resolver.ImportResolver._rename_type
    monkeypatch.setattr(import_resolver.ImportResolver, "_rename_type",
                        lambda self, *a: renamed.append(a[0]) or real(self, *a))
    closure = import_resolver.collect_closure(str(main), project_root=str(tmp_path))
    assert renamed == []
    assert sorted(Path(f).name for f in closure["files"]) == sorted(_TWINS)
    # A compile still renames both: main sees neither private Tag.
    from module_interface import parse_source
    resolver = import_resolver.ImportResolver(str(tmp_path), use_cache=False)
    resolver.resolve(parse_source(main.read_text(), str(main)), str(main))
    assert renamed == ["Tag", "Tag"]


@pytest.mark.unit
def test_collect_closure_still_refuses_a_twin_conflict(tmp_path):
    import import_resolver
    files = dict(_TWINS)
    files["a.ritz"] = files["a.ritz"].replace("struct Tag", "pub struct Tag")
    files["b.ritz"] = files["b.ritz"].replace("struct Tag", "pub struct Tag")
    main = _write(tmp_path, files)
    with pytest.raises(import_resolver.ImportError, match="Conflicting struct definition for 'Tag'"):
        import_resolver.collect_closure(str(main), project_root=str(tmp_path))


@pytest.mark.unit
def test_the_twin_pass_resolves_a_modules_imports_once(tmp_path, monkeypatch):
    """_process_import resolves each import once; the twin pass asks every
    file of the closure about each twin, and resolves a file's imports the
    first time only."""
    import import_resolver
    main = _write(tmp_path, _TWINS)
    asked: dict[tuple, int] = {}
    real = import_resolver.ImportResolver._resolve_import_path

    def counted(self, parts, from_file):
        key = (tuple(parts), from_file)
        asked[key] = asked.get(key, 0) + 1
        return real(self, parts, from_file)

    monkeypatch.setattr(import_resolver.ImportResolver, "_resolve_import_path", counted)
    from module_interface import parse_source
    resolver = import_resolver.ImportResolver(str(tmp_path), use_cache=False)
    resolver.resolve(parse_source(main.read_text(), str(main)), str(main))
    assert asked and max(asked.values()) <= 2, asked


@pytest.mark.unit
def test_a_closure_query_leaves_no_cyclic_garbage(tmp_path):
    """A closure's modules are freed as the query returns: nothing it built
    waits for a full collection, which on a large closure walks ~1M AST
    nodes several times over."""
    import gc

    import import_resolver
    main = _write(tmp_path, _TWINS)
    gc.collect()
    gc.disable()
    try:
        import_resolver.collect_closure(str(main), project_root=str(tmp_path))
        assert gc.collect() == 0
    finally:
        gc.enable()
