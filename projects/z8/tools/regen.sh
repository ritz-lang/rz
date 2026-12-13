#!/bin/bash
# Generate z8's parser from grammars/z8.grammar with ritzgen, into lib/js/
# (parser.ritz and tokens_gen.ritz). With --check, generate into a scratch
# directory and fail if the committed files differ: they are never edited by
# hand (docs/DESIGN.md §2), so a difference is a stale regen or a hand edit.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
RITZ=$(cd "$HERE/../ritz" && pwd)
RITZGEN=$RITZ/tools/ritzgen
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Built by the compiler z8 is tested with (RZ_TEST_COMPILER, set by `rz
# test`): the builder image's ritz0 can't build it.
if ! RITZ_PATH=$RITZ python3 "$RITZ/build.py" build "$RITZGEN" \
        --compiler "${RZ_TEST_COMPILER:-ritz0}" > "$WORK/build.log" 2>&1; then
    echo "FAIL: ritzgen does not build:" >&2
    tail -n 20 "$WORK/build.log" >&2
    exit 1
fi
# Where that build linked ritzgen: not under its own build/ when the tree
# reaches it through a symlink (the builder's workspace, build_pipeline's
# get_output_dir).
GEN=$(cd "$RITZ" && python3 -c '
import sys
from pathlib import Path
from build_pipeline import get_output_dir
pkg = Path(sys.argv[1])
print(get_output_dir(pkg.resolve(), {"name": "debug"}, invoked_as=pkg) / "ritzgen")
' "$RITZGEN") || { echo "FAIL: no output dir for ritzgen" >&2; exit 1; }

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
