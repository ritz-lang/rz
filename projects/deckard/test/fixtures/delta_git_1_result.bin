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
