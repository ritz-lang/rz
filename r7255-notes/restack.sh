#!/bin/bash
# restack.sh: move my one squashed commit onto 7114's head (which holds 7252 and 7108).
set -e
OLD=$(cat $TMPDIR/stack)
git add -A projects; git diff --cached --quiet || git commit -qm wip
git push -q --force-with-lease origin HEAD:refs/heads/ritz-task-7255
MSG=$(git log --format=%s --reverse $OLD..HEAD | head -1)
git reset -q --soft $OLD; git commit -qm "$MSG"; MINE=$(git rev-parse HEAD)
git fetch -q origin ritz-task-7114; B=$(git rev-parse FETCH_HEAD)
git checkout -q -B ritz-task-7255 $B; echo $B > $TMPDIR/stack
git cherry-pick $MINE > $TMPDIR/pick.log 2>&1 || { grep CONFLICT $TMPDIR/pick.log; echo "MINE=$MINE"; exit 1; }
git push -q --force-with-lease origin HEAD:refs/heads/ritz-task-7255; echo "on $B"
