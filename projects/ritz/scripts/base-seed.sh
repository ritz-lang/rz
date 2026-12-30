#!/usr/bin/env bash
# Build <commit>'s ritz1 with ritz0 and print "<key> <compiler>", the seed a
# host with no published toolchain uses in place of the one CI would publish
# for that commit.
#
#   base-seed.sh <commit>
#   base-seed.sh --keep <commit> <ritz1>
#
# CI seeds every bootstrap from the newest published ritz1 (TOOLCHAIN.md,
# "Seeding the bootstrap"), so ritz1's sources must stay compilable by the
# ritz1 before them.  A gate seeded by ritz0 cannot see that rule broken;
# seeded by its base's ritz1 it can.
#
# <key> is <commit>'s ritz0-seeded toolchain key.  The compiler is cached in
# $RZ_BASE_SEED_CACHE/<key>/ritz1 (default ~/.cache/rz-base-seed), apart from
# the published toolchains, so `seed-compiler.sh --latest` and a cache-hit
# plan never take it for a published one.  Concurrent builds of one key wait
# on the first.  A base that does not build is an error, never a fallback.
#
# `--keep` files a ritz1 a gate built of <commit> (seeded by its base's, as
# CI seeds) as <commit>'s base seed, so the next train, whose base it
# becomes, need not build one: a ritz1 of one source is one compiler
# whichever seed built it (the fixed point; seed-cross-check.sh).  A seed
# already kept stays.
set -euo pipefail

KEEP=""
if [[ "${1:-}" == --keep ]]; then
    KEEP="${3:?usage: base-seed.sh --keep <commit> <ritz1>}"
    shift
fi
BASE="${1:?usage: base-seed.sh <commit>}"
ROOT="$(git rev-parse --show-toplevel)"
CACHE="${RZ_BASE_SEED_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/rz-base-seed}"
BUILD_WAIT_SECONDS=1800

COMMIT="$(git -C "$ROOT" rev-parse --verify --quiet "$BASE^{commit}")" \
    || { echo "base-seed: $BASE is not a commit" >&2; exit 2; }
KEY="$(cd "$ROOT" && python3 projects/ritz/tools/builder_src_key.py --toolchain "$COMMIT")"
DEST="$CACHE/$KEY"
COMPILER="$DEST/ritz1"

found() { printf '%s %s\n' "$KEY" "$COMPILER"; exit 0; }

if [[ -n "$KEEP" ]]; then
    if [[ -x "$COMPILER" ]]; then
        echo "base-seed: $KEY is already kept" >&2
        exit 0
    fi
    [[ -x "$KEEP" ]] || { echo "base-seed: $KEEP is not a compiler" >&2; exit 2; }
    mkdir -p "$DEST"
    cp "$KEEP" "$COMPILER.tmp.$$"
    mv -n "$COMPILER.tmp.$$" "$COMPILER" || true
    rm -f "$COMPILER.tmp.$$"
    echo "base-seed: kept ${COMMIT:0:12}'s ritz1 as $KEY" >&2
    exit 0
fi

[[ -x "$COMPILER" ]] && found

mkdir -p "$CACHE"
LOCK="$CACHE/.$KEY.lock"
until mkdir "$LOCK" 2>/dev/null; do
    owner="$(cat "$LOCK/pid" 2>/dev/null || true)"
    if [[ -n "$owner" ]] && ! kill -0 "$owner" 2>/dev/null; then
        mv "$LOCK" "$LOCK.stale.$$" && rm -rf "$LOCK.stale.$$"
        continue
    fi
    (( SECONDS < BUILD_WAIT_SECONDS )) \
        || { echo "base-seed: timed out waiting for another build of $KEY" >&2; exit 2; }
    sleep 2
    [[ -x "$COMPILER" ]] && found
done
echo $$ > "$LOCK/pid"

WT="$(mktemp -d "${TMPDIR:-/tmp}/rz-base-seed.XXXXXX")"
cleanup() {
    git -C "$ROOT" worktree remove --force "$WT/rz" 2>/dev/null || true
    rm -rf "$WT" "$LOCK"
}
trap cleanup EXIT

[[ -x "$COMPILER" ]] && found
echo "=== Building the base seed: ritz1 of ${COMMIT:0:12} (key $KEY) with ritz0 ===" >&2
git -C "$ROOT" worktree add -q --detach "$WT/rz" "$COMMIT"
# Labelled: ci_local counts the toolchain job's ritz1 links, and this one is
# not the gate's.
make -C "$WT/rz/projects/ritz" ritz1-bootstrap SEED=ritz0 2>&1 | sed -u 's/^/[base seed] /' >&2
mkdir -p "$DEST"
cp "$WT/rz/projects/ritz/ritz1/build/ritz1" "$COMPILER.tmp"
mv "$COMPILER.tmp" "$COMPILER"
found
