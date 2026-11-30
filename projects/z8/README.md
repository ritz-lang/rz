# z8 - a JavaScript engine in Ritz.
#
# Epic: AGAST #5183 ("EPIC: z8, a JavaScript engine in Ritz (rewrite of sage;
# test262 as the bar; Tempest cuts over later)"). The design lives in the epic
# and in docs/DESIGN.md (written by the Z0 room); this package is the skeleton
# the other rooms fill in.
#
# This package is outside the workspace sweep (rz.toml [workspace.exclude]) so
# it cannot fail a multi-compiler build-all or test-all while it is being
# built. Its gate is the builder matrix after each merge, non-blocking: a
# failure prints a ready-to-file AGAST task tagged with the epic above.
#
# Build and test it by name:
#
#     ./rz build z8
#     ./rz test z8
#     ./projects/z8/z8 --help
#     ./projects/z8/z8 --version
