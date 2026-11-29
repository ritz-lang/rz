#!/bin/bash
# Regenerate the frozen .ll corpus from ../../corpus-src/ with ritz1_selfhosted, its
# ritz0/ entries with ritz0 (llvmlite's typed-pointer dialect, AGAST #5038),
# and copy the two runtime shims. A person runs this after changing a source;
# CI never does. Commit the regenerated text as it comes out.
#
#   RITZ1=<path to ritz1_selfhosted> bash regen.sh
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(cd ../../../.. && pwd)
RITZ1=${RITZ1:-$ROOT/projects/ritz/ritz1/build/ritz1_selfhosted}
RITZ=$ROOT/projects/ritz
SRC=$ROOT/projects/rllvm/corpus-src   # not under tests/: rz test reads only test/
[ -x "$RITZ1" ] || { echo "regen.sh: no ritz1_selfhosted at $RITZ1" >&2; exit 1; }

# ritz1's sig cache skips a source it thinks unchanged and then writes no .ll;
# a fresh cache, and deleting each output first, make every file regenerate.
export RITZ_CACHE_DIR
RITZ_CACHE_DIR=$(mktemp -d)
trap 'rm -r "$RITZ_CACHE_DIR"' EXIT

# Compile from the source's directory, so its messages name it by basename.
gen() {   # gen <dir> <name> [ritz1 flags...]
    local dir=$1 name=$2
    shift 2
    rm -f "$dir/$name.ll"
    (cd "$SRC/$dir" && "$RITZ1" "$name.ritz" -o "$OLDPWD/$dir/$name.ll" -I "$RITZ" -I . "$@")
    [ -s "$dir/$name.ll" ] || { echo "regen.sh: no $dir/$name.ll" >&2; exit 1; }
}

# gen0 <src dir> <name> [ritz0 flags...]: corpus/ritz0/<name>.ll. --no-runtime:
# the shim is the entry, as for ritz1's output.
gen0() {
    local dir=$1 name=$2
    shift 2
    rm -f "ritz0/$name.ll"
    (cd "$SRC/$dir" && RITZ_PATH="$RITZ:$ROOT/projects" python3 "$RITZ/ritz0/ritz0.py" \
        "$name.ritz" -o "$OLDPWD/ritz0/$name.ll" --no-runtime "$@" >/dev/null)
    [ -s "ritz0/$name.ll" ] || { echo "regen.sh: no ritz0/$name.ll" >&2; exit 1; }
    # ritz0's DIFile names the absolute source directory: keep it relative to
    # the checkout, so the frozen text is the same on every host.
    sed -i "s|directory: \"$ROOT/|directory: \"|" "ritz0/$name.ll"
}

# gen_pkg <package> <module> <name>: one module of a ritz0 build of a real
# package (`build.py build -g` keeps each module's .ll in build/debug/obj),
# as corpus/ritz0/<name>.ll: the shell image's userspace (AGAST #5038).
gen_pkg() {
    local pkg=$1 mod=$2 name=$3 ll
    (cd "$ROOT" && RITZ_PATH="$RITZ:$ROOT/projects" python3 "$RITZ/build.py" \
        build "projects/$pkg" -g --no-cache >/dev/null)
    ll=$(ls -t "$ROOT/projects/$pkg/build/debug/obj/${mod}_"*.ll | head -1)
    cp "$ll" "ritz0/$name.ll"
    sed -i "s|directory: \"$ROOT/|directory: \"|" "ritz0/$name.ll"
}

for name in hello intrin_run intrin asm_run asm simd abi_a abi_b comdat_a comdat_b weak_strong; do
    gen hosted "$name"
done
gen freestanding pic --target x86_64-unknown-none
gen freestanding large --target x86_64-unknown-none
gen freestanding kernel --target x86_64-none-elf --no-red-zone --stack-protector

gen0 hosted hello
gen0 hosted intrin_run
gen0 freestanding pic --target x86_64-unknown-none
gen_pkg indium ping indium_ping
gen_pkg harland/system e1000e netd_e1000e

cp "$RITZ/runtime/ritz_start.x86_64.ll" hosted/shim.ll
cp "$RITZ/runtime/ritz_start.harland.x86_64.ll" freestanding/harland_start.ll
