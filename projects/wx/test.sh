#!/usr/bin/env bash
# wx's host checks that need no Wine and no MinGW: the generated enums are the
# table's, and wine/check_thunks.py refuses each kind of wrong thunk. The DLLs
# themselves are checked at the end of wine/build.sh.
set -u
cd "$(dirname "$0")" || exit 1
exec python3 -m pytest -q -p no:cacheprovider tests
