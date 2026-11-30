#!/bin/sh
# Regenerate the index fixtures the Ritz tests read. Each fixture is an index
# file real git wrote, plus the `git ls-files --stage` listing of the same
# repository, so the codec is checked against git itself and not against a
# hand-built expectation. Stat fields are not reproducible, so the committed
# bytes are the fixture; this script records how they were made.
#
# Run from the deckard package root:  sh test/differential/make_indexes.sh
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=$(CDPATH= cd -- "$here/../data" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

export GIT_AUTHOR_NAME=deckard GIT_AUTHOR_EMAIL=deckard@example.com
export GIT_COMMITTER_NAME=deckard GIT_COMMITTER_EMAIL=deckard@example.com
export GIT_AUTHOR_DATE='2001-02-03T04:05:06 +0000'
export GIT_COMMITTER_DATE='2001-02-03T04:05:06 +0000'

# The shared worktree: regular, executable and symlink entries, plus nesting.
populate() {
    mkdir -p src/deep
    printf 'read me\n' > README
    printf '#!/bin/sh\necho hi\n' > run.sh
    chmod +x run.sh
    ln -s README link
    printf 'a\n' > src/a.txt
    printf 'b\n' > src/deep/b.txt
}

# version 2
repo="$work/v2"
git init -q "$repo"
(
    cd "$repo"
    populate
    git add README run.sh link src/a.txt src/deep/b.txt
    cp .git/index "$out/index.v2"
    git ls-files --stage > "$out/index.v2.ls-files"
)

# version 3: skip-worktree and intent-to-add set the extended flags
repo="$work/v3"
git init -q "$repo"
(
    cd "$repo"
    git config index.version 3
    populate
    git add README run.sh link src/a.txt src/deep/b.txt
    git update-index --skip-worktree src/a.txt
    printf 'later\n' > added.txt
    git add -N added.txt
    cp .git/index "$out/index.v3"
    git ls-files --stage > "$out/index.v3.ls-files"
)

# version 4: prefix-compressed paths
repo="$work/v4"
git init -q "$repo"
(
    cd "$repo"
    git config index.version 4
    populate
    git add README run.sh link src/a.txt src/deep/b.txt
    cp .git/index "$out/index.v4"
    git ls-files --stage > "$out/index.v4.ls-files"
)

# TREE extension: `git write-tree` records a valid cached tree
repo="$work/tree"
git init -q "$repo"
(
    cd "$repo"
    populate
    git add README run.sh link src/a.txt src/deep/b.txt
    git write-tree > /dev/null
    cp .git/index "$out/index.tree"
    git ls-files --stage > "$out/index.tree.ls-files"
)

# REUC extension: an unresolved merge keeps stages 1, 2 and 3; resolving and
# adding the path records those stages in resolve-undo.
repo="$work/reuc"
git init -q "$repo"
(
    cd "$repo"
    printf 'base\n' > conf
    git add conf
    git commit -qm base
    git checkout -q -b side
    printf 'side\n' > conf
    git commit -qam side
    git checkout -q master
    printf 'main\n' > conf
    git commit -qam main
    if git merge side >/dev/null 2>&1; then
        echo "expected a conflict" >&2
        exit 1
    fi
    cp .git/index "$out/index.conflict"
    git ls-files --stage > "$out/index.conflict.ls-files"
    printf 'resolved\n' > conf
    git add conf
    cp .git/index "$out/index.reuc"
    git ls-files --stage > "$out/index.reuc.ls-files"
)

# SHA-256 object format: 32-byte object IDs and a 32-byte checksum.
repo="$work/sha256"
git init -q --object-format=sha256 "$repo"
(
    cd "$repo"
    populate
    git add README run.sh link src/a.txt src/deep/b.txt
    cp .git/index "$out/index.sha256"
    git ls-files --stage > "$out/index.sha256.ls-files"
)

echo "wrote fixtures to $out"
