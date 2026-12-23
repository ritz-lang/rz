#!/usr/bin/env bash
# What wx's Windows side is built with, on CI and on every rz host.
#
#   toolchain.sh packages   the Debian/Ubuntu packages, one per line
#   toolchain.sh check      build a program for each machine and report the
#                           versions; exit 1 naming everything that is wrong
#
# Wine needs the C compilers, flex and bison; DXVK and VKD3D-Proton need the
# C++ ones, meson and glslang. Only MinGW's win32 thread variant is listed: it
# is the one the unsuffixed names mean when both are installed, so every
# machine builds with the same compiler.
set -euo pipefail

packages=(
    gcc-mingw-w64-x86-64-win32 g++-mingw-w64-x86-64-win32
    gcc-mingw-w64-i686-win32 g++-mingw-w64-i686-win32
    flex bison meson ninja-build glslang-tools
)
declare -A formats=([x86_64]=pei-x86-64 [i686]=pei-i386)
problems=()

# installed <tool>: report its version, or record that it is missing.
installed() {
    if ! command -v "$1" >/dev/null; then
        problems+=("no $1")
        return 1
    fi
    echo "$1: $("$1" --version 2>&1 | head -n 1 || true)"
}

# builds <compiler> <source> <format>: it links the program, for that machine.
builds() {
    local out="$work/probe.exe"
    if ! "$1" -o "$out" "$2"; then
        problems+=("$1 cannot build ${2##*/}")
    elif [[ "$("${1%-*}-objdump" -f "$out" 2>/dev/null)" != *"file format $3"* ]]; then
        problems+=("$1 does not make $3")
    fi
}

check() {
    local arch prefix name
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    cat > "$work/probe.c" <<'C'
#include <windows.h>
int main(void) { return GetCurrentProcessId() == 0; }
C
    cat > "$work/probe.cpp" <<'CPP'
#include <mutex>
#include <thread>
int main() { std::mutex m; std::thread t([&] { std::lock_guard<std::mutex> hold(m); }); t.join(); }
CPP
    for arch in x86_64 i686; do
        prefix="$arch-w64-mingw32"
        installed "$prefix-objdump" || true
        ! installed "$prefix-gcc" || builds "$prefix-gcc" "$work/probe.c" "${formats[$arch]}"
        ! installed "$prefix-g++" || builds "$prefix-g++" "$work/probe.cpp" "${formats[$arch]}"
    done
    for name in flex bison meson ninja glslangValidator; do
        installed "$name" || true
    done
    [[ ${#problems[@]} -eq 0 ]] && return
    printf 'toolchain.sh: %s\n' "${problems[@]}" >&2
    echo "install: sudo apt-get install -y --no-install-recommends ${packages[*]}" >&2
    exit 1
}

case "${1:-}" in
    packages) printf '%s\n' "${packages[@]}" ;;
    check) check ;;
    *) echo "usage: toolchain.sh packages | check" >&2; exit 2 ;;
esac
