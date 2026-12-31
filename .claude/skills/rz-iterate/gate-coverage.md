# Gate coverage reference (rz-iterate)

What the pre-merge gate runs, against what CI runs after the merge. Read it
when a gate verdict, a CI red on `main` or a new main.yml job raises the
question; the loop itself is in [`SKILL.md`](SKILL.md).

### Gate coverage: what runs before a merge (AGAST #1838, #3969)

`.github/workflows/main.yml` is the compiler workflow, and it runs on push to
`main`, i.e. **after** the merge. Before the merge, the only check is the gate:
`make -C projects/ritz ci-local` over main.yml's `build-all`, `test-all`,
`tools-tests` and bootstrap jobs (`toolchain` and the two that need it;
room gate and train gate, both through run-gate.sh's default command), at the `train` tier (AGAST #5061): it skips the
release-only steps — the full ritz0 unit suite (its
likely-first pre-pass still runs), the ritz0/key seed cross-check (#5073)
and the bootstrap from the tree's release seed (#5074). A tag or release runs
the `release` tier (`--tier release`, or main.yml's tag trigger), which adds
those three back, and the `ritz0-os` job, the OS built a second time by
ritz0 (#7297; run-gate.sh's `RZ_GATE_TIER=release` adds the job, the tier a
train that changes the language wholesale asks for). The `spec` tier (`--tier spec`; run-gate.sh's
`RZ_GATE_TIER=spec`, shown as `TIER=`) is the quick one: the train tier minus the
regression-only steps, each marked in main.yml with `if: ...
github.event.inputs.tier != 'spec'` (ci_local's `SPEC_MARKER`, read like the
release marker, so a `tier: spec` dispatch skips the same steps). It keeps
smoke, ritz1's build and fixed point, the doc examples, the example suites,
the bootstrap matrix, ritz1's unit suites, ritzlib's tests, `rz build --all`,
the smoke stack, one OS image and its Tier-1 boot, the tools/ suite and its
ratchets, and `rz test --all --tier spec --full <touched>`: each package's
`[test] spec` files (a package without one is build-only), and every test of
each package the diff since the gate's base touched (ci_local's `SPEC FULL:`
line; with no base, every package in full). Its quote carries `TIER=spec
FULL=[...]`, and `smoke-plan.sh check` takes it only for a diff whose plan
the spec tier runs (`spec_covers`). It drops the E2E and feature boots,
the valet E2Es, the differentials, the parity sweeps and the builder-matrix
suites. `test_ci_local.py`'s `SPEC_TIER_STEPS` lists the spec tier step by
step; an unmarked new step joins it. The spec tier never gates a train. So:

| main.yml job | before merge | after merge (CI) |
|---|---|---|
| `build-all` (`./rz build --all`, which follows its share of the host as `test-all` does, the E2Es, the smoke stack, then the OS image, built once and handed with the whole build to `boots`) | yes (#2141) | yes |
| `boots` (build-all's ~70 OS boots, a matrix of shards side by side on runners of their own, each a near-equal share by `boot_costs.toml` from `boot_costs.py shard`; each unpacks build-all's build, boots, fails if a boot rewrote `out/`, and uploads its serial logs, #6646) | yes: ci-local folds the shards back into build-all, whose one boot pool runs the same boots as before the split (`BOOT_SHARD_JOB`; ci-local fails a gate whose log shows an OS image built twice) | yes |
| `test-all` (`./rz test --all --compiler ritz1`, the one package test sweep, #6104; under ci-local `--parallel` it follows its share of the host through `--jobs-file`, widening as the other jobs exit, #6501) | yes (#3969, Aaron 2026-11-18) | yes |
| `rz-parity` (rz's parity with rz0 under ritz0, beside test-all's sweep rather than after it, #6500; a compiler step: it runs only in a compiler gate or for a change to rz or rz0) | yes | yes |
| `tools-tests` (the tools/ suite, own job) | yes (#5409: ~266 s leaves the bootstrap chain, so the gate's wall is the slowest job) | yes |
| `toolchain` (smoke, then builds ritz1_bootstrap + ritz1 and the native rz once and hands them to `build-all`, `test-all` and the three jobs below, which `needs: toolchain` and run side by side; no other job builds a compiler, and ci-local fails a gate whose log shows one built, #6103) | yes (#5901: the old serial `bootstrap` job, split) | yes |
| `compiler-suites` (docs, examples, harness, ritz1-unit, ritz0, matrix-full, regression.sh) | yes | yes |
| `selfhosted-build` (ritzlib tests, builder-matrix suites, every package built by the self-hosted compilers) | yes | yes |
| `ritz0-os` (the OS image built by ritz0, its Tier-1 boot and its packages' suites under ritz0, compiler steps: within the release tier a gate whose compiler closure is unchanged skips them, and so does one where ritz0's own sources did not move or an earlier gate proved them; the gate's one image, ritz1's, is build-all's, #6107) | no (#7297: release tier only, a second build of the OS build-all builds with ritz1; ritz0 is proven on every train by its unit pre-pass and the bootstrap; `RZ_GATE_TIER=release` runs it) | on a tag or a release dispatch |
| `indium-acceptance` (`make release`'s disk walked as its owner would, first-boot setup to /home and /var surviving a reboot, `projects/indium/tools/test_acceptance_boot.sh`; its `indium-acceptance-sums` artifact is what the release job holds its own build to) | no (#6498: it builds the release image, a second build of the OS; the boots it chains each run on every train, on build-all's image) | yes, and on every tag |
| `read-set-audit` (strace of the two scoped regression steps) | no (#4315: ~15 min traced; it checks the gate's own skip rule, not the change) | yes |
| `gitea-push` (pushes main to `ritz-lang/rz` on git.fucken.ninja, whose webhook starts `.woodpecker/builder.yml`; secret `GITEA_PUSH_TOKEN`, a warning and no push without it) | no (#4846: a push to another forge, which only a push to main does) | yes, on a push to main |
| `builder-fleet` (asks huburght's Woodpecker whether it can run the builder matrix, after a `gitea-push` that pushed; the hosted `builder-packages` / `builder-matrix` run only when it can't) | no (#4846: an HTTP probe of `ci.fucken.ninja`, which the room gate's sandbox has no network for) | yes |
| `builder-watch` (when `builder-fleet` said Woodpecker, polls `ci.fucken.ninja` until this commit's pipeline starts; still pending 10 min after creation, the hosted `builder-packages` / `builder-matrix` run, their log saying why) | no (#4846: HTTP polling of `ci.fucken.ninja`, as `builder-fleet`) | yes |
| `builder-packages` (computes the builder-matrix package list) | no (#4825: needs no toolchain, but is read by `builder-matrix`, which does need network) | yes |
| `builder-image` (builds and tests the builder image of the commit, `projects/builder/test.sh`, for `builder-matrix`; for a push to main, publishes it as `ghcr.io/ritz-lang/rz-builder:<commit>`, the image of every `.woodpecker/builder.yml` step, #4846) | no (#4847: Docker and apt's network; smoke-plan.sh's `builder` target runs the same test.sh before a merge that touches `projects/builder`) | yes |
| `full-run-report` (on the daily scheduled full run, files its red verdict as an AGAST task, deduplicated by the red jobs: `.github/scripts/report_full_run.py`, secret `AGAST_TOKEN`) | no (#7359: it reports a run on `main`, which only the schedule makes) | yes, when the scheduled run is red |
| `release-seed` (on a `ritz1-v*` tag, attaches the commit's `toolchain-<key>` tarball to its GitHub release, so `SEED=<release>` can fetch it after the Actions cache evicts it; `projects/ritz/docs/RELEASE.md`) | no (#5074: a release upload, which only a tag does) | yes, on a `ritz1-v*` tag |
| `indium-release` (on an `indium-v*` tag, once every release-tier job and `indium-acceptance` are green: `make -C projects/indium release`, its `SHA256SUMS` held to the accepted build's, then the tag's draft GitHub release, `.github/scripts/publish_indium_release.sh`; a dispatch with `indium_dry_run` stops before publishing; `projects/indium/docs/RELEASE.md`) | no (#6491: a release upload, which only a tag does) | yes, on an `indium-v*` tag |
| `indium-builder-release` (on an `indium-v<ver>-builder.<n>` tag, once every release-tier job is green: `make -C projects/indium builder-release`, booted by `projects/indium/tools/test_gold_boot.sh` as a fleet host fetches it, then the tag's draft pre-release from the bytes that booted, `.github/scripts/publish_indium_release.sh`; `indium-acceptance` and `indium-release` skip such a tag; a dispatch with `indium_dry_run` stops before publishing; `projects/indium/docs/RELEASE.md`) | no (#7356: a release upload, which only a tag does) | yes, on an `indium-v*-builder.*` tag |
| `builder-matrix` (one run per package in `builder-image`'s image, the checkout mounted as its workspace; buddhafinger is #4826's first opt-in; hosted only when `builder-fleet` finds Woodpecker down or `builder-watch` sees it not start the commit, else `.woodpecker/builder.yml` runs the same list on huburght, #4846) | no (#4825, #4826, #4847: runs Docker, which the room gate's sandbox doesn't give it) | yes, on a push to main |
| `deckard-monorepo` (`projects/deckard/tools/monorepo_clone_check.sh`: deckard and git clone a localhost mirror of the commit; fsck, tree, index, refs and modes must match; both clones' time and peak RSS in the summary) | no (#6630, Aaron 2026-12-18: the monorepo clone is minutes, so it runs beside `builder-matrix`, not on every train) | yes, on a push to main |
| `deckard-monorepo-guest` (`projects/harland/tools/test_deckard_monorepo_boot.sh` on `build-all`'s OS image: `/bin/deckard` on a Harland guest clones a mirror of the commit into `/home` over verified HTTPS; every path must match git's clone; wall times and peak memory in the summary) | no (#6630: many minutes even under KVM; the slice, `session_suite.sh net`'s `deckard` test, is the train's) | yes, on a push to main |

**The toolchain job's seed.** CI seeds its bootstrap from the newest
published toolchain; a gate host with none published seeds a compiler-scope
diff from its base's ritz1 (`RZ_TOOLCHAIN_SEED_BASE`, the header's
`SEED_BASE=` line; `projects/ritz/docs/TOOLCHAIN.md`, "Seeding the
bootstrap"), so a ritz1 source that its own seed cannot compile fails the
gate as it fails CI (#6760). A ritz0-seeded gate passed #6700's, and main's
toolchain job went red.

The matrix's **gating** packages are the exception to that last row (#5340):
the selfhosted-build job's "Build and test builder-matrix packages under each compiler"
step runs `rz build` (ritz0, ritz1_bootstrap, ritz1) + `rz test` (both
self-hosted, #5814) for each of `builder_matrix.gate_packages()`
(today buddhafinger) before the merge, so a suite that would turn main red
cannot ride a green train. The skeleton epics are non-gating (#5194) and are
not run there. The list is held to `builder_matrix` by
`projects/ritz/tools/test_selfhosted_gate.py`.

The one other workflow, `.github/workflows/builder.yml` (#4824), is where
`ghcr.io/ritz-lang/rz-builder` comes from. Out of band from main.yml, it
builds and tests the image (`projects/builder/test.sh`), then pushes
`:<tag>`, `:ritz1-<sha12>` and `:<commit>` for any git tag, or `:main` and
`:<commit>` for a push to main that changes the builder. It isn't in the gate
or in this table. main.yml's `builder-image` adds `:<commit>` for every push
to main (#4846), for huburght's Woodpecker. Before a merge that touches `projects/builder`,
smoke-plan.sh's `builder` target runs the same test.sh.

**Proven closures.** The compiler steps run in a gate only when
the change moves the compiler closure (`tools/compiler_closure.py`), and
only once per closure key: every gate passes `--ledger`, which records each
compiler step that passed at HEAD's key in the ledger
(`tools/compiler_ledger.py`: the git ref `refs/rz/compiler-proven` on
origin, and `$RZ_TOOLCHAIN_PUBLISH_DIR/compiler-proven.tsv` when that is
set). A later gate with that key, such as a fix-forward train holding the
same compiler car, prints `SKIPPED <step>: compiler closure <K> proven at
<sha7> (<date>)` instead. A step that failed is not recorded, but the steps
that passed beside it are. In a sharded gate each shard records its own
steps, and the shard that records last proves the key for planning. ritz0's OS image and its boot run only when
ritz0's own sources moved. smoke-plan.sh and train.sh treat a proven key
as no language change. `RZ_GATE_COMPILER=1` runs everything.

**What a path gates** (#7359, `tools/gate_scope.py`, one rule with a
table test). A train or spec gate with a base sweeps only the packages its
diff reaches and the packages that read them (`rz test --all --only`,
`RZ_GATE_PACKAGES`): a package's own files, a known-failures entry's
`build`/`parity` package, a gate tool's naming packages; `.claude/`, docs
and the compiler's docs reach none; the compiler, ritzlib, the build
system, rz, `.github/`, the root and anything unknown reach every package.
The compiler jobs (compiler-suites, selfhosted-build) run only for a
change that reaches the compiler, ritzlib, the build system or a gate tool;
a closure that moved only in the compiler's test corpora (ritz0's tests,
ritz1's tests, examples: `TEST_READERS`) runs the suites that read them,
in compiler-suites alone, and razm's corpus runs razm's sweep. When the
boots' read set (`ritz0_scope.BOOTS`) is reached, each boot runs only for
the packages its main.yml step declares in `BOOT_PACKAGES` (over the
workflow's `BOOT_BASE_PACKAGES`: harland, indium, rzsh, coreutils, authd
and `@image`, every package the image ships, since every boot boots that
image) and their dependencies, its own driver scripts, or a known-failures
`boot` entry for its script; a compiler, ritzlib, workflow or root path,
or a package no boot declares, boots them all. So per-boot scoping saves
boots only for packages the image does not ship (the native set, fakelan,
imds) and for driver scripts. A new boot step needs a `BOOT_PACKAGES`, and
every package the boots read must be declared by one (test_gate_scope.py). A release gate,
`--compiler-gate run` and `RZ_GATE_COMPILER=1` in run-gate.sh's
environment run everything: a train's full tier by hand is
`RZ_GATE_COMPILER=1 train.sh gate` on the train host (a remote
`gate --next <host>` does not carry it). A miss lands on `main`, where
main.yml's daily `schedule:` run (every package, every compiler step)
catches it and `full-run-report` files the red run as an AGAST task
(`.github/scripts/report_full_run.py`, deduplicated by its red jobs).

**A budget-only gate verdict is terminal, and `rz` accepts that REAP.** A gate
can end `EXIT=2` with the only failing step `[compiler-suites] ritz0 unit tests`, the
log printing a `test budget: … breach(es)` line, and pytest reporting `0
failed`: correctness passed and only the CPU budget cap was exceeded. The room
pushes and REAPs quoting `EXIT=2 budget-only: <raw> / factor <f> = <norm> vs
cap`; it must not re-gate or wait for another gate slot, and `rz` lands the
commit like any other. Distinguish `test budget: no calibration at <path>`:
that is a host setup error (fix the machine and re-gate), not this verdict.
Polling a gate in the foreground is a legitimate wait, not a wedged room.

**A wall budget breach is budget-only too** (#6645). After its timing
table ci_local prints `wall budget: <n> breach(es)`, then one line for each
gate job and boot over its ceiling in `projects/ritz/tools/boot_costs.toml`
(the normalised p90 of recent train gates + 20%, at least + 60 s; walls are
divided by the CPU factor and `RZ_TEST_BUDGET_SCALE`, as the CPU budget's
figures are). A breach alone exits 7 and the gate `EXIT=2` with every step
passed: `train.sh land` lands it, and a room REAPs `EXIT=2 budget-only:
wall <n> breach(es)`. `rz` files one ticket per breached job or boot (the
line, the log, the commit range), unless one is open for it already. A
ceiling moves only with a ticket that says why, as `tools_budget.toml`'s
caps do. `latency.sh summary` lists the breaches in its window's gate logs,
and `python3 projects/ritz/tools/boot_costs.py check <log>...` checks any
recorded gate.

**QEMU starts.** The timing table gives each boot step the guests it started
(`qemu: N starts, S s`) and ends in `boot stage: N QEMU starts, S
QEMU-seconds, W s wall`: every boot step's guests, their lifetimes summed,
and the time from a job's first guest to its last one's end
(`projects/ritz/tools/qemu_log.py`). Accelerator and `help` probes don't
count.

`read-set-audit` is the one job the gate does not run. It traces
"Regression harness self-tests" and "Differential corpus regression" and
fails on a read outside their read sets (`tools/ritz0_scope.py --trace`),
so a scoped skip that should have run turns main red after the fact.

`tools-tests` is main.yml's own job too (AGAST #5409): the tools/ suite
depends on none of the bootstrap chain's compilers, and it was that chain's
largest step (~266 s of ~875 s at p50). Running it beside the chain keeps the
gate's wall the slowest job instead of the sum.

`test-all` runs between build-all and bootstrap, in workflow order, on the
CAS build-all just warmed. It's main.yml's own job, not a copy of its
command, so the gate and CI can't drift. The sweep prints one verdict line
per package, `PKG PASS|KNOWN|XPASS|SETUP|FAIL <id>`, with the failures last
so `run-gate.sh --wait` (`grep '^PKG '`, `tail -20`) shows them.
`build` entries in `known-failures/` stay advisory (`PKG KNOWN`); any other
failure fails the gate. pr.yml (a pull_request workflow that never fired,
since nothing lands by PR) and the advisory `lint-all` job were deleted.
ritz-lint is a local pre-commit hook
(`projects/ritz/tools/ritz-lint/install-hook.sh`).

The boot pool starts each run of boots longest first (#6642), by the
seconds in `projects/ritz/tools/boot_costs.toml`; a boot with no entry
sorts as the longest, and `tools/test_ci_local.py` fails when a main.yml
boot has none. `ci_local.py --list` shows the pool's order with each
boot's cost. Refresh the table from recent train gates, and model the
pool's wall at a width:

    python3 projects/ritz/tools/boot_costs.py refresh $(ls -t ~/dev/ritz-lang/gate-logs/train-*.log | head -30)
    python3 projects/ritz/tools/boot_costs.py makespan --width 6
