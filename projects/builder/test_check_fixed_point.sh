#!/usr/bin/env bash
# Self-test for check_fixed_point.sh, on a fake ritz1 tree in a temp dir.
#
#   bash projects/builder/test_check_fixed_point.sh
#
# The fake tree has what the check relies on and nothing else: build/ritz1
# (stage 2, here a shell script that "compiles" a module by printing it), the
# stage-2 `_sh.ll` it made, and a Makefile with ritz1's BUILD_DIR / RITZ1 /
# RITZ1_SELFHOSTED interface.  Two knobs make stage 3 differ from stage 2:
# FP_NOISE_MODULE makes the compiler emit one module differently, and
# FP_NOISE_LINK makes the link differ while every module's IR matches.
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
    cat > "$t/build/ritz1" <<'EOF'
#!/bin/sh
cat "$1"
if [ "${FP_NOISE_MODULE:-}" = "$(basename "$1" .ritz)" ]; then echo noise; fi
EOF
    chmod +x "$t/build/ritz1"
    cat > "$t/Makefile" <<'EOF'
BUILD_DIR ?= build
RITZ1 ?= build/ritz1
RITZ1_SELFHOSTED ?= $(BUILD_DIR)/ritz1
MODULES = a b c

$(BUILD_DIR)/%_sh.ll: src/%.ritz
	$(RITZ1) $< > $@

$(RITZ1_SELFHOSTED): $(patsubst %,$(BUILD_DIR)/%_sh.ll,$(MODULES))
	{ cat build/ritz1; if [ -n "$(FP_NOISE_LINK)" ]; then echo '# noise'; fi; } > $@
	chmod +x $@
EOF
    local m
    for m in a b c; do "$t/build/ritz1" "$t/src/$m.ritz" > "$t/build/${m}_sh.ll"; done
}

# expect <name> <want-status> <want-text> [ENV=value ...]
expect() {
    local name="$1" want="$2" text="$3"
    shift 3
    local t="$tmp/$name"
    make_tree "$t"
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
    elif [[ -e "$t/build-stage3" ]]; then
        echo "FAIL $name: build-stage3 left behind"; fails=$((fails + 1))
    else
        echo "ok   $name"
    fi
}

expect identical 0 "✓ stage 2 == stage 3 (3 modules)"
expect module-differs 1 "first differing module: b_sh.ll" FP_NOISE_MODULE=b
expect only-module-named 1 "1 of 3 modules differ" FP_NOISE_MODULE=c
expect link-differs 1 "every module's IR is identical; the ritz1 link differs" FP_NOISE_LINK=1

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
