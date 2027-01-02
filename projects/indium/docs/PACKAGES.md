# Indium packages and the distribution repository

Design for AGAST #7355 (IB3), under milestone IB #7352, "Indium builds
Indium". Aaron, 2026-12-27: *"we can put things into packages, and install
from packages. This allows us to build a distribution repository for quick
installs of binaries, but will also facilitate building and deploying
replacements locally - for example replacing /bin/steven with a release
build of a steven build that I made from source."*

This page is about **system packages**: programs and their files installed
into an Indium machine's system dataset. Library packages for the host
build (source plus a prebuilt archive under `$RITZ_PACKAGES`) are a
different thing, documented in
[`projects/ritz/docs/PACKAGES.md`](../../ritz/docs/PACKAGES.md).

It builds on, and does not repeat:

- harland's [`SUPERVISOR.md`](../../harland/docs/SUPERVISOR.md) section 10
  (the signed index, the key chain, the installed record), 9.3 (an install
  is a clone of the system dataset, confirmed and booted) and 11 (`updated`
  and the trusted prompt);
- [`ROOT_POOL.md`](../../harland/docs/ROOT_POOL.md) section 3 (system
  datasets, the trial boot, rollback);
- [`DISTRIBUTION.md`](DISTRIBUTION.md) section 5 (what ships, and where, is
  said in `ritz.toml`) and 4.4 (content keys);
- [`RELEASE.md`](RELEASE.md) (how an Indium release is cut and signed).

## 1. Summary

- **A package is one `.rzpkg` file per `ritz.toml` package**: a ustar
  archive holding SUPERVISOR.md's signed index first and the files at their
  install paths after it. The index gains a build record: the commit, the
  toolchain source key, the profile, and a build key per file. A locally
  built package and a repository one are the same format and differ only in
  who signed them (section 2).
- **Two kinds of signer.** Distribution packages are signed by a release key
  certified by a root in AWS KMS, one for `main` and one for releases; a
  developer's local builds by their own root, which a machine trusts only
  after `sudo update trust` on the trusted prompt (section 3).
- **The repository is static files over HTTPS**: per channel, a signed
  repository index and the packages. `updated` fetches with grab's library
  and checks the signature, a rising generation and an expiry; the server is
  not trusted (section 4).
- **One install path.** Whether a package came from the repository
  (`sudo update install steven`) or from a local build (`rz install
  steven`), it ends as the same request to `updated`: verify, write into one
  clone, confirm, boot it (section 5).
- **An image is a set of packages** written in at assembly time, with an
  installed record, so every file in an image belongs to a package (section
  6).
- **IB2's builder job** builds the packages on Indium after each landing and
  a publisher on the host signs and uploads them (section 7).
- **The same inputs give the same bytes** on Linux and on Indium; a gate
  test holds it (section 8).

Open questions are decision cards #7361-#7366; the work is code cards
#7367-#7374 (section 10).

## 2. A package on disk

### 2.1 The file

`<name>-<version>.rzpkg`, a ustar archive:

```text
steven-0.1.0+g3ceb9cc744e1.rzpkg
├── index.signed                 # first member: the RZPKSIDX envelope (SUPERVISOR.md 10)
└── files/
    └── bin/
        └── steven               # at its install path, under files/
```

