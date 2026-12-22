#!/usr/bin/env bash
# venus_qemu/build.sh: build the QEMU every Venus boot runs on, a QEMU that
# can honour the guest's PAT (`-accel kvm,honor-guest-pat=on`).
#
#   build.sh            build it, if not built; print its binary
#   build.sh --path     print its binary if built, else exit 1
#
# On an Intel CPU with self-snoop KVM ignores guest PAT and maps all guest
# memory WB (KVM_X86_QUIRK_IGNORE_GUEST_PAT); only the VMM can clear the
# quirk. NVIDIA's host-visible, uncached Vulkan memory is not snooped, so a
# guest's WC or UC map of a Venus blob reads stale lines through a WB EPT
# entry (projects/harland/docs/VENUS_MAP_INFO.md). The distro's QEMU 10.2.1
# has no switch for the quirk. QEMU 11.0 added `honor-guest-pat`, but it also
# drops the hda-output use-timer property that harland's hda_qemu.sh sets;
# honor-guest-pat.patch backports the switch alone to the gate's 10.2.1, so
# a Venus machine differs from every other boot's by the guest's PAT only.
#
# The source is the 10.2.1 release tarball, checked against SOURCE_SHA256,
# with the patch, built for x86_64 with KVM, OpenGL, virglrenderer (Venus),
# slirp, VNC and GTK. It installs to VENUS_QEMU_PREFIX (default
# ${XDG_CACHE_HOME:-$HOME/.cache}/rz/venus-qemu-<version>-<patch digest>),
# where ../venus_qemu.sh finds it; a new patch is a new prefix. A -dev
# package the build needs and the host lacks is fetched with `apt-get
# download`, with the -dev packages it depends on, and unpacked into a
# sysroot beside the prefix: no root needed, and the binary links against
# the host's own libraries.
set -euo pipefail

VERSION=10.2.1
SOURCE_URL="https://download.qemu.org/qemu-$VERSION.tar.xz"
SOURCE_SHA256=a3717477d8e2c84d630bfffbc20f6cd3293eb45aa1e6dac6d0cc27689991c9e1
PATCH="$(cd "$(dirname "$0")" && pwd)/honor-guest-pat.patch"
PATCH_DIGEST="$(sha256sum "$PATCH" | cut -c1-12)"
PREFIX="${VENUS_QEMU_PREFIX:-${XDG_CACHE_HOME:-$HOME/.cache}/rz/venus-qemu-$VERSION-$PATCH_DIGEST}"
TARGET=x86_64
BIN="$PREFIX/bin/qemu-system-$TARGET"

if [ "${1:-}" = --path ]; then
    [ -x "$BIN" ] || exit 1
    printf '%s\n' "$BIN"
    exit 0
