# deckard - a git implementation in Ritz.
#
# Epic: AGAST #5181 ("EPIC: Deckard, a git implementation in Ritz (local
# repos, then clone/fetch/push over HTTPS and SSH)"). The milestones DM1-DM6
# and the design live in the epic and in docs/DESIGN.md (written by the K0
# room); this package is the skeleton the other rooms fill in.
#
# This package is outside the workspace sweep (rz.toml [workspace.exclude]) so
# it cannot fail a multi-compiler build-all or test-all while it is being
# built. Its gate is the builder matrix after each merge, non-blocking: a
# failure prints a ready-to-file AGAST task tagged with the epic above.
#
# Build and test it by name:
#
#     ./rz build deckard
#     ./rz test deckard
#     ./projects/deckard/deckard --help
#     ./projects/deckard/deckard --version
#
# Objects (DM1) are implemented:
#
#     lib/object/id.ritz        ObjectId (SHA-1 or SHA-256), parse and print
#     lib/object/object.ritz    the four kinds, decode/encode, hash_object
#     lib/object/tree.ritz      tree entries, byte-exact parse and write
#     lib/object/commit.ritz    commit headers and message
#     lib/object/tag.ritz       annotated tag headers and message
#     lib/odb/store.ritz        ObjectBuf and the ObjectStore trait
#     lib/odb/loose.ritz        loose objects: squeeze zlib, atomic writes
#     lib/repo.ritz             discovery of the .git directory, from a main
#                               or a linked worktree
#     lib/worktrees.ritz        a repository's worktrees: the list, who has a
#                               branch in use
#     lib/worktree_path.ritz    the worktree a path names, a path for a new one
#     lib/worktree_record.ritz  the record of one linked worktree: its links,
#                               its lock, whether prune would drop it
#
# Merging (DM4) has its library layer, with no command yet:
#
#     lib/merge/base.ritz       merge bases, as `git merge-base --all` finds them
#     lib/merge/tree.ritz       the tree-level 3-way merge into index stages 1-3
#
# Commands:
#
#     deckard hash-object [-w] <file>   the blob ID, optionally stored loose
#     deckard cat-file -t|-s|-p <obj>   type, size or pretty content
#     deckard checkout|switch ...       move HEAD and the worktree, through
#                                       lib/checkout's confined writes
#     deckard worktree add|list|lock|unlock|move|remove|prune|repair ...
#                                       linked worktrees, as git keeps them
#     deckard -C <dir> ...              run as if started in <dir>
#     deckard remote [-v|add|rm|get-url|set-url]  the configured remotes
#     deckard clone [--depth <n>] [--shallow-since <date>] [--[no-]single-branch]
#                   [-b <branch>] [--bare] <url> [<dir>]  copy a remote over http(s) or ssh
#     deckard clone --shared [--no-checkout] <path> [<dir>]  borrow a local
#                                       repository's objects (alternates)
#     deckard ls-remote [--heads] [--tags] [<remote> [<pattern>...]]
#     deckard merge-base [--all | --is-ancestor] <commit> <commit>
#     deckard rev-list [--count] --first-parent <rev>   a commit and its
#                                       first parents, or how many
#     deckard show <rev>:<path>         a blob's bytes or a tree's names
#     deckard fetch [-u] [--depth <n> | --shallow-since <date> | --unshallow]
#                   [<remote>] [<refspec>...]   download refs and objects
#     deckard pull [--rebase] [<remote> ...]      fetch, then merge or rebase
#     deckard push [-f] [-u] [<remote> [<refspec>...]]  update a remote
#
# Packed objects, the index and refs are later milestones (DM2, DM3).
