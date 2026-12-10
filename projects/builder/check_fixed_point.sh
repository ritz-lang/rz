#!/usr/bin/env bash
# Stage 2 == stage 3: ritz1 rebuilds itself byte for byte (AGAST #4822).
#
#   bash projects/builder/check_fixed_point.sh [<ritz1 dir>]   # default projects/ritz/ritz1
#
# stage 1 is build/ritz1_bootstrap (ritz0 compiled it), stage 2 is build/ritz1
# (stage 1 compiled it), both from `make -C projects/ritz ritz1-bootstrap`.
# Stage 3 is what stage 2 makes of the same sources.  The bootstrap has
# reached its fixed point when stage 3 is the same file as stage 2.
#
# Stage 3 is built by ritz1's own Makefile, so it gets exactly the module
# list, ritzlib objects, link order and flags that stage 2 got: in a copy of
# build/ with the stage-2 IR and objects removed, and RITZ1 pointed at stage
# 2.  build/ itself is left as it was.
#
# Every stage-3 `_sh.ll` is compared with stage 2's, then the binary; a
# difference names the first differing module.
#
# A stage 2 seeded from a published build tree (toolchain_gate.py writes
# build/ritz1.seeded, the sha256 of the ritz1 it installed) was compiled and
# linked by the publisher's clang and ld, the builder image's, not this
# host's: identical IR does not make identical bytes across them.  Stage 2 is
# then relinked here from its own `_sh.ll`, in a second copy of build/, and
# stage 3 is compared with that relink.  The gate's toolchain job runs
# this after its build (main.yml), and test_check_fixed_point.sh tests it.
# Exit 0 identical, 1 different, 2 setup.
set -euo pipefail

dir="${1:-projects/ritz/ritz1}"
cd "$dir" || { echo "check_fixed_point: no directory $dir" >&2; exit 2; }
stage2=build/ritz1
[[ -x "$stage2" ]] || { echo "check_fixed_point: $dir/$stage2 missing; run make -C projects/ritz ritz1-bootstrap" >&2; exit 2; }

b3=build-stage3
b2=build-stage2
rm -rf "$b3" "$b2"
trap 'rm -rf "$b3" "$b2"' EXIT
cp -a build "$b3"
# Only the ritz1-compiled half is rebuilt: the `_sh` objects, ritz1's and the
# self-hosted link's ritzlib objects alike.  The non-`_sh` ritzlib objects and
# the runtime shim are shared from the first build.
find "$b3" -maxdepth 1 \( -name '*_sh.ll' -o -name '*_sh.o' -o -name '*_sh.d' -o -name 'ritz1' \) -delete

echo "=== stage 3: ritz1 built by ritz1 ==="
# clang warns once per module about the target triple; show make's output
# only when it fails.
if ! make -s -j"$(nproc)" BUILD_DIR="$b3" RITZ1="$stage2" RITZ1_SELFHOSTED="$b3/ritz1_stage3" \
        "$b3/ritz1_stage3" > "$b3/stage3.log" 2>&1; then
    tail -40 "$b3/stage3.log" >&2
    echo "check_fixed_point: building stage 3 failed" >&2
    exit 2
fi

s2="$(sha256sum < "$stage2" | cut -d' ' -f1)"
s3="$(sha256sum < "$b3/ritz1_stage3" | cut -d' ' -f1)"
echo "stage 2 $s2"
echo "stage 3 $s3"

# Every module's IR is compared, not only when the binaries differ: a
# difference the link happens to hide is still a compiler that does not
# rebuild itself.
n=0
differ=()
for ll in "$b3"/*_sh.ll; do
    n=$((n + 1))
    cmp -s "$ll" "build/${ll##*/}" || differ+=("${ll##*/}")
done
if (( ${#differ[@]} )); then
    printf '  differs: %s\n' "${differ[@]}"
    echo "✗ stage 2 != stage 3: ${#differ[@]} of $n modules differ; first differing module: ${differ[0]}" >&2
    exit 1
fi
if [[ "$s2" == "$s3" ]]; then
    echo "✓ stage 2 == stage 3 ($n modules)"
    exit 0
fi
if [[ "$(head -c 64 build/ritz1.seeded 2>/dev/null)" != "$s2" ]]; then
    echo "✗ stage 2 != stage 3: every module's IR is identical; the ritz1 link differs" >&2
    exit 1
fi

echo "=== stage 2 is seeded: relinking it here from its own IR ==="
cp -a build "$b2"
find "$b2" -maxdepth 1 \( -name '*_sh.o' -o -name '*_sh.d' \) -delete
if ! make -s -j"$(nproc)" BUILD_DIR="$b2" RITZ1="$stage2" RITZ1_SELFHOSTED="$b2/ritz1_stage2" \
        "$b2/ritz1_stage2" > "$b2/stage2.log" 2>&1; then
    tail -40 "$b2/stage2.log" >&2
    echo "check_fixed_point: relinking stage 2 failed" >&2
    exit 2
fi
r2="$(sha256sum < "$b2/ritz1_stage2" | cut -d' ' -f1)"
echo "stage 2 relinked $r2"
if [[ "$r2" != "$s3" ]]; then
    echo "✗ stage 2 relinked here != stage 3: every module's IR is identical; the ritz1 link differs" >&2
    exit 1
fi
echo "✓ stage 2 == stage 3 ($n modules; seeded stage 2 relinked here)"
