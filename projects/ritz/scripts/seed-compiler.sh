#!/usr/bin/env bash
# Resolve `SEED=<toolchain key>` to the published compiler binary (AGAST
# #5073).  `make -C projects/ritz ritz1-bootstrap SEED=<key>` builds the
# next compiler with *this* binary instead of ritz0, so the compile path
# runs no Python.
#
#   seed-compiler.sh <key>     print the compiler for toolchain-<key>
#   seed-compiler.sh --latest  print the most recently published one
#
# Sources, in order:
#   1. $RZ_SEED_COMPILER, an explicit compiler path (tests, a host that has
#      already unpacked one);
#   2. $RZ_TOOLCHAIN_CACHE/<key>/rz/projects/ritz/ritz1/build/ritz1, the
#      layout toolchain_gate.py unpacks into;
#   3. $RZ_TOOLCHAIN_PUBLISH_DIR/toolchain-<key>.{json,tar.gz}, verified
#      with sha256sum and unpacked with tar (no Python);
#   4. $RZ_TOOLCHAIN_TARBALL + $RZ_TOOLCHAIN_SHA256, the same pair named
#      directly;
#   5. $RZ_TOOLCHAIN_URL with {key}, fetched with curl when it is installed.
#
# $RZ_TOOLCHAIN_PIN_SHA256, set for a release seed (release-seed.sh pin,
# AGAST #5074), is the sha256 the release registry pins: an artifact or a
# cached unpack with any other sha256 is refused, whatever its descriptor
# says.
#
# Exit 3 (SETUP) when nothing published for the key, so `auto` can fall
# back to ritz0; a corrupt or mismatched artifact exits 2 and is never
# unpacked.  This script deliberately uses no Python: the seeded bootstrap's
# whole point is that no Python compiler is on the path.
set -euo pipefail

SELFHOSTED=projects/ritz/ritz1/build/ritz1
CACHE="${RZ_TOOLCHAIN_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/rz-toolchain}"

die() { echo "seed-compiler: $*" >&2; exit 2; }
missing() { echo "seed-compiler: $*" >&2; exit 3; }

is_key() { [[ "$1" =~ ^[0-9a-f]{1,64}$ ]]; }

# The compiler inside an unpacked/cached toolchain root.
compiler_in() {
    local root=$1
    if [[ -x "$root/rz/$SELFHOSTED" ]]; then
        printf '%s\n' "$root/rz/$SELFHOSTED"
    else
        return 1
    fi
}

