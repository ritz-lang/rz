#!/usr/bin/env bash
# Attach a release's toolchain tarball to its GitHub release (AGAST #5074).
#
#   publish_release_seed.sh <tag> <key> <dir>
#
# <dir> holds toolchain-<key>.{json,tar.gz}, restored from the Actions cache
# a push to main published.  The cache evicts what nobody reads; a release
# asset does not, so a seed stays fetchable for as long as the next release
# needs it.  The descriptor must name <key>, record the fixed-point check,
# and hash its tarball, or nothing is uploaded.  `gh` reads GH_TOKEN.
set -euo pipefail

tag=${1:?usage: publish_release_seed.sh <tag> <key> <dir>}
key=${2:?usage: publish_release_seed.sh <tag> <key> <dir>}
dir=${3:?usage: publish_release_seed.sh <tag> <key> <dir>}
descriptor="$dir/toolchain-$key.json"
tarball="$dir/toolchain-$key.tar.gz"

die() { echo "publish_release_seed: $*" >&2; exit 2; }

[[ -f "$descriptor" && -f "$tarball" ]] || die "no toolchain-$key.{json,tar.gz} in $dir"
field() { sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\{0,1\}\([^\",}]*\).*/\1/p" "$descriptor"; }
[[ "$(field key)" == "$key" ]] || die "$descriptor names key $(field key), not $key"
[[ "$(field fixed_point)" == true ]] || die "$descriptor records no fixed-point check"
sha=$(field sha256)
actual=$(sha256sum "$tarball" | cut -d' ' -f1)
[[ "$actual" == "$sha" ]] || die "$tarball: sha256 $actual is not the descriptor's $sha"

echo "release $tag: toolchain-$key sha256 $sha"
gh release create "$tag" "$descriptor" "$tarball" --verify-tag \
    --title "$tag" --notes "Compiler release $tag: toolchain-$key, sha256 $sha.
Seed the next release with SEED=$tag (projects/ritz/docs/RELEASE.md)."
