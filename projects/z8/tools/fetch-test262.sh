#!/bin/sh
# Fetch the pinned test262 suite into the cache and print its directory.
#
#   TEST262_DIR=$(tools/fetch-test262.sh)
#   z8 --test262 --engine z8 "$TEST262_DIR"
#
# The pin is test262.lock (one place): the commit names the cache entry, and
# the tarball's sha256 is checked before it is unpacked. The suite is never
# vendored. TEST262_CACHE overrides the cache root
# (default ${XDG_CACHE_HOME:-$HOME/.cache}/z8/test262).
set -eu

unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=../test262.lock
. "$here/../test262.lock"

cache=${TEST262_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/z8/test262}
dest="$cache/$TEST262_COMMIT"

if [ -f "$dest/.complete" ]; then
    printf '%s\n' "$dest"
    exit 0
fi

mkdir -p "$cache"
tmp=$(mktemp -d "$cache/.fetch.XXXXXX")
# The cleanup is the script's own scratch: nothing under the cache survives it.
# shellcheck disable=SC2064
trap "rm -rf '$tmp'" EXIT HUP INT TERM

url="$TEST262_TARBALL_URL/$TEST262_COMMIT"
echo "fetching $url" >&2
curl -fsSL --retry 3 -o "$tmp/test262.tar.gz" "$url"

actual=$(sha256sum "$tmp/test262.tar.gz" | cut -d' ' -f1)
if [ "$actual" != "$TEST262_SHA256" ]; then
    echo "fetch-test262: checksum mismatch" >&2
    echo "  want $TEST262_SHA256" >&2
    echo "  got  $actual" >&2
    exit 1
fi

tar -xzf "$tmp/test262.tar.gz" -C "$tmp"
rm -rf "$dest"
mv "$tmp/test262-$TEST262_COMMIT" "$dest"
: > "$dest/.complete"
printf '%s\n' "$dest"
