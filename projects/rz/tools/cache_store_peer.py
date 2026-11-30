#!/usr/bin/env python3
"""The Python half of the cache store's cross-implementation test.

`test/test_cache_store.ritz` drives this through `python3` so the store that
`lib.cache` writes and reads is the same on-disk store rz0's `cas.py` uses.

    cache_store_peer.py put <root> <key> <ext> <file>   # cas.ArtifactStore.put
    cache_store_peer.py get <root> <key> <ext>          # stored bytes on stdout

`get` exits 1 when the key is absent, so a miss is distinct from empty bytes.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "projects" / "ritz"))

import cas  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd = argv[1]
    store = cas.ArtifactStore(Path(argv[2]))
    if cmd == "put" and len(argv) == 6:
        store.put(argv[3], argv[4], Path(argv[5]))
        return 0
    if cmd == "get" and len(argv) == 5:
        stored = store.get(argv[3], argv[4])
        if stored is None:
            return 1
        sys.stdout.buffer.write(stored.read_bytes())
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
