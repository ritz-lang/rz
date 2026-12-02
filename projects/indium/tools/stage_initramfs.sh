#!/usr/bin/env bash
# Build the packages in indium's initramfs and stage their ELFs in two
# directories (AGAST #2759, #4834, #5092): the one implementation of
# initramfs.pkgs, shared by indium's Makefile, tools/mkiso.sh and harland's
# boot scripts.
#
#   stage_initramfs.sh [--no-build] [--check-compiler NAME] <bin-dir> <test-dir>
#   stage_initramfs.sh --build-only
#   stage_initramfs.sh --list
#
# initramfs.pkgs: one package per line, `#` starts a comment, then optional
# fields:
#
#   compiler=ritz1_bootstrap   the package needs a ritz1 compiler (Buddhafinger,
#                              #4813): when COMPILER is ritz0 or unset it is
#                              built with ritz1_bootstrap instead. Any ritz1
#                              compiler builds it as itself, so an OS built
#                              with ritz1 (the builder image's, which ships
#                              no other) needs neither ritz0 nor
#                              ritz1_bootstrap.
#   bin=SRC[:DEST]             stage SRC.elf as DEST.elf in <bin-dir>
#                              (/bin/DEST); repeatable. Naming any bin= means
#                              only the named ELFs are staged: Buddhafinger's
#                              Linux editor never reaches the image.
#   test=SRC[:DEST]            stage SRC.elf as DEST.elf in <test-dir>
#                              (/test/DEST); repeatable (AGAST #5092). The
#                              fixtures init's Tier-1 suite and the boot
#                              scripts spawn live here, not beside the tools
#                              in /bin. Without bin=, the package's other
#                              ELFs stay in /bin, so a new tool ships without
#                              a declaration.
#
# An entry with neither bin= nor test= stages every build/debug/*.elf into
# <bin-dir>. The two directories are emptied first. Each staged ELF keeps its
# build manifest beside it (DEST.elf.manifest.json; mkinitramfs.py packs
# *.elf only).
#
#   --no-build       stage what is already built (the boot scripts'
#                    SKIP_BUILD=1); a package with nothing built is skipped
#                    with a note instead of failing
#   --check-compiler NAME
#                    every staged ELF's manifest must name NAME, or its
#                    entry's compiler= where that applies (test_tier1_boot.sh's
#                    COMPILER); an applied compiler= is checked always
#   --build-only     build every package, stage nothing: a boot script
#                    builds before its checks and stages (--no-build) into
#                    its work dir later
#   --list           print each entry's package name, one per line
#
# Whenever a build here uses ritz1_bootstrap (an applied compiler= entry, or
# COMPILER=ritz1_bootstrap), it is brought up to date first, once:
# `make -C projects/ritz ritz1_bootstrap`, a no-op when it is current, so a
# stale ritz1_bootstrap never builds the image.
#
# Environment: COMPILER, the compiler for entries without compiler= (unset:
# rz's default); RZ_CLI (default <repo>/rz) and PKGS_ROOT (default
# <repo>/projects), which tools/test_harland_userland.py points at fakes;
# RITZ1_MAKE (default `make -C <repo>/projects/ritz ritz1_bootstrap`), the
# command that brings ritz1_bootstrap up to date; RZ_TIMING_ORIGIN and
# RZ_TIMING, the build timeline tools/phase.py stamps the `===` lines on and
# exports to each `rz build` (RZ_TIMING=0: no stamps, no summary).
#
# Exit: 0 staged; 1 a build failed (ritz1_bootstrap's included), a package built no
# ELF, a named bin is missing, a manifest names the wrong compiler, or a bad
# entry; 2 usage; 3 a toolchain binary is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
PKGS_FILE="$INDIUM_DIR/initramfs.pkgs"
RZ_CLI="${RZ_CLI:-$ROOT_DIR/rz}"
PKGS_ROOT="${PKGS_ROOT:-$PROJECTS_DIR}"
EXIT_SETUP=3

usage() { echo "usage: stage_initramfs.sh [--no-build] [--check-compiler NAME] <bin-dir> <test-dir> | --build-only | --list" >&2; exit 2; }

build=1 stage_out=1 check="" list=0 bin_dir="" test_dir=""
while [ $# -gt 0 ]; do
    case "$1" in
        --no-build) build=0; shift ;;
        --check-compiler) [ $# -ge 2 ] || usage; check="$2"; shift 2 ;;
        --build-only) stage_out=0; shift ;;
        --list) list=1; shift ;;
        -*) usage ;;
        *)
            if [ -z "$bin_dir" ]; then bin_dir="$1"
            elif [ -z "$test_dir" ]; then test_dir="$1"
            else usage
            fi
            shift ;;
    esac
