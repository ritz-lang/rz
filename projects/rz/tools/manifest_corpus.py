#!/usr/bin/env python3
"""Emit the ritz.toml model corpus reference (AGAST #5103).

Every `ritz.toml` in the repository is parsed by the Python reader
(`projects/ritz/manifest.py`, the source of truth), rendered to the canonical
JSON dump `lib/manifest_dump.ritz` produces, and written next to its text in
`projects/rz/testdata/manifest_corpus.json`.  The Ritz test
`projects/rz/test/test_manifest_corpus.ritz` parses those same frozen texts
with the Ritz model and compares the two dumps: agreement for every manifest
in the repository is the parity claim of #5103.

The corpus is frozen on purpose, for the same reason ritzlib's TOML corpus
is (`projects/ritz/tools/toml_corpus.py`): a live-tree corpus goes stale
whenever an unrelated change touches any package's ritz.toml, and the full
gate runs `./rz test --all`, so it would turn `main` red for a manifest the
model handles correctly.  The frozen set is every manifest the tree had when
it was taken; re-take it when you want the newer files covered.

    python3 projects/rz/tools/manifest_corpus.py            # reference to stdout
    python3 projects/rz/tools/manifest_corpus.py --write    # regenerate the file
    python3 projects/rz/tools/manifest_corpus.py --check    # exit 1 if stale

`--check` compares against the live tree; it is a manual drift check, not a
CI gate (see above).  The checked-in file is generated data: never edit it by
hand.
"""

import argparse
import json
import sys
from pathlib import Path

# projects/rz/tools/manifest_corpus.py -> the repository root.
REPO = Path(__file__).resolve().parents[3]
REFERENCE = REPO / "projects/rz/testdata/manifest_corpus.json"
COMPILER = REPO / "projects/ritz"

sys.path.insert(0, str(COMPILER))
import manifest  # noqa: E402  (the Python reader this corpus is the oracle for)

# Directories that never hold a package: build output and the VCS store.
SKIP_DIRS = {"build", ".git"}


def manifests(repo: Path = REPO) -> list[Path]:
    """Every `ritz.toml` under `repo`, sorted, build/ and .git/ skipped."""
    found = []
    for path in repo.rglob("ritz.toml"):
        rel_parts = path.relative_to(repo).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        found.append(path)
    return sorted(found, key=lambda p: p.relative_to(repo).as_posix())


def string_list(value):
    """A STRING_OR_LIST's str-or-list value as a list, as manifest.py does."""
    return [value] if isinstance(value, str) else list(value)


def profile(config: dict, name: str) -> dict:
    """`get_build_profile` in the key spelling and order the Ritz dump uses."""
    effective = manifest.get_build_profile(config, name)
    return {
        "name": effective["name"],
        "opt-level": effective["opt_level"],
        "debug": effective["debug"],
        "lto": effective["lto"],
    }


def canonical(config: dict) -> dict:
    """The typed model as `lib/manifest_dump.ritz` renders it.

    The key order here is the Ritz `canonical_json` order: the corpus test
    compares each side's emitted text, so insertion order is part of the
    claim.
    """
    pkg = config.get("package", {})
    declared_sources = pkg.get("sources")
    pkg_sources = (["src"] if declared_sources is None
                   else string_list(declared_sources))
    build = config.get("build", {})

    libs = []
    for entry in config.get("lib", []):
        only_for = {}
        for os_name, value in entry.get("only_for", {}).items():
            only_for[os_name] = string_list(value)
        libs.append({
            "name": entry["name"],
            "sources": string_list(entry.get("sources", pkg_sources)),
            "only_for": only_for,
        })

    bins = []
    for entry in config.get("bin", []):
        name = entry["name"]
        nested = entry.get(name, {})
        flags = nested.get("flags", {})
        bins.append({
            "name": name,
            "entry": entry.get("entry"),
            "path": entry.get("path"),
            "sources": string_list(entry.get("sources", pkg_sources)),
            "declared_sources": "sources" in entry,
            "freestanding": entry.get("freestanding", False),
            "target": entry.get("target", ""),
            "target_os": entry.get("target_os", ""),
            "link_runtime": entry.get("link_runtime", False),
            "linker_script": nested.get("linker", {}).get("script"),
            "asm_files": list(nested.get("asm", {}).get("files", [])),
            "flags": {
                "code-model": flags.get("code-model", ""),
                "no-red-zone": flags.get("no-red-zone", False),
                "stack-protector": flags.get("stack-protector", False),
                "pic": flags.get("pic", False),
                "opt-level": flags.get("opt-level"),
            },
        })

    return {
        "name": pkg.get("name"),
        "version": pkg.get("version"),
        "description": pkg.get("description"),
        "sources": string_list(pkg_sources),
        "test_only": build.get("test_only", False),
        "has_bins": "bin" in config,
        "has_libs": "lib" in config,
        "build": {
            "opt-level": build.get("opt-level", 0),
            "debug": build.get("debug", True),
            "lto": build.get("lto", False),
        },
        "profiles": {
            "debug": profile(config, "debug"),
            "release": profile(config, "release"),
        },
        "libs": libs,
        "bins": bins,
    }


def reference(repo: Path = REPO) -> dict:
    """The whole reference: every manifest's repo-relative path, text and dump."""
    files = []
    for path in manifests(repo):
        rel = path.relative_to(repo).as_posix()
        text = path.read_text(encoding="utf-8")
        # manifest.load validates against the schema, so an invalid manifest
        # aborts the generator rather than freezing a wrong dump.
        config = manifest.load(path)
        files.append({"path": rel, "text": text, "dump": canonical(config)})
    return {
        "note": (
            "Generated by projects/rz/tools/manifest_corpus.py --write. "
            "Frozen set of every ritz.toml at generation time; do not edit."
        ),
        "files": files,
    }


def render(repo: Path = REPO) -> str:
    return json.dumps(reference(repo), indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true",
                       help="regenerate the checked-in reference")
    group.add_argument("--check", action="store_true",
                       help="exit 1 if the checked-in reference is stale")
    args = parser.parse_args(argv)

    fresh = render()
    if args.write:
        REFERENCE.write_text(fresh, encoding="utf-8")
        print(f"wrote {REFERENCE.relative_to(REPO)} "
              f"({len(reference()['files'])} manifests)")
        return 0
    if args.check:
        if not REFERENCE.is_file():
            print(f"missing {REFERENCE.relative_to(REPO)}", file=sys.stderr)
            return 1
        if REFERENCE.read_text(encoding="utf-8") != fresh:
            print(f"{REFERENCE.relative_to(REPO)} is stale; regenerate it "
                  f"with {Path(__file__).name} --write", file=sys.stderr)
            return 1
        return 0
    sys.stdout.write(fresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
