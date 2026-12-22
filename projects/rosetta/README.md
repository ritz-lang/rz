# Rosetta: the Wine fork

Our changes to Wine, on top of a pinned upstream commit. Wine's own source and
history are fetched when the fork is made and never committed here, and neither
are the DLLs built from it.

| File | What |
|---|---|
| `pin.sh` | the Wine release, and the commit the fork must come out as |
| `patches/` | our changes, applied in order with `git am` |
| `prepare.sh` | upstream + patches + syscall numbers = the fork, refused unless it is `FORK_COMMIT` |

[`projects/wx/wine/build.sh`](../wx/wine/README.md) runs `prepare.sh` and builds
the fork's PE side. The numbers come from the table it passes,
`projects/wx/wine/syscalls.tsv`, which also makes ntk's enums.

The fork's Unix side is neither built nor able to run: its tables assume
numbers without gaps, and nothing in it answers a real `syscall`.

## Changing the pin

For another Wine release, set `WINE_TAG` and `WINE_COMMIT`, rebase `patches/`
and import the table again (wx's README, "Changing the table"). Then, as after
any change to `patches/` or the table, run `build.sh`. It stops and prints the
fork's new commit: put it in `pin.sh` as `FORK_COMMIT` and run it again.
