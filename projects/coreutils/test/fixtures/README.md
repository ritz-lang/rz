# Differential fixtures

Input files for `test/test_differential.ritz`, which runs every case under
the host's `/usr/bin/<tool>` (GNU coreutils on Linux) and under the built
`./<tool>.linux`, comparing stdout, the exit status and, for tee, the file
bytes. No expected output is stored here: GNU is the oracle.

Run with `./rz test coreutils` from the workspace root.

`df/wsl.mountinfo` is not a GNU fixture: it is a `/proc/self/mountinfo` in
the shape WSL gives one, read by `test/test_df.ritz`. One device is mounted
at several points (`/dev/sdd` at `/`, `/mnt/wslg/distro`, `/var/lib/docker`
and `/var/tmp`; a file from `/run/lock`'s tmpfs bound over
`/proc/sys/fs/binfmt_misc/status`), and each line is a file system with
blocks, so every line is one `df` could list.
`df/wsl.listing` is the mount point GNU df names for each device of that
table, one a line, in the order a bare `df` prints them.
