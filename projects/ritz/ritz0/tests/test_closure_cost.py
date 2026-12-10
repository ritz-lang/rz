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
