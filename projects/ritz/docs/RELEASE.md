# Compiler releases: each release seeds the next

Main's toolchain follows main: every commit's compiler is built by the
newest published one (`SEED=auto`, [TOOLCHAIN.md](TOOLCHAIN.md), "Seeding
the bootstrap"). That is right for iterating, and wrong as a base for the
next version of the language, which needs a compiler that does not move. A
**release** is that compiler: one fixed-point build of `ritz1`, frozen under
a name (`ritz1-v1`), that the next release's tree is built with.

```
ritz0 ──seeds──▶ main's toolchain (SEED=auto) ──cut──▶ ritz1-v1
                                                         │ seeds
                                                         ▼
                                     v1.1 tree (default SEED=ritz1-v1)
                                                         │ self-hosts, cut
                                                         ▼
                                                      ritz1-v1.1 ──seeds──▶ v1.2 ...
```

Once a tree is seeded by a release, it is written in plain Ritz with no
ritz0: its bootstrap never runs the Python compiler, and the release tier
proves it.

## The registry

`projects/ritz/release/seeds` names every release and the tree's default
seed:

```
default auto
release ritz1-v1 <toolchain key> <sha256 of toolchain-<key>.tar.gz> <commit>
```

- `default` is the `SEED` this tree builds with when none is given: `auto`
  on main, a release name on a release branch.
- A `release` line pins a name to one compiler: the toolchain key of the
  commit that built it, the sha256 of its tarball, and the commit. It is
  never edited: a fix is a new release under a new name.

`projects/ritz/scripts/release-seed.sh` reads it with no Python:
`resolve ritz1-v1` prints the toolchain key `SEED=ritz1-v1` stands for,
`pin` the key, sha256 and commit, `url` the release's asset URL, and
`check` validates the file. `tools/release_cut.py` is the only writer.

The sha256 in the registry is the trust anchor. A release seed is unpacked
only if its bytes hash to the pin, whatever a mirror's descriptor says.

## Cutting a release

1. **Pick the commit** on main whose compiler is the release. Its toolchain
   must be published (the push to main that built it exported
   `toolchain-<key>` to the Actions cache), and its `release` tier must be
   green:

   ```bash
   make -C projects/ritz ci-local ARGS="--tier release --job build-all --job test-all --job tools-tests --job toolchain --job rz-parity --job compiler-suites --job selfhosted-build --job ritz0-os"
   ```

2. **Tag it and push the tag**: `git tag -a ritz1-v1 <commit> -m ritz1-v1`.
   The tag runs main.yml at the `release` tier; when every gate job is
   green, the `release-seed` job attaches `toolchain-<key>.{json,tar.gz}`
   to the GitHub release `ritz1-v1` (the cache evicts; a release asset
   does not), and builder.yml publishes the image
   `ghcr.io/ritz-lang/rz-builder:ritz1-v1`. An Indium release cut from the
   same commit is tagged `indium-v<ver>` in the same push
   ([`../../indium/docs/RELEASE.md`](../../indium/docs/RELEASE.md)): its
   `manifest.json` names this release, and its `indium-release` job warns
   until step 3's line is on main with the image's toolchain key.

3. **Record it** from the release's own assets:

   ```bash
   gh release download ritz1-v1 --dir dist/ritz1-v1
   python3 projects/ritz/tools/release_cut.py cut ritz1-v1 \
       --commit <commit> --descriptor dist/ritz1-v1/toolchain-<key>.json
   ```

   `cut` refuses an artifact without a recorded fixed-point check, bytes
   that do not hash to the descriptor, a key that is not the toolchain key
   of `<commit>` (pass `--seed <key>` when a published seed built it), and a
   name already released. Land the registry line on main like any change.

## Working on the next release

A release branch (`v1.1`) starts from main after the cut and makes the
release its default seed:

```bash
python3 projects/ritz/tools/release_cut.py default ritz1-v1
```

From then on `make ritz1-bootstrap` on that tree builds stage 1 with
`ritz1-v1`, fetched from its release by its pinned sha256, and the
stage-2 == stage-3 check runs as always. The release tier's
`Bootstrap from the tree's release seed (no ritz0)` step
(`scripts/release-seed-check.sh`) builds the tree that way with
`RITZ0=false`, so any recipe that reaches for the Python compiler fails the
gate. On main, whose default is `auto`, the step SKIPs.

When the v1.1 tree's own compiler builds itself, cut `ritz1-v1.1` from it
the same way; the next branch defaults to that.

## A bad release

A release name never moves. If `ritz1-v1` turns out to miscompile:

- a branch seeded by it pins `default` to the previous good release, or to
  `ritz0` while the language still matches ritz0 (the recovery path B5
  keeps, [TOOLCHAIN.md](TOOLCHAIN.md));
- the fixed compiler is cut as the next release, and the branch moves its
  default to it.
