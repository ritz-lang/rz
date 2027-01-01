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

It builds the pinned LTP release inside `linux --root` with Alpine's own compiler,
the way LTP's Alpine CI does (`projects/lx/bench/ltpbench.sh`: the packages,
the release by sha256, `./configure`, `make -j1`, `make clean`, `make -jN`,
`make install`), runs kirk's `syscalls` suite there, and prints two tables
beside the same phases run on plain Linux. *Correctness* counts the tests
that passed, failed, broke, skipped and warned on each side, then names each
test that ends worse under lx and no known entry covers (`new`), and each
known entry that no longer holds (`stale`). A test lx passes, or skips where
Linux did not pass it, is not worse. After `--quick` both sides count only
the tests lx ran, and `run`, which Linux timed over every test, has no
ratio. *Speed* gives each phase's wall time on both sides and their ratio,
the guest's Linux syscalls a second (lx counts them per vCPU and reports them
at exit), the Harland syscalls forwarded to CPU 0 meanwhile and CPU 0's busy
share.

- `ltpbench -j N` sets make's jobs; the default is one per vCPU.
  `LX_CPUS` (1 to 4, default all 4 here) and `LX_MEMORY_MIB` (default
  2048, set so that a run does not take its size from the host's free
  memory) size the guest.
- Each phase writes `~/ltpbench/logs/PHASE.log` and a row of
  `~/ltpbench/runs.tsv`. A failed phase stops the run: fix it, then
  `ltpbench --from PHASE`. `ltpbench --report` prints the tables again.
- The Linux side is `/share/linux/ltpbench/ltp_linux.tsv`, recorded on a
  Linux host (it names the VM, if any), by the same script in the same Alpine
  release, in a container of the same CPU count and memory as the guest
  (default capabilities and seccomp, so the tests cannot change the host):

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

**2027-01-01, bc-skronk-amd** (c8a.metal-48xl, EPYC 9R45, bare metal, SVM),
the commit that added `ltpbench`, on 1daddfaf1085: 4 vCPUs, 2048 MiB; Linux
on the same host with the same CPU count and memory. Linux built the LTP that
lx ran here, with the same script in the same Alpine, less its debug info.
Two guests ran half the tests each, at the same time.

| correctness | lx | Linux |
|---|---|---|
| tests | 1552 | 1552 |
| passed | 738 | 926 |
| failed | 151 | 98 |
| broken | 362 | 387 |
| skipped | 301 | 139 |
| warnings | 0 | 2 |

lx does worse than Linux at 239 tests, each an entry in
`known-failures/7312.toml` with the first thing it says. Another 134 end
differently but no worse: lx passes, or skips what Linux did not pass.
Of Linux's own 485 failed or broken, 182 found no test device, 140 name a
refused permission and 110 no kernel `.config`: the container's limits.

`setup` took 289.8 s there and `configure` 107.4 s. The times below are all of
the day before, on 5b51c75982b1, where lx passed 726: the build from
`ltpbench --quick`, the suite, in one guest, from `ltpbench --from run`. Other
work shared the host: load about 100 to 230 on 192 CPUs.

| speed | lx s | Linux s | lx/Linux | lx syscalls/s | forwards | CPU 0 busy |
|---|---|---|---|---|---|---|
| setup | 360.5 | 4.0 | 90x | 2379 | 3214270 | 25.2% |
| configure | 152.2 | 5.6 | 27x | 7584 | 1584329 | 14.7% |
| make -j4 | 7196.2 | 150.8 | 48x | 9809 | 77703168 | 16.5% |
| install | 777.9 | 25.8 | 30x | 3984 | 9442689 | 17.9% |
| run | 3117.7 | 1338.3 | 2.3x | 22394 | 3909819 | 2.0% |

`make -j1` (267.6 s on Linux) and `clean` have not run under lx. `setup`
includes two downloads. Linux has no syscall count: `perf` was not allowed.
Everything was on the host's shared disk but lx's `run`, which had its home
disk on tmpfs. Much of `run` is tests that sleep, and under lx five end at
324 s, 27 minutes together (`mq_notify03`, `sendfile07`, `sendfile07_64`,
`sendmmsg01`, `splice02`). On 1daddfaf1085 `sendmmsg01` ends in time.

The disk is a small part of the gap. 129 programs (the `fcntl`, `open`,
`mmap`, `read` and `fork` directories, `make -j4`; lx once, Linux three
times):

