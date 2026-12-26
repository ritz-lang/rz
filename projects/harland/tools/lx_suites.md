# Running the lx guest suites

Run these commands from the workspace root with the ritz1 compiler built. Use
a scratch directory outside the checkout. The image manifest covers changes
in the checkout, so a log written there can invalidate the next boot.

## Hosted Ritz and LTP

The LTP archive supplies both the Linux syscall cases and the Open POSIX
suite. Use a Linux x86-64 host with GCC, glibc, make, the LTP build
dependencies, Python 3.11 or newer, QEMU, OVMF and the Alpine package cache
or network access. The shell comparison also needs unprivileged user
namespaces for its Linux reference run.

```sh
tools=projects/harland/tools
work=$(mktemp -d)
bash "$tools/build_lx_posix.sh" "$work/ltp"
(cd "$work/ltp" && ./configure --prefix=/opt/ltp && make -C lib -j4)
python3 "$tools/lx_hosted.py" "$work/hosted" "$work/ltp"
```

The hosted runner compiles every ritzlib and coreutils test once, records
its report on Linux, then boots the same binaries in groups of eight, beside
the GNU coreutils release the tests compare with (`GNU_DEBS`). Every case
must end as it did on Linux. `lx_hosted_expected.tsv` holds the exceptions:
binary, case, what lx gives (`fail` or `skip`), and why. A gap to be closed
is a `known-failures/` entry, not a row there. `--jobs N` boots N guests at
once, 2 GiB each: four take about 4 minutes.

Boot suite `lx` runs `GATE`, a tenth of the files, the same way in the train
gate (test `lx/hosted`). After a change to lxk, run them all by hand.

The final group runs the syscall tests. Each
LTP program must report the Linux pass count with no failures, broken tests,
skips or warnings. Use `--reuse --batch 0` to rerun the first group with
the existing Linux binaries. A diagnostic group only reports that group.

## Open POSIX and Alpine utilities

The guest runs the suite on a pinned Debian trixie glibc (`GLIBC_DEBS` in
`lx_posix.py`), not the host's: a host ld.so may use instructions the guest
CPU lacks. The runner refuses a suite that needs a newer glibc than the pin,
so on a newer host build it in the same release:

```sh
docker run --rm -v "$PWD/$tools:/tools:ro" -v "$work:/out" debian:trixie \
    sh -c 'apt-get update && apt-get install -y gcc make curl xz-utils ca-certificates &&
           bash /tools/build_lx_posix.sh /out/ltp'
```

```sh
suite="$work/ltp/testcases/open_posix_testsuite"
python3 "$tools/lx_posix.py" "$suite" "$work/posix"
KEEP_WORK="$work/shell" bash "$tools/test_lx_shell.sh"
```

The pinned inventory in `lx_posix_expected.tsv` lists compile-only targets
as `compiled` and executable targets with their required exit code. The
runner writes `observed.json` and a separate directory per boot with the
ordered case names and serial log. An interrupted batch fails the run.
The runner preserves complete records and schedules the remaining cases
after the interruption for a fresh boot. Use a fresh output directory and
`--batch N` for a zero-based diagnostic batch.

Both Python runners use the workspace boot gate for named case failures.
An entry must identify the case and the exact failure status. A changed
failure or an unexpected pass fails the gate. Missing reports, incomplete
boots and missing targets always fail. The shell runner compares the Alpine
Linux reference with the checked-in transcript, then compares the guest
with Linux for both shells and both sets of utilities.

## Guest smoke tests

```sh
bash "$tools/boot_suite.sh" lx
bash "$tools/boot_suite.sh" lx-alpine
KEEP_WORK="$work/linux" bash "$tools/test_lx_linux_boot.sh"
```

The `lx` suite is one boot: the kernel's vm self-tests, then a static ELF,
BusyBox, a job-controlled shell, threads, container calls, the caps, an
island, hosted Ritz tests and one process's threads on four vCPUs at once,
a result per test
(`boot_suites.md`). `lx-alpine` runs Alpine's python, apk and tcc the same
way; no gate runs it, since its packages are fetched. The network test uses three boots on one scratch disk. Its mirror serves signed Alpine
packages. Its local HTTPS fixture serves the C project and probes the guest
listener. The boot driver uses a pseudo-terminal.