fi
[ $# -eq 0 ] || { echo "usage: $0 [--path]" >&2; exit 2; }
if [ -x "$BIN" ]; then
    printf '%s\n' "$BIN"
    exit 0
fi

# The -dev packages the configure line below needs. Each one the host lacks
# is fetched, with every -dev it depends on that the host lacks in turn.
DEV_PACKAGES="libvirglrenderer-dev libepoxy-dev libgbm-dev libdrm-dev libslirp-dev libpixman-1-dev libgtk-3-dev"

WORK="$PREFIX.build"
SYSROOT="$WORK/sysroot"
mkdir -p "$WORK/debs" "$SYSROOT/pc"

# A multi-arch package is installed once per architecture: ask for amd64's.
version_of() {
    dpkg-query -W -f '${Version}\n' "$1:amd64" 2>/dev/null \
        || dpkg-query -W -f '${Version}\n' "$1" 2>/dev/null
}

installed() {
    { dpkg-query -W -f '${Status}\n' "$1:amd64" 2>/dev/null \
        || dpkg-query -W -f '${Status}\n' "$1" 2>/dev/null; } | grep -q " installed$"
}

# fetch_dev PKG: unpack PKG into the sysroot unless the host has it, then
# its -dev dependencies. Its headers must be those of the library the host
# runs, so a dependency pinned to a version (`libfoo1 (= V)`) must be the
# host's installed one. PKG.done marks a package whose dependencies are in
# too, so a rerun after a failed fetch takes up where it stopped.
declare -A FETCHING=()
fetch_dev() {
    local pkg="$1" deb dep name ver have
    installed "$pkg" && return 0
    [ -e "$WORK/debs/$pkg.done" ] && return 0
    [ -z "${FETCHING[$pkg]:-}" ] || return 0
    FETCHING[$pkg]=1
    command -v apt-get >/dev/null \
        || { echo "venus_qemu/build.sh: install $pkg (no apt-get to fetch it)" >&2; return 1; }
    if apt-cache policy "$pkg" | grep -q "^  Candidate: (none)$"; then
        # A virtual package: satisfied by a provider the host has, else
        # fetch the first.
        local providers
        providers="$(apt-cache showpkg "$pkg" | sed '1,/^Reverse Provides:/d' | cut -d' ' -f1)"
        for dep in $providers; do installed "$dep" && return 0; done
        [ -n "$providers" ] || { echo "venus_qemu/build.sh: nothing provides $pkg" >&2; return 1; }
        fetch_dev "${providers%%$'\n'*}"
        return
    fi
    (cd "$WORK/debs" && apt-get download -q "$pkg" >&2)
    deb="$(ls "$WORK/debs/${pkg}_"*.deb | head -n 1)"
    dpkg-deb -x "$deb" "$SYSROOT"
    # One dependency per line, its first alternative: `name (op version)`.
    while read -r name ver; do
        name="${name%:any}"
        if [[ "$ver" =~ ^\(=\ (.*)\)$ ]] && installed "$name"; then
            have="$(version_of "$name")"
            [ "$have" = "${BASH_REMATCH[1]}" ] || {
                echo "venus_qemu/build.sh: $pkg is for $name ${BASH_REMATCH[1]}, the host runs $have: upgrade the host" >&2
                return 1
            }
        fi
        case "$name" in *-dev) fetch_dev "$name" ;; esac
    done < <(dpkg-deb -f "$deb" Depends | tr ',' '\n' | sed 's/|.*//; s/^ *//')
    touch "$WORK/debs/$pkg.done"
}

for dev in $DEV_PACKAGES; do
    fetch_dev "$dev"
done
# The unpacked .pc files name /usr; point them at the sysroot. A -dev's
# libfoo.so links to the runtime's libfoo.so.N beside it, which is in the
# host's /usr, not here.
for pc in "$SYSROOT"/usr/lib/x86_64-linux-gnu/pkgconfig/*.pc "$SYSROOT"/usr/share/pkgconfig/*.pc; do
    [ -f "$pc" ] || continue
    sed "s|^prefix=/usr\$|prefix=$SYSROOT/usr|; s|^libdir=/usr/|libdir=$SYSROOT/usr/|; s|^includedir=/usr/|includedir=$SYSROOT/usr/|" \
        "$pc" > "$SYSROOT/pc/${pc##*/}"
done
for link in "$SYSROOT"/usr/lib/x86_64-linux-gnu/*.so; do
    [ -L "$link" ] && [ ! -e "$link" ] || continue
    target="$(readlink "$link")"
    ln -sfn "/usr/lib/x86_64-linux-gnu/${target##*/}" "$link"
done
export PKG_CONFIG_PATH="$SYSROOT/pc${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"

tarball="$WORK/qemu-$VERSION.tar.xz"
if [ ! -f "$tarball" ]; then
    curl -fsSL -o "$tarball.part" "$SOURCE_URL"
    mv "$tarball.part" "$tarball"
fi
echo "$SOURCE_SHA256  $tarball" | sha256sum -c --quiet - \
    || { echo "venus_qemu/build.sh: $tarball is not QEMU $VERSION's release" >&2; exit 1; }
src="$WORK/qemu-$VERSION"
rm -rf "$src"
tar -C "$WORK" -xJf "$tarball"

cd "$src"
patch -p1 --quiet < "$PATCH"
./configure --prefix="$PREFIX" --target-list="$TARGET-softmmu" \
    --enable-kvm --enable-opengl --enable-virglrenderer \
    --enable-slirp --enable-vnc --enable-pixman \
    --enable-gtk --disable-docs --disable-werror --disable-sdl \
    --disable-xen --disable-tools --disable-guest-agent >&2
make -j"$(nproc)" >&2
make install >&2
printf '%s\n' "$BIN"
