#!/bin/bash
# Push the branch, only when on it with no rebase under way and nothing of mine missing.
g=$(git rev-parse --git-dir)
[ -d "$g/rebase-merge" ] || [ -d "$g/rebase-apply" ] && { echo "NOT PUSHED: rebase under way"; exit 1; }
[ "$(git branch --show-current)" = ritz-task-7114 ] || { echo "NOT PUSHED: not on the branch"; exit 1; }
[ -f projects/harland/svc/src/svc_user_caps.ritz ] || { echo "NOT PUSHED: my files are missing"; exit 1; }
git push -q --force-with-lease origin HEAD:refs/heads/ritz-task-7114 && echo "pushed $(git rev-parse --short HEAD)"
