#!/usr/bin/env bash
# The tests for /ritz-review and the rule book's wiring. smoke-plan.sh runs
# every test-*.sh in a changed skill directory, so a change here is checked.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
exec python3 -m pytest -q -p no:cacheprovider projects/ritz/tools/test_ritz_review.py
