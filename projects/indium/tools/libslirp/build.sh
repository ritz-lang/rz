#!/bin/bash
# Build libslirp 4.9.1 for Indium's user-net hop.
#
# The distro library is built with window scale off, so a guest download is
# credited one 16-bit window. This applies window-scale.patch (scale on the
# SYN, 4 MiB socket buffers) and the urgent-data cap from CVE-2026-9539,
# then installs the shared library at DEST/install/lib/libslirp.so.0.
#
# Usage: build.sh DEST
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo "usage: build.sh DEST" >&2
    exit 2
fi

dest=$1
here=$(cd "$(dirname "$0")" && pwd)
src=$dest/src
tarball=$dest/libslirp-v4.9.1.tar.gz
url=https://gitlab.freedesktop.org/slirp/libslirp/-/archive/v4.9.1/libslirp-v4.9.1.tar.gz

mkdir -p "$dest"
if [ ! -f "$tarball" ]; then
    curl -fL --retry 3 --max-time 120 -o "$tarball.partial" "$url"
    mv "$tarball.partial" "$tarball"
fi

rm -rf "$src" "$dest/build"
mkdir -p "$src"
tar -xzf "$tarball" -C "$src" --strip-components=1
patch -d "$src" -p1 --forward --batch < "$here/CVE-2026-9539.patch"
patch -d "$src" -p1 --forward --batch < "$here/window-scale.patch"

meson setup "$dest/build" "$src" \
    --prefix="$dest/install" \
    --libdir=lib \
    -Ddefault_library=shared
meson compile -C "$dest/build"
meson install -C "$dest/build"

test -f "$dest/install/lib/libslirp.so.0"

# The download hop: two readers must each hold more than 1 MiB in flight.
cc -O2 -I "$src/src" -I "$dest/build" -o "$dest/windowtest" \
    "$here/windowtest.c" \
    -L "$dest/install/lib" -lslirp $(pkg-config --libs glib-2.0)
LD_LIBRARY_PATH="$dest/install/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    "$dest/windowtest"
