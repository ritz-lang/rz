#!/bin/bash
# End to end: generate a parser from test/support/js.grammar, build it with
# the host in test/support/js_host under the run's compiler, and check what
# it makes of each JavaScript-shaped source. The unit suites pin the
# generated text; this pins that it compiles and parses as JavaScript does.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
RITZ=$(cd "$HERE/../.." && pwd)
COMPILER=${RZ_TEST_COMPILER:-ritz0}
GEN=$PWD/ritzgen
[ -x "$GEN" ] || GEN=$HERE/build/debug/ritzgen

# By its real path: build.py keeps the outputs of a package it reaches
# through a symlink elsewhere.
WORK=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/src" "$WORK/gen"
cp "$HERE"/test/support/js_host/*.ritz "$WORK/src/"
"$GEN" "$HERE/test/support/js.grammar" --output-dir "$WORK/gen" >/dev/null
cp "$WORK/gen/parser.ritz" "$WORK/src/parser.ritz"
cp "$WORK/gen/tokens.ritz" "$WORK/src/tokens_gen.ritz"
cp "$WORK/gen/lexer_scan_gen.ritz" "$WORK/src/lexer_scan_gen.ritz"
cat > "$WORK/ritz.toml" <<'TOML'
[package]
name = "js_host"
version = "0.1.0"
description = "A parser ritzgen generated from js.grammar, and its host"

[[bin]]
name = "js_host"
path = "src/main.ritz"
TOML

if ! RITZ_PATH=$RITZ python3 "$RITZ/build.py" build "$WORK" --compiler "$COMPILER" \
        >"$WORK/build.log" 2>&1; then
    echo "the generated parser does not build under $COMPILER:"
    cat "$WORK/build.log"
    exit 1
fi

cat > "$WORK/expected" <<'OUT'
ok
error: unexpected token
ok
error: unexpected token
ok
ok
error: unterminated regex
ok
error: unterminated template
ok
error: not a parameter list
ok
error: unexpected token
ok
ok
error: not an assignment target
error: too deep
ok
ok
error: unexpected token
ok
error: unexpected token
error: unexpected token
OUT
"$WORK/build/debug/js_host" >"$WORK/got"
diff -u "$WORK/expected" "$WORK/got"
