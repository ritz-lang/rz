# Running the lx guest suites

Run these commands from the workspace root with the ritz1 compiler built. Use
a scratch directory outside the checkout. The image manifest covers changes
in the checkout, so a log written there can invalidate the next boot.

Set these for every command below:

```sh
tools=projects/harland/tools
work=$(mktemp -d)
```

## Hosted Ritz

Use a Linux x86-64 host with Python 3.11 or newer, QEMU, OVMF and the Alpine
package cache or network access.

```sh
python3 "$tools/lx_hosted.py" "$work/hosted"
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

Use `--reuse --batch 0` to rerun the first group with the existing Linux
binaries. A diagnostic group only reports that group.

## LTP and Open POSIX: the build

One LTP release has both the syscall programs and the Open POSIX suite. The
guest runs them on a pinned Debian trixie glibc (`GLIBC_DEBS` in
`lx_posix.py`), not the host's, so that a result does not move with the
host's glibc. So build them in that release:

```sh
docker run --rm -v "$PWD/$tools:/tools:ro" -v "$work:/out" debian:trixie \
    sh -c 'apt-get update && apt-get install -y gcc make pkg-config libcap-dev curl xz-utils ca-certificates &&
           bash /tools/build_lx_posix.sh /out/ltp && bash /tools/build_lx_ltp.sh /out/ltp'
```

## LTP syscall programs

```sh
python3 "$tools/lx_ltp.py" "$work/ltp" "$work/ltp-logs" --jobs 6
```

`lx_ltp.tsv` is the subset: the programs for the calls of files, memory,
processes, signals, threads and sockets that finish clean on Linux, one row
each with the checks Linux passes. A guest must pass as many, with no
failure, skip or warning. A `skip` row is a program with nothing to check in
a guest, and why. Every other difference is a `known-failures/` entry, and
one that starts to pass fails the run until its entry goes. `--only NAME...`
runs a few. The guest is root in an island of its own, with /tmp on a disk.

No boot of the gate runs LTP. A fix that makes a program pass adds its check
to `projects/lx/guest/c6test.c`, which boot suite `lx` runs. After a new LTP
release, `lx_ltp.py --linux LTP`, as root in the container above, says which
rows are out of date.

## LTP inside `linux`: the benchmark

At an Indium prompt, with netd holding a lease and about 6 GB free in the
home directory:

```sh
ltpbench
```

It builds the pinned LTP release inside `linux` with Alpine's own compiler,
the way LTP's Alpine CI does (`projects/lx/bench/ltpbench.sh`: the packages,
the release by sha256, `./configure`, `make -j1`, `make clean`, `make -jN`,
`make install`), runs kirk's `syscalls` suite there, and prints two tables
beside the same phases run on plain Linux. *Correctness* counts the tests
that passed, failed, broke, skipped and warned on each side, then names each
test that ends differently under lx and no known entry covers (`new`), and
each known entry that no longer holds (`stale`). *Speed* gives each phase's
wall time on both sides and their ratio, the guest's Linux syscalls a second
(lx counts them per vCPU and reports them at exit), the Harland syscalls
forwarded to CPU 0 meanwhile and CPU 0's busy share.

- `ltpbench -j N` sets make's jobs; the default is one per vCPU.
  `LX_CPUS` (1 to 4, default all 4 here) and `LX_MEMORY_MIB` (default
  2048, set so that a run does not take its size from the host's free
  memory) size the guest.
- Each phase writes `~/ltpbench/logs/PHASE.log` and a row of
  `~/ltpbench/runs.tsv`. A failed phase stops the run: fix it, then
  `ltpbench --from PHASE`. `ltpbench --report` prints the tables again.
- The Linux side is `/share/linux/ltpbench/ltp_linux.tsv`, recorded on a
  Linux host (it names the VM, if any), by the same script in the same Alpine release, in
  a container of the same CPU count and memory as the guest (default
  capabilities and seccomp, so the tests cannot change the host):

  ```sh
  python3 "$tools/lx_ltp_bench.py" linux "$work/linux" --cpus 4 --memory-mib 2048 \
      --out projects/lx/bench/ltp_linux.tsv
  ```

  It names the host, CPU, kernel, date and commit. Linux's syscall count
  needs `perf` (`kernel.perf_event_paranoid` of 2 or less); without it the
  column is `-`.
- The known differences are `known-failures/` entries of gate `boot`, unit
  `lx/bench/ltpbench.sh ltpbench-<test>-<digest>-<status>` (lx_gate.key),
  which the image build lists in `/share/linux/ltpbench/known.tsv`. A new
  difference is an entry in `known-failures/7312.toml`.

No gate runs it. The numbers are below, newest first.

### Results

**2026-12-31, bc-skronk, `ltpbench --quick`, stopped in `make-jN`.** No test
has run under lx yet, so there is no correctness table.

| phase | lx s | Linux s | lx/Linux | forwards | CPU 0 busy |
|---|---|---|---|---|---|
| setup | 4091.2 | 4.3 | 951x | 1475144 | 91.0% |
| configure | 2909.3 | 9.7 | 300x | 1612272 | 88.9% |

These are not lx's cost on a real machine. bc-skronk is an EC2 virtual
machine (c8i.48xlarge), so lx runs as a third-level guest, where probes put
an exit at 0.6 to 0.8 ms of wall time. Other work shared the host (load 110 to
240), and `setup` includes two downloads. At configure's ratio `make-jN`
would take about 16 hours there: take the full run on bare metal.

What the exits are spent on: every path call asks the host about each
directory on the way. Unpacking small files with `tar` took about 85 exits a
file one directory down and about 270 nine down.

The syscall counter's own cost is within the noise: `sysloop 2000000`, 30
paired rounds, a median of 12 ns a call more with the counter than without
(quartiles -80 and +168) on calls of about 2000 ns.

## Open POSIX and Alpine utilities

The runner refuses a suite that needs a newer glibc than the pin. The shell
comparison's Linux reference run needs unprivileged user namespaces, or
docker where the host forbids them.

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

The Python runners use the workspace boot gate for named case failures.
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
(`boot_suites.md`). `lx-alpine` runs Alpine's python, apk and tcc, and
Ubuntu's Rust ls and cat and GNU cp from its image pinned by digest, the
same way; no gate runs it, since its packages and image are fetched. Both boot on
the SVM backend under TCG; `LX_BACKEND=vmx` boots them on the VMX backend
under KVM. The network test uses three boots on one scratch disk. Its mirror serves signed Alpine
packages. Its local HTTPS fixture serves the C project and probes the guest
listener. The boot driver uses a pseudo-terminal.
