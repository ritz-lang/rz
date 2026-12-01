# Differential fixtures

Input files for `test/test_differential.ritz`, which runs every case under
the host's `/usr/bin/<tool>` (GNU coreutils on Linux) and under the built
`./<tool>.linux`, comparing stdout, the exit status and, for tee, the file
bytes. No expected output is stored here: GNU is the oracle.

Run with `./rz test coreutils` from the workspace root.
