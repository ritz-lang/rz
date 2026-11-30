# rythoz - a Python implementation in Ritz.
#
# Epic: AGAST #5182 ("EPIC: Rythoz, a Python implementation in Ritz (CPython
# as reference, CPython's test suite as the bar)"). The design lives in the
# epic and in docs/DESIGN.md (written by the Y0 room); this package is the
# skeleton the other rooms fill in.
#
# This package is outside the workspace sweep (rz.toml [workspace.exclude]) so
# it cannot fail a multi-compiler build-all or test-all while it is being
# built. Its gate is the builder matrix after each merge, non-blocking: a
# failure prints a ready-to-file AGAST task tagged with the epic above.
#
# Build and test it by name:
#
#     ./rz build rythoz
#     ./rz test rythoz
#     ./projects/rythoz/rythoz --help
#     ./projects/rythoz/rythoz --version
