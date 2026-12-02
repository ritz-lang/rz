# Buddhafinger benchmarks

The editor's performance workloads (AGAST #5276), run on ritzunit's BN1
bench harness (AGAST #5249). They are kept apart from the functional tests:
`make test` never times them, though `./rz test buddhafinger` smoke-runs each
one once so a bench that stops compiling or traps fails the package.

```bash
./rz bench buddhafinger                                  # run every bench
make -C projects/buddhafinger bench                      # the same
make -C projects/buddhafinger bench-check                # compare with baseline.json
./rz bench buddhafinger --save baseline                  # re-record the baseline
```

`./rz bench` builds each `bench/*.ritz` file with ritz1 (the compiler the
editor itself needs), links ritzunit's driver, and reports each bench's
median, p95, minimum and MAD in nanoseconds per call. `--save NAME` writes
`bench/NAME.json`; `--compare NAME` reports the difference against it and
fails on a regression past `--threshold` (a percentage).

`bench-check` uses `--threshold 100%`: a median may be up to twice its
baseline before the check fails. That budget covers a shared host's noise;
re-record `baseline.json` on the machine you gate on rather than loosening
the threshold one bench at a time. The baseline is a timing of the host it
was recorded on and is not portable between machines.

## The benches

Each file loads its buffer and paints/positions it once in setup, outside
the timed span, then `iter_state` times one operation on that same state:

| Key | What one timed call does |
|---|---|
| `buffer/insert_char` | type one character in Insert mode, mid-buffer (100,000 lines) |
| `buffer/delete_undo_char` | Normal-mode `x` then `u`: delete the character under the cursor and restore it |
| `search/search_large_file` | reset to the top, then `n`: a search that scans a 200,000-line buffer (the needle is on the last line) |
| `render/full_screen` | compose the whole 40 x 120 frame and flush it to `/dev/null`, as the event loop does after a key |

The flush goes to `/dev/null`, so a call measures the editor's painting,
not a terminal emulator's drawing. `src/bench/workloads.ritz` generates the
code-shaped text, so with highlighting on the lexer sees keywords, names,
numbers and punctuation rather than one comment or string.

## Notes on the numbers

- These run a debug build (the bench binary is not `--release`), so the
  absolute times are slower than a shipped editor's. They are comparable
  across commits measured the same way, which is what a baseline is for.
- `search/search_large_file` is a whole-file scan in nanoseconds, so its
  `ops/s` figure is small by design; read its `median_ns`.
- The buffers are generated in memory and never written to disk, so a run
  needs no scratch directory and leaves nothing behind.
