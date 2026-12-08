#!/bin/bash
# Generate z8's parser from grammars/z8.grammar with ritzgen, into lib/js/
# (parser.ritz and tokens_gen.ritz). With --check, generate into a scratch
# directory and fail if the committed files differ: they are never edited by
# hand (docs/DESIGN.md §2), so a difference is a stale regen or a hand edit.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
RITZ=$(cd "$HERE/../ritz" && pwd)
GEN=$RITZ/tools/ritzgen/build/debug/ritzgen
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

if ! RITZ_PATH=$RITZ python3 "$RITZ/build.py" build "$RITZ/tools/ritzgen" >/dev/null 2>&1; then
    echo "FAIL: ritzgen does not build" >&2
    exit 1
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
"$GEN" "$HERE/grammars/z8.grammar" --output-dir "$WORK" >/dev/null
mv "$WORK/tokens.ritz" "$WORK/tokens_gen.ritz"

drift=0
for f in parser.ritz tokens_gen.ritz; do
    if [ "$CHECK" -eq 1 ]; then
        if ! cmp -s "$WORK/$f" "$HERE/lib/js/$f"; then
            echo "FAIL: lib/js/$f has drifted from grammars/z8.grammar; run tools/regen.sh" >&2
            drift=1
        fi
    else
        cp "$WORK/$f" "$HERE/lib/js/$f"
        echo "Generated lib/js/$f"
    fi
done
exit $drift
