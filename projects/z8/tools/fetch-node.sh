#!/bin/sh
# Fetch the pinned Node 22 for `z8 --test262 --reference`, print the binary.
#
#   RITZ_REF_NODE=$(tools/fetch-node.sh) z8 --test262 --reference ...
#
# The pin is node.lock; the tarball's sha256 is checked before unpacking.
# NODE_CACHE overrides the cache root (default
# ${XDG_CACHE_HOME:-$HOME/.cache}/z8/node). The tarball is linux-x64; the
# builder image documents the host it carries.
set -eu

unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=../node.lock
. "$here/../node.lock"

cache=${NODE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/z8/node}
dest="$cache/$NODE_VERSION-linux-x64"

if [ -x "$dest/bin/node" ]; then
    printf '%s\n' "$dest/bin/node"
    exit 0
fi

mkdir -p "$cache"
tmp=$(mktemp -d "$cache/.fetch.XXXXXX")
# shellcheck disable=SC2064
trap "rm -rf '$tmp'" EXIT HUP INT TERM

url="$NODE_BASE_URL/$NODE_VERSION/$NODE_TARBALL"
echo "fetching $url" >&2
curl -fsSL --retry 3 -o "$tmp/node.tar.gz" "$url"

actual=$(sha256sum "$tmp/node.tar.gz" | cut -d' ' -f1)
if [ "$actual" != "$NODE_SHA256" ]; then
    echo "fetch-node: checksum mismatch" >&2
    echo "  want $NODE_SHA256" >&2
    echo "  got  $actual" >&2
    exit 1
fi

tar -xzf "$tmp/node.tar.gz" -C "$tmp"
rm -rf "$dest"
mv "$tmp/node-$NODE_VERSION-linux-x64" "$dest"
printf '%s\n' "$dest/bin/node"
