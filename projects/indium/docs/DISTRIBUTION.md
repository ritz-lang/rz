# Indium as a distribution: build pipeline, packaging, sources, one image

Plan for epic AGAST #5507. Child tickets: C2 #5509 (build pipeline), C3 #5510
(packaging convention), C4 #5511 (monorepo in the image), C5 #5512 (image
size; its analysis is [`IMAGE_SIZE.md`](IMAGE_SIZE.md) and is referenced
here, not repeated), C6 #5513 (one image selected by boot parameters).

Line references are to commit `ef8784504`. The system as built, image layout
included, is summarised in Harland's
[`SYSTEM.md`](../../harland/docs/SYSTEM.md). How what ships becomes
installable packages, and the repository they are served from, is
[`PACKAGES.md`](PACKAGES.md).

## 1. Summary

**The directive.** An Indium build uses the fully bootstrapped compiler and
compiles only Harland variants. No Linux target is built for Indium except
the bootstrap set: `ritz1`, `rllvm`, `razm`, `rld` and, eventually, `rz`
itself (ritz0 compiles ritz1 first, then ritz1 compiles the rest). Once
that bootstrap exists, an incremental Indium build must be fast.

**The problem.** A `make shell-image` with nothing changed takes 99.0 s on a
warm page cache (1:51.7 on a colder one) and re-runs 126 of its 132 link
targets. Touching one file costs the same. Where the 99 s goes:

