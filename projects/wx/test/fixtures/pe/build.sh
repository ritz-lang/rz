#!/usr/bin/env bash
# Make the PE32+ images the loader's tests read: hello.exe, and small stand-ins
# for the ntdll.dll and kernel32.dll it imports from, and startup.dll, the
# ntdll.dll of the wx boot test. The images are committed,
# so a test run needs neither clang nor lld-link; run this after changing a .c.
#
#   build.sh [OUT_DIR]      default: this directory
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="$(realpath "${1:-$here}")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

for name in ntdll kernel32 hello startup; do
    clang --target=x86_64-pc-windows-msvc -c -O1 -ffreestanding -fno-stack-protector \
        -fno-ident -o "$name.obj" "$here/$name.c"
done
link=(lld-link /nologo /nodefaultlib /timestamp:0 /dynamicbase)
"${link[@]}" /dll /noentry /base:0x180000000 /out:ntdll.dll ntdll.obj \
    /export:ByOrdinal=only_ordinal,@8,NONAME
"${link[@]}" /dll /noentry /base:0x180000000 /out:kernel32.dll kernel32.obj ntdll.lib \
    /export:HeapAlloc=NTDLL.RtlAllocateHeap \
    /export:HeapAllocTwice=KERNEL32.HeapAlloc \
    "/export:ForwardedByOrdinal=NTDLL.#8"
"${link[@]}" /entry:start /subsystem:console /base:0x140000000 /out:hello.exe \
    hello.obj kernel32.lib ntdll.lib
"${link[@]}" /dll /noentry /base:0x180000000 /out:startup.dll startup.obj
install -m 644 ntdll.dll kernel32.dll hello.exe startup.dll "$out/"
