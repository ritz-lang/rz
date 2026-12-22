#!/usr/bin/env bash
# Make the Wine fork's source tree: the pinned upstream commit, patches/, and
# the syscall table's numbers, as commits whose ids are the same on every host.
#
#   prepare.sh SRC_DIR WX_SYSCALLS TABLE
#
# SRC_DIR is created, or reset if an earlier run made it. WX_SYSCALLS is the
# built wx-syscalls tool and TABLE the syscalls.tsv it numbers the fork from.
# RZ_WINE_URL names another repository to fetch the pinned commit from, such as
# a local clone. Fails unless the result is pin.sh's FORK_COMMIT.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$here/pin.sh"
[ $# -eq 3 ] || { echo "usage: prepare.sh SRC_DIR WX_SYSCALLS TABLE" >&2; exit 2; }
src="$1"
tool="$2"
table="$3"
marker=rz-wine-fork     # in .git: this tree is ours to reset

if [ -e "$src" ] && [ ! -e "$src/.git/$marker" ]; then
    echo "prepare.sh: $src exists and is not a tree this script made" >&2
    exit 1
fi
if [ ! -e "$src" ]; then
    git init -q "$src"
    touch "$src/.git/$marker"
fi

# Nothing of the host's git configuration may reach a commit id.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME="rz wx" GIT_AUTHOR_EMAIL="wx@localhost"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
fork() { git -C "$src" -c core.autocrlf=false -c commit.gpgsign=false "$@"; }

fork cat-file -e "$WINE_COMMIT^{commit}" 2>/dev/null ||
    fork fetch -q --depth 1 "${RZ_WINE_URL:-$WINE_URL}" "$WINE_COMMIT"
rm -rf "$src/.git/rebase-apply"
fork checkout -q -f --detach "$WINE_COMMIT"
fork clean -qfdx
fork am -q --committer-date-is-author-date "$here"/patches/*.patch

"$tool" wine "$table" "$src"
date="$(fork show -s --format=%aI HEAD)"
GIT_AUTHOR_DATE="$date" GIT_COMMITTER_DATE="$date" \
    fork commit -q -a -m "ntdll, win32u: Number the syscalls as rz's syscall table does."

head="$(fork rev-parse HEAD)"
if [ "$head" != "$FORK_COMMIT" ]; then
    echo "prepare.sh: the fork is $head, but pin.sh says $FORK_COMMIT" >&2
    exit 1
fi
