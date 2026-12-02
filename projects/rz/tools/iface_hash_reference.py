#!/usr/bin/env python3
"""Reference interface hashes for rz's store lookup (AGAST #5282).

The native rz cannot walk a parsed module the way ritz0's
``module_interface.interface_hash`` does, so it reads the digest that a front
end recorded in the shared store, beside the module's interface text. This
tool runs rz0's own ``module_interface`` over one real module closure, which
records those digests in ``$RITZ_CACHE_DIR``, and prints both them and the key
rz0's default (interface-mode) build derives from them.

``test/test_iface_hash.ritz`` runs this with a private store, obtains every
digest natively from that store, and compares the digests and the final key.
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

import build_pipeline  # noqa: E402
import cas            # noqa: E402
import cache          # noqa: E402
import module_interface  # noqa: E402
import producers      # noqa: E402

COMPILER = "ritz1_bootstrap"
# A module with a real import closure (src.cli, src.args and their imports).
SOURCE = "projects/rz/src/main.ritz"


def relative(path: Path) -> str:
    return Path(path).resolve().relative_to(ROOT).as_posix()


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


def main() -> int:
    source = ROOT / SOURCE
    closure = build_pipeline.cas_closure(source, ROOT / "projects" / "ritz")
    files = [source, *(Path(p) for p in closure)]
    # interface_hash records the language-neutral digest beside the text.
    hashes = {relative(p): module_interface.interface_hash(str(p)) for p in files}
    flags = key_flags()
    flags["deps"] = module_interface.SCHEMA
    compiler_fp = cache.compute_codegen_hash(ROOT / "projects" / "ritz", COMPILER)
    target = cas.target_id()
    material = cas.module_key_material(
        compiler_fp=compiler_fp, source=source, closure=closure, flags=flags,
        target=target, repo_root=ROOT,
        dep_digest=lambda p: module_interface.interface_hash(str(p)))
    doc = {
        "compiler": COMPILER,
        "compiler_fp": compiler_fp,
        "target": target,
        "deps_schema": module_interface.SCHEMA,
        "text_schema": module_interface.TEXT_SCHEMA,
        "source": relative(source),
        "imports": [relative(p) for p in closure],
        "files": [
            {"path": relative(p), "digest": hashes[relative(p)],
             "text_key": module_interface.text_key(Path(p).read_bytes())}
            for p in files
        ],
        "material": json.dumps(material, sort_keys=True, separators=(",", ":")),
        "key": cas.material_digest(material),
    }
    json.dump(doc, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
