#!/bin/sh
# Regenerate the merge fixtures the Ritz merge tests read, with real git as
# the oracle. Run from the deckard package root:
#
#     sh test/differential/merge_corpus.sh [seed]
#
# It writes two fixture repositories under test/data, each an `objects/pack`
# git packed plus an `answers` file git wrote:
#
#   merge-bases/    a generated commit history: a hand-built criss-cross,
#                   then random forks and merges (octopus merges, several
#                   roots, and runs of equal and out-of-order committer
#                   dates included). Each answer line is
#                   `<one> <two> [<base>...]`, the bases in the order
#                   `git merge-base --all` prints them; none for unrelated
#                   commits.
#   tree-merges/    random base/ours/theirs trees: files, executables,
#                   symlinks, gitlinks and nested directories, mutated so
#                   sides agree, differ, delete, and turn a file into a
#                   directory or back. Each case is
#                   `merge <base> <ours> <theirs>`, the `git ls-files
#                   --stage` lines `git read-tree -m -i --aggressive` leaves,
#                   then `end`.
#
# The histories have no commit-graph, so git's merge-base walk orders
# commits by committer date, as Deckard's does. The fixtures are committed,
# so the tests need no git and run in a fraction of the time this takes.
set -eu

seed=${1:-5689}
GIT=${GIT:-git}
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
data=$(CDPATH= cd -- "$here/../data" && pwd)

export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export GIT_AUTHOR_NAME=deckard GIT_AUTHOR_EMAIL=deckard@example.com
export GIT_COMMITTER_NAME=deckard GIT_COMMITTER_EMAIL=deckard@example.com
export GIT_AUTHOR_DATE='1700000000 +0000'

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT


# commit <time> [<parent>...]: a commit over the empty tree, committed <time>
# seconds after 1600000000, its ID printed.
commit() {
    when=$1
    shift
    set -- $(for p in "$@"; do printf -- '-p %s ' "$p"; done)
    GIT_COMMITTER_DATE="$((1600000000 + when)) +0000" $GIT commit-tree "$@" -m "c$when" "$empty"
}

# A generated history, then git's answer for pairs of it.
merge_bases_corpus() {
    # The criss-cross: two merges of the same pair, each merged again.
    r=$(commit 1000)
    a=$(commit 1010 "$r")
    b=$(commit 1020 "$r")
    c=$(commit 1030 "$a" "$b")
    d=$(commit 1040 "$b" "$a")
    e=$(commit 1050 "$c")
    f=$(commit 1060 "$d")
    n=0
    for id in "$r" "$a" "$b" "$c" "$d" "$e" "$f"; do
        eval "c_$n=$id"
        n=$((n + 1))
    done

    # A random DAG on top. Each line of the plan is `<date> <parent index>...`;
    # index k is the commit in $c_k, counted from 0, and a plan never names a
    # later commit. Dates mostly rise; some repeat or go backwards (skew).
    awk -v seed="$seed" -v base=7 'BEGIN {
        srand(seed)
        n = 150
        date = 2000
        for (i = 0; i < n; i++) {
            have = base + i
            u = rand()
            if (u < 0.15) step = 0
            else if (u < 0.22) step = -int(rand() * 40)
            else step = 1 + int(rand() * 30)
            date += step
            u = rand()
            if (u < 0.04) { print date; continue }       # another root
            if (u < 0.30) parents = 2
            else if (u < 0.34) parents = 3
            else parents = 1
            line = date
            for (p = 0; p < parents; p++) {
                # Lean towards recent commits so branches stay alive.
                if (rand() < 0.7) pick = have - 1 - int(rand() * 12)
                else pick = int(rand() * have)
                if (pick < 0) pick = 0
                line = line " " pick
            }
            print line
        }
    }' > "$work/plan"

    while read -r when picks; do
        parents=""
        for k in $picks; do
            eval "parents=\"\$parents \$c_$k\""
        done
        # shellcheck disable=SC2086 # the parents are separate words
        id=$(commit "$when" $(printf '%s\n' $parents | awk '!seen[$0]++'))
        eval "c_$n=$id"
        n=$((n + 1))
    done < "$work/plan"

    count=$n
    {
        printf '%s %s\n' "$e" "$f"
        printf '%s %s\n' "$c" "$d"
        printf '%s %s\n' "$a" "$b"
        printf '%s %s\n' "$a" "$c"
        printf '%s %s\n' "$f" "$f"
        awk -v seed="$seed" -v n="$count" 'BEGIN {
            srand(seed + 1)
            for (i = 0; i < 300; i++) {
                x = int(rand() * n)
                if (rand() < 0.6) y = n - 1 - int(rand() * 40)
                else y = int(rand() * n)
                if (y < 0) y = 0
                print x, y
            }
        }' | while read -r x y; do
            eval "printf '%s %s\\n' \"\$c_$x\" \"\$c_$y\""
        done
    } > "$work/pairs"

    while read -r one two; do
        bases=$($GIT merge-base --all "$one" "$two" | tr '\n' ' ') || bases=""
        printf '%s %s %s\n' "$one" "$two" "$bases" | sed 's/ *$//'
    done < "$work/pairs" > answers
}

