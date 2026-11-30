#!/usr/bin/env bash
# Compile every example in the rule book, under each compiler that is built,
# and check the book's wiring. smoke-plan.sh runs every test-*.sh in a changed
# skill directory, so a rule page edited in a room is compiled before it is
# pushed. `make -C projects/ritz tools-unit` runs the same tests in the gate.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
exec python3 -m pytest -q -p no:cacheprovider projects/ritz/tools/test_ritz_review.py \
    -k "rule_book or wiring or comment_rule"
