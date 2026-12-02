#!/usr/bin/env bash
# Build ritz1_bootstrap + ritz1, or fetch published compiler bytes and skip
# the build (AGAST #5072, #5073).
#
# main.yml's bootstrap job runs this in place of `make ritz1-bootstrap`; a
# room gate asks toolchain_gate.plan the same question (run-gate.sh).  Two
# decisions, in this order:
#
#   1. Is this commit's ritz0-seeded build published?  Then its compiled
#      bytes are seeded into the checkout and no bootstrap runs (#5072).
#   2. Otherwise build it, seeded by the tree's release when its default
#      seed is one (a release branch, AGAST #5074: no fallback, a release
#      tree never builds from anything else), else by the newest published
#      toolchain whose bytes this host can resolve (`SEED=<key>`) -- the
#      seed chain.  With nothing published, fall back to ritz0, which a
#      bare checkout always has.
#
# The build's *actual* key is the seeded one, so the key asked of the plan
# in step 2 is computed with `--seed`; a seeded build runs no Python
# compiler.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

plan_for() {
    python3 projects/ritz/tools/toolchain_gate.py plan HEAD --key "$1" 2>/dev/null || true
}

seed_published() {
    python3 projects/ritz/tools/toolchain_gate.py seed HEAD --key "$1" --checkout "$ROOT"
    echo "=== Seeded toolchain-$1; no bootstrap ==="
}

# 1. The ritz0-seeded artifact, the #5072 cache-hit path.
KEY="$(python3 projects/ritz/tools/builder_src_key.py --toolchain HEAD)"
PLAN="$(plan_for "$KEY")"
if [[ "$PLAN" == bootstrap=0* ]]; then
    seed_published "$KEY"
    exit 0
fi

# 2. Build.  The seed is the tree's release, else the newest published
# toolchain on this host.  MAKE_SEED is what `make` is given: a release by
# name, so the Makefile applies its pinned sha256.
DEFAULT_SEED="$(bash projects/ritz/scripts/release-seed.sh default)"
if bash projects/ritz/scripts/release-seed.sh is-release "$DEFAULT_SEED"; then
    SEED="$(bash projects/ritz/scripts/release-seed.sh resolve "$DEFAULT_SEED")"
    MAKE_SEED="$DEFAULT_SEED"
else
    SEED="$(bash projects/ritz/scripts/seed-compiler.sh --latest-key 2>/dev/null)" || SEED=""
    MAKE_SEED="$SEED"
fi
if [[ -n "$SEED" && "$SEED" != ritz0 ]]; then
    KEY="$(python3 projects/ritz/tools/builder_src_key.py --toolchain --seed "$SEED" HEAD)"
    PLAN="$(plan_for "$KEY")"
    if [[ "$PLAN" == bootstrap=0* ]]; then
        seed_published "$KEY"
        exit 0
    fi
    echo "=== Building ritz1_bootstrap + ritz1 (toolchain-$KEY, seed $MAKE_SEED) ==="
    make -C projects/ritz ritz1-bootstrap SEED="$MAKE_SEED"
else
    echo "=== Building ritz1_bootstrap + ritz1 (toolchain-$KEY, seed ritz0) ==="
    make -C projects/ritz ritz1-bootstrap
fi
