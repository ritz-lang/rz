#!/usr/bin/env bash
# projects/deckard/tools/monorepo_clone_check.sh - deckard clones this
# monorepo as git does.
#
#   monorepo_clone_check.sh [--deckard <binary>] [--commit <rev>] [--keep]
#
# Serves a bare mirror of <rev> (default HEAD) of this checkout over smart
# HTTP on 127.0.0.1 (monorepo_mirror.sh), then clones it with `deckard clone`
# and with `git clone`, and requires of deckard's clone:
#   - `git fsck --strict` accepts it;
#   - its working tree equals git's (`diff -r`, symlinks compared as links);
#   - its index (`git ls-files -s`), refs (`git for-each-ref`) and HEAD
#     equal git's;
#   - every path's type, mode bits and symlink target equal git's;
#   - `git status --porcelain` is empty.
# Prints the wall time and peak RSS of both clones. Hermetic: no network
# beyond localhost, no global or system git config. Needs the full history
# of the checkout (a CI checkout: fetch-depth 0) and python3.
#
# <binary> defaults to projects/deckard/build/release/deckard
# (`./rz build deckard --release`). --keep leaves the work directory.
#
# Exit: 0 every check passed; 1 a check failed; 2 bad arguments or setup.
set -euo pipefail

TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DECKARD_DIR="$(cd "$TOOLS_DIR/.." && pwd)"
REPO="$(git -C "$TOOLS_DIR" rev-parse --show-toplevel)"
# shellcheck source=monorepo_mirror.sh
source "$TOOLS_DIR/monorepo_mirror.sh"

DECKARD="$DECKARD_DIR/build/release/deckard"
COMMIT=HEAD
KEEP=0
LIFETIME=1800

usage() {
    echo "usage: monorepo_clone_check.sh [--deckard <binary>] [--commit <rev>] [--keep]" >&2
    exit 2
}
while (($#)); do
    case "$1" in
        --deckard) (($# >= 2)) || usage; DECKARD="$2"; shift 2 ;;
        --commit) (($# >= 2)) || usage; COMMIT="$2"; shift 2 ;;
        --keep) KEEP=1; shift ;;
        *) usage ;;
    esac
done
[[ -x "$DECKARD" ]] || { echo "monorepo_clone_check: no deckard binary at $DECKARD" >&2; exit 2; }
DECKARD="$(cd "$(dirname "$DECKARD")" && pwd)/$(basename "$DECKARD")"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/deckard-monorepo.XXXXXX")"
cleanup() {
    monorepo_stop
    if ((KEEP)); then
        echo "monorepo_clone_check: work directory kept at $WORK"
    else
        rm -rf "$WORK"
    fi
}
trap cleanup EXIT

# Neither client may read the user's or the system's configuration.
export HOME="$WORK/home" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export GIT_TERMINAL_PROMPT=0
mkdir -p "$HOME"

FAILED=0
fail() {
    echo "FAIL: $*"
    FAILED=1
}

# measure <out-file> <cmd>...: runs <cmd>, writes "<seconds> <peak-MB>" to
# <out-file>; the peak is the largest resident set of <cmd> or any process
# it waited for, as wait4(2) reports it.
measure() {
    python3 - "$@" <<'PY'
import resource, subprocess, sys, time
start = time.monotonic()
code = subprocess.run(sys.argv[2:]).returncode
seconds = time.monotonic() - start
peak_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
with open(sys.argv[1], "w") as out:
    out.write(f"{seconds:.1f} {peak_kb // 1024}\n")
sys.exit(code)
PY
}

monorepo_mirror "$WORK/served" "$REPO" "$COMMIT" >"$WORK/mirror.log" 2>&1 \
    || { echo "monorepo_clone_check: could not mirror $COMMIT"; cat "$WORK/mirror.log"; exit 2; }
monorepo_serve "$WORK/served" "$LIFETIME" || exit 2
URL="http://127.0.0.1:$MIRROR_PORT/rz.git"
SHA="$(git -C "$WORK/served/rz.git" rev-parse main)"
echo "monorepo_clone_check: $SHA served at $URL"

measure "$WORK/deckard.cost" "$DECKARD" clone "$URL" "$WORK/deckard" \
    || { echo "FAIL: deckard clone exited non-zero"; exit 1; }
measure "$WORK/git.cost" git clone -q "$URL" "$WORK/git" \
    || { echo "monorepo_clone_check: git clone failed"; exit 2; }
read -r DECKARD_S DECKARD_MB < "$WORK/deckard.cost"
read -r GIT_S GIT_MB < "$WORK/git.cost"
echo "deckard clone: ${DECKARD_S} s, ${DECKARD_MB} MB peak RSS"
echo "git clone:     ${GIT_S} s, ${GIT_MB} MB peak RSS"

D="$WORK/deckard" G="$WORK/git"

git -C "$D" fsck --strict --no-progress >"$WORK/fsck.log" 2>&1 \
    || { fail "git fsck --strict rejects deckard's clone"; cat "$WORK/fsck.log"; }

diff -r --no-dereference -x .git "$D" "$G" >"$WORK/tree.diff" 2>&1 \
    || { fail "the working trees differ"; head -40 "$WORK/tree.diff"; }

# same <what> <command>...: <command>'s output in deckard's clone equals
# its output in git's.
same() {
    local what="$1"; shift
    (cd "$D" && "$@") >"$WORK/d.out" 2>&1 || fail "$what: '$*' failed in deckard's clone"
    (cd "$G" && "$@") >"$WORK/g.out" 2>&1 || fail "$what: '$*' failed in git's clone"
    if ! cmp -s "$WORK/d.out" "$WORK/g.out"; then
        fail "$what differ"
        diff "$WORK/d.out" "$WORK/g.out" >"$WORK/same.diff" || true
        head -40 "$WORK/same.diff"
    fi
}
same "index entries (ls-files -s)" git ls-files -s
same "refs (for-each-ref)" git for-each-ref --format='%(refname) %(objectname) %(symref)'
same "HEAD" git symbolic-ref HEAD
same "HEAD commit" git rev-parse HEAD
same "upstream config" git config --get-regexp '^(remote|branch)\.'
# find(1) lists in directory order, which differs between the two clones.
listing() {
    find . -path ./.git -prune -o -printf '%y %m %l %P\n' | LC_ALL=C sort
}
same "types, modes and symlink targets" listing

STATUS="$(git -C "$D" status --porcelain)"
[[ -z "$STATUS" ]] || { fail "git status in deckard's clone is not clean"; head -20 <<<"$STATUS"; }

FILES="$(git -C "$D" ls-files | wc -l)"
if ((FAILED)); then
    echo "monorepo_clone_check: FAIL ($FILES files, $SHA)"
    exit 1
fi
echo "monorepo_clone_check: PASS ($FILES files, $SHA)"
