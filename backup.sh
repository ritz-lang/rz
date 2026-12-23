#!/bin/bash
# backup.sh <message>: commit the dev clone's work and push it to the wip ref on the server
git -C $TMPDIR/dev add -A; git -C $TMPDIR/dev commit -qm "$1"
cd /home/aaron/dev/ritz-lang/rz-task-6555 && git fetch -q $TMPDIR/dev HEAD && git push -q origin +FETCH_HEAD:refs/wip/ritz-task-6555 && git ls-remote origin refs/wip/ritz-task-6555
