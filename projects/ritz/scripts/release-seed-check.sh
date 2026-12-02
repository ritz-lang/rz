#!/usr/bin/env bash
# The release tier's seeded build (AGAST #5074): a tree whose default seed is
# a release (a v1.1 branch seeded by `ritz1-v1`) must bootstrap from that
# release alone.  `RITZ0=false` makes any recipe that reaches for the Python
# compiler fail the build, so a green run shows no Python compiler was used.
#
# The build runs in a fresh copy of the committed tree, so the bootstrap's
# own stage-2 == stage-3 check runs on `build/` as it always does, and the
# gate's `build/` is left alone.  A tree that defaults to `auto` or `ritz0`
# (main) has no release to prove and SKIPs.  Run from the workspace root.
set -euo pipefail

SCRIPTS=projects/ritz/scripts
default=$(bash "$SCRIPTS/release-seed.sh" default)

if ! bash "$SCRIPTS/release-seed.sh" is-release "$default"; then
    echo "SKIP: this tree's default seed is '$default', not a release"
    exit 0
fi

read -r key sha _ < <(bash "$SCRIPTS/release-seed.sh" pin "$default")
echo "release seed $default = toolchain-$key (sha256 $sha)"

tree=$(mktemp -d)
trap 'rm -rf "$tree"' EXIT
git archive HEAD | tar -x -C "$tree"

# The registry's sha256 is the trust anchor, not a mirror's descriptor: the
# seed is unpacked only if its bytes hash to the pin.  RZ_RELEASE_TARBALL
# names a local copy; otherwise the release's own asset is fetched.
tarball="${RZ_RELEASE_TARBALL:-}"
if [[ -z "$tarball" ]]; then
    command -v curl >/dev/null || { echo "release-seed-check: needs curl or RZ_RELEASE_TARBALL" >&2; exit 2; }
    url=$(bash "$SCRIPTS/release-seed.sh" url "$default")
    tarball="$tree/toolchain-$key.tar.gz"
    curl -fsSL "$(dirname "$url")/toolchain-$key.tar.gz" -o "$tarball"
fi

# A fresh cache, so an earlier unpack the pin never checked is not reused.
unset RZ_TOOLCHAIN_PUBLISH_DIR RZ_TOOLCHAIN_URL RZ_SEED_COMPILER
RZ_TOOLCHAIN_CACHE="$tree/.rz-toolchain"
export RZ_TOOLCHAIN_CACHE
export RZ_TOOLCHAIN_TARBALL="$tarball" RZ_TOOLCHAIN_SHA256="$sha"
make -C "$tree/projects/ritz" ritz1-bootstrap SEED="$key" RITZ0=false
