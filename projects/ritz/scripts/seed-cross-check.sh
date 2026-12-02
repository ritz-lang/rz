#!/usr/bin/env bash
# The release tier's seed cross-check (AGAST #5073).
#
# Until Ritz deliberately diverges from ritz0, the two ways to build the
# compiler must agree: the historical ritz0-seeded bootstrap and a
# key-seeded one (`SEED=<toolchain key>`).  This builds both into their own
# build directories and requires that the ritz1 they produce is one
# compiler: identical bytes, or -- if linking differs benignly -- identical
# IR on a corpus.
#
#   SEED=<toolchain key> bash projects/ritz/scripts/seed-cross-check.sh
#
# With no SEED (and none resolvable as the latest published toolchain) it
# prints SKIP and exits 0: a tag on a repository whose seed chain has not
# started yet cannot cross-check a seed that does not exist.  The release
# notes must say which it was.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
RITZ1_DIR=projects/ritz/ritz1
RITZ0_BUILD=build-cross-ritz0
SEED_BUILD=build-cross-seed

SEED_KEY="${SEED:-${RZ_TOOLCHAIN_SEED:-}}"
if [[ -z "$SEED_KEY" || "$SEED_KEY" == auto ]]; then
    SEED_KEY="$(bash projects/ritz/scripts/seed-compiler.sh --latest-key 2>/dev/null || true)"
fi
if [[ -z "$SEED_KEY" ]]; then
    echo "SKIP seed cross-check: no published toolchain seed (set SEED=<toolchain key>)"
    exit 0
fi
if [[ "$SEED_KEY" == ritz0 ]]; then
    echo "SKIP seed cross-check: SEED=ritz0 is the bootstrap itself, nothing to compare"
    exit 0
fi

echo "=== Cross-check: ritz0-seeded vs seed $SEED_KEY ==="
work=""
cleanup() {
    [[ -n "$work" ]] && rm -rf "$work"
    rm -rf "${RITZ1_DIR:?}/${RITZ0_BUILD:?}" "${RITZ1_DIR:?}/${SEED_BUILD:?}"
    :
}
trap cleanup EXIT
rm -rf "${RITZ1_DIR:?}/${RITZ0_BUILD:?}" "${RITZ1_DIR:?}/${SEED_BUILD:?}"
make -C projects/ritz ritz1-bootstrap SEED=ritz0 BUILD_DIR="$RITZ0_BUILD"
make -C projects/ritz ritz1-bootstrap SEED="$SEED_KEY" BUILD_DIR="$SEED_BUILD"

ritz0_cc="$RITZ1_DIR/$RITZ0_BUILD/ritz1"
seed_cc="$RITZ1_DIR/$SEED_BUILD/ritz1"
for cc in "$ritz0_cc" "$seed_cc"; do
    [[ -x "$cc" ]] || { echo "seed cross-check: $cc missing" >&2; exit 2; }
done

if cmp -s "$ritz0_cc" "$seed_cc"; then
    echo "✓ ritz0-seeded and seed-$SEED_KEY-seeded bootstraps produce the same compiler bytes"
    exit 0
fi

# Not byte-identical (a different link order can do that); the compilers
# must still behave the same.  Compile a corpus with each and compare the
# IR and the exit status.  `work` is cleaned by the EXIT trap above.
export RITZ_PATH="$ROOT/projects/ritz"
work="$(mktemp -d)"
shopt -s nullglob
corpus=(projects/ritz/ritz1/test/*.ritz examples/tier1_basics/*.ritz)
[[ ${#corpus[@]} -gt 0 ]] || { echo "seed cross-check: empty corpus" >&2; exit 2; }

fail=0
for src in "${corpus[@]}"; do
    ra=0; rb=0
    "$ritz0_cc" "$src" -o "$work/a.ll" 2>"$work/a.err" || ra=$?
    "$seed_cc" "$src" -o "$work/b.ll" 2>"$work/b.err" || rb=$?
    if [[ $ra -ne $rb ]]; then
        echo "✗ $src: exit $ra (ritz0-seeded) vs $rb (seed-seeded)" >&2
        fail=1
    elif [[ $ra -eq 0 ]] && ! cmp -s "$work/a.ll" "$work/b.ll"; then
        echo "✗ $src: emitted IR differs" >&2
        fail=1
    fi
done
if [[ $fail -ne 0 ]]; then
    echo "✗ the ritz0-seeded and seed-$SEED_KEY-seeded compilers disagree" >&2
    exit 1
fi
echo "✓ ritz0-seeded and seed-$SEED_KEY-seeded compilers agree on ${#corpus[@]} programs"
