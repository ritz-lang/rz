# Indium releases: cutting, publishing and verifying one

An Indium **release** is one commit of this repository, built into one
bootable disk, published on GitHub under a tag, and run by people who did
not build it. This page is the checklist for cutting one, written so
someone other than its author can follow it. The compiler's own releases
are a separate process ([`../../ritz/docs/RELEASE.md`](../../ritz/docs/RELEASE.md)),
paired with Indium's at v1.

## What a release is

**One version for the whole image** (R-D1, AGAST #6473). The kernel, the
loader and `/bin/init` carry the image's version, not their own:

| Tree | Version | Example |
|---|---|---|
| a commit tagged `indium-v<ver>` | `<ver>` | `1.0.0` |
| a commit tagged for the builder image | `<next>-builder.<n>` | `1.0.0-builder.1` |
| an untagged commit | the next patch, `-dev+<sha12>` | `1.0.1-dev+3ceb9cc744e1` |
| a tree with tracked edits | `.dirty` after the build metadata | `1.0.0+3ceb9cc744e1.dirty` |

`projects/indium/tools/indium_version.py version` prints it. The image
carries it in `/etc/os-release` (`VERSION_ID`, `BUILD_ID` the commit's
sha12), `/sys/boot/version` (the kernel's own copy, so a mismatched kernel
and initramfs show), the kernel banner's first line, `uname -r` and the
motd. Nothing reads a clock: one commit gives the same bytes on every
build. The boot command line is configuration, not identity, and carries
no version.

Versions follow SemVer: a patch release (`1.0.1`) fixes, a minor
(`1.1.0`) adds, a major breaks the data disk or the boot ABI.

## Artifacts

**Where** (R-D2, AGAST #6475): a GitHub release on the tag
(`https://github.com/ritz-lang/rz/releases/tag/indium-v<ver>`), and for
EC2 a public AMI in `us-west-2`.

### In `projects/indium/dist/indium-<ver>/` (`make -C projects/indium release`)

The release build (R3, AGAST #6485) makes these from a clean, tagged tree,
reproducibly: two builds of one commit give the same `SHA256SUMS`.
`DIST_DIR=<dir>` moves the dist root. `<ver>` keeps the build metadata,
so a dev build lands in `indium-1.0.1-dev+3ceb9cc744e1/`.

| File | What it is |
|---|---|
| `indium-<ver>-x86_64.img` | the boot disk: GPT with one EFI System Partition holding the loader, the kernel, the image and the default `harland/cmdline` (`quiet first-boot -- mode=prism-v2`) |
| `indium-<ver>-x86_64.img.zst` | the same disk, compressed; the asset people download |
| `BOOTX64.EFI` | the UEFI loader, as on the disk |
| `kernel.elf` | the Harland kernel, version-stamped, as on the disk |
| `initramfs.tar` | the image: `/bin`, `/etc`, `/share` and the dev-box layer, no `/test` |
| `indium-run` | the QEMU launcher (R5, AGAST #6489), `dist/indium-run`: POSIX sh, run with no checkout |
| `INSTALL.md` | how to verify, run, reset and upgrade it, [`INSTALL.md`](INSTALL.md) |
| `manifest.json` | version, commit, toolchain key, compiler, the `ritz1-v<n>` release if the commit is tagged one, the image plan, and each file's and layer's sha256 and size |
| `SHA256SUMS` | the sha256 of every file above, `manifest.json` included |

### On the GitHub release

CI's `indium-release` job uploads `indium-<ver>-x86_64.img.zst`,
`indium-run`, `INSTALL.md`, `manifest.json` and `SHA256SUMS`, with
`projects/indium/release-notes/v<ver>.md` as the release body. The other
files above are listed in `SHA256SUMS` but not uploaded: the disk holds
them. Added by hand:

| What | Who adds it |
|---|---|
| `SHA256SUMS.sig` | the release manager, by hand, with a key made for this release and deleted after it (step 5) |
| the AMI id | the release manager, in the release body, after `release-ami` |

## Cutting a release

Roles: the **release manager** (Aaron) holds the AWS credentials and the
signing key; anyone can do steps 1-3 and 5 and hand over.

1. **Pick the commit on main.** Milestone A's acceptance gate (AGAST
   #6462) and the train gate must be green on it. Check the notes'
   generated part is current and finish the hand-written top
   ([below](#release-notes)); that edit is the release commit.

2. **Build it locally once**, to catch a dirty or unbuildable tree before
   the tag does:

   ```bash
   RELEASE_DEV=1 make -C projects/indium release -j4
   projects/indium/tools/test_release_boot.sh
   ```

   `release` refuses a dirty tree, and an untagged commit unless
   `RELEASE_DEV=1` (the version is then `-dev`). It also refuses an image
   holding build output or anything else its recipe did not ask for,
   naming the paths ([`IMAGE_SIZE.md`](IMAGE_SIZE.md)). `test_release_boot.sh
   [DIST_DIR]` boots the newest dist's disk as a user would (the disk
   alone, under OVMF, nothing from the host), checks `SHA256SUMS`, that
   the banner names this version, and that it reaches the default mode
   without a fallback or panic. Exit 3 is a setup error (no OVMF, no
   dist), not a failed release.

3. **Tag and push.** Annotated tags, never lightweight:

   ```bash
   git tag -a indium-v1.0.0 <commit> -m "Indium 1.0.0"
   git tag -a ritz1-v1 <commit> -m ritz1-v1     # when paired, as at v1
   git push origin indium-v1.0.0 ritz1-v1
   ```

   Push paired tags together, as above: `manifest.json` names the
   `ritz1-v*` tag on the commit, so one added later changes the manifest,
   and a rebuild no longer matches.

   The `indium-v*` tag runs main.yml's release tier and milestone A's
   acceptance gate (the `indium-acceptance` job, on a release disk it
   builds), then the `indium-release` job (R7, AGAST #6491). That job builds
   the release again and refuses it unless its `SHA256SUMS` is the accepted
   disk's, byte for byte, then makes a **draft** GitHub release
   (`.github/scripts/publish_indium_release.sh`). Re-running the job
   replaces the draft's assets and body; a published release it refuses to
   touch.

   A paired `ritz1-v<n>` tag runs the compiler's own release job; record it
   as [`RELEASE.md`](../../ritz/docs/RELEASE.md) says. `indium-release`
   warns when no compiler is paired, when the pair is not in main's registry
   yet (it is recorded after its tag), and when the registry gives it
   another toolchain key than the image's. Read those warnings before
   publishing the draft.

   To rehearse all of it on a branch, with a `-dev` version, no tag and
   nothing published:

   ```bash
   gh workflow run main.yml --ref <branch> -f indium_dry_run=true
   ```

4. **Build the AMI** (R6, AGAST #6490), by hand: EC2 is never driven from
   CI (Aaron's cost rule, 2026-11-08).

   ```bash
   gh release download indium-v1.0.0 --dir projects/indium/dist/indium-1.0.0-published
   make -C projects/indium release-ami VERSION=1.0.0
   ```

   It checks the published disk's sha256 against the published
   `SHA256SUMS` before uploading, so the AMI is provably the bytes CI
   built. It registers a UEFI + ENA AMI, boots it on a t3 with a data
   volume, checks it over SSH, makes it public in `us-west-2`, and cleans
   up everything but the AMI. Note the AMI id it prints; it is also in the
   directory's `ec2.json`, with its snapshot and the disk's sha256s. The
   AMI's disk differs from the release's in its `harland/cmdline` alone,
   the EC2 line (`iac/README.md`, "A release's AMI"). Commit the boot log it
   saves under `projects/indium/boot-logs/`.

5. **Sign `SHA256SUMS`** with a release key that is made, used and deleted
   in one session. The production root, a key in AWS KMS, certifies it
   (SUPERVISOR.md section 10); this uses the normal `aws` login:

   ```bash
   T=projects/harland/tools/pkgkeys.py
   ROOT=kms:arn:aws:kms:us-west-2:<account>:key/<key id>
   SUMS=projects/indium/dist/indium-1.0.0-published/SHA256SUMS
   K=$(mktemp -d /dev/shm/indium-release.XXXXXX)     # RAM: the key is never on a disk
   python3 $T rotate-release --root root.pub --root-signer "$ROOT" \
       --from newest.cert --key "$K/release.key" --out release-1.0.0.cert --days 3650
   python3 $T sign-index --cert release-1.0.0.cert --signer "file:$K/release.key" \
       --index "$SUMS" --out SHA256SUMS.sig
   rm -r "$K"
   python3 $T verify --root root.pub --signed SHA256SUMS.sig --extract "$K.sums"
   cmp "$K.sums" "$SUMS" && rm "$K.sums"
   ```

   If the release has a package channel (PACKAGES.md section 4), sign its
   packages before the `rm -r`: nothing can sign under this cert after it.

   - `newest.cert` is the last cert issued under the root, for a release or
     for the `main` channel; this release's cert is the newest from here on.
     For the root's very first cert, use `issue-release --sequence 1` in
     place of `rotate-release --from newest.cert`.
   - `--days 3650`: the signature stops verifying when the cert expires, and
     a release stays downloadable for years. The long window is safe
     because the key is gone.
   - If the release's packages are published as a channel, re-issue the
     `main` channel's cert afterwards (PACKAGES.md section 3.1) and sign its
     packages again under it: a machine that installed one of the release's
     refuses certs older than this one.

6. **Publish.** Upload the signature, add the AMI id and the root key's
   fingerprint to the body, and publish the draft:

   ```bash
   gh release upload indium-v1.0.0 SHA256SUMS.sig
   gh release edit indium-v1.0.0 --notes-file <body with the AMI id> --draft=false
   ```

7. **After.** Close the release ticket with the release URL, the AMI id
   and the tag's commit. Start `release-notes/v<next>.md` from the
   template (copy this release's file, empty the hand-written sections).

## The gold builder image

The builder image ([`DISTRIBUTION.md`](DISTRIBUTION.md) section 5.5) is
released by the same path under a tag of its own,
`indium-v<next>-builder.<n>`: `<next>` is the Indium release it comes before,
and `<n>` counts up by one and never starts over. It is a **pre-release**, so
`latest` never names it, and its body is
[`BUILDER_IMAGE.md`](BUILDER_IMAGE.md), its `INSTALL.md`.

| | The full image | The builder image |
|---|---|---|
| Build | `make release` | `make builder-release`, into `dist/builder/indium-<ver>/` |
| Files | as above | the same, and `indium-builder`, which fetches and boots it |
| `manifest.json`'s `image` | `release` | `builder` |
| Boot line | the desktop | the serial console's login, with first-boot setup |
| CI on the tag | `indium-acceptance`, `indium-release` | `indium-builder-release` alone; the other two skip a `-builder.` tag |
| Accepted by | milestone A's walk | `tools/test_gold_boot.sh`, on the bytes it then publishes |

Each target refuses the other's tag. Both run after the release tier.

**When.** Cut one when a fleet host needs something the last does not have:
a toolchain change, a kernel fix, a new base program. Nothing cuts one on a
schedule. **Who.** CI builds, boots and drafts it; the release manager tags
and publishes.

1. Rehearse it, publishing nothing, on the commit to tag:

   ```bash
   RELEASE_DEV=1 make -C projects/indium builder-release
   projects/indium/tools/test_gold_boot.sh
   ```

   or on a branch in CI: `gh workflow run main.yml --ref <branch> -f indium_dry_run=true`.

2. Tag a commit that is on main:

   ```bash
   git fetch origin main
   git tag -a indium-v1.0.0-builder.1 <commit> -m "Indium builder image 1.0.0-builder.1"
   git push origin indium-v1.0.0-builder.1
   ```

3. When `indium-builder-release` is green, publish its draft:

   ```bash
   gh release view indium-v1.0.0-builder.1
   gh release edit indium-v1.0.0-builder.1 --draft=false
   ```

4. Fetch and boot it on a fleet host, as [`BUILDER_IMAGE.md`](BUILDER_IMAGE.md)
   says. A bad one is withdrawn as any release is ([below](#a-bad-release)),
   and `<n+1>` replaces it.

It has no `SHA256SUMS.sig` and no AMI yet. The checksums catch a damaged
download, not a replaced one: what vouches for them is GitHub over HTTPS. On
EC2 a machine takes its account from the instance's metadata over TCP, which
Indium does not have there yet (AGAST #7327).

## Release notes

`projects/indium/release-notes/v<ver>.md` is the release body. Its top is
written by hand: what the release is, the highlights per epic, how to run
it on QEMU and EC2, upgrading and verifying, known issues and what was
deferred. Its bottom, between the `BEGIN release_notes.py` and `END`
markers, is generated:

```bash
python3 projects/indium/tools/release_notes.py indium-v1.0.0 indium-v1.1.0 \
    --into projects/indium/release-notes/v1.1.0.md
python3 projects/indium/tools/release_notes.py --check projects/indium/release-notes/v1.1.0.md
```

It lists every commit in the range by layer (kernel, distribution,
desktop, apps, toolchain, other) and by the subject's `<scope>:` prefix,
the AGAST tickets they cite, the known issues in `known-failures/*.toml`,
and the items deferred to the next release from
[`../release-notes/deferred.toml`](../release-notes/deferred.toml), all
read at the range's end. Its output depends only on the two refs. For the
first release there is no earlier tag: v1.0.0's range starts at the commit
main was on when the v1 epic (AGAST #6460) opened. Regenerate it on the
release commit with the tag as the end, then tag that.

## Verifying a download

```bash
gh release download indium-v1.0.0 --repo ritz-lang/rz --dir indium-1.0.0
cd indium-1.0.0
python3 pkgkeys.py verify --root indium-root.pub --signed SHA256SUMS.sig --extract sums
cmp sums SHA256SUMS                 # the signed list is the list
sha256sum --ignore-missing -c SHA256SUMS
zstd -d indium-1.0.0-x86_64.img.zst
```

`pkgkeys.py` is `projects/harland/tools/pkgkeys.py` (standard library
only); the root public key is in the release notes, and in every image at
`/etc/keys/root/`. Inside a booted system, `cat /etc/os-release` and
`uname -a` name the version and the commit, and `cat /sys/boot/version`
shows the kernel agrees.

To check the build itself, check out the tag and run `make -C
projects/indium release`: the `SHA256SUMS` must match the published one
byte for byte.

## A bad release

**A tag never moves**, and a published artifact is never replaced. If
`indium-v1.0.0` is broken:

- fix it on main and cut `indium-v1.0.1` (the next patch) the same way;
- edit the bad GitHub release: prefix its title with `[withdrawn]`, add a
  first line naming the problem and the fixed release, and mark it a
  pre-release so `latest` moves to the fix; leave its assets for anyone
  verifying an old download;
- deregister its AMI only when it is unsafe to boot (a security bug), and
  say so in the release body; otherwise leave it, marked in the body;
- a bad paired compiler release follows the compiler's own rule
  ([`../../ritz/docs/RELEASE.md`](../../ritz/docs/RELEASE.md), "A bad
  release").

A tag pushed by mistake before its release published is deleted only if no
CI job published anything from it; otherwise it is a bad release.

## What v1 supports

- **QEMU** with UEFI firmware (OVMF), x86-64, through `indium-run`:
  q35 with the Intel IOMMU, VirtIO block, net and GPU, HD Audio
  ([`INSTALL.md`](INSTALL.md)).
- **AWS EC2** Nitro instances, t3 tested (UEFI boot, NVMe EBS, ENA), in
  `us-west-2`; copy the AMI to another region yourself.
- **Real hardware is not supported** in v1. Laptops and desktops (SATA,
  e1000e, real GPUs) continue under AGAST #48 (M2.4); a report is welcome,
  a fix is not promised.

Support is the latest patch of the latest minor: fixes land in the next
patch release, not as patches to an older one.