done
if [ "$stage_out" -eq 0 ]; then
    [ -z "$bin_dir" ] && [ -z "$test_dir" ] && [ "$build" -eq 1 ] && [ -z "$check" ] || usage
elif [ "$list" -eq 0 ]; then
    [ -n "$bin_dir" ] && [ -n "$test_dir" ] || usage
    [ "$bin_dir" != "$test_dir" ] || { echo "FAIL: <bin-dir> and <test-dir> are the same: $bin_dir" >&2; exit 2; }
fi

# The entries, comments stripped: "pkg field field ..." per line.
mapfile -t ENTRIES < <(sed -e 's/#.*//' "$PKGS_FILE" | awk 'NF')
[ "${#ENTRIES[@]}" -gt 0 ] || { echo "FAIL: no packages in $PKGS_FILE"; exit 1; }

if [ "$list" -eq 1 ]; then
    for e in "${ENTRIES[@]}"; do set -- $e; echo "$1"; done
    exit 0
fi

if [ "$stage_out" -eq 1 ]; then
    rm -rf "$bin_dir" "$test_dir" && mkdir -p "$bin_dir" "$test_dir" \
        || { echo "FAIL: can't create $bin_dir and $test_dir"; exit 1; }
fi

# Each entry's package, compiler pin and bin=/test= fields, checked before
# any build: a bad entry fails before ritz1_bootstrap or anything else is built.
# A pin stands in only for ritz0, which can't build a pinned package.
case "${COMPILER:-ritz0}" in
    ritz0) pins_apply=1 ;;
    *) pins_apply=0 ;;
esac

PKG=() PIN=() BINS=() TESTS=()
for e in "${ENTRIES[@]}"; do
    set -- $e
    pkg="$1"; shift
    pin="" bins="" tests=""
    for f in "$@"; do
        case "$f" in
            compiler=ritz1_bootstrap) [ "$pins_apply" -eq 1 ] && pin=ritz1_bootstrap ;;
            compiler=*) echo "FAIL: $pkg: $f: only compiler=ritz1_bootstrap can be pinned"; exit 1 ;;
            bin=?*) bins="$bins ${f#bin=}" ;;
            test=?*) tests="$tests ${f#test=}" ;;
            *) echo "FAIL: $pkg: unknown field '$f' in $PKGS_FILE"; exit 1 ;;
        esac
    done
    PKG+=("$pkg") PIN+=("$pin") BINS+=("$bins") TESTS+=("$tests")
done

PHASE=(python3 "$SCRIPT_DIR/phase.py")
if [ "$build" -eq 1 ]; then
    RZ_TIMING_ORIGIN="$("${PHASE[@]}" origin)"
    export RZ_TIMING_ORIGIN
    # Each package's build time, and every rz line, for the closing summary.
    timing_dir="$(mktemp -d)" || { echo "FAIL: no scratch directory for build times"; exit 1; }
    trap 'rm -rf "$timing_dir"' EXIT
    case " ${PIN[*]} ${COMPILER:-} " in
        *" ritz1_bootstrap "*)
            "${PHASE[@]}" say "=== Bringing ritz1_bootstrap up to date ==="
            ${RITZ1_MAKE:-make -C "$PROJECTS_DIR/ritz" ritz1_bootstrap} || { echo "FAIL: ritz1_bootstrap did not build"; exit 1; } ;;
    esac
fi

# manifest_compiler FILE: the compiler a build manifest names, or "". Read
# with bash builtins: a Python start-up per staged ELF was most of a no-op
# stage. "compiler" is a top-level key and no nested record uses the name,
# so its first occurrence is the one.
manifest_compiler() {
    local text="" re='"compiler": *"([^"]*)"'
    IFS= read -r -d '' text 2>/dev/null < "$1"
    [[ $text =~ $re ]] && printf '%s\n' "${BASH_REMATCH[1]}"
    return 0
}

# stage SRC_ELF DEST_NAME OUT_DIR WANT: copy one ELF (and its manifest) into
# OUT_DIR; WANT is the compiler --check-compiler requires of it.
stage() {
    local src="$1" dest="$3/$2.elf" want="$4"
    cp "$src" "$dest" || return 1
    [ -f "$src.manifest.json" ] && cp "$src.manifest.json" "$dest.manifest.json"
    if [ -n "$want" ]; then
        [ -f "$dest.manifest.json" ] || { echo "FAIL: $(basename "$src") has no build manifest ($src.manifest.json)"; return 1; }
        local by
        by="$(manifest_compiler "$dest.manifest.json")"
        [ "$by" = "$want" ] || { echo "FAIL: $(basename "$src") was built by ${by:-an unknown compiler}, not $want"; return 1; }
    fi
}

