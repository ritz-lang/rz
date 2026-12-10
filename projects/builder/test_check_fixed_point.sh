#!/usr/bin/env bash
# Self-test for check_fixed_point.sh, on a fake ritz1 tree in a temp dir.
#
#   bash projects/builder/test_check_fixed_point.sh
#
# The fake tree has what the check relies on and nothing else: build/ritz1
# (stage 2, here a shell script that "compiles" a module by printing it, with
# the objects it was linked from appended after its `exit`), the stage-2
# `_sh.ll` and `_sh.o` it made, and a Makefile with ritz1's BUILD_DIR / RITZ1
# / RITZ1_SELFHOSTED interface.  Three knobs make stage 3 differ from stage
# 2: FP_NOISE_MODULE makes the compiler emit one module differently,
# FP_NOISE_LINK makes every link differ (by its build directory) while every
# module's IR matches, and FP_TOOLS names the clang and ld in every object
# and link, so a stage 2 built by other tools differs from a stage 3 built
# here.  `seed` installs such a stage 2 the way toolchain_gate.py seeds a
# published build tree, marker and all.
# Exit 0 when every case gives the expected status and output.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECK="$HERE/check_fixed_point.sh"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fails=0

indent() { while IFS= read -r line; do printf '    %s\n' "$line"; done <<< "$1"; }

make_tree() {
    local t="$1"
    mkdir -p "$t/src" "$t/build"
    printf 'fn a\n' > "$t/src/a.ritz"
    printf 'fn b\n' > "$t/src/b.ritz"
    printf 'fn c\n' > "$t/src/c.ritz"
    # The runtime every link starts with, like ritz_start.x86_64.o.
    cat > "$t/build/start.o" <<'EOF'
#!/bin/sh
cat "$1"
if [ "${FP_NOISE_MODULE:-}" = "$(basename "$1" .ritz)" ]; then echo noise; fi
exit 0
EOF
    cat > "$t/Makefile" <<'EOF'
BUILD_DIR ?= build
RITZ1 ?= build/ritz1
RITZ1_SELFHOSTED ?= $(BUILD_DIR)/ritz1
MODULES = a b c
FP_TOOLS ?= here
.SECONDARY:

$(BUILD_DIR)/%_sh.ll: src/%.ritz $(RITZ1)
	$(RITZ1) $< > $@

$(BUILD_DIR)/%_sh.o: $(BUILD_DIR)/%_sh.ll
	{ cat $<; echo '# compiled by $(FP_TOOLS)'; } > $@

$(RITZ1_SELFHOSTED): $(patsubst %,$(BUILD_DIR)/%_sh.o,$(MODULES))
	{ cat $(BUILD_DIR)/start.o $^; echo '# linked by $(FP_TOOLS)'; \
	  if [ -n "$(FP_NOISE_LINK)" ]; then echo '# noise $(BUILD_DIR)'; fi; } > $@
	chmod +x $@
EOF
    local m
    chmod +x "$t/build/start.o"
    for m in a b c; do "$t/build/start.o" "$t/src/$m.ritz" > "$t/build/${m}_sh.ll"; done
    make -s -C "$t" build/ritz1 RITZ1=build/start.o FP_TOOLS="${2:-here}"
}

# seed <tree>: stage 2 as a published build tree carries it, built by the
# publisher's clang and ld, installed as toolchain_gate.py's seed_build_tree
# installs it: one mtime on every file, and the marker.
seed() {
    make_tree "$1" elsewhere
    sha256sum < "$1/build/ritz1" | cut -d' ' -f1 > "$1/build/ritz1.seeded"
    touch "$1"/build/*
}

# expect <name> <want-status> <want-text> [ENV=value ...]
expect() {
    local name="$1" want="$2" text="$3"
    shift 3
    local t="$tmp/$name"
    "${TREE:-make_tree}" "$t"
    local before after out rc=0
    before="$(cd "$t/build" && sha256sum ./* | sort)"
    out="$(env "$@" bash "$CHECK" "$t" 2>&1)" || rc=$?
    after="$(cd "$t/build" && sha256sum ./* | sort)"
    if [[ "$rc" != "$want" ]]; then
        echo "FAIL $name: exit $rc, want $want"; indent "$out"; fails=$((fails + 1))
    elif [[ "$out" != *"$text"* ]]; then
        echo "FAIL $name: output lacks '$text'"; indent "$out"; fails=$((fails + 1))
    elif [[ "$before" != "$after" ]]; then
        echo "FAIL $name: build/ changed"; fails=$((fails + 1))
    elif [[ -e "$t/build-stage3" || -e "$t/build-stage2" ]]; then
        echo "FAIL $name: a scratch build directory left behind"; fails=$((fails + 1))
    else
        echo "ok   $name"
    fi
}

expect identical 0 "✓ stage 2 == stage 3 (3 modules)"
expect module-differs 1 "first differing module: b_sh.ll" FP_NOISE_MODULE=b
expect only-module-named 1 "1 of 3 modules differ" FP_NOISE_MODULE=c
expect link-differs 1 "every module's IR is identical; the ritz1 link differs" FP_NOISE_LINK=1

# A seeded stage 2 was linked by the publisher's tools: it is relinked here
# from its own IR, and stage 3 must be that relink, byte for byte.
TREE=seed expect seeded-relinked 0 "✓ stage 2 == stage 3 (3 modules; seeded stage 2 relinked here)"
TREE=seed expect seeded-link-differs 1 "stage 2 relinked here != stage 3" FP_NOISE_LINK=1
TREE=seed expect seeded-module-differs 1 "first differing module: a_sh.ll" FP_NOISE_MODULE=a
# Without the marker, or with one naming other bytes, a stage 2 another
# linker made is a link difference, as before.
unmarked() { seed "$1"; mv "$1/build/ritz1.seeded" "$1.marker"; }
TREE=unmarked expect unseeded-other-linker 1 "the ritz1 link differs"
stale() { seed "$1"; echo 0000 > "$1/build/ritz1.seeded"; }
TREE=stale expect stale-marker 1 "the ritz1 link differs"

# No stage 2 to start from, and a stage 3 that does not build: setup errors.
t="$tmp/no-stage2"; make_tree "$t"; mv "$t/build/ritz1" "$tmp/no-stage2-ritz1"
rc=0; out="$(bash "$CHECK" "$t" 2>&1)" || rc=$?
if [[ "$rc" == 2 && "$out" == *"build/ritz1 missing"* ]]; then echo "ok   no-stage2"
else echo "FAIL no-stage2: exit $rc"; indent "$out"; fails=$((fails + 1)); fi

t="$tmp/stage3-fails"; make_tree "$t"; mv "$t/src/c.ritz" "$tmp/stage3-fails-c.ritz"
rc=0; out="$(bash "$CHECK" "$t" 2>&1)" || rc=$?
if [[ "$rc" == 2 && "$out" == *"building stage 3 failed"* ]]; then echo "ok   stage3-fails"
else echo "FAIL stage3-fails: exit $rc"; indent "$out"; fails=$((fails + 1)); fi

if (( fails )); then
    echo "✗ test_check_fixed_point: $fails case(s) failed" >&2
    exit 1
fi
echo "✓ test_check_fixed_point: every case passed"