| files on | lx s | Linux s |
|---|---|---|
| the host's disk | 247.1 | 3.1 to 3.2 |
| tmpfs | 213.6 | 3.2 to 3.3 |

Where the vCPUs' time goes, from cycle counters in a profiling build of lxk
(not in the tree), 240 s of `make -j4` in LTP's syscalls directory: 37%
waiting for lxk's kernel lock, 27% idle, 25% in host calls, 1% in user code,
the rest in lxk. Compiling one program at a time, where the lock is hardly
waited for, about 70% of the busy time is host calls, led by `readlink` (one
for each directory of a path) and `lseek`.

The syscall counter's own cost is within the noise: `sysloop 2000000`, 30
paired rounds on bc-skronk, a median of 12 ns a call more with the counter
than without (quartiles -80 and +168) on calls of about 2000 ns.

**What a nightly run would cost.** From nothing, without `make -j1`, about
3.2 hours of one 5-CPU, 5 GB machine: 2.4 to build, 0.9 to run. `make -j1`
would add about 3.5 hours at `make -j4`'s ratio. The suite alone, on a kept
home disk that has LTP installed (`ltpbench --from run`), is 52 minutes:
run that nightly, and the build weekly or after a change to lx's file calls.

**bc-skronk** (c8i.48xlarge, itself a VM, so lx was a third-level guest) took
4091 s for `setup` and 2909 s for `configure`. Take numbers on bare metal.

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
`LX_BACKEND` picks the guests' backend ("Backends", below).
Don't run `stress/threads/fork/fork_s-c1` on a Linux host to compare: it forks
until a limit stops it. Give it a container with `--pids-limit 1100`.

The Python runners use the workspace boot gate for named case failures.
An entry must identify the case and the exact failure status. A changed
failure or an unexpected pass fails the gate. Missing reports, incomplete
boots and missing targets always fail. The shell runner compares the Alpine
Linux reference with the checked-in transcript, then compares the guest
with Linux for both shells and both sets of utilities.

## Speed

```sh
LX_BACKEND=svm-kvm bash "$tools/lx_speed.sh"
```

It prints what system calls, page faults, pipes, forks and execs cost under
lx, beside the same binary (`projects/lx/guest/speedtest.c`) on the host. It
judges nothing. Use `vmx` on an Intel host.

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
the SVM backend under TCG unless `LX_BACKEND` says otherwise. SVM runs a guest's vCPUs at once; VMX runs them in turn on one CPU,
each until it leaves for the host, so a thread there waits out a sibling's
whole call. `threads` finds out which it has, allows that call in its latency
limits in turn, and fails when the backend gives the other one. Inside a VM
that nests another, `BOOT_TIMEOUT` has to be raised. The network test uses three boots on one scratch disk. Its mirror serves signed Alpine
packages. Its local HTTPS fixture serves the C project and probes the guest
listener. The boot driver uses a pseudo-terminal.

## Backends

Every boot of an lx, wx or vm guest takes its backend from `LX_BACKEND`
(`accel_lx` in `accel.sh`; `test_lx_linux_boot.sh` and `test_wx_boot.sh` take
it as their argument too):

| `LX_BACKEND` | harland's backend | runs on |
|---|---|---|
| `svm` (the default) | SVM | TCG's model of an SVM CPU, on any host |
| `svm-kvm` | SVM | KVM on an AMD host, `kvm_amd` with `nested=1` |
| `vmx` | VMX | KVM on an Intel host, `kvm_intel` with `nested=1` |

`svm-kvm` and `vmx` print `SKIP` and exit 0 on a host that can't run them, so
look for `boot: KVM` in the output. After a change to `kernel/src/vm`, boot
the suites on both vendors' hardware, whose timing TCG does not have. Even
`svm-kvm` is not a bare machine, since the host's KVM carries out harland's
VMRUN: it hides a wrong guest PAT, for one.

## Terraform load

```sh
LX_BACKEND=svm-kvm bash "$tools/lx_terraform.sh" "$work/terraform"
```

Three VMs (`VMS`) each run eight containers (`GUESTS`), and each container
one `terraform init` and six applies and destroys (`CYCLES`) of eight
`random_pet`: Go programs of many threads, which find a backend's rare faults.
All 312 steps must exit 0 with no SIGILL. It takes about 6 minutes under KVM
on an EPYC 9R45, and needs the network for the provider.