# stage_all PKG SRC_GLOB OUT_DIR WANT [SKIP_SRC...]: stage every ELF matching
# SRC_GLOB into OUT_DIR, except the named sources. Reports a package with
# nothing built when staging a --no-build image.
stage_all() {
    local pkg="$1" glob="$2" out="$3" want="$4"; shift 4
    local elfs=($glob) f skip
    if [ ! -f "${elfs[0]}" ]; then
        [ "$build" -eq 0 ] && return 2   # nothing built: the caller notes it
        echo "FAIL: $pkg built no ELFs"
        return 1
    fi
    local rc=0 name
    for f in "${elfs[@]}"; do
        name="${f##*/}"; name="${name%.elf}"
        skip=0
        for s in "$@"; do [ "$name" = "$s" ] && { skip=1; break; }; done
        [ "$skip" -eq 0 ] && { stage "$f" "$name" "$out" "$want" || rc=1; }
    done
    return "$rc"
}

rc=0
for i in "${!PKG[@]}"; do
    pkg="${PKG[$i]}" pin="${PIN[$i]}"
    read -ra bins <<< "${BINS[$i]}"
    read -ra tests <<< "${TESTS[$i]}"
    # An applied pin's manifest must always name it: the stale build/debug
    # of another compiler's build must never pass as it.
    want="${pin:-$check}"
    compiler="${pin:-${COMPILER:-}}"

    debug_dir="$PKGS_ROOT/$pkg/build/debug"
    if [ "$build" -eq 1 ]; then
        "${PHASE[@]}" say "=== Building $pkg${compiler:+ with $compiler} ==="
        began="$("${PHASE[@]}" now)"
        "$RZ_CLI" build "$pkg" ${compiler:+--compiler "$compiler"} | tee -a "$timing_dir/build.log"
        brc=${PIPESTATUS[0]}
        "${PHASE[@]}" took "$pkg" "$began" >> "$timing_dir/packages"
        [ "$brc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: build of $pkg: a toolchain binary is missing" >&2; exit "$EXIT_SETUP"; }
        [ "$brc" -eq 0 ] || { echo "FAIL: build of $pkg failed"; exit 1; }
    fi

    [ "$stage_out" -eq 1 ] || continue

    # The fixture sources in this entry: a test=-only package keeps every
    # other ELF in /bin.
    test_srcs=()
    for t in "${tests[@]}"; do test_srcs+=("${t%%:*}"); done

    if [ "${#bins[@]}" -eq 0 ] && [ "${#tests[@]}" -eq 0 ]; then
        stage_all "$pkg" "$debug_dir/*.elf" "$bin_dir" "$want"
        nrc=$?
        [ "$nrc" -eq 2 ] && echo "note: $pkg: nothing built in $debug_dir; not staged"
        [ "$nrc" -eq 1 ] && rc=1
        continue
    fi

    for b in "${bins[@]}"; do
        src="${b%%:*}" dest="${b#*:}"
        if [ ! -f "$debug_dir/$src.elf" ]; then
            [ "$build" -eq 0 ] && { echo "note: $pkg: $src.elf not built in $debug_dir; not staged"; continue; }
            echo "FAIL: $pkg built no $src.elf"; exit 1
        fi
        stage "$debug_dir/$src.elf" "$dest" "$bin_dir" "$want" || rc=1
    done
    for t in "${tests[@]}"; do
        src="${t%%:*}" dest="${t#*:}"
        if [ ! -f "$debug_dir/$src.elf" ]; then
            [ "$build" -eq 0 ] && { echo "note: $pkg: $src.elf not built in $debug_dir; not staged"; continue; }
            echo "FAIL: $pkg built no $src.elf"; exit 1
        fi
        stage "$debug_dir/$src.elf" "$dest" "$test_dir" "$want" || rc=1
    done
    # No bin= list: everything not named a fixture stays /bin (AGAST #5092),
    # so a new tool ships without touching this file.
    if [ "${#bins[@]}" -eq 0 ]; then
        stage_all "$pkg" "$debug_dir/*.elf" "$bin_dir" "$want" "${test_srcs[@]}"
        nrc=$?
        [ "$nrc" -eq 2 ] && echo "note: $pkg: nothing built in $debug_dir; not staged"
        [ "$nrc" -eq 1 ] && rc=1
    fi
done
[ "$build" -eq 1 ] && "${PHASE[@]}" summary initramfs "$timing_dir/packages" "$timing_dir/build.log"
exit "$rc"
