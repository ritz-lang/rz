# z8's GC stress corpus

Scripts that allocate and drop heap values in the shapes a collector gets
wrong: closures capturing loop bindings, reference cycles, arrays of objects,
string building, thrown and caught errors, and JSON round trips. Each runs
inside a function, so nothing it allocates is reachable from the realm when
it ends.

`test.sh` runs each case under `z8 --gc-stress`, which collects at every
allocation point and, when the script ends, collects once more from the
realm's roots alone: a live entry those roots do not reach is a leak,
reported on stderr with exit status 3. Every case here and in `test/js/` also runs with
and without the flag, and the two runs must agree on stdout and exit status.

The format is `test/js/`'s (see its README): `.out` is the exact stdout,
`.exit` the status when it is not 0. Expectations were generated under the
pinned reference, Node v22.11.0 (`node.lock`, `tools/fetch-node.sh`);
`RITZ_REF_NODE=<path> ./rz test z8` re-checks them.
