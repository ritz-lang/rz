#!/usr/bin/env bash
# Resolve a release name in `SEED` to the toolchain it froze (AGAST #5074).
#
#   release-seed.sh default            the tree's default SEED
#   release-seed.sh resolve [<seed>]   <seed> (or the default) as a SEED the
#                                      bootstrap takes: `ritz0`, `auto` and a
#                                      toolchain key pass through; a release
#                                      name becomes its toolchain key
#   release-seed.sh pin <name>         "<toolchain key> <sha256> <commit>"
#   release-seed.sh url <name>         RZ_TOOLCHAIN_URL for the release's assets
#   release-seed.sh is-release <seed>  exit 0 if <seed> names a release
#   release-seed.sh list               the release names, oldest first
#   release-seed.sh check              validate the registry
#
# The registry is projects/ritz/release/seeds, or $RZ_RELEASE_SEEDS.  Exit 2
# on a malformed seed or registry, 3 when a name has no release.  No Python:
# `make ritz1-bootstrap SEED=ritz1-v1` must run without it.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REGISTRY="${RZ_RELEASE_SEEDS:-$HERE/../release/seeds}"
URL_BASE="${RZ_RELEASE_URL_BASE:-https://github.com/ritz-lang/rz/releases/download}"

NAME_RE='^[a-z][a-z0-9]*-v[0-9]+(\.[0-9]+)*$'
KEY_RE='^[0-9a-f]{1,64}$'
SHA_RE='^[0-9a-f]{64}$'
COMMIT_RE='^[0-9a-f]{40}$'

die() { echo "release-seed: $*" >&2; exit 2; }
missing() { echo "release-seed: $*" >&2; exit 3; }

# The registry's records, one per line, comments and blank lines dropped.
records() {
    [[ -r "$REGISTRY" ]] || die "$REGISTRY: no release registry"
    sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^[[:space:]]*$/d' "$REGISTRY"
}

# "<key> <sha256> <commit>" of release <name>, or nothing.
release_of() {
    records | awk -v name="$1" '$1 == "release" && $2 == name { print $3, $4, $5; exit }'
}

default_seed() {
    local seed
    seed=$(records | awk '$1 == "default" { print $2; exit }')
    [[ -n "$seed" ]] || die "$REGISTRY: no default seed"
    printf '%s\n' "$seed"
}

# A seed the bootstrap understands without the registry.
is_plain_seed() { [[ "$1" == ritz0 || "$1" == auto || "$1" =~ $KEY_RE ]]; }

resolve() {
    local seed=$1 pin
    if is_plain_seed "$seed"; then
        printf '%s\n' "$seed"
        return
    fi
    [[ "$seed" =~ $NAME_RE ]] \
        || die "seed '$seed' is not ritz0, auto, a toolchain key or a release name"
    pin=$(release_of "$seed")
    [[ -n "$pin" ]] || missing "no release named $seed in $REGISTRY"
    printf '%s\n' "${pin%% *}"
}

pin() {
    local pin
    [[ "$1" =~ $NAME_RE ]] || die "'$1' is not a release name"
    pin=$(release_of "$1")
    [[ -n "$pin" ]] || missing "no release named $1 in $REGISTRY"
    printf '%s\n' "$pin"
}

check() {
    local kind name key sha commit extra n=0 defaults=0 default="" names=" " bad=0
    complain() { echo "release-seed: $REGISTRY: record $n: $*" >&2; bad=1; }
    while read -r kind name key sha commit extra; do
        n=$((n + 1))
        case "$kind" in
            default)
                defaults=$((defaults + 1))
                [[ $defaults -eq 1 ]] || complain "a second default"
                [[ -z "$key" ]] || complain "default takes one seed"
                default=$name
                ;;
            release)
                [[ "$name" =~ $NAME_RE ]] || complain "release name '$name' is not <compiler>-v<N>[.<M>]"
                [[ "$names" != *" $name "* ]] || complain "release $name is recorded twice"
                [[ "$key" =~ $KEY_RE ]] || complain "release $name: toolchain key '$key' is not 1-64 lowercase hex"
                [[ "$sha" =~ $SHA_RE ]] || complain "release $name: sha256 '$sha' is not 64 lowercase hex"
                [[ "$commit" =~ $COMMIT_RE ]] || complain "release $name: commit '$commit' is not a full 40-hex SHA"
                [[ -z "$extra" ]] || complain "release $name: trailing fields '$extra'"
                names+="$name "
                ;;
            *)
                complain "unknown record '$kind' (expected default or release)"
                ;;
        esac
    done < <(records)
    [[ $defaults -gt 0 ]] || { echo "release-seed: $REGISTRY: no default seed" >&2; bad=1; }
    if [[ -n "$default" ]] && ! is_plain_seed "$default" && [[ "$names" != *" $default "* ]]; then
        echo "release-seed: $REGISTRY: default seed $default is not a recorded release" >&2
        bad=1
    fi
    [[ $bad -eq 0 ]] || exit 2
}

cmd=${1:-}
[[ $# -gt 0 ]] && shift
case "$cmd" in
    default) default_seed ;;
    resolve) resolve "${1:-$(default_seed)}" ;;
    pin) pin "${1:?usage: release-seed.sh pin <name>}" ;;
    url)
        pin "${1:?usage: release-seed.sh url <name>}" >/dev/null
        printf '%s/%s/toolchain-{key}.json\n' "$URL_BASE" "$1"
        ;;
    is-release) [[ -n "$(release_of "${1:?usage: release-seed.sh is-release <seed>}")" ]] ;;
    list) records | awk '$1 == "release" { print $2 }' ;;
    check) check ;;
    *)
        echo "usage: release-seed.sh default | resolve [<seed>] | pin <name> | url <name> | is-release <seed> | list | check" >&2
        exit 2
        ;;
esac