# Unpack toolchain-<key>.tar.gz beside its descriptor, verifying the bytes.
unpack() {
    local key=$1 tarball=$2 descriptor=$3 sha name dest tmp actual
    sha=$(sed -n 's/.*"sha256"[[:space:]]*:[[:space:]]*"\([0-9a-f]\{64\}\)".*/\1/p' "$descriptor")
    name=$(sed -n 's/.*"tarball"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$descriptor")
    [[ -n "$sha" ]] || die "$descriptor: no sha256"
    [[ -z "${RZ_TOOLCHAIN_PIN_SHA256:-}" || "$sha" == "$RZ_TOOLCHAIN_PIN_SHA256" ]] \
        || die "$descriptor: sha256 $sha is not the release's pin $RZ_TOOLCHAIN_PIN_SHA256"
    [[ -n "$name" ]] || name=$(basename "$tarball")
    [[ "$(dirname "$descriptor")/$name" == "$tarball" || "$name" == "$(basename "$tarball")" ]] \
        || die "$descriptor names $name, not $(basename "$tarball")"
    actual=$(sha256sum "$tarball" | cut -d' ' -f1)
    [[ "$actual" == "$sha" ]] \
        || die "$tarball: sha256 $actual does not match the descriptor's $sha"

    dest="$CACHE/$key"
    mkdir -p "$CACHE"
    # A second gate on the host may be unpacking the same key; a lock
    # directory makes one do the work and the other wait for the marker.
    LOCK_DIR="$CACHE/.$key.lock"
    if ! mkdir "$LOCK_DIR" 2>/dev/null; then
        for _ in $(seq 1 120); do
            [[ -f "$dest/.complete" ]] && { compiler_in "$dest"; return; }
            sleep 1
        done
        die "timed out waiting for another process to unpack toolchain-$key"
    fi
    trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

    # Unpack unless this exact artifact already is: a different one under
    # the same key (one a release pin refused) is replaced.
    if [[ "$(cat "$dest/.complete" 2>/dev/null)" != "$sha" ]]; then
        mkdir -p "$CACHE"
        tmp="$CACHE/.$key.tmp.$$"
        rm -rf "$tmp"
        mkdir -p "$tmp"
        tar -xzf "$tarball" -C "$tmp" || { rm -rf "$tmp"; die "$tarball: not a readable tarball"; }
        [[ -x "$tmp/rz/$SELFHOSTED" ]] \
            || { rm -rf "$tmp"; die "$tarball: no rz/$SELFHOSTED (not a build-tree artifact)"; }
        rm -rf "$dest"
        mv "$tmp" "$dest"
        printf '%s\n' "$sha" > "$dest/.complete"
    fi
    # The tarball is content-addressed with mtime 0; make must see the seed
    # as newer than the sources it is about to compile.
    touch "$dest/rz/$SELFHOSTED"
    compiler_in "$dest"
}

resolve() {
    local key=$1

    if [[ -n "${RZ_SEED_COMPILER:-}" ]]; then
        [[ -x "$RZ_SEED_COMPILER" ]] || die "RZ_SEED_COMPILER=$RZ_SEED_COMPILER is not executable"
        printf '%s\n' "$RZ_SEED_COMPILER"
        return
    fi

    local hit
    if [[ -z "${RZ_TOOLCHAIN_PIN_SHA256:-}" \
          || "$(cat "$CACHE/$key/.complete" 2>/dev/null)" == "$RZ_TOOLCHAIN_PIN_SHA256" ]]; then
        hit=$(compiler_in "$CACHE/$key") && { printf '%s\n' "$hit"; return; }
    fi

    local publish="${RZ_TOOLCHAIN_PUBLISH_DIR:-}"
    if [[ -n "$publish" && -f "$publish/toolchain-$key.json" ]]; then
        unpack "$key" "$publish/toolchain-$key.tar.gz" "$publish/toolchain-$key.json"
        return
    fi

    if [[ -n "${RZ_TOOLCHAIN_TARBALL:-}" ]]; then
        [[ -n "${RZ_TOOLCHAIN_SHA256:-}" ]] \
            || die "RZ_TOOLCHAIN_TARBALL needs RZ_TOOLCHAIN_SHA256"
        local dir d; dir=$(mktemp -d); d="$dir/toolchain-$key.json"
        printf '{"key":"%s","sha256":"%s"}\n' "$key" "$RZ_TOOLCHAIN_SHA256" > "$d"
        unpack "$key" "$RZ_TOOLCHAIN_TARBALL" "$d"
        return
    fi

    if [[ -n "${RZ_TOOLCHAIN_URL:-}" ]]; then
        command -v curl >/dev/null || die "RZ_TOOLCHAIN_URL needs curl"
        local dir; dir=$(mktemp -d)
        curl -fsSL "${RZ_TOOLCHAIN_URL//\{key\}/$key}" -o "$dir/toolchain-$key.json" \
            || die "cannot fetch the descriptor for toolchain-$key"
        local name; name=$(sed -n 's/.*"tarball"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' \
            "$dir/toolchain-$key.json")
        [[ -n "$name" ]] || name="toolchain-$key.tar.gz"
        curl -fsSL "$(dirname "${RZ_TOOLCHAIN_URL//\{key\}/$key}")/$name" \
            -o "$dir/toolchain-$key.tar.gz" || die "cannot fetch toolchain-$key.tar.gz"
        unpack "$key" "$dir/toolchain-$key.tar.gz" "$dir/toolchain-$key.json"
        return
    fi

    missing "no published toolchain-$key (set RZ_TOOLCHAIN_PUBLISH_DIR, RZ_TOOLCHAIN_URL, RZ_TOOLCHAIN_TARBALL+RZ_TOOLCHAIN_SHA256, or RZ_SEED_COMPILER)"
}

latest_key() {
    local publish="${RZ_TOOLCHAIN_PUBLISH_DIR:-}" newest base
    if [[ -n "$publish" ]]; then
        newest=$(find "$publish" -maxdepth 1 -name 'toolchain-*.json' \
            -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -1 | cut -d' ' -f2- || true)
        if [[ -n "$newest" ]]; then
            basename "$newest" .json | sed 's/^toolchain-//'
            return
        fi
    fi
    # A cache hit is a published toolchain too; the newest extraction's
    # directory name is its key.  Skip the store's own dot directories.
    while IFS= read -r newest; do
        base=$(basename "$newest")
        if is_key "$base"; then
            printf '%s\n' "$base"
            return
        fi
    done < <(ls -1dt "$CACHE"/*/ 2>/dev/null || true)
    missing "no published toolchain (nothing in ${publish:-no publish dir} or $CACHE)"
}

case "${1:-}" in
    --latest)
        key=$(latest_key)
        resolve "$key"
        ;;
    --latest-key)
        latest_key
        ;;
    "")
        echo "usage: seed-compiler.sh <toolchain key> | --latest" >&2
        exit 2
        ;;
    *)
        is_key "$1" || die "toolchain key $1 is not 1-64 lowercase hex characters"
        resolve "$1"
        ;;
esac
