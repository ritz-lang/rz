#!/usr/bin/env python3
"""Reference keys for projects/rz's cache parity test (AGAST #5107).

For every workspace project it picks a few Ritz source files and computes,
with rz0's own `cas.py`, the module's canonical key material and store key.
`test/test_cache_key.ritz` recomputes each with `lib.cache` and compares byte
for byte, so a drift in the key derivation is a test failure rather than a
cold cache.

The closure of these entries is the module itself (the key material's shape,
flags, identity and source digest are what is compared); one extra entry has
three imports, so the sorted `imports` array is exercised too.

Run from anywhere; paths in the output are relative to the repository root.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "projects" / "ritz"))
sys.path.insert(0, str(ROOT / "projects" / "ritz" / "ritz0"))

import cas          # noqa: E402
import cache        # noqa: E402
import module_interface  # noqa: E402
import producers    # noqa: E402
import build_pipeline  # noqa: E402

COMPILER = "ritz1_bootstrap"
MAX_PER_PROJECT = 3
SKIP_PARTS = {"build", ".git", "testdata", "tmp", "node_modules", "__pycache__"}
# The entry with several imports: the sorted `imports` array in one key.
MULTI = [
    "projects/rz/src/main.ritz",
    "projects/rz/src/cli.ritz",
    "projects/rz/src/args.ritz",
]


def relative(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def verify_ir_enabled() -> bool:
    return os.environ.get("RITZ_VERIFY_IR", "") in ("1", "true", "yes", "on")


def key_flags() -> dict:
    object_flags = list(build_pipeline.OBJ_CLANG_FLAGS)
    return {
        "compiler": COMPILER,
        "emit": "no-runtime",
        "obj": object_flags,
        "verify_ir": verify_ir_enabled(),
        "producer": producers.obj_identity(object_flags),
    }


def entry(source: Path, closure: list[Path], compiler_fp: str, target: str,
          flags: dict) -> dict:
    material = cas.module_key_material(
        compiler_fp=compiler_fp, source=source, closure=closure, flags=flags,
        target=target)
    return {
        "source": relative(source),
        "closure": [relative(p) for p in closure],
        "material": json.dumps(material, sort_keys=True, separators=(",", ":")),
        "key": cas.material_digest(material),
    }


def interface_entry(source: Path, closure: list[Path], compiler_fp: str,
                    target: str, flags: dict) -> dict:
    """The same key with imports digested by interface (the build's default).

    The Ritz side cannot compute these digests without the ritz0 front end;
    this entry proves the key *assembly* is identical once it has them, which
    is what a pipeline passing interface hashes keys by.
    """
    iface_flags = dict(flags)
    iface_flags["deps"] = module_interface.SCHEMA
    digests = {relative(p): module_interface.interface_hash(str(p))
               for p in closure}
    material = cas.module_key_material(
        compiler_fp=compiler_fp, source=source, closure=closure,
        flags=iface_flags, target=target,
        dep_digest=lambda p: module_interface.interface_hash(str(p)))
    return {
        "source": relative(source),
        "closure": [{"path": relative(p), "digest": digests[relative(p)]}
                    for p in closure],
        "deps": module_interface.SCHEMA,
        "material": json.dumps(material, sort_keys=True, separators=(",", ":")),
        "key": cas.material_digest(material),
    }


def project_sources() -> list[Path]:
    """The first few Ritz sources of every workspace project, sorted."""
    found: list[Path] = []
    for toml in sorted((ROOT / "projects").rglob("ritz.toml")):
        if SKIP_PARTS & set(toml.parts):
            continue
        pkg = toml.parent
        sources: list[Path] = []
        for sub in ("src", "lib"):
            base = pkg / sub
            if base.is_dir():
                sources.extend(sorted(base.rglob("*.ritz")))
        found.extend(sources[:MAX_PER_PROJECT])
    return found


def main() -> int:
    compiler_fp = cache.compute_codegen_hash(ROOT / "projects" / "ritz", COMPILER)
    target = cas.target_id()
    flags = key_flags()
    entries = [entry(src, [src], compiler_fp, target, flags)
               for src in project_sources()]
    multi = [ROOT / p for p in MULTI]
    if all(p.is_file() for p in multi):
        entries.append(entry(multi[0], multi, compiler_fp, target, flags))
    doc = {
        "compiler": COMPILER,
        "compiler_fp": compiler_fp,
        "target": target,
        "entries": entries,
        "interface_entries": (
            [interface_entry(multi[0], multi, compiler_fp, target, flags)]
            if all(p.is_file() for p in multi) else []),
    }
    json.dump(doc, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
