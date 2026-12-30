# Toolchain requirements

## The pin

**ritz requires clang/LLVM 21.** CI installs and pins exactly that version
(`.github/actions/setup`, driven by `CLANG_VERSION` in
`.github/workflows/main.yml` and `pr.yml`). Local development should match.

Check what you have:

```sh
clang --version        # expect: clang version 21.x
command -v opt         # needed for RITZ_VERIFY_IR; ubuntu ships it only
command -v llvm-as     # under /usr/lib/llvm-21/bin
```

On Debian/Ubuntu:

```sh
sudo apt-get install -y clang-21 lld-21 llvm-21
export PATH=/usr/lib/llvm-21/bin:$PATH
```

If your distro does not carry 21, use the upstream installer:

```sh
wget -qO- https://apt.llvm.org/llvm.sh | sudo bash -s 21
```

## shellcheck

**ritz requires shellcheck 0.11**, and it comes from pip, not the system:
`shellcheck-py`, a wheel that carries the static shellcheck binary, is in
`requirements-dev.txt` and pinned in `requirements.lock` (AGAST #4360). The
setup action's pip install puts it in CI's Python bin dir, and a gate host's
shared venv (`~/dev/.venv`, or `~/dev/nevelis/.venv` on omegalisk) gets it
from the same line, with no `sudo` and no system package:

```sh
python -m pip install -r projects/ritz/requirements.txt \
    -r projects/ritz/requirements-dev.txt -c projects/ritz/requirements.lock
shellcheck --version   # expect: version: 0.11.0, from the venv's bin/
```

Before this, the gate hosts had no shellcheck, so every shellcheck test
skipped there and a shell finding failed CI only (#4359). Tests now get the
binary from `ritz0/harness/shellcheck_tool.py`, which fails the test (never
skips) when shellcheck is missing or is not the version the lock pins, and
prints the install line above. To move to a newer shellcheck, change the pin
in `requirements.lock` and the bound in `requirements-dev.txt` together.

## Why the version is pinned at all

`build.py` shells out to bare `clang` to lower emitted `.ll` files to objects.
Nothing used to say *which* clang. CI got whatever `ubuntu-latest` shipped;
developers got whatever their distro shipped. For compiling ordinary C that
would be a non-issue.

It is an issue here because the regression gate
(`scripts/regression.sh`) is built around **allowlists** of examples a given
compiler is known not to be able to compile — and clang is the component that
decides what "cannot compile" means. An allowlist calibrated against one
LLVM verifier is noise when read by another.

The concrete damage (AGAST #1308). On commit `eef15af`, one machine and one
CI runner, same script:

```
LOCAL  (clang 21.1.8):  Stage 3: 42 passed, 35 skipped
CI     (runner clang):  Stage 3: 50 passed, 35 skipped
```

Eight examples "failed" locally and "passed" in CI. CI additionally printed
**fifteen** `on the allowlist but COMPILES — remove it` warnings on every
green run. Drift detection is the only force that makes the allowlist shrink
rather than accumulate, and a warning that fires unconditionally is a warning
nobody reads. The gate was green and meant steadily less. Two separate
local/CI splits were investigated and misattributed to "environment" before
the cause was understood.

## Why we pinned *forward*, not back

Pinning to the runner's older clang was the available alternative. It would
have been quieter, and it would have been wrong.

The eight examples are not "examples ritz1 cannot compile". They are examples
where **ritz1 emits malformed IR that an older LLVM verifier happens to wave
through.** The captured failure for `tier2_stdlib_16_tr` is:

```
clang linking failed: invalid LLVM IR input:
Instruction does not dominate all uses!
```

That is a genuine dominance violation in ritz1's output — the same family as
the PHI-placement bug fixed in AGAST #1267. A permissive verifier accepting
it does not make the IR valid. It makes a real codegen bug invisible until the
toolchain moves, at which point it resurfaces as an unexplained CI break far
from the commit that introduced it.

So the pin goes forward: to the newest clang we test against, which is the
one that tells the truth. Entries that were hiding as "compiler debt" are now
filed as the codegen bugs they are.

## `RITZ_VERIFY_IR` — the durable version

Pinning makes the allowlist mean one thing everywhere. It does not stop the
meaning from shifting again the next time we bump. `RITZ_VERIFY_IR=1` does:

```sh
RITZ_VERIFY_IR=1 make matrix-full
RITZ_VERIFY_IR=1 ./scripts/regression.sh
```

With it set, `build.py` runs the LLVM verifier (`opt -passes=verify`, or
`llvm-as` as a fallback) over every module we emit *before* handing it to
clang. Invalid IR then fails at the point of emission, naming the offending
function, instead of depending on whichever clang is installed to notice.

CI sets it for both bootstrap gate steps. It is off by default locally so
that ordinary `rz build` does not pay for a verifier pass on every module;
turn it on when you are working on codegen, and always when you are about to
add or remove an allowlist entry.

> **A green `RITZ_VERIFY_IR=1` run is not by itself evidence that anything was
> verified.** When neither `opt` nor `llvm-as` is on PATH, verification
> degrades to a one-line warning and returns success — deliberately, so
> developers who have not opted in are never blocked. Ubuntu installs both
> tools *only* under `/usr/lib/llvm-21/bin`, never as unsuffixed names, so a
> shell without the `export PATH` above takes that branch every time. The
> failure mode is silent and looks exactly like success.
>
> Confirm the verifier is reachable before quoting a run as evidence:
>
> ```sh
> command -v opt || echo 'NOT VERIFIED - put /usr/lib/llvm-21/bin on PATH'
> ```
>
> and check the build output contains no `RITZ_VERIFY_IR set but ... not
> verified` line. CI is protected structurally: `install-toolchain` fails the
> job when the pin does not put a verifier on PATH, precisely so a vacuous
> green cannot be mistaken for a real one.

The rule that follows: **an allowlist entry is a claim about the compiler.**
Before adding one, verify it fails for the reason you think it does. Before
trusting one, check it still fails at all.

## The published toolchain tarball (room gates without Docker)

A room gate has no Docker daemon, so it cannot build `rz-builder` and
bootstrap the compiler itself. The compiler bytes are published instead as
a content-addressed tarball (AGAST #5071). `export-build` takes them from
the **bootstrap** stage:

    rz/projects/ritz/ritz1/build/  both compilers and the .ll/.o/.d
                                   intermediates `make ritz1-bootstrap`
                                   produces
    toolchain/                     the image's /toolchain: clang/lld/llvm-ar
                                   and binutils at their own paths, with
                                   their ldd closure

(`export` takes the smaller runtime tree instead: `/rz`, with
`ritz1` and the staged sources, plus the same `/toolchain`.)

`projects/ritz/tools/toolchain_tarball.py` packs those two trees
deterministically (sorted, uid/gid 0, mtime 0, gzip mtime 0) into
`toolchain-<key>.tar.gz` and records the sha256 in `toolchain-<key>.json`.
`<key>` is the **toolchain** key from
`projects/ritz/tools/builder_src_key.py --toolchain` (AGAST #5072): the git
tree hashes of only what builds the compiler -- the seed, `ritz1/src`,
`ritz1/runtime`, its build recipe, `ritzlib`, the runtime shims,
rllvm/razm/rld, `requirements.lock`, the top Makefile, and the builder's
compile recipe. A harland or docs edit does not move it, so the compiler is
fetched rather than rebuilt. The image and its `:src-<key>` tag keep the
wider key (layer 2: the toolchain key plus the rest of the staged tree).

Where the image exists (CI's `builder-image` job), export it.  Use
`export-build` from the **bootstrap** stage image (`projects/builder/test.sh
--keep` leaves it tagged `rz-builder-bootstrap:<sha12>`): its `/src` holds
the whole `projects/ritz/ritz1/build` tree -- both compilers and the
`.ll/.o/.d` intermediates -- so seeding it makes a later
`make ritz1-bootstrap` a no-op rather than a rebuild:

```sh
KEY=$(python3 projects/ritz/tools/builder_src_key.py --toolchain HEAD)
python3 projects/ritz/tools/toolchain_tarball.py export-build \
    --image rz-builder-bootstrap:<sha12> --key "$KEY" --out dist/toolchain
```

(`export`, from the `runtime` image's `/rz` and `/toolchain`, ships only
`ritz1`; a gate that needs just the compiler binary may still
use it.)  Both write the tarball and its descriptor, and both record
`"fixed_point": true` in the descriptor: the bootstrap stage ran
`check_fixed_point.sh`, so a build that fetched this artifact need not run
the stage-2 == stage-3 check again.  CI's `toolchain` job runs it anyway;
seeding writes `build/ritz1.seeded` (the sha256 of the ritz1 it installed),
and the check relinks that stage 2 from its own `.ll` with the host's clang
and ld before comparing it with stage 3, because the image's tools link the
same IR to other bytes (AGAST #6131).

**Who publishes, who fetches (AGAST #5072).** Only a trusted run publishes:
CI on a push to `main` exports the tarball and saves it in the Actions
cache under `rz-toolchain-<key>`. A pull request, the merge train and a
room gate only fetch -- the `toolchain` job restores the cache, seeds the
bytes, and runs no bootstrap.  That job then hands its build to the jobs
that `needs: toolchain` (`scripts/toolchain-handoff.sh`, AGAST #5901), in the
same `toolchain-<key>` format, so none of them bootstraps either. `projects/ritz/scripts/toolchain-build.sh` is
that build-or-seed step, and `run-gate.sh` asks the same question via
`toolchain_gate.py plan`: with a published artifact it seeds and drops the
bootstrap jobs, otherwise it runs the full gate. A gate or train host given
`RZ_TOOLCHAIN_PUBLISH_DIR` (or `RZ_TOOLCHAIN_URL`) pointing at a mirror of
`toolchain-<key>.{tar.gz,json}` fetches it the same way. The gate host's own
clang stays on `PATH`; only the compiler bytes come from the artifact, so a
commit whose staged tree differs from the
publishing one still builds and tests its own sources.

## Seeding the bootstrap (AGAST #5073)

The toolchain is a chain: each compiler is built by the previous one.
`make ritz1-bootstrap SEED=<toolchain key>` builds stage 1 with the published
`ritz1` named by that key, builds stage 2 with stage 1, and runs the
stage-2 == stage-3 fixed-point check. `SEED` selects the compiler that builds
stage 1:

| `SEED` | stage 1 built by |
|---|---|
| `<toolchain key>` | the published compiler `toolchain-<key>` |
| `<release>` (`ritz1-v1`) | the toolchain that release froze, only if its bytes hash to the sha256 `release/seeds` pins ([RELEASE.md](RELEASE.md)) |
| `auto` | the most recently published toolchain this host can resolve, else ritz0 |
| `ritz0` | the historical Python bootstrap (the recovery path) |

With no `SEED`, the tree's default from `projects/ritz/release/seeds` applies:
`auto` on main, the seeding release on a release branch.

`projects/ritz/scripts/seed-compiler.sh` resolves a key to a binary without
Python: `$RZ_SEED_COMPILER`, the cache `<key>/rz/projects/ritz/ritz1/build/ritz1`,
`$RZ_TOOLCHAIN_PUBLISH_DIR/toolchain-<key>.{json,tar.gz}` (sha256-verified,
unpacked with `tar`), `$RZ_TOOLCHAIN_TARBALL` + `$RZ_TOOLCHAIN_SHA256`, or
`$RZ_TOOLCHAIN_URL` with `{key}` (fetched with `curl`). A seeded build runs
no Python compiler: the stage-1 compiler is a compiled `ritz1`, and ritz0's
tree, `cas.py` and the llvmlite lock are not inputs and not installed (the
builder image's `--build-arg SEED=<key>` skips them). The dependency scan
(`mkdeps.py`) and the tree packaging remain Python build tools, not compilers.

**The key follows the seed.** With `--seed <key>`, `builder_src_key.py`
drops ritz0's tree, `cas.py` and `requirements.lock` from the toolchain key
and folds in `seed <key>` instead. Editing ritz0 therefore no longer moves a
seeded key, while ritz1, ritzlib, the runtime shims and the builder recipe
still do. The seeded and ritz0-seeded keys are different by construction.

**Recovery from a bad seed.** Pin `SEED=ritz0` (or
`RZ_TOOLCHAIN_SEED=ritz0`) on any build, publish, or gate invocation and the
historical bootstrap runs unchanged; nothing published is trusted or
consumed. `toolchain-build.sh` takes `RZ_TOOLCHAIN_SEED` over the tree's
default, seeds from the newest resolvable published toolchain, and falls back
to ritz0 when none is published, so a bare checkout and a host with no
artifact still build.

**ritz1's source must compile under the ritz1 before it.** CI seeds every
bootstrap from the last published compiler, so a commit that teaches ritz1
something cannot rely on it in ritz1's own source: the seed does not know it
yet. Land the compiler change; use it in `ritz1/src` once a toolchain with it
is published. A ritz0-seeded build cannot catch the mistake, so a gate host
with nothing published seeds from its base's ritz1 instead:
`run-gate.sh` passes `RZ_TOOLCHAIN_SEED_BASE=<base>` for a diff that can
change the compiler, and `toolchain-build.sh` builds that commit's ritz1 with
ritz0 (`scripts/base-seed.sh`, once per base, cached in
`~/.cache/rz-base-seed/<key>`, apart from the published toolchains) and
seeds from it. A base that does not build fails the gate; there is no
fallback to ritz0. No other checkout can resolve that seed by its key, so
the build keeps it: `make pin-seed` copies it into `ritz1/build/seed/`, and
a later `make` given no `SEED` (a gate job handed the build, rz rebuilding a
copy of it) compiles with it. ritz0 objects would not link against the
seed's, which name globals differently. An explicit `SEED` drops the pin.
A clean tree's build then files its own ritz1 as HEAD's base seed
(`base-seed.sh --keep`, never replacing one), so the train that lands it,
the next gate's base, finds its seed built: a ritz1 of one source is one
compiler whichever seed built it, which the fixed point and the release
cross-check hold. Under a gate, smoke's build step is this build
(`tools/smoke.py`), and the job's build step finds it current.

**The release cross-check.** A tag's `release` tier runs
`projects/ritz/scripts/seed-cross-check.sh`: it builds both the ritz0-seeded
and a key-seeded compiler into their own `build-cross-*` directories and
requires identical compiler bytes, or identical IR on the
`ritz1/test` + `tier1_basics` corpus. It SKIPs while no seed has been
published. This holds the two paths together until the language diverges
from ritz0 on purpose.

A room gate resolves and unpacks it **once per key** (AGAST #5071's
`toolchain_gate.py`):

```sh
export RZ_TOOLCHAIN_URL='https://example.invalid/rz-toolchain/toolchain-{key}.json'
ROOT=$(python3 projects/ritz/tools/toolchain_gate.py resolve HEAD)
eval "$(python3 projects/ritz/tools/toolchain_gate.py env "$ROOT")"
python3 projects/ritz/tools/toolchain_gate.py build-os "$ROOT"
```

`resolve` checks the cache first, then the descriptor sources, verifies the
tarball's sha256 against the descriptor **before writing anything**, and
extracts into `<cache>/<key>/` with a `.complete` marker. A second call for
the same key and sha256 returns that tree untouched; a tarball whose bytes
do not hash to the descriptor's sha256 is refused, so a corrupted or
swapped artifact never reaches a build. The cache is
`$RZ_TOOLCHAIN_CACHE`, else `$XDG_CACHE_HOME/rz-toolchain`, else
`~/.cache/rz-toolchain`.

`build-os` installs the tarball's `ritz1` (and `ritz1_bootstrap`, when the
tarball carries it) at the checkout's `projects/ritz/ritz1/build/` (the
paths `build_pipeline.py` resolves compilers from), puts the tarball's
native tools first on `PATH` and its libraries on `LD_LIBRARY_PATH`, and
sets the image's `RITZ_*` names for whatever its `/rz` carries
(`RITZ_PACKAGES`, `RITZ_RLLVM`, `RITZ_RAZM`, `RITZ_RLD`; the same values the
Dockerfile's runtime stage sets). It then runs
`projects/indium/tools/build_os.sh ritz1`, and sets
`RITZ1_MAKE=true` so an initramfs entry pinned to `ritz1` uses the seeded
binary instead of `make` rebuilding it from the host's toolchain. The same
toolchain bytes as the image therefore write `out/<compiler>/<profile>/`
and its MANIFEST with no container runtime (B2's hand-off, #5070). Today's
runtime image ships only `ritz1`; B1 (#5069) makes that the
compiler every gate builds with.

## Releases

A fixed compiler release (`ritz1-v1`) is a toolchain frozen under a name,
which seeds the next release's tree with no ritz0: `SEED=ritz1-v1`. Cutting,
publishing and seeding from one is [RELEASE.md](RELEASE.md).