- **One per `ritz.toml` package**, named after it. Its files are what that
  package ships by DISTRIBUTION.md section 5's rule: each Harland `[[bin]]`
  at `/bin/<name>` (or its `install` path, or `/test`), its aliases, and the
  data files the package declares (a service's `/etc/services/<name>.toml`;
  a Prism app's registry lines, section 2.4). A package that ships nothing is
  not packaged.
- **The directory SUPERVISOR.md section 10 describes, archived.** The
  install code (`harland/svc/src/pkg_install.ritz`) reads that directory;
  `updated` unpacks the archive into its own state dataset first (section
  5.1), and the install code checks each file's hash as it copies it.
- **The index is the first member**, so a reader verifies the signature
  before it reads any file. A member the index does not name, a link, a
  device, an absolute name or `..` is refused.
- **Reproducible**: members sorted by name, mtime 0, uid and gid 0, mode
  from the index. Two packs of the same build give the same bytes.
- **Uncompressed** in format 1. The files are stripped ELFs; a compressed
  container is C5's codec question (DISTRIBUTION.md decision 12), and a
  later format number.
- An **unsigned** package carries `index.toml` in place of `index.signed`.
  Nothing installs it; it is what a builder hands a publisher to sign
  (section 7).
- `rz package <name>` writes one, on Linux or on Indium
  ([`projects/rz/README.md`](../../rz/README.md), "Packages").

### 2.2 The index

SUPERVISOR.md section 10's index, with `format` and a build record added:

```toml
format = 1
name = "steven"
version = "0.1.0+g3ceb9cc744e1"
sequence = 1081081856              # section 2.3
replaces = ["/bin/steven"]

[build]
commit = "3ceb9cc744e1f0..."        # the tree's commit; `dirty = true` when it had edits
dirty = false
toolchain = "…"                    # the toolchain SOURCE key: builder_src_key.py --toolchain
profile = "release"
target = "x86_64-unknown-none"
built_on = "harland"                # or "linux": a cross-build

[[file]]
path = "/bin/steven"
sha256 = "…"
mode = "exec"
unit = "…"                          # the file's build key (below)
```

- **`unit`** is DISTRIBUTION.md section 4.4's level-2 key, with two
  changes: it holds the toolchain's **source** key, not the hashes of the
  toolchain binaries, and every path in it is workspace-relative. Then a
  Linux build and an Indium build of the same tree have the same `unit`
  though their toolchains are different ELFs (section 8), and the builder
  can tell, without building, that a package has not changed (section 7).
- **Everything is signed.** The build record is inside the index, so who
  built it from what is as trustworthy as the files.
- `pkg_index.ritz` refuses any key it does not know, and keeps doing so for
  everything but these.
- **Release profile.** Packages are built `release`, as DL2 #6763 says. An
  image assembled from packages (section 6) therefore ships release builds;
  the whole ELF with its symbols stays in the build directory for rdb and
  rprof, as DISTRIBUTION.md 5.2 already does for `/bin`.

### 2.3 Version and sequence

- **`version`** is the `ritz.toml` version plus `+g<sha12>` of the commit,
  and `.dirty<8 hex of the tree key>` for a tree with edits: the same rule
  as library packs. It is for people; nothing orders by it.
- **`sequence`** orders releases of one package (SUPERVISOR.md 10: a lower
  one is a downgrade and needs the prompt). It is `(count << 16) | n`:
  - `count` is the number of first-parent commits on main up to the build's
    commit (`git rev-list --count --first-parent`). Main is linear and only
    grows, so every later commit is higher.
  - `n` is 0 for a distribution package. A local build takes the next `n`
    from a counter beside the developer's key, so each local build is newer
    than the distribution build of the commit it started from and than the
    developer's previous local build, and older than any distribution build
    of a later commit.

On Indium the commit, the count and whether the tree has edits come from the
git clone the package is built in, which `rz` reads through `deckard`; a
shallow clone is refused, since its commits can't be counted. An input is an
edit when its bytes are not those HEAD holds, so a build that took ritzlib
from an image of another commit is marked. A tree that is no clone, a copy of
the image's `/src/rz`, has them in its `SOURCE_COMMIT` and `MANIFEST.sha256`.
The toolchain is always the image's own, and so is its key.

A newer distribution package does not silently replace a local one: see
"held" in section 5.2.

### 2.4 A Prism app

A package brings its apps to the launcher itself. Its `ritz.toml` gives a
registry line for each, in `/etc/prism/apps.conf`'s format
([`prism/src/broker/registry.ritz`](../../prism/src/broker/registry.ritz)):

```toml
[indium]
apps = ["calc | Calculator | /bin/calc | | toplevel | direct"]
```

- `rz package` ships the lines as one data file,
  `/etc/prism/apps/<package>.conf`, listed and hashed in the index like any
  other.
- A session's apps are `apps.conf`'s (or the built-in table's), then those of
  every such file the installed record, `/etc/packages/installed.toml`,
  names. A file the record does not name is not read, so an uninstalled
  package's app is gone from the launcher.
- A package's app is one the user starts, and may ask for `gpu` and `audio`.
  A line with the role `wm`, `greeter` or `launcher`, a capability an account
  grants, `account` itself, or an `elevate` is left out: only the system's own
  registry gives those. So is a line whose id is already registered.
- What is left out is said on the console, and costs only itself: no package
  can keep a session from starting.

## 3. Keys and trust

### 3.1 Who signs what

| Package | Signed by | Certified by | Where the private key is |
|---|---|---|---|
| Distribution, `main` channel | the repository release key | the repository root (decision #7649) | the publisher host only (decision #7362) |
| Distribution, release channel (`indium-1.0`) | the Indium release key | the production root | nowhere: made, used and deleted in the release's signing session (RELEASE.md step 5) |
| A developer image's own packages | the dev release key | the dev root (DEV flag) | `projects/harland/keys/dev/`, never committed (SUPERVISOR.md 10) |
| A local build | the developer's local release key | the developer's local root | `~/.config/rz/keys/`, on the machine that built it |

Every row is SUPERVISOR.md section 10's chain (`RZPKROOT` → `RZPKRCRT` →
`RZPKSIDX`) unchanged. Only roots differ.

**Two roots (#7649).** The repository root certifies the online key that
signs `main`, and only images that follow `main` carry it. The production
root certifies release keys, and a release image carries that root alone, so
a stolen online key signs nothing a release machine accepts. Both are keys
in AWS KMS whose private halves never leave it (SUPERVISOR.md section 10).
The publisher finds their records in `projects/indium/keys/` as
`repository-root.pub` and `production-root.pub` and holds each channel to its
own; it refuses a `main` certificate longer than 30 days.

**An online repository release key (#7362).** `main` publishes after every
landing, so something must sign without Aaron. A release key certified by the
repository root with `not_after` 30 days out lives on the publisher host;
Aaron re-issues its cert monthly. A stolen key is bounded by its `not_after`,
and once a newer cert is installed, by the cert-sequence ratchet.

The publisher makes its own key, and only the public half travels:

```bash
T=projects/harland/tools/pkgkeys.py
python3 $T gen-key --key main-2027-01.key       # on the publisher: prints the public key
```

Aaron certifies it, with the normal `aws` login, and sends back `main.cert`,
which is not a secret:

```bash
ROOT=kms:arn:aws:kms:us-west-2:<account>:key/<the repository root's key id>
python3 $T rotate-release --root projects/indium/keys/repository-root.pub \
    --root-signer "$ROOT" --from newest.cert \
    --public-key <the 64 hex digits> --out main.cert --days 30
```

- Check that the fingerprint `rotate-release` prints is the one `gen-key`
  printed: a public key swapped on the way would certify somebody else's.
- `newest.cert` is the last cert issued under the repository root. The
  ratchet is per root, so releases (RELEASE.md step 5) count separately. For
  the root's very first cert, use `issue-release --sequence 1` in place of
  `rotate-release --from newest.cert`.
- Make a new key each month.

**A renewed certificate signs every current package again** (`indium_repo.py
renew`, or the next `publish`). A certificate must be valid when a package is
installed, so a package unchanged for 30 days would otherwise stop
installing; and the first package a machine installs under the new one makes
it refuse every package signed under the old. The index inside is the same,
byte for byte, so a machine that has the package has nothing to do. The file
is a new one, `<name>-<version>.cert<sequence>.rzpkg`.

### 3.2 Local keys

`rz key init` makes the developer's own root and a release key certified by
it (one year), in `~/.config/rz/keys/`, mode 0600, on Linux or on Indium.
The root is a normal (non-DEV) record: it is not the dev root, which every
developer image shares.

A machine trusts it only after:

```sh
sudo --service updated -- update trust ~/.config/rz/keys/root.pub
```

`updated` writes the root record into a clone at
`/etc/keys/local/<fingerprint>.pub` and confirms it: a system change like a
package, booted and rolled back the same way. The trusted prompt shows the
fingerprint and says that every package this key signs will be trusted on
this machine (SUPERVISOR.md S-D6, #6029, decided local keys go through the
prompt). A DEV root is refused. `update untrust <fingerprint>`, asked the same
way, removes it; `rz key show` prints the fingerprint. What the key's packages
installed stays and still runs, services too, since the signature was checked
when they were installed: the prompt lists those packages (as many as it has
room for, and how many more), and uninstalling them removes it. A service of `svc install`, whose
signature is checked at each start, no longer starts; that does not count
against the new system's trial boot (SUPERVISOR.md 9.3).

`/etc/keys/local/` is no package's to write, like `/etc/keys` (SUPERVISOR.md
10). `svc_trust.ritz` reads it beside `/etc/keys/root/`.

### 3.3 What a machine trusts by default

| Image | Roots it trusts |
|---|---|
| a release image | the production root(s) in `/etc/keys/root/`; a DEV chain is refused |
| an image that follows `main` | the same, plus the repository root |
| a developer image (`make shell`, `make prism`, IB1's builder image) | the same, plus the dev root in `/etc/keys/dev/` (a DEV chain allowed) |
| any machine, later | plus each local root added with `update trust` |

The repository root's record is `/etc/keys/root/repository-root.pub`, the name
it has in `projects/indium/keys/`. That name is how a prompt tells "main
channel" from "Indium release", which is any other root there.

A local root can sign any package name, `authd` included: that is what
trusting it means, and why adding one is a prompt. A machine that never
trusted one runs only what the production root's keys signed.

## 4. The repository

### 4.1 Layout

Static files, served over HTTPS:

```text
<base>/                                    # e.g. https://<bucket>.s3.us-west-2.amazonaws.com/indium
├── main/                                  # a channel
│   ├── repo.signed                        # RZPKREPO envelope over repo.toml
│   └── pkgs/
│       ├── steven/steven-0.1.0+g3ceb9cc744e1.rzpkg
│       └── rzsh/rzsh-0.3.0+g3ceb9cc744e1.rzpkg
└── indium-1.0/                            # a release channel, frozen at the release's commit
    ├── repo.signed
    └── pkgs/…
```

**Where** (#7361): recommended an S3 bucket in `us-west-2`, public read.
Nothing runs there, a publish is an upload, and the signatures make the
host untrusted, so it needs no more than to serve bytes. Indium releases
themselves stay on GitHub (RELEASE.md).

A version has a `+` in it, and S3 reads a `+` in a URL's path as a space. A
client must ask for it as `%2B`.

**One upload login per channel.** The login on the `main` publisher can read,
write and delete under `<base>/main/` and nowhere else; each release channel
has its own. `indium_repo.py policy --channel C --store s3://<bucket>/<prefix>`
prints the IAM policy, and `--aws-profile` names the login to use.

**Channels** (#7366): recommended `main`, which follows main after every
landing, and one frozen channel per Indium minor release, patched only by
that release's patch releases. A machine follows the one channel named in
`/etc/packages/repo.toml`: the developer image `main`, a release image its
own.

A published `.rzpkg` is never overwritten: a file name names one set of
bytes. The publisher keeps the last five versions of each package, and
deletes a file only once an index that does not name it is up.

### 4.2 The repository index

```toml
channel = "main"
generation = 4127                  # rises with every publish, never reused
created = 1798329600               # unix seconds
expires = 1798934400               # 7 days on; 35 on a release channel
commit = "3ceb9cc744e1f0..."
toolchain = "…"

[sets]
base = ["indium", "svc", "rzsh", "coreutils", "ritz1", "…"]
developer = ["…"]

[[withdrawn]]                      # a bad version someone may have installed
name = "steven"
version = "0.1.0+g9a1b2c3d4e5f"
reason = "loses unsaved drafts"    # for people
content = "…"                      # its files' digest; absent if it was gone already

[[package]]
name = "steven"
units = "…"                        # the digest of its files' paths, modes and unit keys
version = "0.1.0+g3ceb9cc744e1"
sequence = 1081081856
path = "pkgs/steven/steven-0.1.0+g3ceb9cc744e1.rzpkg"
size = 2412544
sha256 = "…"                        # of the .rzpkg

[[package.older]]                  # up to four, newest first
version = "0.1.0+g1f2e3d4c5b6a"
sequence = 1080819712
path = "pkgs/steven/steven-0.1.0+g1f2e3d4c5b6a.rzpkg"
size = 2412032
sha256 = "…"
```

- **`[sets]`** comes from `ritz.toml`: `base` is the packages with a program
  of `tier = "base"` (DISTRIBUTION.md 5.5), `developer` every other package
  that ships. A set names only packages the channel has.
- **`units`** tells a builder, without fetching the package, whether it would
  build the same thing again (section 7).
- **`withdrawn`** is added to by `indium_repo.py withdraw`, which also makes
  the version before current. The list only grows. The publisher does not
  publish a withdrawn version again, nor a later one that installs the same
  bytes. A machine that has one shows it, with the reason, in `update list`.
- **An older version** is listed under the certificate it was signed with,
  so after a renewal a machine may refuse one that is not the current.
- **A release channel's index lasts 35 days** and is signed again by hand
  each month. Its release key was deleted after signing (RELEASE.md step 5),
  so that is `renew` with a new one-off key, certified the same way.
  `refresh` changes `expires` and nothing else, the generation included.

It is signed in a fourth chain record, **`RZPKREPO`**: the `RZPKSIDX`
envelope with its own magic, so a package index can never be replayed as a
repository index, or the reverse (the chain's existing rule: no signature
over one kind can be replayed as another). Each package inside is still
signed on its own, so a package fetched from anywhere verifies without the
repository index.

### 4.3 How a machine fetches

`updated` has it done, unattended (SUPERVISOR.md 11.1: it may check for,
download and verify packages; it applies nothing on its own), a minute after a
boot, every six hours after that (`indium/services/update-check.toml`), and for
each request that names the channel. Two processes share the work:

- **`updatefetch`** (SUPERVISOR.md 11.4) talks to the network, with grab's
  library: HTTPS, certificates verified against the image's trust store. It
  can write in `/var/lib/updated/cache` and nowhere else, and reads the
  certificates there and nothing else. `updated` tells it a URL, a name and the
  most bytes it may take.
- **`updated`** parses no TLS and no HTTP. It reads what is in that directory
  through no link, and believes none of it before a signature or a hash does.

**Which channel.** `/etc/packages/repo.toml` names it:

```toml
url = "https://<bucket>.s3.us-west-2.amazonaws.com/indium"
channel = "main"
```

An image without it follows none, and `update list` says so. The URL is HTTPS
and plain. The file has no override in `/var/etc`: `sudo update follow URL
CHANNEL` changes it, through the prompt, in a clone as an install does, so a
rollback takes it back and it holds from the next boot.

**Taking an index**, in this order:

1. `<url>/<channel>/repo.signed` is fetched, 1 MiB of index at most.
2. Its chain is verified, as for a package index, before it is parsed. A
   certificate older than the newest this machine has seen is refused (below).
3. The root has to be the channel's: the main channel's for `main`, the release
   root for `indium-*`, a local one for any other name. A development root, in
   an image that has one, may sign any.
4. Its `channel` has to be the one that was asked for.
5. It has to be no older than the last one taken of this channel under this
   root. Certificate sequence comes first and `generation` second: a thief
   with an old key can publish the highest generation there is, and the next
   certificate outranks it.
6. Its `expires` must not have passed.

A refusal names which. An index that is taken is written down before anything
of it is used, in `/var/lib/updated/channel.toml`: channel, root, certificate
sequence, generation and `created`. A state that does not read refuses every
index; it is not started over. The machine needs a storage disk for it: with no
`/var` a channel can't be followed, since each boot would forget what the last
one saw.

**The certificate floor.** A newer certificate in an index raises the lowest
one accepted under its root, for packages too, whether or not one was installed
under it. The floor in the installed record (SUPERVISOR.md 9.4) goes back with
a rollback; this one does not.

**The clock** comes from the network, unsigned. No date is checked against a
time before the image was built (`BUILD_TIME` in `/etc/os-release`, the commit's
time) or before the newest index taken was `created`. So a clock that is
set back makes no expired index good again. An index has to have been created
while its certificate was valid, or it would move that floor for ever.

**Packages.** `updated` has each one that is named fetched to
`/var/lib/updated/cache/<sha256>`, at most the `size` the index gives, and
checks its length and hash against the index. One that is there already is not
fetched again. Then it goes to the install (section 5.1), which checks its own
signature; its name, version, sequence and root have to be the index's too.
Taking an index deletes the downloads it does not name.

The server, the network and the CDN are untrusted. HTTPS adds privacy and
keeps a broken proxy from wasting a download; the signatures are the trust.

## 5. The commands

### 5.1 One install path

```text
  sudo update install steven                  rz install steven
          │  (repository)                             │  (local build)
          ▼                                           ▼
  fetch repo.signed, verify,               rz build --release; rz package;
  fetch steven-<v>.rzpkg,                  sign with ~/.config/rz/keys
  check its sha256                                    │
          └───────────────────┬───────────────────────┘
                              ▼
        updated: one request naming one or more .rzpkg files
          1. each index.signed verified before any other member is read
          2. unpacked into /var/lib/updated/staging/<n>/
          3. pkg_install: one clone, every package checked against the
             record as it stands after the ones before it, all written,
             recorded; any failure discards the clone
          4. services the packages change are swapped from the clone
             (SUPERVISOR.md 9.3 steps 2-4); confirm
          5. /bin is the new dataset's at once, and the next boot runs it,
             on trial (ROOT_POOL.md 3)
```

There is one installer, `updated` (S4 #6014), and one install routine,
`install_archives` (`harland/svc/src/pkg_update.ritz`), for every source of a
package. It takes several archives into one clone: a repository update, or an
image's set, is many packages, and SUPERVISOR.md 10 allows only one staged
clone until the reboot. The request gives, with each file, the SHA-256 of the
`index.signed` the user approved, and an archive with another index is
refused. A package that is installed already, with every file intact, is
reported as unchanged; when all of them are, there is no clone and no reboot.

**When it takes effect.** At once, and for good: `rz install` means "this
version of the program in the path from now on" (#7363).

- **A program** in `/bin`, and a file in `/lib`, `/share`, `/src` or `/test`:
  the next exec or open gets the new one, with no reboot. A program that runs
  and a file that is open stay as they are (ROOT_POOL.md 3, "The live switch").
- **A service** is swapped live from the clone. One that is not swapped
  (SUPERVISOR.md 9.3 lists which) stays on the build the machine booted, also
  when it is started again, until the next boot.
- **A file in `/etc`**, such as a manifest or an app's registry entry, changes
  with the next boot: `/etc` is a copy made at the boot.

There is one update a boot: after one, `updated` refuses the next until the
machine is restarted, or it would be left out of a clone made from the booted
dataset.

### 5.2 From the repository

```sh
update list                                      # what is installed, and what the channel has
alias up='sudo --service updated -- update'
up install steven grab                           # those packages, from the channel
up apply                                         # every installed package the channel has newer
up follow https://packages.example/indium main   # another channel, from the next boot
```

All but `list` go through the trusted prompt (SUPERVISOR.md 11.2), which
names each package, its version, its signer and any capability a manifest
adds. An `apply` may have more packages than the prompt has lines: it names
the signer and the packages in a few, then what they change that needs a look.
A word with a `/` in it, or that ends in `.rzpkg`, is a file; any other is a
package of the channel. The download comes before the prompt, which waits for
it as long as `updated` says it goes on.

`update list` prints what `updated` wrote after its last check, to
`/run/etc/packages/updates`. After the channel, its index's generation and
date, and why the last check failed if it did, each package has a line:

| It says | The package |
|---|---|
| `current` | is the channel's release |
| `newer: V` | has a newer release, which `apply` installs |
| `held, signed by another key; the channel has V` | was installed under another root (below) |
| `ahead of the channel, which has V` | is newer than the channel's |
| `not in the channel` | is no longer, or never was |
| `WITHDRAWN: reason` | is a version the channel took back, before one of the above |

**Held.** A package whose installed copy was signed by a root that is not
the channel's (a local build) is **held**: `update apply` skips it and
`update list` says so. `sudo update install steven` returns it to the
channel's build; that is a downgrade by sequence when the local build was
newer, so the prompt says so. Without this, the next `apply` would undo
Aaron's own steven. The installed record names the root each package was
installed under, and `Installed.takes_update`
(`harland/svc/src/pkg_installed.ritz`) decides it.

### 5.3 From a local build: replacing `/bin/steven`

On Indium, in a clone of the tree (`/home/<user>/rz`):

```sh
rz key init                                 # once per developer
sudo update trust ~/.config/rz/keys/root.pub  # once per machine
# edit projects/steven/...
rz install steven
#   builds steven release, packs steven-0.1.0+g<sha>.dirty<k>.rzpkg,
#   signs it with the local key, then runs
#   sudo --service updated -- update install <that file>
steven                                      # the new build, after a reboot too
```

The whole round, with a `deckard push`, the uninstall and a rollback, is a gate: the
`develop` stage of `tools/test_prism_boot.sh`.

`rz install` itself holds no right to change the system. It builds first and
starts `sudo` last, so the trusted prompt comes when the package is finished
and only the updater's client gets the right, never the build. `--sign` and
`--cert` name another key, `-o` another directory for the `.rzpkg`.

On Linux, `rz package steven --sign file:~/.config/rz/keys/release.key
--cert ~/.config/rz/keys/release.cert` writes the same file; copy it to the
machine and run `sudo update install ./steven-….rzpkg`.

A package is installed whole: `rz install coreutils` replaces all of
coreutils' files, and the unchanged ones are written with the bytes they
already had. To replace one binary, install the package that ships it.

### 5.4 Rolling back

| What | Command | What happens |
|---|---|---|
| The last install, before its reboot | `sudo update rollback` | `/bin` is the booted dataset's again at once, and the next boot runs it, for good, the installed record with it. A service that was swapped goes back with that boot, or with `svc rollback` |
| The last install, after its reboot | `sudo update rollback` | ROOT_POOL.md's rollback: the next boot runs the dataset from before, for good. Nothing changes until then |
| An install whose boot fails | nothing | the trial: a boot that never reports svcd ready falls back by itself |
| A service that fails its watch window | nothing | svcd rolls the swap back (SUPERVISOR.md 9.2) |
| A local build, later | `sudo update install steven` | the channel's build again (section 5.2) |

A rollback goes back one dataset. Going further back is installing an older
package, a downgrade on the prompt.

`rz uninstall <pkg>` runs `sudo --service updated -- update uninstall <pkg>`.
`updated` clones the system, removes from the clone each file the package
added, puts back each file of the image's that it replaced, takes them out of
the record, and confirms the clone, as for an install
(`harland/svc/src/pkg_uninstall.ritz`). `/bin` is the clone's at once, and a
service of the package runs on its build until the next boot. It needs no
signature: like a rollback, it is the user's word on the prompt. The package's
sequence stays in the record, so an older release still needs a downgrade's
approval.

**No uninstall takes away a program the image shipped.** An install that
replaces a file no package has a record of, as every file of the image is,
moves that file aside in the clone, to `/replaced/<its path>`, and the
installed record lists it in the package's `replaced`. That is the same for a
file the user named and for a release from the channel, `update apply` included.
Later releases of the package leave it there, so after `rz install rzsh`,
however often, `rz uninstall rzsh` brings back the image's `/bin/rzsh`, its
bytes and mode.
The prompt lists what goes and what comes back; what comes back is of unknown
age, so an old fault may come with it. A package whose record has no
`replaced`, one installed before the record had it, stays installed: `updated`
can't tell whether a program of the image would go with it. Roll back, or
install the channel's build over it.

An uninstall is refused before the prompt when a service would keep its
manifest and lose a program that the package added: the service would fail in
the next boot, which would then fall back and undo the uninstall. So is the
uninstall of a service that a service which stays names in `requires` or
`after`. A service that is not enabled counts too, as `sshd` is in most boots,
and the manifest that counts is the one svcd reads: this machine's own, where
it has one. `sshd` has no rule of its own, so a package that replaced it gives
the image's back, and one that added all of it can go: `authd` still logs users
in on the machine. Losing its program is refused for `authd` as well, whose
manifest is in `/etc/logins`; and a package that added that manifest, where the
image had none, is never uninstalled, since nobody could log in after it.

### 5.5 The name `rz install`

Decided (#7363): `rz install` means a system install on Indium, from source
as if it were a package. There is no PREFIX and no make-style copy into a
tree: the install paths come from `ritz.toml` and the package index. The
host-only library commands of
[`projects/ritz/docs/PACKAGES.md`](../../ritz/docs/PACKAGES.md) are
`rz lib pack`, `rz lib install` and `rz lib uninstall`, served by rz0
(`tools/rz-routes`). On Linux, `rz install` and `rz uninstall` refuse and name
`rz package` and `rz lib install`.

## 6. Images made of packages

IB1 #7353 defines a thin base: the kernel and loader, init, svcd and the
services a login needs, the shell and core tools, the toolchain, deckard,
Prism and its terminal. Recommended (#7364): **every image, the base
included, is assembled from packages at image-assembly time**, on the host:

1. The plan names the image's sets. A set is declared where the package is,
   in `ritz.toml` (IB1's base key, generalised to `[indium] sets =
   ["base"]`), so C3's rule (DISTRIBUTION.md 5) stays the one statement of
   what ships.
2. The assembler takes those sets' `.rzpkg` files, from a local `rz
   package` run or from a channel, verifies each against the image's own
   roots, writes their files into the tree `root_pool.py` packs, and writes
   `/etc/packages/installed.toml` (every package, its sequence, root key and
   files, the cert sequence per root) and `/etc/packages/repo.toml` (the base URL
   and channel).
3. `/etc`, zoneinfo and the source layer are the image's own, as today.

What that buys:

- **Every file has an owner.** The first update of a program the image
  shipped needs no downgrade approval, because the record exists: the gap
  SUPERVISOR.md 10 and S4 #6014 point (2) leave open ("The image ships no
  record today").
- **The image boots offline**: EC2 with no egress, a test VM, a laptop on a
  train. First boot installs nothing.
- **What was tested is what ships.** A boot test boots the bytes of the
  packages the channel serves.
- **A full image is the base plus a set**: the developer image is `base` +
  `developer`; a release image is the release channel's sets.

Installing more at first boot (a `packages=<set>` boot word) can be added
later without changing any of this, if an image is ever shipped too small
to use offline.

## 7. Who builds the repository

```text
train lands on main
      │
      ▼
builder host: IB2's job (#7354) boots IB1's image under KVM
      │   rz package --all   (on Indium, unsigned: index.toml)
      │   skips a package whose every unit key equals the channel's
      ▼
exported .rzpkg files on the host
      │
      ▼
publisher (host): indium_repo.py publish --channel main
      │   works out each index from its own checkout; refuses any other
      │   signs each index and repo.toml with the channel's key
      │   uploads new packages, then repo.signed
      ▼
<base>/main/
```

- **IB2's job builds.** It already boots the builder image, builds every
  package with the guest's own toolchain and exports the result (#7354);
  it exports packages instead of loose binaries (P7 #7373).
- **Only what changed.** Each published index holds its files' `unit`
  keys, so the job computes the keys and builds only the packages whose
  keys moved. A landing that touches one program republishes one package.
- **The publisher doesn't take the builder's word.** Its checkout is a clean
  commit of main that follows the channel's. `rz package <name> --describe`
  prints there, with nothing built, the index the package must have: name,
  version, sequence, paths, modes, `unit` keys and build record. The
  builder's index must be that text byte for byte, with the hashes of the
  files beside it, and the archive must be the one those contents pack to.
  What is left to trust the builder for is the files' bytes, which section
  8's comparison checks.
- **The publisher keeps its own copy** of the last index it published
  (`--state`), and refuses a store that shows an older one or none: whoever
  controls the bucket can't make it reuse a generation or forget a
  withdrawal. Move that directory with the publisher.
- **The publisher signs**, on the host, never in the guest: the online key
  stays on one machine. `refresh` re-signs `repo.toml` with a new `expires`
  daily, so a healthy job never lets a channel lapse, and a dead one is
  noticed within a week.
- **A failed package build publishes nothing for that package**: the
  channel keeps its previous version, and the failure is filed as IB2 says.
- **Release channels** are published once, from the release's commit,
  signed by hand with the release (RELEASE.md).

Until IB2's job is running, the publisher can take Linux cross-builds: the
format is the same and `built_on` says which, limited to packages that pass
section 8's test.

## 8. Linux cross-builds and Indium builds

Both build a package by one plan, `projects/rz/src/guest_build.ritz`: `ritz1`
→ `rllvm` → `rld` from the same sources, each program's objects linked in the
order its imports are found. On Linux `guest_on_linux.ritz` runs it with the
checkout's own tools; `rz build` there has a plan of its own, which links in
path order, so its programs are not a package's. The two systems differ in the toolchain's binaries (Linux ELFs and Harland ELFs of the
same programs) and in where the tree sits (a host checkout, `/src/rz`,
`/home/<user>/rz`).

**What they have in common:** the format, the
install paths, the version and sequence rules, and the `unit` key, which is
built from the toolchain's source key and workspace-relative paths so that
both sides compute the same value from the same inputs.

**A package is byte-identical (#7365).** The same `unit` key gives the same
`sha256`. What it buys:

- the repository can be built on either side and checked by the other;
- a local `rz install` of an unedited package equals the installed one, and
  is a no-op;
- anyone can rebuild a distribution package and compare it.

[`projects/indium/reproducible.toml`](../reproducible.toml) lists the
packages held to it. The train gate packages each on Linux and, in one boot,
on the guest from two trees, and compares every index and file
(`projects/harland/tools/test_package_bytes_boot.sh`); only `built_on` may
differ. The publisher signs a listed package only when given both builds
(`publish --compare DIR`) with every file the same, and takes only
Indium-built bytes for any other.

A difference is fixed in `rz`, the compiler, `rllvm` or `rld`, not by
post-processing. What to suspect: absolute paths (DWARF `comp_dir`, private
symbol keys, which hash a path relative to `rz.toml`), object and archive
member order, and anything that reads a clock or the host name. Stripping
`/bin` files drops `.debug_line`.

## 9. Threats

SUPERVISOR.md section 12 covers a malicious package, a downgrade and an
update that gains authority. What packages and the repository add:

| Threat | Defence | Residual |
|---|---|---|
| A compromised repository host or CDN | every package and the repository index are signed; the host is untrusted | denial of service |
| A server that attacks the client's TLS or HTTP | `updatefetch` alone reads either; it holds one directory, the certificates and the resolver | what it writes there is refused by hash or signature; it can use the network |
| A mirror serving an old, genuinely signed repository index | neither certificate nor `generation` may fall; `expires` 7 days; no clock set back before the image or the newest index | up to 7 days of stale view for a machine that never saw a newer one |
| A repository index replayed as a package index, or the reverse | distinct magic, `RZPKREPO` | — |
| A stolen online repository key | trusted only by images that follow `main`; 30-day `not_after`; the cert floor once an index or package under a newer cert is taken; the root in KMS | packages signed with it until it expires or is superseded on that machine |
| A stolen local key | trusted only on the machines its owner added it to; `update untrust` | those machines, until untrusted |
| A malicious archive (links, `..`, extra members, index not first) | refused before unpacking; unpacked confined to updated's staging | — |
| A `.rzpkg` that verifies but was built from other sources than it claims | the publisher works out the build record itself; section 8's comparison before signing | a builder that lies about the bytes of a package not yet reproducible |
| A stolen upload login | it reaches one channel; everything there is signed; the publisher refuses an index older than its own | that channel's files deleted or put back, until republished |
| A bad version already installed | the signed `withdrawn` list | `update list` shows it; nobody is told unasked |

## 10. Cards

Decisions for Aaron, each with a recommendation:

| Card | Question | Recommended |
|---|---|---|
| #7361 | where the repository is served from | an S3 bucket in `us-west-2` |
| #7362 | which key signs distribution packages | an online repository release key, 30 days, from the repository root (#7649) |
| #7363 | what `rz install` means | a system install; library installs become `rz lib install` |
| #7364 | when packages beyond the base go into an image | at assembly time, the base included |
| #7365 | cross-built and Indium-built packages: byte-identical? | yes, held by a gate test |
| #7366 | how often the repository publishes | a `main` channel per landing, plus a frozen channel per release |

The work, under milestone IB #7352:

| Card | What | Needs |
|---|---|---|
| P1 #7367 | `rz package`: the `.rzpkg`, the index's build record, signing in Ritz | S2 #6012 |
| P2 #7368 | `rz key init`; `update trust` through the prompt; `/etc/keys/local/` | S4 #6014 |
| P3 #7369 | `updated` takes archives, several packages into one clone | S4 #6014, P1 |
| P4 #7370 | the publisher, `repo.toml`, `RZPKREPO` | P1, #7361, #7362, #7366 |
| P5 #7371 | `update list` / `install` / `apply` from a channel, with grab | P4, P3 |
| P6 #7372 | images assembled from packages, with the installed record | P1, IB1 #7353, #7364 |
| P7 #7373 | IB2's job packages and publishes `main` | P4, IB2 #7354 |
| P8 #7374 | the same bytes on Linux and Indium | P1, IB2 #7354, #7365 |

DL2 #6763 (`rz install` from a local build, through `updated`) is section
5.3 and now waits on P1, P2, P3 and #7363; DL3 #6764 puts a Prism app's
registry entry in its package (section 2.4); DL4 #6765 is section 5.1's live
switch of `/bin`; DL5 #6766's gate (edit rzsh, install, reboot, roll back) is
section 5.3 and 5.4 end to end.
