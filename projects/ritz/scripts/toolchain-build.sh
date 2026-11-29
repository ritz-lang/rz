#!/usr/bin/env bash
# Build ritz1_bootstrap + ritz1_selfhosted, or seed a published toolchain-<key> and
# skip the build (AGAST #5072).
#
# main.yml's bootstrap job runs this in place of `make ritz1-bootstrap`; a
# room gate asks toolchain_gate.plan the same question (run-gate.sh).  The
# decision is the toolchain key's: if a build for it is published and can be
# resolved (a restored cache, RZ_TOOLCHAIN_PUBLISH_DIR, RZ_TOOLCHAIN_URL ...)
# its compiled bytes are seeded into the checkout and the bootstrap is
# redundant; otherwise the compiler is built as before, and a trusted run
# publishes the result for the commits that follow.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

KEY="$(python3 projects/ritz/tools/builder_src_key.py --toolchain HEAD)"
PLAN="$(python3 projects/ritz/tools/toolchain_gate.py plan HEAD 2>/dev/null)" || PLAN=""

case "$PLAN" in
    bootstrap=0*)
        python3 projects/ritz/tools/toolchain_gate.py seed HEAD \
            --key "$KEY" --checkout "$ROOT"
        echo "=== Seeded toolchain-$KEY; no bootstrap ==="
        ;;
    *)
        echo "=== Building ritz1_bootstrap + ritz1_selfhosted (toolchain-$KEY) ==="
        make -C projects/ritz ritz1-bootstrap
        ;;
esac