# Random trees, then the index git's tree-level merge leaves for each case.
tree_merges_corpus() {
    blobs=""
    for word in alpha beta gamma delta epsilon; do
        blobs="$blobs $(printf '%s\n' "$word" | $GIT hash-object -w --stdin)"
    done
    gitlink=$(commit 999)

    # Random cases: one line per tree entry, `<case> <side> <mode> <blob#> <path>`.
    # Sides are 0 base, 1 ours, 2 theirs. A tree's paths never clash: a name is
    # a file or a directory within one tree, never both.
    awk -v seed="$seed" 'function pick_mode(   u) {
            u = rand()
            if (u < 0.70) return "100644"
            if (u < 0.85) return "100755"
            if (u < 0.97) return "120000"
            return "160000"
        }
        # A fresh node at depth d: kind 0 absent, 1 file, 2 directory.
        function fresh(id, d,   u, k) {
            u = rand()
            if (u < 0.25) { kind[id] = 0; return }
            if (u < 0.70 || d >= 2) {
                kind[id] = 1; mode[id] = pick_mode(); blob[id] = int(rand() * 5)
                return
            }
            kind[id] = 2
            for (k = 0; k < 3; k++) fresh(id "/" names[k], d + 1)
        }
        function copy(from, to,   k) {
            kind[to] = kind[from]; mode[to] = mode[from]; blob[to] = blob[from]
            if (kind[from] == 2)
                for (k = 0; k < 3; k++) copy(from "/" names[k], to "/" names[k])
        }
        # A side derived from the base node at depth d.
        function mutate(from, to, d,   u, k) {
            if (rand() < 0.55) { copy(from, to); return }
            if (kind[from] == 0) { fresh(to, d); return }
            u = rand()
            if (kind[from] == 1) {
                copy(from, to)
                if (u < 0.40) blob[to] = int(rand() * 5)
                else if (u < 0.60) mode[to] = pick_mode()
                else if (u < 0.80) kind[to] = 0
                else if (d < 2) {
                    kind[to] = 2
                    for (k = 0; k < 3; k++) fresh(to "/" names[k], d + 1)
                }
                return
            }
            if (u < 0.70) {
                kind[to] = 2
                for (k = 0; k < 3; k++) mutate(from "/" names[k], to "/" names[k], d + 1)
            } else if (u < 0.85) {
                kind[to] = 0
            } else {
                kind[to] = 1; mode[to] = pick_mode(); blob[to] = int(rand() * 5)
            }
        }
        function emit(c, side, id, path,   k) {
            if (kind[id] == 1) print c, side, mode[id], blob[id], path
            if (kind[id] == 2)
                for (k = 0; k < 3; k++) emit(c, side, id "/" names[k], path "/" names[k])
        }
        BEGIN {
            srand(seed + 2)
            split("a b.c d e f", top, " ")
            names[0] = "x"; names[1] = "y-z"; names[2] = "y"
            for (c = 0; c < 120; c++) {
                for (t = 1; t <= 5; t++) {
                    n = top[t]
                    if (c % 10 == 9) kind["0:" n] = 0
                    else fresh("0:" n, 0)
                    mutate("0:" n, "1:" n, 0)
                    if (rand() < 0.2) copy("1:" n, "2:" n)
                    else mutate("0:" n, "2:" n, 0)
                    for (side = 0; side < 3; side++) emit(c, side, side ":" n, n)
                }
            }
        }' > "$work/trees"

    # tree <case> <side>: write that side's tree and print its ID.
    tree() {
        rm -f "$work/index"
        awk -v c="$1" -v s="$2" -v blobs="$blobs" -v link="$gitlink" '
            BEGIN { split(blobs, b, " ") }
            $1 == c && $2 == s {
                if ($3 == "160000") print $3, "commit", link "\t" $5
                else print $3, "blob", b[$4 + 1] "\t" $5
            }' "$work/trees" |
            GIT_INDEX_FILE="$work/index" $GIT update-index --add --index-info
        GIT_INDEX_FILE="$work/index" $GIT write-tree --missing-ok
    }

    c=0
    while [ "$c" -lt 120 ]; do
        base=$(tree "$c" 0)
        ours=$(tree "$c" 1)
        theirs=$(tree "$c" 2)
        printf 'merge %s %s %s\n' "$base" "$ours" "$theirs"
        rm -f "$work/merged"
        GIT_INDEX_FILE="$work/merged" $GIT read-tree -m -i --aggressive "$base" "$ours" "$theirs"
        GIT_INDEX_FILE="$work/merged" $GIT ls-files --stage
        printf 'end\n'
        c=$((c + 1))
    done > answers
}

# fixture <name>: run <name>_corpus in a fresh repository, then pack its
# objects and copy them and the answers to test/data/<name>.
fixture() {
    repo="$work/$1"
    $GIT init -q "$repo"
    (
        cd "$repo"
        $GIT config core.commitGraph false
        $GIT config gc.auto 0
        empty=$($GIT hash-object -w -t tree /dev/null)
        "$(echo "$1" | tr - _)_corpus"
        # No ref names these objects, so pack every one, not the reachable.
        $GIT cat-file --batch-all-objects --batch-check='%(objectname)' |
            $GIT pack-objects -q .git/objects/pack/pack > /dev/null
        $GIT prune-packed
    )
    out="$data/$1"
    rm -rf "$out"
    mkdir -p "$out/objects/pack"
    cp "$repo"/.git/objects/pack/pack-*.pack "$repo"/.git/objects/pack/pack-*.idx "$out/objects/pack/"
    cp "$repo/answers" "$out/answers"
}

fixture merge-bases
fixture tree-merges
