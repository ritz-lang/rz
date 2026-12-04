#!/usr/bin/env bash
# Regenerate the protocol v2 transcripts in this directory from a real git.
#
# A fixed-date origin with two branches and an annotated tag is cloned over
# file:// with protocol.version=2, and then fetched from after one more
# commit, and fetched into a clone that has diverged by 40 commits. `--upload-pack` wraps git-upload-pack in `tee`, so each session's
# client bytes land in <name>.req and the server's in <name>.resp, unedited.
set -euo pipefail

out=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

export GIT_AUTHOR_NAME=Deckard GIT_AUTHOR_EMAIL=deckard@example.com
export GIT_COMMITTER_NAME=Deckard GIT_COMMITTER_EMAIL=deckard@example.com
export GIT_AUTHOR_DATE='2026-01-01T00:00:00Z' GIT_COMMITTER_DATE='2026-01-01T00:00:00Z'
export GIT_CONFIG_NOSYSTEM=1 HOME="$work"
git config --global init.defaultBranch main
git config --global protocol.version 2

git init -q "$work/origin"
cd "$work/origin"
echo one > a.txt && git add a.txt && git commit -qm one
echo two > b.txt && git add b.txt && git commit -qm two
git tag -a v1 -m 'release one'
git branch topic
cd "$work"

tee_pack() {
    printf '#!/bin/sh\ntee "%s/%s.req" | git-upload-pack "$@" | tee "%s/%s.resp"\n' \
        "$work" "$1" "$work" "$1" > "$work/up-$1"
    chmod +x "$work/up-$1"
}

tee_pack clone
git clone -q --no-local --upload-pack="$work/up-clone" "file://$work/origin" clone

cd "$work/origin"
echo three > c.txt && git add c.txt && git commit -qm three
cd "$work/clone"
tee_pack fetch
git fetch -q --upload-pack="$work/up-fetch" origin

# A clone with 40 commits the origin lacks: its first batches of haves are
# all unknown to the server, so negotiation takes several rounds. The
# consecutive negotiator walks newest first; the default one (skipping) would
# offer the remote-tracking tips first and finish in one.
git clone -q --no-local "file://$work/origin" "$work/diverged"
cd "$work/diverged"
for i in $(seq 1 40); do
    stamp="2026-01-02T00:00:$(printf %02d "$i")Z"
    echo "$i" > local.txt && git add local.txt
    GIT_AUTHOR_DATE=$stamp GIT_COMMITTER_DATE=$stamp git commit -qm "local $i"
done
cd "$work/origin"
echo four > d.txt && git add d.txt && git commit -qm four
cd "$work/diverged"
tee_pack negotiate
git -c fetch.negotiationAlgorithm=consecutive fetch -q --upload-pack="$work/up-negotiate" origin

for name in clone fetch negotiate; do
    cp "$work/$name.req" "$work/$name.resp" "$out"/
done
