#!/usr/bin/env bash
# Copy the part of git a package's tests run into <dest>, at its own paths.
#
#   bash projects/builder/collect_git.sh <dest>
#
# deckard's tests run real git beside deckard and compare the two: init,
# commit, clone, fetch and push over a path and over HTTP, and
# git-http-backend behind test/http_backend_server.py. The Dockerfile's
# `git` stage builds git from source without perl, python or gettext; this
# ships, from that install:
#
#   - /usr/bin/git, and every symlink to it: the dashed builtins a local
#     clone or push spawns (git-upload-pack, git-receive-pack) and
#     git-core/git;
#   - git-http-backend, and git-remote-http with its https symlink;
#   - the shared libraries all three load (collect_toolchain.sh);
#   - /usr/share/git-core/templates, which `git init` copies.
#
# The shell and perl commands git-core also holds, the daemon, scalar and
# the other helpers do not ship. The runtime stage copies <dest> over /;
# projects/builder/test.sh checks the result.
set -euo pipefail

dest="${1:?usage: collect_git.sh <dest>}"
core=/usr/libexec/git-core
here="$(dirname "${BASH_SOURCE[0]}")"
bins=(/usr/bin/git "$core/git-http-backend" "$core/git-remote-http")

bash "$here/collect_toolchain.sh" "$dest" "${bins[@]}"
targets="$(printf '%s\n' "${bins[@]}")"
for link in $(find /usr/bin "$core" -maxdepth 1 -type l); do
    if grep -qxF "$(realpath "$link")" <<<"$targets"; then
        cp -a --parents "$link" "$dest"
    fi
done
cp -a --parents /usr/share/git-core/templates "$dest"
