#!/usr/bin/env bash
# Build the PE side of our Wine fork: every DLL, driver and program Wine runs
# on the Windows side of its syscalls, and nothing of its Unix side.
#
#   build.sh WX_SYSCALLS [WORK_DIR]
#
# WX_SYSCALLS is the built wx-syscalls tool. In WORK_DIR (default
# ../build/wine): src/ is the fork (projects/rosetta), obj/ the build tree, and
# x86_64-windows/ the result, with a MANIFEST naming the fork commit, the
# compiler and every file's sha256. RZ_WINE_JOBS sets make's job count.
#
# Needs x86_64-w64-mingw32-gcc, gcc, make, flex, bison, perl and python3. The same
# toolchain gives the same bytes wherever WORK_DIR is.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rosetta="$here/../../rosetta"
. "$rosetta/pin.sh"
[ $# -eq 1 ] || [ $# -eq 2 ] || { echo "usage: build.sh WX_SYSCALLS [WORK_DIR]" >&2; exit 2; }
tool="$(realpath "$1")"
work="${2:-$here/../build/wine}"
arch=x86_64-windows

for need in git gcc make flex bison perl python3 x86_64-w64-mingw32-gcc x86_64-w64-mingw32-objdump; do
    command -v "$need" >/dev/null || { echo "build.sh: $need is not installed" >&2; exit 1; }
done

mkdir -p "$work"
work="$(cd "$work" && pwd)"
"$rosetta/prepare.sh" "$work/src" "$tool" "$here/syscalls.tsv"

# The timestamps in PE headers and type libraries.
SOURCE_DATE_EPOCH="$(git -C "$work/src" show -s --format=%ct "$WINE_COMMIT")"
export SOURCE_DATE_EPOCH TZ=UTC LC_ALL=C

rm -rf "$work/obj" "${work:?}/$arch"
mkdir "$work/obj"
cd "$work/obj"
# The Unix side is never built, so none of the libraries it would use matter:
# switching them off keeps the host's copies out of the result.
without=(x freetype wayland opengl vulkan alsa pulse oss gstreamer ffmpeg gnutls
    sane usb v4l2 cups dbus krb5 gssapi gphoto pcap fontconfig opencl sdl udev unwind
    gettext netapi capi inotify hwloc pcsclite)
../src/configure -q --enable-archs=x86_64 --disable-tests "${without[@]/#/--without-}" \
    CROSSCFLAGS=-O2 > configure.log 2>&1 || { tail -30 configure.log >&2; exit 1; }

# The PE files makedep's Makefile knows how to make.
grep -oE "^(dlls|programs)/[^ :/]+/$arch/[^ :/]+\.(dll|exe|com|drv|sys|ocx|cpl|acm|ax|ds|tlb|msstyles)\b" \
    Makefile | sort -u > targets
[ -s targets ] || { echo "build.sh: the Makefile names no PE files" >&2; exit 1; }
xargs make -j"${RZ_WINE_JOBS:-$(nproc)}" < targets > make.log 2>&1 ||
    { grep -E "error|Error" make.log | head -30 >&2; exit 1; }

mkdir "$work/$arch.new"
xargs cp -t "$work/$arch.new" < targets
python3 "$here/check_thunks.py" "$here/syscalls.tsv" "$work/$arch.new"
(
    cd "$work/$arch.new"
    sums="$(sha256sum -- *)"
    {
        echo "fork $FORK_COMMIT"
        echo "wine $WINE_TAG $WINE_COMMIT"
        echo "compiler $(x86_64-w64-mingw32-gcc --version | head -1)"
        echo "linker $(x86_64-w64-mingw32-ld --version | head -1)"
        echo "$sums"
    } > MANIFEST
)
mv "$work/$arch.new" "$work/$arch"
echo "$(wc -l < targets) PE files in $work/$arch"
