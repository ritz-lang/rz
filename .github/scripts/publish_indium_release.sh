#!/usr/bin/env bash
# Publish an Indium release build as the draft GitHub release of its tag.
#
#   publish_indium_release.sh check <dist> <accepted>
#   publish_indium_release.sh publish <tag> <dist> <accepted>
#
# <dist> is the indium-<ver>/ that `make -C projects/indium release` or
# `builder-release` made from the checkout this runs in.  <accepted> is the
# SHA256SUMS of the build that was booted: the indium-acceptance job's own for
# the full image, which also shows the build to reproduce, and a copy taken
# after its boot for the builder image.  The two must be the same bytes, so
# what is published is what was accepted.
#
# The builder image's release is a pre-release, so `latest` never names it,
# and its body is the INSTALL.md it ships; the full image's is its release
# notes.
#
# `check` runs every check that needs no tag, prints what a release would
# hold, and never calls `gh`.  `publish` also holds <tag> to the manifest's
# version and commit, then makes the draft, or replaces the assets and body
# of the draft an earlier run left.  A release that is no longer a draft is
# never touched.  `gh` reads GH_TOKEN.
#
# The compiler pairing is a warning, not a refusal: the registry line of the
# ritz1-v* release cut from this commit lands on main after its tag, so it
# is read from origin/main and may not be there yet.
#
# Exit: 0 done; 1 `gh` failed; 2 bad usage or a refused release.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RELEASE_SEED="$HERE/../../projects/ritz/scripts/release-seed.sh"
SEEDS=projects/ritz/release/seeds
NOTES_DIR=projects/indium/release-notes
# GitHub refuses a release asset of 2 GiB or more.
ASSET_LIMIT=$((2 * 1024 * 1024 * 1024))

usage() {
    echo "usage: publish_indium_release.sh check <dist> <accepted> | publish <tag> <dist> <accepted>" >&2
    exit 2
}
die() { echo "publish_indium_release: $*" >&2; exit 2; }
warn() { echo "::warning::publish_indium_release: $*"; }

case "${1:-}" in
    check) [[ $# -eq 3 ]] || usage; tag="" ;;
    publish) [[ $# -eq 4 && -n "$2" ]] || usage; tag=$2; shift ;;
    *) usage ;;
esac
dist=${2%/}
accepted=$3
root=$(git rev-parse --show-toplevel)

[[ -f "$dist/manifest.json" && -f "$dist/SHA256SUMS" ]] \
    || die "$dist is not a release build: no manifest.json and SHA256SUMS"
[[ -f "$accepted" ]] || die "$accepted: missing: no accepted build to compare with"

# "-" stands for null: `read` drops an empty field.
fields=$(python3 -c '
import json, sys
m = json.load(open(sys.argv[1]))
print(m["version"], m["commit"], m["arch"], m["image"], m["toolchain_key"], m["ritz1_release"] or "-")
' "$dist/manifest.json") || die "$dist/manifest.json does not read"
read -r version commit arch image key ritz1 <<< "$fields"

assets=("indium-$version-$arch.img.zst" indium-run INSTALL.md)
[[ "$image" != builder ]] || assets+=(indium-builder)
assets+=(manifest.json SHA256SUMS)
for name in "${assets[@]}"; do
    [[ -f "$dist/$name" ]] || die "$dist has no $name"
    [[ "$name" == SHA256SUMS ]] || awk -v n="$name" '$2 == n { f = 1 } END { exit !f }' "$dist/SHA256SUMS" \
        || die "SHA256SUMS does not list $name"
    size=$(stat -c %s "$dist/$name")
    ((size < ASSET_LIMIT)) || die "$name is $size bytes; a GitHub release asset must be under $ASSET_LIMIT"
done

(cd "$dist" && sha256sum --quiet -c SHA256SUMS) || die "$dist does not match its own SHA256SUMS"
if ! diff -u "$accepted" "$dist/SHA256SUMS"; then
    die "this build is not the accepted one: their SHA256SUMS differ (above)"
fi
head=$(git rev-parse HEAD)
[[ "$commit" == "$head" ]] || die "the manifest names commit $commit, not the checkout's $head"

if [[ "$image" == builder ]]; then
    echo "a builder image, toolchain key $key"
elif [[ "$ritz1" == - ]]; then
    warn "no ritz1-v* tag on $commit: no compiler release is paired with this image"
else
    registry=$(mktemp)
    trap 'rm -f "$registry"' EXIT
    git show "origin/main:$SEEDS" > "$registry" 2>/dev/null || cat "$root/$SEEDS" > "$registry"
    if pin=$(RZ_RELEASE_SEEDS="$registry" bash "$RELEASE_SEED" pin "$ritz1"); then
        read -r pin_key _ pin_commit <<< "$pin"
        if [[ "$pin_key" == "$key" && "$pin_commit" == "$commit" ]]; then
            echo "paired with $ritz1, toolchain key $key"
        else
            warn "$ritz1 is registered with toolchain key $pin_key at $pin_commit, but this image has $key at $commit"
        fi
    else
        warn "$ritz1 is not in main's $SEEDS yet; record it (projects/ritz/docs/RELEASE.md) with toolchain key $key"
    fi
fi

if [[ "$image" == builder ]]; then
    notes="$dist/INSTALL.md"
    about=(--prerelease --title "Indium builder image $version")
else
    # A development build has the notes of the release it leads to, or none yet.
    notes="$root/$NOTES_DIR/v${version%-dev+*}.md"
    about=(--title "Indium $version")
fi
about+=(--notes-file "$notes")
echo "Indium $version, commit $commit:"
(cd "$dist" && stat -c '  %n (%s bytes)' "${assets[@]}")
if [[ -z "$tag" ]]; then
    [[ -s "$notes" ]] || warn "no release notes at $notes yet"
    echo "checked; nothing published"
    exit 0
fi

[[ "$tag" == "indium-v$version" ]] || die "tag $tag is not the manifest's version, indium-v$version"
tagged=$(git rev-parse --verify --quiet "refs/tags/$tag^{commit}") || die "no tag $tag in this checkout"
[[ "$tagged" == "$commit" ]] || die "$tag is on $tagged, not the built commit $commit"
[[ -s "$notes" ]] || die "no release notes: $notes"

# Listed, not viewed: `gh release view` fails alike for no release and for no
# answer, and a second `create` would make a second draft.
releases=$(gh release list --limit 1000 --json tagName,isDraft \
    --jq '.[] | "\(.tagName) \(.isDraft)"') || { echo "publish_indium_release: gh release list failed" >&2; exit 1; }
existing=$(awk -v t="$tag" '$1 == t { print $2 }' <<< "$releases")
files=("${assets[@]/#/$dist/}")
case "$existing" in
    "")
        gh release create "$tag" "${files[@]}" --draft --verify-tag "${about[@]}" || exit 1
        ;;
    true)
        gh release upload "$tag" "${files[@]}" --clobber || exit 1
        gh release edit "$tag" --draft "${about[@]}" || exit 1
        ;;
    false) die "$tag is already published; a published release is never replaced (projects/indium/docs/RELEASE.md)" ;;
    *) die "GitHub has several releases for $tag; delete the extra drafts" ;;
esac
echo "draft release $tag is ready to sign and publish"