- 66.3 s (67%) builds 34 Linux targets. 49.9 s of that is Linux programs no
  image holds (buddhafinger's Linux editor alone is 32.4 s); 16.4 s rebuilds
  the bootstrap set (`rllvm`, `razm`, `rld`, `rz`) that already exists;
- 26.5 s recompiles 92 Harland targets that did not change, because the
  `rz build` has no object cache and no up-to-date check;
- packing the tar and the disk is under 0.5 s. Packing is not the cost.

Around that, shell and prism are two tars and two 64 MiB disks built from
the same `/bin` and `/test`, and packaging is a hand-kept list
(`initramfs.pkgs`) plus a 61-binary package (`projects/indium/user`) that
holds other projects' programs.

**The target model.** Indium is the distribution: it owns the image, `init`,
`/etc` and the layout. Programs are inputs from the projects that own them.
The bootstrap set is a toolchain unit with a content key; an Indium build
verifies that key and never builds the unit. Everything an Indium build
compiles is a Harland binary. There is one image; what it boots into (shell,
Prism, a test, one program) is a boot parameter. Each binary, the kernel,
each layer and the image is a content-keyed unit, and the build log stamps
every line with elapsed milliseconds and says what was reused.

**The order of work.**

1. C2: timing on every build line; the cache wired into the native build;
   Harland targets only, with the toolchain consumed and not rebuilt; then
   real file targets driven by content keys.
2. C6: one image for every mode and test, selected by a command line the
   loader reads from the boot volume.
3. C3: one rule in `ritz.toml` decides what ships; `initramfs.pkgs` goes
   away; the programs in `projects/indium/user` move to their owners.
4. C5, then C4: a compressed, deduplicated initramfs and a computed disk
   size first; then the tracked monorepo at `/src/rz` as its own layer.

## 2. Current state

### 2.1 Root cause: the native build reuses nothing

`tools/rz-routes:21` routes `build` to `rz`. Its pipeline says so
itself:

- `projects/rz/src/build_step.ritz:9`: "No cache: every step runs every
  build (#5107 adds the cache)";
- `projects/rz/src/build_compile.ritz:8`: "No cache: every module compiles
  every build";
- `projects/rz/src/build_one.ritz:7-9`: "Everything is rebuilt every time".

AGAST #5107 landed the store and its key parity with rz0
(`projects/rz/lib/cache.ritz`, `lib/cache_key.ritz`) and #5282 the interface
hashes, but no `projects/rz/src/build_*.ritz` imports `lib.cache`.
`--no-cache` is parsed (`projects/rz/src/args.ritz:134`) and used only by
the test runner. The binary-level check the Python reference has,
`binary_is_up_to_date` (`projects/ritz/build_pipeline.py:1163-1181`, used at
`:1911`), was not ported either. (It has since been: section 4.4.)

The compiler is not the trigger: in the measured no-op run `ritz1_bootstrap`
was not relinked, and 126 targets were rebuilt anyway.

### 2.2 How an image was built, per mode

The measured baseline, when shell and prism each packed their own image
onto their own disk; section 7 has the one image both boot now.
`make -C projects/indium shell-image`, step by step:

1. **`compiler`** (phony, `Makefile:153-157`): picks `ritz1_bootstrap` when
   it is built, else ritz0 (`Makefile:66-67`), and runs
   `make -C ../ritz ritz1_bootstrap`. That graph has real file targets
   (`projects/ritz/ritz1/Makefile:310-322, 378`) and is a no-op when
   current: the one incremental step.
2. **`kernel`** (phony, `Makefile:160-162`) runs harland's phony `kernel`
   (`projects/harland/Makefile:40-47`): `rz build harland`, which compiles
   the kernel (158 modules), `BOOTX64.EFI` and `HWINV.EFI`. The measured run
   did this twice.
3. **`initramfs-bin`** (phony, `Makefile:252-253`) runs
   `tools/stage_initramfs.sh`, which deletes both staging directories
   (`:111`), brings `ritz1_bootstrap` up to date again (`:140-146`), runs
   `rz build <pkg> --compiler C` for each `initramfs.pkgs` entry, one at a
   time (`:188-204`), and copies the selected ELFs into `build/initramfs-bin`
   (`/bin`) and `build/initramfs-test` (`/test`) (`:213-244`).
4. **`$(HOST_RAZM)`** (`Makefile:327-328`) has the phony `initramfs-bin` as
   its prerequisite, so `build/isr_stubs.linux.o` (`:330-332`) is reassembled
   every run, with razm's Linux binary that the stager built as a side
   effect.
5. **`$(SHELL_TAR)`** (`Makefile:339-345`): `selfhost_src.py stage` copies a
   compiler source subset, then `mkinitramfs.py` packs `/bin`, `/test`,
   `/etc`, zoneinfo and the dev-box extras (`Makefile:47-57`).
6. **`$(SHELL_DISK)`** (`Makefile:179-189`) depends on the phony `kernel`;
   `tools/mkuefi.py` writes a fixed 64 MiB FAT32 disk (`mkuefi.py:117`).
   The loader reads the whole tar into memory
   (`projects/harland/boot/src/main.ritz:1498-1546`).

`make prism-image` (`Makefile:352-357`) is the same graph with a different
last step, so a prism build after a shell build repeats steps 1-4.

The gate builds the same content a second way:
`projects/indium/tools/build_os.sh` runs the kernel build and the same
stager into `out/<compiler>/<profile>/` and writes a `MANIFEST`
(`tools/os_build.py`, AGAST #5062). It is skipped when the MANIFEST names
this tree, but the tree key is `git rev-parse HEAD` (`os_build.py:59-64`,
`build_os.sh:45, 57`), so every commit rebuilds the whole OS, for three
compilers (`.github/workflows/main.yml:242, 859, 863`). The boot scripts
then pack their own initramfs from that staging: 36 `mkinitramfs.py` calls
in 25 files, with eight different programs as `/bin/init`.

### 2.3 What else stops reuse

| Cause | Evidence |
|---|---|
| Every image target depends on a phony target | `Makefile:143` lists `compiler kernel initramfs-bin`; `:179`, `:252`, `:327`, `:339`, `:352` depend on them |
| The stager starts from nothing | `stage_initramfs.sh:111`, `:200` |
| Objects live in a per-process scratch directory deleted after the link | `projects/rz/src/build_ctx.ritz:87-95` |
| Each `[[bin]]` compiles its own copy of its import closure | `projects/rz/src/build_exec.ritz:225-247`, `build_free.ritz:242-265`: one `list_deps.py` run and one compile of every module, per binary |
| A package's binaries build one after another | `projects/rz/src/build_one.ritz:203-218`; only one binary's modules run in parallel |
| The gate's OS key is the commit, not the content | `os_build.py:59-64` |
| `./rz` rebuilds `rz` with ritz0 when the tree hash of `projects/rz`, ritzlib, ritz0, grammars, runtime, rllvm or rld moves | `rz:73-109` |

### 2.4 Where the Linux variants come from

`rz build <pkg>` plans every declared target (`build_one.ritz:179`) and has
no flag to select one (`args.ritz:104-155`). The Python `build.py` has
`--bin NAME` (`projects/ritz/build_cli.py:64-74`); the native CLI does not.
The stager's `bin=`/`test=` fields only choose which finished ELFs to copy.

Declared targets of the 14 packages in `initramfs.pkgs`:

| Package | `[[bin]]` | Harland | Linux |
|---|---:|---:|---:|
| indium | 61 | 61 | 0 |
| coreutils | 31 | 15 | 16 |
| prism | 5 | 3 | 2 |
| rz | 3 | 1 | 2 |
| rllvm | 3 | 1 | 2 |
| buddhafinger | 3 | 2 | 1 |
| rzsh, ls, dash, ritz-lsp, rld, razm | 2 each | 1 each | 1 each |
| harland/system, ritz/ritz1 | 1 each | 1 each | 0 |
| **Total** | **120** | **91** | **29** |

plus three `[[lib]]` archives and harland's own three binaries. Of the 91
Harland ELFs, 89 are staged; coreutils' `cat` and `mkdir` are built and
dropped because indium's own copies own those names
(`initramfs.pkgs:38-44`). The measured Linux count matches package for
package, and the only Linux ELF anything consumes is razm's.

### 2.5 What `initramfs.pkgs` and `projects/indium/user` are

`initramfs.pkgs` is a hand-kept list of packages with per-entry fields
(`compiler=`, `bin=SRC[:DEST]`, `test=SRC[:DEST]`); `stage_initramfs.sh` is
its one reader. It has drifted before: coreutils built fifteen Harland tools
while the image staged seven
(`projects/ritz/tools/test_indium_initramfs_pkgs.py:258-262`). Today's guard
test pins the list by restating it, so adding a program means editing the
manifest and the test.

Bin names are not uniform. Some packages name the Harland binary plainly and
the Linux one `X.linux` (coreutils, rzsh, ls); others do the reverse with
`X.harland` (rz, dash, buddhafinger, ritz-lsp, rllvm, rld, razm, ritz1). The
`bin=SRC:DEST` renames paper over that.

`projects/indium/user` is one source directory with 61 `[[bin]]`s in a
1023-line `ritz.toml`. It holds:

- the distribution's inits: `init_interactive`, `init_prism`;
- the kernel acceptance suite: `init` (the Tier-1 runner) and about 45
  fixtures spawned from `/test`;
- boot-test inits used by harland's scripts: `ritz_check`,
  `toolchain_check`, `src_check`;
- programs that belong to other projects: `cat`, `mkdir` (coreutils;
  `echo` and `ps` have moved there), `ping`, `udp-send`, `udp-recv`, `udp-echo`, `ifconfig`, `ip`
  (harland's ring-3 net tools), `dig` (projects/dns), `resolvd`,
  `resolve`, `resolvctl`, `confine` (the DNS resolver service and its
  clients, on projects/dns), `jamz` (the music player);
- the Harland linker scripts, which eleven other packages referenced from
  here (they now live in `projects/ritz/runtime/harland/`);
- two files nothing builds or imports: `libharland.ritz`,
  `portable_hello.ritz`.

`toolchain_check` is a fixture that ships in `/bin`: indium's entry has no
`bin=` list, so anything not named `test=` lands there.

### 2.6 What the images contain

| | default (`initramfs.tar`) | shell | prism |
|---|---|---|---|
| `/bin/init` | `init` (Tier-1 suite) | `init_interactive` | `init_prism` |
| `/bin` | 45 programs | same | same |
| `/test` | 46 fixtures | same | same |
| `/etc`, `/share/zoneinfo`, `/tmp` | yes (`mkinitramfs.py:128-162`) | yes | yes |
| dev-box extras (`Makefile:47-57`) | no | yes | no |
| tar size | - | 51,179,520 B, 714 files | 38,983,680 B, 99 files |
| disk | - | 67,108,864 B | 67,108,864 B |

The dev-box extras are `/lib/ritz_start.o`, `/lib/linker_pie.ld`,
`/lib/isr_stubs.s`, `/lib/isr_stubs.linux.o`, `/share/ritzlib` (4.26 MB),
`/src/rz` (7.68 MB: the self-host subset,
`projects/harland/tools/selfhost_src.py:43-60`), `/home`, `/src/hello.ritz`,
`/src/devbox-pkg` and `/test/rz-workspace`. Everything else in the two tars
is the same content packed twice: `/bin` is 33.96 MB in one and 34.23 MB in
the other, `/test` 4.66 MB in both.

### 2.7 Measured baseline

48-core host, peak RSS about 400 MB, compiler `ritz1_bootstrap`, fresh
worktree at `ef8784504cbc`.

**Whole runs** (`/usr/bin/time`):

| Measurement | Wall | Link targets run |
|---|---:|---:|
| `make shell-image`, cold, including building `ritz1_bootstrap` | 5:03.6 | 132 |
| `make shell-image` again, nothing changed | 1:51.7 | 126 |
| `make prism-image` straight after `shell-image` | 1:55.5 | - |
| `make shell-image` after touching `projects/coreutils/src/cat.ritz` | 1:58.7 | 126 |
| `make shell-image` after touching `projects/ritz/ritzlib/fmt.ritz` | 1:50.7 | 126 |

**The same no-op, every output line stamped** with elapsed milliseconds by a
wrapper on stdout: `make shell-image` 99.016 s, `make prism-image`
100.628 s. This is the 1:51.7 scenario on a warmer page cache; both figures
stand. Each target is charged the time from the previous marker line to its
completion line.

| Where the 99.016 s goes | Targets | Time | Share |
|---|---:|---:|---:|
| Linux targets | 34 | 66.264 s | 67% |
| ... not in the bootstrap set (buddhafinger 32.4 s; 16 coreutils `.linux`; prism, prism_vk; rzsh, ls, dash, ritz-lsp) | | about 49.9 s | |
| ... the bootstrap set rebuilt (rllvm, rllvm-ir, librllvm, rld, librld, razm, librazm) | | 11.962 s | |
| ... the host CLI rebuilt (rz and its alias) | | 4.426 s | |
| Harland and freestanding targets | 92 | 26.459 s | 27% |
| Everything else | | about 6.3 s | 6% |
| ... the kernel make | | about 1.9 s | |
| ... `mkinitramfs.py` | | 0.138 s | |
| ... `mkuefi.py` | | 0.110 s | |
| ... `ritz1_bootstrap`'s make check | | 0.08 s | |
| ... `selfhost_src.py stage` | | 0.075 s | |

| Slowest Linux targets | Time | Slowest Harland targets | Time |
|---|---:|---|---:|
| `libbuddhafinger.a` | 16.722 s | `ritz1.harland` | 1.910 s |
| `buddhafinger` | 15.675 s | `harland.elf` (the kernel) | 1.388 s |
| `rllvm` | 4.068 s | `buddhafinger.harland` | 0.949 s |
| `prism_vk` | 3.598 s | `rllvm.harland` | 0.923 s |
| `rz` | 2.266 s | `netd` | 0.752 s |
| `rz`'s alias (then named `rzrz`) | 2.160 s | | |
| `rllvm-ir` | 2.012 s | | |
| `razm` | 1.972 s | | |

| Package phase (shell) | Time | Package phase | Time |
|---|---:|---|---:|
| buddhafinger | 33.73 s | rld | 2.68 s |
| indium | 18.08 s | ritz/ritz1 | 1.94 s |
| coreutils | 14.21 s | ritz-lsp | 1.20 s |
| rllvm | 7.04 s | rzsh | 1.10 s |
| prism | 4.89 s | dash | 1.07 s |
| rz | 4.88 s | ls | 0.87 s |
| razm | 4.15 s | harland/system | 0.78 s |

Prism's phases are within 1 s of these.

**Projection** for the no-op, from those figures:

| Change | Removes | Leaves |
|---|---:|---:|
| Today | | 99.0 s |
| Build no Linux target outside the bootstrap set | about 49.9 s | about 49.1 s |
| Consume the toolchain instead of rebuilding it (bootstrap set 12.0 s, rz 4.4 s) | about 16.4 s | about 32.7 s |
| Reuse unchanged Harland targets (the cache, then the binary-level skip) | about 26.5 s | about 6.3 s |
| Real file targets instead of phony steps (the kernel make, the repeated checks) | most of the rest | seconds |

**What was built:**

| | Count | Size |
|---|---:|---:|
| ELF executables under `projects/*/build/debug` | 120 | |
| ... Linux (dynamically linked) | 29 | 11.7 MB |
| ... Harland static-pie | 88 | 28.0 MB |
| ... static non-PIE (`harland.elf`, `minimal_syscall`, `portable_getpid`) | 3 | |
| Staged ELFs, `/bin` and `/test` (each with its manifest) | 45 and 46 | |
| Tar entries, shell: all, `/bin`, `/test` | 714, 50, 47 | 51.18 MB |
| Tar entries, prism: all, `/bin`, `/test` | 99, 46, 47 | 38.98 MB |

The `/bin` and `/test` entry counts include the directory entry. The ELF
glob is one directory deep, so it holds `harland.elf` and not
`harland/system` or `ritz/ritz1`; it shows one more static-pie than the
manifests predict for that glob, which is not reconciled. The 34 Linux
targets are the 29 executables plus library archives.

To reproduce, from the workspace root:

```bash
rm -rf projects/indium/build out
MARK=$(mktemp)
/usr/bin/time -f '%e s' make -C projects/indium shell-image 2>&1 | tee cold.log
/usr/bin/time -f '%e s' make -C projects/indium shell-image 2>&1 | tee noop.log
/usr/bin/time -f '%e s' make -C projects/indium prism-image
grep -c '<- ' cold.log noop.log                   # link targets run

# The stamped run: prefix each stdout line with seconds since the start.
make -C projects/indium shell-image 2>&1 | python3 -c '
import sys, time
t0 = time.monotonic()
for line in sys.stdin:
    sys.stdout.write(f"[+{time.monotonic() - t0:.3f}s] {line}")' | tee stamped.log

find projects -path '*/build/debug/*' -newer "$MARK" -type f \
  -exec file {} + | grep -c 'ELF.*executable'     # then split on 'dynamically linked'

T=projects/indium/build/shell-initramfs.tar
tar tf "$T" | wc -l; tar tf "$T" | grep -c '^\./bin'; tar tf "$T" | grep -c '^\./test'
stat -c %s "$T" projects/indium/build/prism-initramfs.tar projects/indium/build/uefi-*.img

touch projects/coreutils/src/cat.ritz             # then time shell-image again
```

Once step 0 of section 4 lands, the wrapper is unnecessary: the build stamps
its own lines.

## 3. Target model

```
toolchain unit (Linux; verified, never built, by an Indium build)
    ritz1, rllvm, razm, rld, eventually rz
            |
            v
units (Harland)                        source layer
    kernel: harland.elf, BOOTX64.EFI       tracked files -> /src/rz
    one per packaged [[bin]]                     |
            |                                    |
            v                                    v
layers:   base    bin    devbox    src    test
              \     |      |       /        |
               v    v      v      v         v
image:        indium  ------------------> indium-test  (indium + test)
                 |
boot params:  mode=shell | mode=prism | mode=prism-v2 | mode=test | run=PATH
```

- **Indium owns** the image definition, `/etc`, zoneinfo placement, the
  layout, its `init` and the tools that assemble an image. It owns no other
  program.
- **A project owns** its programs and says, in its own `ritz.toml`, that a
  binary targets Harland. That statement is what ships it (section 5).
- **The bootstrap set** is the only Linux output Indium depends on: ritz0
  compiles `ritz1`, and `ritz1` compiles `rllvm`, `razm`, `rld` and,
  eventually, `rz`. It is one unit with a content key, produced by the
  build image or by one local bootstrap. An Indium build checks the key and
  uses the binaries; it builds none of them (section 4.3). `rz build <pkg>`,
  `rz test` and the `--all` sweeps keep building Linux variants for host
  tests; that is not an Indium build.
- **Everything an Indium build compiles targets Harland**, including the
  Harland copies of `ritz1`, `rllvm`, `rld`, `razm` and `rz` that are the
  guest's toolchain in `/bin`. They are programs like any other.
- **One image.** Shell, Prism and every test boot the same bytes; a command
  line on the boot volume picks the mode (section 7).
- **Later**, the same plan runs on Indium: the build is `rz`, the sources
  are at `/src/rz`, the toolchain is in `/bin`.

## 4. Build pipeline design (C2)

Before: 99.0 s with nothing changed (1:51.7 on a colder page cache), 1:58.7
for one coreutils file, 1:50.7 for one ritzlib file, 126 targets rebuilt
each time. After: a no-op in seconds, and a one-program change that rebuilds
that program and the image pack.

The order follows the measured costs (section 2.7):

| Step | What it removes from the 99.0 s no-op | Also helps |
|---|---|---|
| 0. Timing on every line | nothing; it is how the rest is measured | every later number |
| 1. The cache in the native build | 26.5 s of unchanged Harland compiles (and the Linux ones, until step 2 stops building them) | every `rz build` and `rz test` in the tree |
| 2. Harland only; toolchain consumed | 66.3 s: 49.9 s of Linux programs no image holds, 16.4 s of bootstrap set and `rz` rebuilt | cold and changed builds, which a cache cannot help |
| 3. Binary-level skip, content keys | the closure discovery and relink left after step 1 | the gate, keyed on content |
| 4. Real file targets | the phony steps: the kernel make (1.9 s), repeated checks | prism after shell |

Steps 1 and 2 are independent and can land in either order. Step 1 makes
unchanged work free everywhere; step 2 removes two thirds of the work from
every Indium build, including the first one after a pull. Packing is under
0.5 s today and is not a target of this ticket.

### 4.1 Step 0: elapsed time on every build line

**Format.** Each phase and target line starts with the time since the build
began, to the millisecond. A completion line also carries how long that
target took. The run ends with the slowest targets and the reuse counts.

```
[+0.000s] === indium: building with ritz1 ===
[+0.081s] toolchain 3f2a9c1e verified (ritz1, rllvm, razm, rld)
[+0.094s] 📦 Building rzsh (debug)...
[+0.102s]   🔨 rzsh <- src/main.ritz (x86_64-unknown-none, 0 asm files)
[+0.118s]   = 40 modules reused, 1 compiled (src/line.ritz)
[+1.204s]   ✓ build/debug/rzsh.elf (1.102s)
...
[+4.137s] indium: 93 units, 91 reused, 2 rebuilt; 0 Linux targets
[+4.137s] slowest: rzsh 1.102s, layer bin 0.140s, image 0.110s
```

**Where it lands.**

- **`rz build`** (`projects/rz/src`): a small clock module holds one
  `Instant` (`projects/ritz/ritzlib/instant.ritz`, `CLOCK_MONOTONIC`) and
  formats the prefix. The lines that get it are the ones the pipeline
  already prints: the package line (`build_one.ritz:146-148`), the target
  line (`build_exec.ritz:42-52`), the completion line (`build_ctx.ritz:32-34`),
  the link notes, and step 1's reuse line. The completion line gains the
  target's duration. `build_all.ritz` measures with the wall clock today
  (`:231, :286`) and moves to the same `Instant`.
- **One timeline across processes.** The first process exports
  `RZ_TIMING_ORIGIN`, its monotonic reading in nanoseconds; a child that
  finds it uses it as the origin. `CLOCK_MONOTONIC` is system-wide, so make,
  the stager and each `rz build` share one clock. Buffered output from
  parallel workers keeps the stamp of when each line was produced.
- **The stager and the Makefile.** `stage_initramfs.sh`'s `=== Building`
  lines and the Makefile's `===` phase lines go through one helper,
  `projects/indium/tools/phase.py`, with the same format and origin;
  `indium_build.py` uses it directly when it replaces the stager.
- **The summary.** The ten slowest targets with their durations, and the
  counts of targets reused and rebuilt, at the end of each `rz build` and of
  the whole image build.

**The switch.** On by default; `RZ_TIMING=0` turns it off. A measurement
that has to be asked for is missing from the run that was slow. The prefix
is one fixed-shape token, so `projects/rz/test/parity.py`'s normaliser
(`:275`) strips it, and a tool that parses build output either strips it or
sets `RZ_TIMING=0`.

**Acceptance.** Every phase, target and completion line of an image build
carries a stamp with three decimals. The per-target durations of a run sum
to within 5% of its total. The tables of section 2.7 are reproduced from one
log with no wrapper. The parity harness passes with timing on.

### 4.2 Step 1: wire the cache into the native build

All in `projects/rz`:

- `build_compile` and `build_step` look a module up in `lib/cache.ritz`
  before emitting and compiling it, and store it after. The key is rz0's,
  through `lib/cache_key.ritz`: the compiler's codegen fingerprint, the
  target, the object flags, the module's identity and source digest, and
  its imports' digests (interface hashes, #5282). A module is then compiled
  once per (compiler, target, flags, content) and shared between binaries,
  packages and worktrees; indium's 61 binaries stop recompiling the ritzlib
  modules they share.
- `--no-cache` bypasses the lookup, as rz0's does.
- Every target prints how many modules were reused and which were compiled
  (the `=` line above).

### 4.3 Step 2: Harland only, and the toolchain consumed

**The toolchain unit.** The bootstrap set is one unit:

| Member | Built by | Locally | In the build image |
|---|---|---|---|
| `ritz1` | ritz0, through `ritz1_bootstrap`, then itself | `projects/ritz/ritz1/build/ritz1` (`make -C projects/ritz ritz1-bootstrap`, `projects/ritz/Makefile:370-372`) | `/rz/projects/ritz/ritz1/build/ritz1` (`projects/builder/Dockerfile:102`) |
| `rllvm`, `razm`, `rld` | `ritz1` | `projects/ritz/build/producers/<id>/` (`projects/ritz/producers.py`) | `/rz/producers/`, named by `RITZ_RLLVM`, `RITZ_RAZM`, `RITZ_RLD` (`Dockerfile:113-114, 158-160`; `projects/builder/pack_tree.py:66-83`) |
| `rz` (eventually) | `ritz1` | `projects/rz/build/debug/rz`, kept by `./rz`'s own key (`rz:73-109`) | `/rz` |

Its key is the sha256 of the members' sha256s. It is written beside the
binaries as a `TOOLCHAIN` record that also names the source key the unit was
built from: `builder_src_key.py --toolchain`, which covers exactly what the
bootstrap reads (ritz0, `ritz1/src`, ritzlib, the runtime shims, rllvm,
razm, rld and the recipes; `projects/builder/README.md`, "Image versioning
by content").

**Where the unit comes from.**

- In CI and task rooms, from the build image, or from the published
  `toolchain-<key>` tarball that is unpacked once per key
  (`projects/ritz/tools/toolchain_tarball.py`, `toolchain_gate.py`). Neither
  runs a bootstrap.
- Locally, from one bootstrap: a new `make -C projects/ritz toolchain`
  builds `ritz1`, then the producers with it, and writes the record.

**What an Indium build does with it.** It verifies and nothing else: the
record exists, each member hashes as recorded, and the record's source key
is this tree's. That is four file hashes and one key computation. If the
check fails the build stops and names the command; it does not start a
bootstrap. Every unit key below holds the toolchain key, so a new toolchain
is a clean miss for everything and never a mix.

Three things change to make that true:

- The image compiler becomes `ritz1`, the fully bootstrapped one, in place
  of `ritz1_bootstrap` (`projects/indium/Makefile:66-67`). It is what the
  build image ships and what `./rz build` already defaults to
  (`rz:110-126`).
- The producers are built by `ritz1`. Locally `producers.py` prefers ritz0
  when llvmlite imports (`tool_compiler`, `:324-343`), and `./rz` builds
  `rz` with ritz0 (`rz:100`).
- The build image keeps its producers for a mounted checkout whose
  toolchain source key equals the image's. Today the entrypoint drops
  `RITZ_RLLVM`, `RITZ_RAZM` and `RITZ_RLD` for every mounted checkout, which
  then rebuilds them (`projects/builder/entrypoint.sh:141-147`).

**Target scoping.**

- `rz build` gains `--bin NAME` (repeatable; parity with
  `build_cli.py:64-74`) and `--target-os OS`, which selects the `[[bin]]`s
  whose `target_os` is `OS`. An Indium build passes `--target-os harland`
  and names the binaries it stages.
- The stager stops building the `rllvm`, `rld` and `razm` packages' Linux
  binaries and archives (12.0 s per run) and the `rz` package's Linux
  binaries (4.4 s). Their Harland binaries are built like any other
  program's.
- `isr_stubs.linux.o` is assembled by the toolchain's `razm` (`RITZ_RAZM`),
  not by `projects/razm/build/debug/razm` (`Makefile:42, 327-332`). That was
  the only Linux variant an image build consumed.
- A test asserts the count: an Indium build links zero Linux targets.

### 4.4 Step 3: skip whole binaries, and content keys

With the object cache a no-op still discovers each closure and relinks each
binary. Skipping those needs a key per binary:

| Level | Unit | Key is the sha256 of |
|---|---|---|
| 1 | toolchain | the sha256 of `ritz1` and of each producer (section 4.3) |
| 2 | binary (a packaged `[[bin]]`, or the kernel set) | level 1, the profile, the resolved `[[bin]]` stanza and flags, the linker script and runtime shim digests, and the sorted `(workspace-relative path, sha256)` of every source in the import closure |
| 3 | layer | the sorted `(image path, sha256)` of its members |
| 4 | image | its layer keys, the kernel key, the disk parameters |

This extends the two layers the gate has
(`projects/ritz/tools/builder_src_key.py`: a toolchain key and a staged-tree
key defined in terms of it; `os_build.py`'s MANIFEST; epic AGAST #5056).
Level 2 is the provenance record `rz` already writes beside every binary,
minus `binary_sha256`, with two changes: paths become workspace-relative
(they are absolute today) and the stanza and linker script digests are
added.

- **Port `binary_is_up_to_date`.** A binary whose manifest matches the
  record computed now is not rebuilt and prints `= <name> up to date`.
  Landed in `projects/rz/src/build_exec.ritz` and `build_free.ritz`: the
  record this build would write, rendered with the digest of the binary on
  disk, must equal the recorded manifest byte for byte, so a rewritten
  binary or a torn manifest never passes. `[[lib]]` archives get the same
  proof from a record of their members and of every module their closures
  hold (rz0 keys archives by cache key, so the two CLIs do not share that
  record).
- **Do not rediscover the closure to find that out.** Rediscovery is one
  `list_deps.py` process per binary, about 0.34 s each. Landed as
  `projects/rz/src/closure_cache.ritz`: each discovery runs `list_deps.py
  --record` and keeps the closure under the sha256 of the query (entry,
  package root, `--deps`, `--sources`, `RITZ_PATH`) and of the resolver's
  code, in `projects/ritz/.ritz-cache/closures/`. The record also keeps the
  candidates the resolver probed and found absent and the `ritz.toml` files
  that registered a namespace, with their digests. A closure is recalled
  only while every probed candidate is still absent and every `ritz.toml`
  hashes the same, and a target is reused only when the manifest rendered
  from it is the recorded one: an edited source, a new import and a new file
  shadowing an import all rediscover. That closes the gap the recorded
  manifest alone left, so no `--verify-closure` is needed. The package's
  provenance (the compiler, producer and linker digests, `clang --version`)
  is computed once per package, not per target.
- **Content, never mtime.** A rebase that rewrites files with the same bytes
  rebuilds nothing.
- **Binaries in parallel.** A package's `[[bin]]`s run on the `-j` pool the
  way `build_all.ritz` schedules packages, with output released in plan
  order.

**Measured** with the binary-level skip, the recorded closures and the
stager's per-ELF Python and `basename` processes removed (C2 #5509): the
same 48-core host, `ritz1_bootstrap`, each run timed by its wall clock and
counted by its `🔨` and `= <name> up to date` lines. The host's load
average was about 290 throughout (other rooms' gates), so the uncontended
figures are lower still.

| Case | Before (section 2.7) | After | Rebuilt / reused |
|---|---:|---:|---:|
| `make shell-image`, nothing changed | 99.0 s, 126 rebuilt | 4.6 s | 0 / 134 |
| `make prism-image` straight after | 100.6 s | 4.2 s | 0 / 134 |
| `touch` on a coreutils and a ritzlib source | 1:58.7, 126 rebuilt | 5.0 s | 0 / 134 |
| one line added to `projects/coreutils/src/cat.ritz` | - | 6.0 s | 2 / 132 (`cat`, `cat.linux`) |
| one line added to `projects/ritz/ritzlib/fmt.ritz` | 1:50.7, 126 rebuilt | 42.7 s | 20 / 119: what imports `fmt` |

What a no-op still spends: about 1.1 s in the kernel make and the
`ritz1_bootstrap` check, 0.2-1.1 s per package at that load in `rz` start-up and
provenance (15 packages), and under 0.5 s packing. The 15 targets a ritzlib
edit rebuilds include the Linux ones step 2 removes; `./rz` also rebuilds
`rz` and the producers whenever ritzlib moves (`rz:73-109`).

### 4.5 Step 4: real file targets driven by stamps

One driver, `projects/indium/tools/indium_build.py`, used by the Makefile,
`build_os.sh` and `mkiso.sh`:

```
indium_build.py plan     # what ships and where (section 5); writes key stamps
indium_build.py build    # verify the toolchain, then build stale units in parallel
indium_build.py check    # the gate's reuse test, by content
```

`plan` is the one phony step. It computes every key and rewrites
`out/<compiler>/<profile>/keys/<unit>.key` only when the key changed. The
layer tars, the initramfs and the disk are ordinary file targets whose
prerequisites are those stamps, so make's mtime rules are driven by content:
when nothing changed no stamp is touched and make has nothing to do.

| Target | Today | After |
|---|---|---|
| `compiler` | phony; runs the `ritz1_bootstrap` make every time | removed; the build verifies the toolchain key |
| `kernel`, `userspace`, `initramfs-bin` | phony, always run | removed; `plan` and `build` own them |
| `shell-image`, `prism-image` | two tars, two disks, behind phony prerequisites | aliases of one `image` target (section 7) |
| layer tars, `initramfs.tar`, the boot volume | n/a | real files behind key stamps |
| `shell`, `prism`, `run*`, `debug*` | build, then QEMU | depend on `image`; differ in the command line |
| `$(HOST_RAZM)`, `$(DEVBOX_ISR_O)`, `$(RUNTIME_SHIM)` | rebuilt through a phony prerequisite | members of the `devbox` layer, made with the toolchain's `razm` |

Outputs move to one root, shared with the gate:

```
out/<compiler>/<profile>/
    kernel/    harland.elf  BOOTX64.EFI  HWINV.EFI
    keys/      <unit>.key
    layers/    base.tar  bin.tar  test.tar  devbox.tar  src.tar
    image/     initramfs.tar  indium-test.tar  MANIFEST
    plan.json  build.log
```

Package build directories stay where they are; only Harland artefacts enter
`out/`. Layers are tar segments and the initramfs is their concatenation,
so a one-program change rewrites `bin.tar` and re-concatenates. The boot
volume's size is computed from its payload instead of fixed at 64 MiB
(C5's finding: 52.3 MB used, the rest padding).

### 4.6 The build log

The log is the stamped output of section 4.1, kept as
`out/<compiler>/<profile>/build.log`, with the same facts machine-readable
in `plan.json`. A rebuilt line names the first input whose digest changed:

```
[+0.412s] = coreutils:head                reused
[+0.415s] * rzsh:rzsh                     rebuilt  (projects/rzsh/src/line.ritz) (1.102s)
[+1.530s] = kernel                        reused
[+1.670s] * layer bin                     rebuilt  (1 of 43 members changed) (0.140s)
[+1.671s] = layer test                    reused
[+1.781s] * image                         packed   (51.2 MB) (0.110s)
```

### 4.7 How the scoped build meets the size work

C5's three findings (`IMAGE_SIZE.md`) and what each means here:

- **Harland-only scoping changes the build tree, not the image.** It stops
  writing 11.7 MB of Linux ELFs under `projects/*/build/debug`. The image
  never held them, so its size does not move.
- **`-Os` for freestanding targets (#5515)** changes the object flags, and
  the flags are in every Harland object's cache key. It lands after step 1:
  one full miss, then ordinary reuse. It also lands after the
  byte-identical check of section 4.8, which it would otherwise break.
- **Deduplicated ritzlib text (9.55 MiB across the static binaries) and a
  compressed tar** shrink the pack. The pack already takes under 0.5 s
  (`mkinitramfs.py` 0.138 s, `mkuefi.py` 0.110 s), so both are size work,
  not speed work, and neither gates this ticket.
- **One image (section 7)** makes the image key the only pack: every
  saving and every cost in the three points above is paid once.

### 4.8 Acceptance

On the baseline host:

| Case | Before | Target |
|---|---:|---|
| `make shell-image`, nothing changed | 99.0 s warm, 1:51.7 colder; 126 rebuilt | at most 5 s, 0 rebuilt |
| One coreutils source file changed | 1:58.7, 126 rebuilt | that program's build plus at most 5 s; 1 binary, the `bin` layer and the image |
| One ritzlib module changed | 1:50.7, 126 rebuilt | only the Harland binaries that import it |
| Prism after shell | 1:55.5 (100.6 s warm) | 0 s of build: the same image (section 7) |
| Linux targets linked by an Indium build | 34 (66.3 s) | 0 |
| Toolchain members built by an Indium build | 7 targets and `rz` (16.4 s) | 0; the key is verified in under 0.5 s |
| Every build line | no time | elapsed time to the millisecond |
| Cold build, toolchain present | to measure with step 0 | at most half the before figure |
| A commit that changes no packaged input | whole OS rebuilt in the gate | 0 units rebuilt |
| The image after steps 1-4 | - | `/bin` and `/test` byte-identical to a build by the same compiler before the change (`os_build.py same`) |

## 5. Packaging convention (C3)

### 5.1 The rule

> A `[[bin]]` with `target_os = "harland"` in a workspace package ships in
> Indium, at `/bin/<name>`.

`<name>` is the bin's name without a trailing `.harland`. `target_os =
"harland"` is already written on all 90 shipped binaries, so adding a
Harland `[[bin]]` to any package puts it in the next image with no other
edit.

Exceptions are declared where the binary is declared:

```toml
[indium]                       # package level, optional
dir = "/test"                  # default directory for this package's bins
compiler = "ritz1"             # initramfs.pkgs' compiler=; only while ritz0 can build an image

[bin.ritzgrep.indium]          # per bin, optional
aliases = ["rg"]               # extra names for the same ELF

[bin."ritz1.harland".indium]
install = "/bin/ritz1"         # a path other than the default

[bin.cat.indium]
ship = false                   # not packaged; a reason is required
reason = "duplicate of X, removed by <ticket>"
```

`manifest.py`'s schema rejects unknown keys, so these tables are added
there, in `projects/rz/lib/manifest_*.ritz`, and to the generated
`RITZ_TOML_SPEC.md`.

**Why this and not a manifest.** A list in indium is a second statement of
something the owning project already said, and the second statement is the
one that drifts (section 2.5). A per-bin opt-in key is still an edit someone
forgets. A convention with declared exceptions makes the default the right
outcome and puts every deviation next to the binary it concerns.

`projects/indium/tools/indium_build.py` implements the rule: `plan`
prints what ships and where, `stage` builds the planned packages and
stages their ELFs into `/bin` and `/test`. `host PACKAGE BIN` builds one
hosted bin the image's recipe runs, such as authd's `adduser`, with the
compiler `stage` gives that package.

### 5.2 Details

- **Scan.** Every package `rz.toml`'s `members` match. A package under
  `[workspace.exclude]` is scanned only if its `ritz.toml` has an `[indium]`
  table (buddhafinger and `ritz/ritz1` are excluded from the `--all` sweep
  and do ship; the fixture workspaces do not).
- **`/bin` or `/test`.** `/bin` unless the package's `[indium] dir` or the
  bin's `install` says `/test`. Everything under `/test` is the `test`
  layer, which only the test image carries (section 7).
- **Symbols.** A `/bin` program is staged without its `.symtab`, `.strtab`
  and `.debug_line` (`tools/elf_strip.py`): the kernel loads a program by
  its program headers and nothing on Harland reads the rest. The whole file
  stays at `projects/<package>/build/debug/<bin>.elf`, which is the one to
  give rdb or rprof for a `/bin` program; no loaded byte differs between
  the two. A `/test` fixture is staged whole, because the profile and
  debugger boots hand the staged file itself to the host tool.
- **Init and image membership.** Not properties of a program. There is one
  `/bin/init`, indium's, and the boot parameters say what it starts.
- **Names.** Two units that resolve to the same image path are an error at
  plan time, not an overwrite in list order. An alias is a name in the
  same directory as its binary. It is meant to be a tar hard link to the
  same bytes; until M10 adds hard-link entries the stager writes a copy.
- **Compiler pin.** `[indium] compiler` keeps `compiler=`'s meaning: it
  applies only when the image compiler is ritz0. With `ritz1` as the one
  image compiler (section 4.3) nothing needs it, and it is removed.

### 5.3 The guard test

`projects/ritz/tools/test_indium_initramfs_pkgs.py` keeps its name and reads
the plan (`indium_build.py plan`) instead of `initramfs.pkgs`. It checks
drift in both directions and restates no list:

- **Built but not shipped.** Every Harland `[[bin]]` in a scanned package is
  in the plan exactly once or carries `ship = false` with a reason. An
  excluded package with a Harland bin and no `[indium]` table fails, unless
  it is a fixture workspace.
- **Shipped or expected but not built.** Every `/bin/NAME` and `/test/NAME`
  that init, `shell_session.py`, a boot script's command line or the dev-box
  smoke names is in the plan. Every `install` and `aliases` names something
  real. No path has two owners. Nothing in `/test` is also in `/bin`. The
  built image's file list equals the plan.

Tests that keep their intent: one planner and no private list in any
consumer; the pin builds with ritz1 and its manifest says so; one compiler
for the image. Tests that pin a hand list (`COREUTILS_HARLAND`, the `bin=`
field assertions) are deleted. For the migration only, one test compares
the plan's names with the names staged before the change.

### 5.4 Moves out of `projects/indium/user`

`/bin` and `/test` names do not change, with the exceptions noted.

| Today in `projects/indium/user` | What it is | Goes to |
|---|---|---|
| `init_interactive`, `init_prism` | the distribution's inits | one `init` in `projects/indium/src/` with both behaviours as modes (section 7); the boot scripts write `-- mode=shell` to the boot volume's `harland/cmdline` instead of installing another init (done) |
| `svcd`, `svc_probe`, with `svc_manifest`, `svc_restart` | the service supervisor (harland `docs/SUPERVISOR.md`), the service its boot test supervises, and their host tests and manifests | new package `projects/harland/svc`, beside the supervisor's design; init imports `svc.svc_restart` for its own restarts; `/bin/svcd` and `/test/svc_probe` unchanged (done) |
| `init` (Tier-1 runner), the `/test` fixtures (`hello`, `exitcode`, `seq10`, `spin`, `fd_*`, `mmap_*`, `cap_*`, `pipe_test`, `pty_test`, `tcp_test`, `tcp_serve_test`, `sys_test`, `writefile`, ...), `minimal_syscall`, `portable_getpid` | the kernel's acceptance suite | new package `projects/harland/tier1`, `[indium] dir = "/test"`; the runner becomes `/test/tier1` |
| `ritz_check`, `src_check`, `paste_check`, `toolchain_check` | inits and fixtures of harland's boot scripts | `projects/harland/tier1`. `toolchain_check` moves from `/bin` to `/test` |
| `prof`, `prof_target` | the in-OS profiler's runner and the hot spot its boot test profiles | new package `projects/harland/proftools`, beside `prof_abi`; `prof_target` keeps `/test/prof_target` by its install line (done) |
| `cat`, `mkdir` | duplicates of coreutils' Harland `cat` and `mkdir` | deleted; coreutils' own become `/bin/cat`, `/bin/mkdir` |
| `echo`, `ps` | core tools | `projects/coreutils` |
| `tool_io.ritz` | a helper shared by the above | with its users; anything general goes to ritzlib |
| `ping`, `ping_cli`, `udp_send`, `udp_recv`, `udp_echo`, `ifconfig`, `ip`, `net_addr`, `net_show`, `net_tool` | ring-3 net tools on harland's `libnet` | new package `projects/harland/nettools` (done) |
| `net_attach`, `dig_transport` | the attach prologue and the DNS transport, shared with `init`, `resolvd` and the TCP boot tests | `libnet`, as `libnet.attach` and `libnet.dns_transport` (done) |
| `dig`, `dig_cli` | the DNS client; its codec is `projects/dns` | `projects/dns/harland`, a package of its own beside dns's Linux `dig`, as `dig.harland`: `libnet` depends on `dns`, so `dns` cannot depend on `libnet` (done) |
| `resolvd`, `resolvd_probe`, `resolve`, `resolvctl`, `confine`, with `dns_sys`, `sys_mount`, `resolvctl_channel`, `resolve_cli`, `confine_cli` | the DNS resolver service, its clients and its boot-test probe; the resolver core is `projects/dns` | `projects/dns/harland`, beside `dig.harland`, at the same image paths (done) |
| `jamz` | the music player: WAV, FLAC, MP3 and Ogg Vorbis on the HDA output | its own package, `projects/jamz` |
| `linker.ld`, `linker_pie.ld`, `linker_spawned.ld`, `user.ld` | what a Harland link reads | `projects/ritz/runtime/harland/`, beside `ritz_start.harland.*` |
| `libharland.ritz`, `portable_hello.ritz` | built and imported by nothing | deleted |
| `test/test_dig_cli.ritz`, `test_net_show.ritz`, `test_ping_cli.ritz`, `test_confine_cli.ritz`, `test_dns_sys.ritz`, `test_resolvctl_limits.ritz`, `test_resolve_cli.ritz` | host tests of the above | with their modules (done) |

After the moves `projects/indium` holds its init, the image definition,
`tools/`, `docs/`, `iac/` and its tests.

What `projects/indium/src` holds, and why (the move is done:
`projects/indium/ritz.toml` declares `init` and `indium-setup`):

| File | Why it is init's |
|---|---|
| `indium_setup.ritz`, `setup_*.ritz`, `init_setup.ritz` | first-boot setup and init's call to it (`docs/FIRST_BOOT.md`) |
| `init.ritz` | PID 1: reads its mode and runs the Tier-1 suite when there is none |
| `boot_mode.ritz` | the mode, read from the command line's words after `--` (section 7.4); `test/test_boot_mode.ritz` is its host test |
| `init_modes.ritz`, `init_split.ritz`, `init_login.ritz` | what each mode starts: rzsh, the Prism sessions, prismd, the console login |
| `init_svcd.ritz` | svcd beside every mode: starts it, and again when it ends |
| `input_check.ritz` | the suite's read of the queued input events, which needs init's bootstrap INPUT capability: no other program holds it |

A follow-on that shortens "adding an app" further: a Harland `[[bin]]` is
about 12 lines because each restates the triple, `freestanding`,
`link_runtime`, `pic` and the linker script. Once the scripts live in the
runtime directory, `target_os = "harland"` can imply all of them.

### 5.5 The builder image

`make builder-image` packs the thin image a person develops on: it boots
to a login, builds and tests a package with its own toolchain, and runs
Prism and its terminal. It is the developer image less everything that is
not a base program. Its programs are the **base tier**, declared where each
binary is declared, as the rest of section 5's exceptions are:

```toml
[indium]
tier = "base"                  # every Harland bin of this package

[bin.cat.indium]
tier = "base"                  # this bin
```

`base` is the one tier, and a base program is in `/bin`: the builder image
has no `/test`. `indium_build.py plan --tier base` prints what it holds,
and `stage --tier base` builds a package whose Harland bins are all base
by its system (`rz build P --target-os harland`) and any other with
`--bin` and its base bins, so no other program of it compiles. The kernel,
the loader and goliath2, which packs the root pool, build in the same pool
of builds. Nothing else is compiled for the image, and it shares no file
with the full one but the kernel.

Besides `/bin` it holds the link inputs a guest build reads at fixed paths
(`/lib/ritz_start.o`, `/lib/linker_pie.ld`), the monorepo at `/src/rz`
(section 6), the splash and wallpaper Prism draws, svcd's
`/etc/services`, and an account store with the default account (`harland`,
password `harland`), made by authd's hosted `adduser`. It boots
`-- mode=login` (`CMDLINE_builder`); `-- mode=shell` and `-- mode=prism-v2`
boot the same image. `make builder` boots it on this terminal.

The list comes from what the image runs. On the guest, `rz build` and `rz
test` exec only `/bin/ritz1`, `/bin/rllvm` and `/bin/rld`
(`projects/rz/src/guest_build.ritz` `image_toolchain`), then the test
programs they link with ritzunit's `bin_main.ritz`: there is no runner
binary, and razm is linked into rllvm. A login runs init's console login,
the services svcd starts, and the session authd starts. The rest is what
working on a checkout needs:

| Program | Package | Why it is in the builder image |
|---|---|---|
| `/bin/init` | indium | PID 1 |
| `/bin/indium-setup` | indium | first-boot setup, which init runs on a machine with no account (`setup=account`) |
| `/bin/svcd`, `/bin/svc`, `/bin/svclog`, `/bin/svcstore` | harland/svc | the supervisor init starts, its control tool, its log writer and reader, and what moves the logs to disk |
| `/bin/updated`, `/bin/update` | harland/svc | the service that updates the system, and its client |
| `/bin/updatefetch` | harland/updatefetch | the process that downloads for it |
| `/bin/netd` | harland/system | the network, an `/etc/services` service |
| `/bin/wifid` | harland/wifi | an `/etc/services` service; exits 0 without a radio |
| `/bin/resolvd` | dns/harland | name resolution, an `/etc/services` service |
| `/bin/authd`, `/bin/home_opener`, `/bin/login`, `/bin/phrase` | authd | the console login (`mode=login`), which opens the account's home, and changing the personal phrase |
| `/bin/sshd`, `/bin/ssh`, `/bin/ssh-keygen`, `/bin/scp` | ssh | logins over the network (`sshd=on`), and reaching a remote |
| `/bin/rzsh` | rzsh | the shell, and the rescue initramfs's |
| `/bin/ls` | ls | listing |
| `/bin/cat`, `/bin/cp`, `/bin/mv`, `/bin/rm`, `/bin/mkdir`, `/bin/rmdir`, `/bin/touch`, `/bin/ln`, `/bin/chmod`, `/bin/stat`, `/bin/du`, `/bin/df` | coreutils | making, moving and inspecting files |
| `/bin/head`, `/bin/tail`, `/bin/wc`, `/bin/ritzgrep`, `/bin/rg`, `/bin/find`, `/bin/sort`, `/bin/uniq`, `/bin/tee` | coreutils | reading and searching a checkout and a build's output |
| `/bin/env`, `/bin/ps`, `/bin/uname`, `/bin/sleep`, `/bin/true`, `/bin/false` | coreutils | the environment, the processes, the machine, and scripts |
| `/bin/rz` | rz | `rz build`, `rz test`, `rz new` |
| `/bin/ritz1`, `/bin/rllvm`, `/bin/rld` | ritz/ritz1, rllvm, rld | the compiler, the `.ll` assembler and the linker `rz` runs |
| `/bin/razm` | razm | the `.s` assembler, run by hand |
| `/bin/deckard` | deckard | git |
| `/bin/prismd`, `/bin/prism-session`, `/bin/prism-wm`, `/bin/prism-greeter`, `/bin/prism-prompt` | prism | the split Prism session (`mode=prism-v2`): the display server, the broker, the window manager, the greeter and the lock prompt |
| `/bin/prism_session` | prism | the one-process session `mode=prism` and the split session's fallback run |
| `/bin/session` | prism | the program authd starts at every login, the console's too |
| `/bin/prismterm` | prism | Prism's terminal |

`projects/ritz/tools/test_indium_initramfs_pkgs.py` holds the tier to the
tree in both directions: every program the sources above name for these
boots (the guest toolchain, `/etc/services`, init's login, shell and Prism
modes, authd's session, the split session's programs) is base, and this
table names exactly the base tier, so a base program without a reason, or
a reason without a program, fails.

**The gate.** `tools/test_builder_boot.sh` builds the image, boots it on
`make builder`'s machine with a blank storage disk, logs in at the console
as `harland`, runs `rz new demo`, `rz build demo`, the program and `rz test
demo`, each exiting 0, and logs out (`tools/builder_session.py`).

**The gold image.** `make builder-release` packs the same tree without the
account store, as one disk with a release's manifest and checksums. It is
published in numbered versions, and `dist/indium-builder` boots one on a host
with no checkout ([`BUILDER_IMAGE.md`](BUILDER_IMAGE.md);
[`RELEASE.md`](RELEASE.md), "The gold builder image").

The full images (`make shell-image`, `make prism-image`) are unchanged and
keep building every Harland bin.

**Measured** on a 28-core shared host (`bangerang`, 2026-12-27, base
`15ec67392`) from a built toolchain, cold meaning no build output outside
the toolchain and an empty object store (`RITZ_CACHE_DIR`), compiler
ritz1. The host was busy: each figure is beside its 1-minute load average.

| Run | Wall | User CPU | Load, start to end |
|---|---:|---:|---|
| `make shell-image`, cold (before) | 221.1 s | 1333 s | 16.3 to 22.0 |
| `make shell-image`, nothing changed | 28.2 s | 30 s | 22.0 to 24.8 |
| `make prism-image` after it | 29.6 s | 32 s | 24.8 to 22.1 |
| `make builder-image`, cold | 103.9 s | 1009 s | 19.3 to 25.5 |
| `make builder-image`, nothing changed | 6.7 s | 7 s | 25.5 to 23.8 |
| `make shell-image`, cold, straight after the builder | 197.9 s | 1300 s | 23.8 to 16.4 |
| `make builder-image`, cold, on a host at load 50 | 190.7 s | 1002 s | 12.1 to 48.2 |
| `make shell-image`, cold, straight after it | 271.3 s | 1380 s | 51.5 to 23.5 |

The builder's cold build is 47% of the first shell-image figure and 53%
and 70% of the two taken beside it: under load the build is bound by the
CPU it is given, not by its order. Four builds every image needs are three
quarters of its CPU, each timed alone: the kernel (57.5 s, 340 s of CPU),
deckard (59.0 s, 208 s), goliath2 (60.8 s, 126 s) and ritz1 (11.3 s,
65 s). The full image builds the kernel before its packages and goliath2
after them; the builder builds all of it in one pool, so on an idle host
its wall is the longest of those, about a minute, and the ten seconds that
pack it.

| | Builder image | Developer image (`indium-test`) |
|---|---:|---:|
| Packages built, besides harland and goliath | 17 | 44 |
| Targets built, theirs included | 59 | 267 |
| Image | 207.7 MiB | 276.3 MiB |
| ... `/src/rz` | 168.5 MiB | 168.5 MiB |
| ... `/bin` | 31.1 MiB | 68.7 MiB |
| ... `/test` | none | 24.7 MiB |
| ... the rest | 8.1 MiB | 14.3 MiB |
| Power-on to a prompt, KVM | 3.6 to 4.6 s (`login: `) | 4.3 to 4.5 s (`/> `) |

### 5.6 The rest of Indium, built on Indium

`make native-build` boots the builder image and has the guest build every
other package of the workspace with its own `rz`, ritz1, rllvm and rld, then
takes the programs back to the host (`tools/native_build.py`). It needs KVM
and exits 0 only when every package built and every program of the full image
is there; a package that failed is named with its first error.

- **What it builds.** Every package with something for Harland (a `[[bin]]`
  with `target_os = "harland"`, or a `[[lib]]`) that the base tier does not
  hold, and the bins outside the base of a package that has both.
  `python3 projects/indium/tools/native_build.py plan` prints them.
- **How.** The boot runs one rzsh script as init's `run=`: it copies
  `/src/rz` to `/var/native-build/rz` on the storage pool, runs `rz build` on
  each package and records each exit status. The guest then powers off.
- **What it keeps.** The storage disk (`NATIVE_STORAGE`), and with it the
  guest's object cache, so the next run compiles what changed.
  `NATIVE_ARGS=--fresh` starts from a blank disk. The guest's console is
  `build/boot/native.log`.
- **What comes out.** `out/ritz1/native`, an OS layer as `tools/build_os.sh`
  writes one, its base programs from the builder image and the rest from the
  guest. The boot tests take it in place of a Linux build:

```bash
make -C projects/indium native-build
OS_PROFILE=native SKIP_BUILD=1 bash projects/harland/tools/test_shell_boot.sh
OS_PROFILE=native SKIP_BUILD=1 bash projects/indium/tools/test_prism_boot.sh
```

The Prism boot's dash stage runs a Linux `rperf` (`./rz build rperf`), and its
home-rebuild stage rebuilds the image with the Linux toolchain, whatever the
layer.

A library whose modules are partly Linux's says so in its manifest
(`only_for`, `projects/ritz/docs/PACKAGES.md`), or it does not build here.

**Measured** on `bc-skronk-metal` (192 CPUs shared with other builds, KVM)
on 2026-12-31, compiler ritz1: 75 packages, 220 programs. The guest had 32
CPUs and 16 GiB. The Linux rows are the same plan (`rz build --image-root`)
over the same packages one after another, held to 32 CPUs. Cold is an empty
object cache; warm is a new checkout with the cache full.

| Build | Cold | Warm | Host load |
|---|---:|---:|---|
| On Indium | 156.1 s | 34.8 s | 6 to 23 |
| On Linux, the same plan | 50.0 s | 5.3 s | 23 to 25 |
| On Linux, the ordinary build, packages in parallel | 30 s | | not recorded |

The guest also copies `/src/rz` first (14.4 s cold, 13.5 s warm), and the
whole job, the builder image included, took 196 s cold and 78 s warm. Cold,
3696 of 5751 module objects came from the cache, stored by an earlier package
of the same run; warm, all of them did. The guest's memory peaked at 2.3 GiB
cold and 0.3 GiB warm. The slowest packages, cold: `lx` 17.7 s, `steven`
14.2 s, `harland/system` 10.3 s, `goliath` 10.2 s and `tempest` 9.7 s.

## 6. The monorepo in the image (C4)

### 6.1 Layout

- **Path:** `/src/rz`, the workspace root. It is where the self-host subset
  lives today and where the guest's `rz` looks.
- **Read-only** on the guest (EROFS): a build runs in a copy under
  `/home/<user>/rz`.
- **Content:** the files git tracks, with their work-tree bytes, at their
  repository paths. Relative paths in manifests keep working, and `.git`,
  `build/`, `out/`, `.ritz-cache/`, `__pycache__` and anything untracked are
  out by construction.
- **`/src/rz/rz.toml`** is the real workspace file, not the synthesised
  two-member one, so the guest's `rz list` shows every project.
- **`/src/rz/MANIFEST.sha256`** is kept, over the shipped set, so
  `src_check` works unchanged. `/src/rz/SOURCE_COMMIT` records the commit
  and whether the tree was dirty.
- **A layer of its own** (`src.tar`), keyed on the tracked file list and
  contents.

### 6.2 Exclusions

One file, `projects/indium/src.exclude`, of path patterns. An exclusion must
never remove a directory `rz.toml` names: a `members` pattern that matches
nothing and a `[workspace.exclude]` entry that matches no package are both
errors, so the staged tree is checked by running `rz list` on it on the
host.

Tracked sizes, uncompressed (`git ls-tree -r -l HEAD`):

| Set | Files | Size |
|---|---:|---:|
| Everything tracked | 6,779 | 64.6 MB |
| ... minus `.github`, `.claude`, `.borque`, `archive/`, `projects/ritz/ucd` (7.9 MB of Unicode data files), `projects/harland/docs/hardware` (2.3 MB of machine dumps) | about 6,460 | about 53 MB |
| Build inputs only (`.ritz`, `.toml`, `.ld`, `.s`, `.ll`, `.grammar`) | 3,071 | 31.9 MB |

`projects/ritz` is 34.1 MB of the total (ritz0 10.3 MB, the UCD data 7.9 MB,
ritz1 4.6 MB, ritzlib 4.1 MB), and 13.9 MB of the tree is Python the guest
cannot run yet. A ustar archive adds a header and padding per file: about
5 MB for the full set.

Recommended default: the second row. Aaron chose the first, everything
tracked, and `src.exclude` ships empty (section 6.5).

### 6.3 What it supersedes

| Today | After |
|---|---|
| `selfhost_src.py stage` into `build/devbox-src` (`Makefile:341`) | the `src` layer; the subset remains as a named profile for `build_selfhost_image.sh`, and `selfhost_src.py check` is unchanged |
| `/share/ritzlib`, 4.26 MB, byte-identical to the copy under `/src` | a view of `/src/rz/projects/ritz/ritzlib`: tar hard-link entries to the same bytes, or the guest toolchain's default path moved there |
| `/src/hello.ritz`, `/src/devbox-pkg`, `/test/rz-workspace` | their paths inside `/src/rz` |
| `/lib/ritz_start.o`, `/lib/linker_pie.ld`, `/lib/isr_stubs.s`, `/lib/isr_stubs.linux.o` | unchanged: what a tool reads at a fixed path stays in `/lib`, where the guest's `rz build` links with it |

The image carries 11.94 MB of source this way today (`/src` 7.68 MB and
`/share` 4.26 MB). The net growth is about 41 MB uncompressed for the
recommended set and about 53 MB for everything tracked.

### 6.4 Order: after C5's container work

Uncompressed, the source layer would double the image. C5 measured what
makes it cheap, and C4 lands behind those changes:

- **A compressed container.** C5 measured today's tar at 48.67 MB and
  5.12 MB under zstd. Source is text and should do at least as well; the
  figure for the `src` layer is measured when it is built. Something must
  decompress it: the loader, or the kernel. `projects/squeeze` has inflate
  in Ritz today and no zstd.
- **Hard links in the initramfs.** The kernel's loader accepts only files
  and directories (`projects/harland/kernel/src/fs/initramfs.ritz:127-131,
  178-181`). Files are adopted in place, not copied
  (`fs/kfs.ritz:340-342`), so a hard-link entry is another name for the
  same bytes. That gives `/share/ritzlib` as a view and the `/bin` aliases
  at no size.
- **A computed boot volume size** (section 4.5).

The loader reads the whole tar into memory, so the layer costs its size in
RAM at every boot. Moving it to a separate read-only volume mounted at
`/src` is the alternative if that cost is too high; it needs kernel work
the layer does not.

### 6.5 As built

Aaron chose everything tracked. `projects/indium/tools/src_layer.py` stages
it and `mkinitramfs.py --layer` appends it to the Indium image, which
every mode boots (section 7). Measured on the dev box:

| | Before | After |
|---|---:|---:|
| `/src/rz` | the self-host subset | 6,900 files, 69.6 MB |
| `src.tar` (the layer) | | 77.0 MB; 12.2 MB under `zstd -19` |
| `indium-initramfs.tar` | 60.3 MB | 130.0 MB |
| initramfs load (7,402 files) | | 0.74 s |
| guest RAM free after boot (2 GiB machine) | | 1.92 GB |

Staging hashes the tracked files and packs in about 1.1 s; while the
layer's key holds, `stage` reuses the tar in about 0.3 s.

Two things C5 was to bring landed here, because the layer needs them:
hard-link entries (the kernel's loader accepts them: `/share/ritzlib` is
394 links into `/src/rz/projects/ritz/ritzlib`, and a tracked symlink to a
file becomes a link) and a `mkuefi.py` disk sized from what it holds (the
shell, prism and unlock boot volumes are FAT32 images `esp_image.py` sizes
the same way, section 7). The compressed container did not: the image carries the layer
uncompressed, and every mode boots the one image, so prism as well as the
shell pays its size in guest RAM at every boot until C5 lands it.

The whole tree exposed two limits of goliath, the guest's filesystem:

- **A directory held at most 256 entries**, and the loader dropped the
  rest. The tracked tree has directories of 814 (`ritz0/tests`), 369 and
  282 entries. The limit is now 65536 (`MAX_DIR_ENTRIES`), and the stager
  refuses a tree with a directory past it, so outgrowing it fails on the
  host, not on the guest.
- **Loading rewrote every directory on each file's path.** With the source
  tree that is 405 MB of directory blobs copied and hashed per boot, and the
  load took 114 s. The loader now collects the archive in a goliath
  `TreeBuild` and stores each directory once, children first: 0.74 s.

`devbox-smoke` checks the result on the guest: `rz list` in `/src/rz` shows
every project the host shows, `/test/src_check` verifies every file against
`MANIFEST.sha256`, and the guest builds and runs the `rz` fixture workspace
of its copy at `/home/harland/rz` with its own toolchain.

## 7. One image, boot parameters (C6)

### 7.1 Why the images differ today

They differ in three things, none of which needs a second image: the
program installed as `/bin/init` (`mkinitramfs.py --init`), the dev-box
files that only the shell tar gets (`Makefile:47-57, 339-345`), and the
QEMU command line (serial console and a storage disk for shell, a display
for prism). The first is a boot parameter, the second is an accident of
which Makefile rule grew the feature, and the third already lives outside
the image.

### 7.2 One image

- **`indium`**: layers `base`, `bin`, `devbox`, `src`. One
  system tree, one kernel, one loader. `make shell` and `make prism`
  boot these same bytes, packed as the root pool
  (`projects/harland/docs/ROOT_POOL.md`), and differ in the command line and
  the QEMU devices.
- **`indium-test`**: `indium` plus the `test` layer, which holds every test
  case: the Tier-1 runner and its fixtures, the boot-check programs
  (`ritz_check`, `toolchain_check`, `src_check`, `tcp_test`) and the
  fixture workspaces. It is a superset, so a test boots exactly the `/bin`
  that ships. Every boot script uses it and none packs its own tar.
- **The kernel needs no test build.** Its self-tests are compiled in and
  selected at boot already (`boot-test`, the fault-injection flags;
  `projects/harland/boot_abi/src/handoff.ritz:30-110`).
- **One `/bin/init`**, indium's. It reads its arguments and becomes what
  `init_interactive`, `init_prism` or a `--init <program>` image was before
  section 7.4.
- A boot that needs different *content* (a broken file, another zoneinfo
  tree) appends a small overlay segment to the shared tar instead of
  packing a new one.

### 7.3 How a command line reaches the kernel on the UEFI path

Today the GRUB path has a command line and the UEFI path has marker files:
the loader tests for about twenty `\harland\<name>` files and sets one
`HarlandBootInfo.flags` bit each (`projects/harland/boot/src/main.ritz:1568-1667`);
the kernel reads the same options as words on the multiboot2 line
(`projects/harland/kernel/src/boot_options.ritz:44-112`,
`kernel/src/main.ritz:297-305`). Flags are booleans, so neither path can
name a program, and the kernel hard-codes `/bin/init`
(`kernel/src/main.ritz:220`).

| Source | Works on | Needs | Verdict |
|---|---|---|---|
| QEMU `fw_cfg` (`-fw_cfg name=opt/harland/cmdline,string=...`) | QEMU only | a `fw_cfg` reader; harland has none | rejected as the mechanism: EC2, the laptop image and GRUB cannot use it. It can later be one more source feeding the same parser |
| UEFI `LoadOptions` (arguments in `startup.nsh`) | only a launch from the EFI shell; a firmware removable-media boot passes none | UCS-2 decoding; `EfiLoadedImage.load_options` is declared and unused (`boot/src/main.ritz:181-191`) | rejected: absent on the default boot path |
| A file on the boot volume, `\harland\cmdline`, read by the loader and passed in BootInfo | every UEFI boot: QEMU, EC2, hardware | one more file read beside `initramfs.tar`'s (`boot/src/main.ritz:1498-1546`); a BootInfo field; the kernel's existing word parser | **chosen** |

"Passed in BootInfo" is the transport in the chosen row, not a source of its
own: something still has to tell the loader.

The change:

- **Loader.** Read `\harland\cmdline` (at most one page) into loader memory
  and record it in `HarlandBootInfo` version 4 as `cmdline_phys` and
  `cmdline_size`, exactly as version 2 added the initramfs
  (`handoff.ritz:149-154`).
- **Kernel.** One parser takes a `StrView` from either source, the
  multiboot2 tag or BootInfo. The flag words keep their names and bits.
- **Marker files** keep working during the migration (the loader ORs them
  in), then each boot script writes words instead and the twenty lookups go.
- **Userland** reads the line at `/sys/boot/cmdline`.
- **The boot volume.** `make shell` and `make prism` lay out a directory per
  mode, holding links to the one loader, kernel and the rescue shell's
  `initramfs.tar`, and a `harland/cmdline` text file, and pack it as
  `<directory>.img`, the FAT32 disk QEMU boots. The system tree is the root
  pool, `<directory>.goliath`, which the command line names with
  `root=<pool id>`. QEMU can serve a directory itself (`fat:`), but as
  FAT16, which holds 516 MB. A boot script whose image
  has no `src` layer may still boot a directory
  (`projects/harland/tools/test_tier1_boot.sh`). A real disk image (EC2,
  laptop, ISO) is packed once with the command line it should boot with.

### 7.4 The grammar

```
cmdline  = { word } [ "--" { arg } ]
word     = flag | key "=" value
flag     = name
key      = name
name     = ( "a".."z" | "0".."9" | "-" | "_" ) { ... }
value    = one or more bytes other than space, tab and newline
arg      = the same; PID 1 reads it from /sys/boot/cmdline, untouched
```

One line of ASCII, at most 4096 bytes; spaces, tabs and newlines separate
words; `#` starts a comment to the end of its line. The same text is valid
after `multiboot2 /boot/harland.elf` in `grub.cfg`. One splitter,
`projects/harland/boot_abi/src/cmdline.ritz`, serves the kernel and init,
so the two cannot disagree on where a word ends. The kernel logs the line
and the flags it chose (`Boot cmdline: ...`, `Boot options: 0x...`), the
same two lines from a GRUB and a UEFI boot given the same words.

Kernel words (before `--`):

| Word | Meaning |
|---|---|
| `boot-test`, `klog-dump`, `storage-format`, `home-mount`, `smp-user`, ... | every marker file's name, setting the same flag (`kernel/src/boot_options.ritz`'s `FLAG_WORDS`); `home-mount` is kept for older command lines and routes nothing: `/var` and `/home` both persist on every storage disk. It names where a pool from before that holds its one subtree, which the first mount moves under `/home` rather than `/var`; a `make prism` disk from before needs it once (`make prism CMDLINE_prism='home-mount quiet -- mode=prism'`) |
| `panic-on-request` | a word only, no marker file: the `PanicTest` syscall panics the kernel (`/test/panic_now`, the crash suite of `harland/tools/boot_suite.py`); without it the syscall is `-ENOSYS` |
| `log-input` | a word only, for tests: the kernel logs the first 64 records of its virtio input devices, key codes included, so what is typed at a passphrase or login prompt is on COM1 |
| `log-vcpus` | a word only, for tests: the kernel logs each vCPU's first entry and the CPU it enters on (`[vm] a vcpu first enters on cpu N`), which reaches the console inside whatever command started the guest (`harland/tools/test_lx_linux_boot.sh`) |
| `scrub-pass=SECONDS` | how long a background scrub of the storage pool takes to read all of it, from 1 to 31536000; default a day (harland `docs/PERSISTENT_TREE.md` §7) |
| `vm-test` | a word only, no marker file: `boot-test`'s vm self-tests and no other, the lx boot suite's (`harland/tools/suite_machine.sh`) |
| `first-boot` | a word only, no marker file: a blank storage disk is not formatted but held for setup (`docs/FIRST_BOOT.md`); the release's line has it |
| `ebs-data-format` | a word only, no marker file: the EBS volume attached as `sdb` is formatted though it is not blank, unless it holds something the kernel knows (`docs/FIRST_BOOT.md`, "The data volume"); only the release AMI's line has it |
| `service-disk=BB:DD.F` | a virtio disk, an NVMe controller or an AHCI HBA, by PCI address on segment 0, that the kernel's own storage stack leaves alone so that a service can own it (harland `docs/STORAGE_SERVICE.md` §9.1) |
| `init=PATH` | the program run as PID 1; default `/bin/init` |

A word the kernel does not know is logged, and fails a `boot-test` boot
(its `cmdline` verdict). A word starting with `/` is a path, not an
option: GRUB passes the kernel's own path first.

Init arguments (after `--`), read by indium's `init`:

| Argument | Meaning |
|---|---|
| (none) | the Tier-1 suite, as `mode=test`: every boot script that does not yet write a line boots `/bin/init` and expects it |
| `mode=shell` | rzsh on the console (`init_interactive`'s behaviour) |
| `mode=prism` | start the Prism desktop, the v1 single-process `/bin/prism_session` (splash, login, wallpaper, tiled terminals, the ALT chords), and stay alive (`init_prism`'s behaviour). It stays the v1 session until the split one has its window manager (prism `ARCHITECTURE_V2.md`, M3) |
| `mode=prism-session` | the same as `mode=prism`; kept for command lines written before the laptop stick took `make prism`'s |
| `mode=prism-v2` | start the split session, `/bin/prismd --broker` + `/bin/prism-session` (which runs `/bin/prism-greeter`, then one fullscreen `/bin/prismterm` after a login, and the greeter again when it exits), falling back to `/bin/prism_session` when the v2 binaries or a grant are missing or either process exits; stay alive |
| `mode=unlock` | the same as `mode=prism-v2`; the word the FDE image boots (`make unlock-image`) |
| `mode=test suite=NAME` | run the suite (`tier1`, or `all`); print the summary; power off |
| `skip=N`, `only=NAME` | of a `mode=test` boot's tests, counted in order across its suites, run none of the first N, or only those named NAME: `harland/tools/boot_suite.py`'s resume after a crash and rerun alone |
| `setup=ec2` | on a machine with no account, make the one its EC2 instance metadata names (`docs/FIRST_BOOT.md`, "EC2") |
| `run=PATH [ARG...]` | spawn `PATH` with the remaining arguments, print `[init] run PATH exited N`, power off |
| `mode=prismd` | `/bin/prismd` with `/bin/prism_client` as its one client, granted the display endpoint on stdin; power off when the client exits (the prism boot test's prismd stage) |
| `client=PATH [ARG...]` | the same, with `PATH` and the remaining arguments as the client (the vidz boot test: `client=/bin/vidz /test/vidz/clip.avi`) |

Before `mode=shell`, `login`, `prism`, `prism-v2` and `unlock`, init reads
`/sys/storage/state` and runs the unlock stage when it reads `locked`: it
runs `/bin/fde_unlock` with DISPLAY, INPUT and BLOCK seeded, revokes all
three when it exits, and starts the mode once the state reads `mounted` or `read-only`
(harland `docs/FULL_DISK_ENCRYPTION.md`, "Unlock, and why it comes before
Prism"). `none`, `plain`, `mounted`, `read-only` and `unusable` (the kernel's mount
refused the disk, so the mode runs without persistent storage) start the
mode directly. A failed client, no mount or an unreadable state prints
`[init_unlock] <why>; halting` and powers off before the mode starts.

A word init does not read, an unknown mode or suite, or `run=` or `client=` with no
path is printed (`[init] boot cmdline: WORD: REASON`) and init exits 1,
which powers off: a typo never boots the wrong mode. Every boot script
picks its mode this way: there is one init, and no image installs another
program as `/bin/init` for a mode.

Examples:

```
quiet -- mode=prism                            # make prism: the v1 desktop, /home and /var persisted
-- mode=prism-v2                               # the split session
-- mode=shell                                  # make shell
-- mode=unlock                                 # make unlock-image: the FDE boot order
boot-test klog-dump smp-user -- mode=test suite=tier1
-- run=/test/tcp_test
-- run=/bin/ritz1 /src/rz/projects/indium/test/fixtures/hello.ritz -o /tmp/hello.ll
```

`run=` replaces every image whose only difference is its init: `--init`
named `tcp_test`, `ritz_check`, `src_check`, `toolchain_check`, `jamz_boot`,
`init_interactive` and `init_prism` across the boot scripts. The last two
are gone: those boots write `-- mode=shell` or `-- mode=prism`.

### 7.5 What it saves

| | Today | One image |
|---|---|---|
| Developer artefacts for shell and prism | 2 tars (51.18 MB, 38.98 MB) and 2 disks (67.11 MB each): 224.4 MB | 1 tar (about 51 MB) and directories of links: about 51 MB |
| Packs after a one-program change, both modes | 4 (2 tars, 2 disks) | 1 |
| Switching between shell and prism | a full image build: 100.6 s measured | writing a text file |
| Initramfs packs in the boot scripts | 36 `mkinitramfs.py` calls in 25 files, 8 different inits | 1 test image per compiler; a command line per boot |
| Kernel builds for tests | 1 (flags) | 1 (flags) |

Measured with M5 and M6 in place (`make shell-image`, then `make
prism-image`, `projects/indium/build/`):

| | Before | After |
|---|---|---|
| Artefacts for shell and prism | `shell-initramfs.tar` 57.35 MB, `prism-initramfs.tar` 44.94 MB, two 67.11 MB disks: 236.5 MB | `indium-initramfs.tar` 60.27 MB and two directories of links and a 14-byte `cmdline`: 60.3 MB |
| Packs by `make prism-image` after `make shell-image` | a tar and a disk | none: the repack of unchanged inputs is byte-identical (`mkinitramfs.py` packs reproducibly), so the image is kept ("indium image unchanged") |
| `make prism-image` after `make shell-image`, wall time | 100.6 s | 148.8 s on a loaded host, all of it the stager's compile pass (C2) |

What the measurements say about that table: a pack is cheap
(`mkinitramfs.py` 0.138 s, `mkuefi.py` 0.110 s), so the 100.6 s for prism
after shell is the compile being repeated, which C2 fixes, not the second
pack. Once C2 lands, C6 saves a fraction of a second per mode and a few
seconds per gate in packing. Its value is structural:

- one image key, so the image is the only pack and "what was tested" is
  byte for byte "what ships";
- no per-script packing: 25 files stop choosing an init and staging extras,
  and a new test is a command line, not a new image;
- shell and prism cannot drift, which is the difference Aaron asked about.

Two things follow for C5. Everything is in one image, so duplicated ritzlib
text across static binaries (C5: 9.55 MiB) and the `/share` copy are paid
by every boot, and deduplication matters more. And prism's image grows to
the shell image's size unless the `src` layer is compressed, which is the
same dependency C4 has.

## 8. Milestones

| # | Ticket | Milestone | Acceptance | Needs |
|---|---|---|---|---|
| M0 | C2 | Elapsed time on every build line: the `[+S.mmms]` prefix, a duration on completion lines, a slowest-targets and reuse summary, in `rz build`, the stager and the Makefile phases; on by default | section 4.1's acceptance; section 2.7's tables reproduced from one log with no wrapper | - |
| M1 | C2 | Wire `lib/cache` lookup and store into the native `build_step`/`build_compile`, keyed as rz0 does, with the reuse line | a second `rz build <pkg>` compiles 0 modules; the stamped no-op shows the 26.5 s of Harland compile gone; parity cases pass | M0 |
| M2 | C2 | Harland only, toolchain consumed: `--bin` / `--target-os`; the toolchain unit, its key and `make -C projects/ritz toolchain`; the Indium build verifies the key and builds no bootstrap-set member; `ritz1` as the image compiler; `isr_stubs.linux.o` from `RITZ_RAZM` | 0 Linux targets linked by an Indium build (34 and 66.3 s today); the key verified in under 0.5 s; a stale toolchain stops the build with the command to run; the same key from the build image and from a local bootstrap of the same tree | M0 |
| M3 | C2 | Binary-level skip with the recorded closure (landed, #5509: section 4.4); content keys; `indium_build.py`; key stamps and real file targets; `out/` as the one root; a computed boot volume size; the gate keyed on content | section 4.8: no-op at most 5 s with 0 rebuilt; one file rebuilds one program, one layer, the image | M1, M2 |
| M4 | C2 | A package's binaries in parallel | cold build, toolchain present, at most half the before figure | M1 |
| M5 | C6 | `\harland\cmdline` in the loader, BootInfo version 4, one parser in the kernel, `init=`, `/sys/boot/cmdline` | a UEFI boot and a GRUB boot given the same line report the same options; marker files still work | - |
| M6 | C6 | One `init` with modes; `make shell` and `make prism` boot one tar from mode directories | prism after shell builds and packs nothing; the two boots load a byte-identical `initramfs.tar` | M3, M5 |
| M7 | C6 | `indium-test`: every boot script boots it with a command line and packs nothing | no `mkinitramfs.py` call outside the image build; every boot test green; marker files retired | M6 |
| M8 | C3 | The convention: schema keys, the planner, the rewritten guard test; `initramfs.pkgs` and `stage_initramfs.sh` deleted | the plan reproduces today's image; adding a Harland `[[bin]]` ships it with no other edit; both drift directions fail the test | M2, M3 |
| M9 | C3 | The moves of section 5.4, one destination per change | names unchanged but for the noted exceptions; every boot test green; `projects/indium/ritz.toml` declares one binary | M8, M6 |
| M10 | C5 | `-Os` for freestanding targets (#5515); a compressed initramfs container; hard-link entries (landed with M11); deduplicated ritzlib text; a contents check that refuses build output in the image | the check in `IMAGE_SIZE.md`; the build log reports each layer; #5515 shows as one full miss, then reuse | M1, M3 |
| M11 | C4 | The `src` layer: staging from tracked files, the exclude file, the real `rz.toml`, `/share/ritzlib` as a view, the superseded dev-box extras removed | on the guest: `rz list` shows every project, `src_check` passes, a package under `/src/rz` builds with the guest toolchain; the measured size delta is recorded | M3, M10 |

M1 and M2 are independent and can run side by side after M0. M5 can start
at once: it touches the loader and the kernel, not the build. M4 blocks
nothing.

Tests that pin today's wiring and change with it:
`test_indium_initramfs_pkgs.py` (it pins `ritz1` as the image
compiler), `test_harland_userland.py`, `test_os_build.py`,
`test_ci_shell_boot.py`, `test_ci_indium_prism.py`, `test_selfhost_src.py`,
`test_repo_cleanup.py` (it pins indium's `cat`), harland's
`test/test_boot_options.ritz` and `boot_abi/test/test_layout.ritz`,
`projects/builder/test.sh` for the producers a mounted checkout keeps, and
`projects/rz/test/parity-cases.txt` and `parity.py` for the new `rz build`
flags and the timing prefix.

### Risks

- **A stale object or binary served as current.** The cache key must hold
  everything that changes the output; rz0's key is the reference and the
  parity tests are the guard. The recorded-closure check has one gap, a new
  file shadowing an import; the gate rediscovers closures.
- **A toolchain that does not match the tree.** Consuming a prebuilt unit is
  only safe if the check is strict: the record's source key must equal this
  tree's, read from the work tree, not the last commit
  (`builder_src_key.py` reads a commit today). An edit to ritzlib or the
  compiler therefore stops every Indium build until the toolchain is rebuilt
  once. That is the directive's contract, and it is the case to make cheap:
  a published `toolchain-<key>` is fetched instead of built when one exists.
- **The image compiler changes.** Images are built by `ritz1_bootstrap`
  today and by `ritz1` after M2. The two accept the same programs (the
  bootstrap's last stage checks it), but the byte-identical check of M2 has
  to compare builds by the same compiler.
- **Output consumers.** Timing on by default puts a prefix on lines other
  tools read. The parity normaliser strips it; anything else that parses
  build output is found by running the gate with it on, in M0.
- **One image is one point of failure.** A program that breaks the pack
  breaks every mode and test. The plan-time checks (duplicate paths, missing
  binaries) run before anything is packed.
- **Boot ABI change.** BootInfo version 4 needs the loader and the kernel
  built together; the version field already gates each addition.
- **`cat` and `mkdir` change implementation.** The names stay; boot scripts
  that read their output need a parity check first.
- **Prism users get the dev-box and source layers.** Until M10 that is
  12 MB more than the prism tar holds today, loaded into memory at boot.
- **Two staging trees during the transition.** `out/` and
  `projects/indium/build/` coexist until M3; the boot scripts must read
  exactly one.

### Decisions needed from Aaron

1. **Timing on by default.** On, with `RZ_TIMING=0` to turn it off
   (recommended), or off unless `RZ_TIMING=1`.
2. **The image compiler.** `ritz1`, the fully bootstrapped compiler, as the
   directive says and the build image ships (recommended), or stay on
   `ritz1_bootstrap`, which is what `make shell` uses today.
3. **A stale toolchain.** The Indium build stops and names the command
   (recommended: it never builds Linux), or `make shell` may chain the
   bootstrap itself when the toolchain's sources moved.
4. **`rz` in the bootstrap set.** Now, built by `ritz1` and covered by the
   toolchain key, or later, leaving `./rz`'s own key logic in place for the
   moment (recommended: later; it is 4.4 s and has its own cache).
5. **The rule's default.** Decided: ship every `target_os = "harland"`
   binary unless it says otherwise. The alternative was an explicit opt-in
   per binary.
6. **The Tier-1 suite's home.** `projects/harland/tier1` (recommended: it
   tests the kernel), or a test package inside indium.
7. **Homes for the rest.** Decided: `projects/harland/nettools` for the net
   tools, `projects/jamz` for the demo and `projects/dns` for the resolver
   family.
8. **`cat` and `mkdir`.** Decided: coreutils' implementations take the
   names. M9 deletes indium's and drops coreutils' `ship = false` once a
   parity check passes. Filling coreutils' other gaps is #5522.
9. **How much of the monorepo.** Everything tracked (64.6 MB), the
   recommended set (about 53 MB), or build inputs only (31.9 MB).
10. **Test cases in the default image.** A separate `indium-test` superset
    (recommended: the shipped image carries no fixtures), or one image that
    always carries `/test` (4.66 MB today), which is the literal "same
    image" for everything.
11. **The default mode.** `mode=shell` when the line names none
    (recommended), or `mode=prism`.
12. **The container's codec.** zstd, which C5 measured and which needs a new
    decoder in Ritz, or deflate, which `projects/squeeze` has today.
13. **The driver's language.** A Python driver over `rz build` now
    (recommended, beside `mkinitramfs.py` and `os_build.py`), or an
    `rz image` command in Ritz from the start so the plan can run on Indium.
14. **The gate's three OS builds.** With one image compiler and content
    keys, whether the gate still builds the OS with ritz0 and
    `ritz1_bootstrap` as well belongs to epic #5056.
