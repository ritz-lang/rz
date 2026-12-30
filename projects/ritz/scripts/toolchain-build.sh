#!/usr/bin/env bash
# Build ritz1_bootstrap + ritz1, or fetch published compiler bytes and skip
# the build.
#
# main.yml's bootstrap job runs this in place of `make ritz1-bootstrap`; a
# room gate asks toolchain_gate.plan the same question (run-gate.sh).  Two
# decisions, in this order:
#
#   1. Is this commit's ritz0-seeded build published?  Then its compiled
#      bytes are seeded into the checkout and no bootstrap runs.
#   2. Otherwise build it, seeded by the tree's release when its default
#      seed is one (a release branch: no fallback, a release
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

# 1. The ritz0-seeded artifact, the cache-hit path.
KEY="$(python3 projects/ritz/tools/builder_src_key.py --toolchain HEAD)"
PLAN="$(plan_for "$KEY")"
if [[ "$PLAN" == bootstrap=0* ]]; then
    seed_published "$KEY"
    exit 0
fi

# 2. Build.  The seed is $RZ_TOOLCHAIN_SEED, else the tree's default: a
# release, a key, ritz0, or `auto`, the newest published toolchain on this
# host.  With none published, $RZ_TOOLCHAIN_SEED_BASE (a gate's base) seeds
# from that commit's ritz1 (base-seed.sh), the compiler CI seeds from once it
# lands; without it, ritz0.  MAKE_SEED is what `make` is given: a release by
# name, so the Makefile applies its pinned sha256.
WANT_SEED="${RZ_TOOLCHAIN_SEED:-$(bash projects/ritz/scripts/release-seed.sh default)}"
if bash projects/ritz/scripts/release-seed.sh is-release "$WANT_SEED"; then
    SEED="$(bash projects/ritz/scripts/release-seed.sh resolve "$WANT_SEED")"
    MAKE_SEED="$WANT_SEED"
elif [[ "$WANT_SEED" == auto ]]; then
    SEED="$(bash projects/ritz/scripts/seed-compiler.sh --latest-key 2>/dev/null)" || SEED=""
    if [[ -z "$SEED" && -n "${RZ_TOOLCHAIN_SEED_BASE:-}" ]]; then
        BASE_SEED="$(bash projects/ritz/scripts/base-seed.sh "$RZ_TOOLCHAIN_SEED_BASE")"
        read -r SEED RZ_SEED_COMPILER <<< "$BASE_SEED"
        export RZ_SEED_COMPILER
    fi
    MAKE_SEED="$SEED"
else
    SEED="$WANT_SEED"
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
    # A job handed this build resolves no seed by its key (a base seed
    # nowhere, a published one only where it was restored): pin it to the
    # build, so those jobs, and rz rebuilding a copy of it, compile with
    # it and not ritz0 (ritz1/Makefile, SEED_PIN_DIR).
    make -s -C projects/ritz/ritz1 pin-seed SEED="$MAKE_SEED"
    # A gate's build is the base seed of the train that lands it.  The key
    # names HEAD's committed sources, so a tree with edits keeps nothing.
    if [[ -n "${BASE_SEED:-}" ]]; then
        if [[ -z "$(git status --porcelain)" ]]; then
            bash projects/ritz/scripts/base-seed.sh --keep HEAD projects/ritz/ritz1/build/ritz1
        else
            echo "base-seed: the tree has edits; HEAD's ritz1 is not kept" >&2
        fi
    fi
else
    echo "=== Building ritz1_bootstrap + ritz1 (toolchain-$KEY, seed ritz0) ==="
    make -C projects/ritz ritz1-bootstrap SEED=ritz0
fi
