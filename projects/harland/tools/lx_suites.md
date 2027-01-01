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
