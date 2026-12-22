# shellcheck shell=bash disable=SC2034
# The Wine release our fork is built from, and the commit prepare.sh must make
# of it. FORK_COMMIT changes with the release, patches/ or the
# syscall table: prepare.sh prints the new one (README.md, "Changing the pin").
WINE_URL=https://gitlab.winehq.org/wine/wine.git
WINE_TAG=wine-11.0
WINE_COMMIT=db11d0fe6a169c457e23d007e20404643d067aa8
FORK_COMMIT=9f1467d458150ff4be10e18255f757a1460c218b
