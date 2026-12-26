#!/usr/bin/env bash
# Copy the part of git a package's tests run into <dest>, at its own paths.
#
#   bash projects/builder/collect_git.sh <dest>
#
# deckard's tests run real git beside deckard and compare the two: init,
# commit, clone, fetch and push over a path, over HTTP and over git://,
# with git-http-backend behind test/http_backend_server.py and `git daemon`
# behind test/support/daemon.ritz. The Dockerfile's
# `git` stage builds git from source without perl, python or gettext; this
# ships, from that install:
#
#   - /usr/bin/git, and every symlink to it: the dashed builtins a local
#     clone or push spawns (git-upload-pack, git-receive-pack) and
#     git-core/git;
#   - git-http-backend, and git-remote-http with its https symlink;
#   - git-daemon, which runs `git upload-pack` and `git receive-pack` for
#     each connection;
#   - the shared libraries all four load (collect_toolchain.sh);
#   - /usr/share/git-core/templates, which `git init` copies.
#
# The shell and perl commands git-core also holds, scalar and the other
# helpers do not ship. The runtime stage copies <dest> over /;
# projects/builder/test.sh checks the result.
set -euo pipefail

dest="${1:?usage: collect_git.sh <dest>}"
core=/usr/libexec/git-core
here="$(dirname "${BASH_SOURCE[0]}")"
bins=(/usr/bin/git "$core/git-http-backend" "$core/git-remote-http" "$core/git-daemon")

bash "$here/collect_toolchain.sh" "$dest" "${bins[@]}"
targets="$(printf '%s\n' "${bins[@]}")"
for link in $(find /usr/bin "$core" -maxdepth 1 -type l); do
    if grep -qxF "$(realpath "$link")" <<<"$targets"; then
        cp -a --parents "$link" "$dest"
    fi
done
cp -a --parents /usr/share/git-core/templates "$dest"
