# Deckard design

Deckard is a git client written in idiomatic Ritz: local repositories first
(objects, packs, index, refs, working tree), then `clone`/`fetch`/`push` over
smart HTTP and SSH. It is a standalone application in this monorepo, listed in
`rz.toml` `[workspace.exclude]` and built and tested by the builder matrix
after merge, non-blocking. It is not part of the compiler regression suite.

A repository and a remote are **untrusted input**. Deckard is a client only:
it never serves `upload-pack` or `receive-pack`, opens no listening socket, and
does not reimplement a primitive another package owns. The protocol layers are
**sans-IO**: they are fed bytes and return bytes or events, and own no socket,
clock, terminal or random source. This document is the contract the layers are
built against; git's own format documents are normative where they are cited.

## 1. Layers and where code lives

All library code is under `lib/`; only the binary's argument parsing, wiring
and exit codes are under `src/`. A package that already does a job keeps it.

| Layer | Files | Job | Depends on |
|---|---|---|---|
| object | `lib/object/id.ritz`, `tree.ritz`, `commit.ritz`, `tag.ritz` | `ObjectId`, the four kinds, byte-exact codecs | cryptosec (K1 #5184, SHA-256), `ritzlib` |
| odb | `lib/odb/store.ritz`, `loose.ritz`, `packed.ritz`, `db.ritz` | one `ObjectStore` trait over loose and packed stores; `ObjectDb` reads loose, then packed | `lib/object`, squeeze (G3 #5174) |
| pack | `lib/pack/idx.ritz`, `reader.ritz`, `base_cache.ritz`, `delta.ritz`, `writer.ritz`, `receive.ritz`, `spool.ritz`, `mapped.ritz`, `install.ritz` | idx v2 lookup, pack read, the bounded delta-base cache, delta codec, pack writing, a fetched pack's check and its spool file, mapping and installing | `lib/object`, `ritzlib.mapping` |
| index | `lib/index.ritz` | `.git/index` v2/v3/v4 read and write, extensions preserved | `lib/object` |
| merge | `lib/merge/base.ritz`, `tree.ritz` | merge bases (criss-cross included); the tree-level 3-way merge into index stages 1-3 | `lib/object`, `lib/odb`, `lib/index` |
| refs | `lib/refs.ritz`, `lib/refs/store.ritz`, `files.ritz`, `reflog.ritz`, `name.ritz`, `short.ritz`, `clash.ritz` | loose refs, `packed-refs`, `HEAD`, reflogs, name validation; the refs a short name may mean and the branch `-` or `@{-N}` means; a name that cannot be a ref beside another (`a` and `a/b`); a linked worktree's own refs kept apart from the shared ones | `lib/object` |
| config | `lib/config.ritz` | `.git/config` and `~/.gitconfig`, includes, comments kept | `ritzlib` |
| proto | `lib/proto/pktline.ritz`, `v2.ritz`, `fetch.ritz`, `push.ritz` | pkt-line and protocol v2 as a sans-IO state machine | `lib/object`, `lib/pack` |
| worktree | `lib/checkout.ritz`, `lib/checkout_plan.ritz`, `lib/pathsafe.ritz`, `lib/ignore.ritz` | checkout, `.gitignore` layering, path confinement | ritzlib P2 #5199, D1 #5198 |
| repo | `lib/repo.ritz` | discover a repository from a main or a linked worktree (`Layout`: the worktree, its own directory, the shared one) and own its stores | every layer above |
| worktrees | `lib/worktrees.ritz`, `lib/worktree_path.ritz`, `lib/worktree_record.ritz`, `lib/roots.ritz`, `lib/expiry.ritz`, `lib/quote.ritz` | a repository's worktrees: the list, which one has a branch in use, the one a path names; one linked worktree's record (its link files, its lock, whether `prune` would drop it); what every worktree keeps alive | `lib/repo`, `lib/refs`, `lib/config` |
| remote | `lib/remote/refspec.ritz`, `remote.ritz` | refspecs (`+`, globs), `[remote]` and `[branch]` config, the URL forms git reports | `lib/config`, `lib/refs` |
| transport | `lib/transport/remote.ritz`, `http.ritz`, `ssh.ritz`, `ssh_url.ritz`, `daemon.ritz`, `daemon_url.ritz`, `pipe.ritz`, `answer.ritz`, `error.ritz`, `options.ritz`, `dial.ritz`, `resolve.ritz`, `connect.ritz`, `harland_connect.ritz`, `ssh_exec.ritz`, `credential.ritz`, `sink.ritz` | a remote over the transport its URL names: smart-HTTP round trips over http or https, one ssh command per service, or one git daemon connection per service (upload-pack v2, receive-pack v0); the stream a service keeps open, and the answer readers all share; the platform's lookup and connect; the Authorization a request carries; the pack's receiver | `lib/proto`, `projects/http` (grab's client, `http.tls`), `projects/dns`, `projects/ssh` (`ssh.linux.exec`) |
| commands | `src/cli.ritz`, `src/main.ritz`, `src/main_harland.ritz`, `src/cmd_*.ritz`, `src/branch_*.ritz`, `src/checkout_*.ritz`, `src/worktree_*.ritz`, `src/start_*.ritz`, `src/held.ritz`, `src/setting.ritz`, `src/remote_fetch.ritz`, `src/fetch_*.ritz` | argv, wiring, exit codes; each platform's entry hands the network commands its connections | `lib/*`, ssh #5136 |

A file that outgrows one job splits along a named seam (S-ORG-3); the table's
directories are the seams chosen up front.

### What lives in a lower layer

No private copies. Each row names the owner and the card that gives Deckard
the API it calls:

| Need | Owner | Card |
|---|---|---|
| SHA-1 (collision-detecting) and SHA-256 | `projects/cryptosec` | K1 #5184, existing `sha256.ritz` |
| zlib inflate / deflate (loose objects, packs) | `projects/squeeze` | G3 #5174 (decode), Z-enc #5201 (encode) |
| line diff and unified output (`diff`, merge) | `projects/ritz/ritzlib` | D1 #5198 |
| confined path resolution and openat walk | `projects/ritz/ritzlib` | P2 #5199 |
| URL parse, HTTP/1.1 client, TLS | `projects/grab` epic | #5167 |
| SSH transport | `projects/ssh` epic | #5136 |

If a needed form is missing (a `StrView` decoder, a bounded read API), the fix
goes in the owning package first, with its test, and Deckard uses it. A second
`Vec`, a second inflate, or a second SHA in `lib/` is a reject.

### The object layer

`ObjectId` is an enum so the hash kind travels with the value; it is never a
bare byte array at a call site. It is a copy type and is passed by value.
Sketches below show types, signatures and the checks that matter; a body is
elided where it is not the point.

```ritz
# object/id: what a repository calls an object, and the hash that names it.
import cryptosec.sha1 { Sha1 }
import ritzlib.sha256 { Sha256 }
import ritzlib.gvec { Vec }
import ritzlib.option { Option }
import ritzlib.result { Result }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }

# The hash a repository records object IDs with, from extensions.objectFormat.
pub enum HashKind
    Sha1
    Sha256

impl HashKind
    pub fn raw_len(self: HashKind) -> i64
        match self
            Sha1 => 20
            Sha256 => 32
    pub fn hex_len(self: HashKind) -> i64
        self.raw_len() * 2

# A git object ID. A copy type, passed by value into maps and comparisons.
pub enum ObjectId
    Sha1([20]u8)
    Sha256([32]u8)

impl ObjectId
    pub fn kind(self: ObjectId) -> HashKind
        match self
            Sha1(_) => HashKind.Sha1
            Sha256(_) => HashKind.Sha256

    # 40 hex digits for SHA-1, 64 for SHA-256; any other length or digit is Err.
    pub fn parse(text: StrView) -> Result<ObjectId, IdError>

    # The ID as the on-disk name and the wire spell it.
    pub fn to_hex(self: ObjectId) -> String

    # Append the raw hash bytes to `out` (tree entries, index, pack).
    pub fn write_raw(self: ObjectId, out: @&Vec<u8>)

    pub fn same(self: ObjectId, other: ObjectId) -> bool
```

An object ID is the hash of the type, a space, the decimal body length, a NUL,
and the body. The hash comes from cryptosec, not from Deckard:

```ritz
# The ID git gives this body. A detected SHA-1 collision is rejected, as git does.
pub fn hash_object(kind: HashKind, obj: ObjectKind, body: [u8]) -> Result<ObjectId, ObjectError>
    var header: String = string_new()
    format_into(@&header, "{obj.name()} {body.len}")
    header.push(0)
    match kind
        Sha1 =>
            var h = Sha1.new()
            h.update(header.as_bytes())
            h.update(body)
            match h.finish()
                Ok(sum) => Ok(ObjectId.Sha1(sum))
                Err(_) => Err(ObjectError.Collision)
        Sha256 =>
            var h = Sha256.new()
            h.update(header.as_bytes())
            h.update(body)
            Ok(ObjectId.Sha256(h.finish()))
```

A decoded object borrows the bytes that were inflated for it. Nothing in
`lib/` owns an object body; the caller does:

```ritz
# One decoded object. `body` views an ObjectBuf and must not outlive it.
pub struct Object
    kind: ObjectKind
    body: [u8]

pub enum ObjectKind
    Blob
    Tree
    Commit
    Tag

impl ObjectKind
    # The word that starts an object header and a `cat-file -t` line.
    pub fn name(self: ObjectKind) -> StrView
        match self
            Blob => "blob"
            Tree => "tree"
            Commit => "commit"
            Tag => "tag"
```

Blobs are the body. Trees are repeated `<octal-mode> SP <name> NUL <raw-id>`;
`name` views the tree body, so parsing allocates only the entry vector. A mode
is octal text, read as octal:

```ritz
# One tree entry. `name` views the tree body and must not outlive it.
pub struct TreeEntry
    mode: FileMode
    name: StrView
    id: ObjectId

# The modes git writes, as the integer a tree entry's octal text names.
pub enum FileMode: u32
    Directory = 0x4000       # 040000
    Regular = 0x81A4         # 100644
    Executable = 0x81ED      # 100755
    Symlink = 0xA000         # 120000
    Submodule = 0xE000       # 160000

impl FileMode
    # The mode an entry's octal text names, or None for an unknown one.
    pub fn from_octal(text: StrView) -> Option<FileMode>
```

Commits and tags are kept as their raw headers in file order:

```ritz
# One header line, value included verbatim (continuation lines keep "\n ").
struct Header
    name: StrView
    value: StrView

pub struct CommitObject
    headers: Vec<Header>     # views the object body
    message: StrView

impl CommitObject
    pub fn tree(self: @CommitObject) -> Result<ObjectId, ObjectError>
    pub fn parents(self: @CommitObject) -> Vec<ObjectId>
    pub fn author(self: @CommitObject) -> Result<Signature, ObjectError>
    pub fn committer(self: @CommitObject) -> Result<Signature, ObjectError>
```

A tag is parsed the same way (`TagObject`), with `object`, `type` and `tag`
accessors over its headers. Keeping every header means an unknown one
(`gpgsig`, `mergetag`, `encoding`) and the exact order survive a
parse/serialise round trip, which is what byte-for-byte compatibility with
real git requires. `Signature` keeps the
timezone as its literal text (`+hhmm`) for the same reason, and parses the name,
email and epoch with bounds checks.

Tree modes are octal text read as octal (`40000`, `100644`, `100755`,
`120000`, `160000`), not decimal. Writing sorts by name with a directory
compared as `name + "/"`, which is git's order.

### The odb and pack layers

One trait is the only way a caller reads an object, whatever stores it came
from:

```ritz
# odb/store: the single object-read interface.
import ritzlib.gvec { Vec, vec_new }
import ritzlib.result { Result }
import ritzlib.span { Span }
import ritzlib.strview { StrView }

pub enum OdbError
    NotFound(ObjectId)
    Corrupt(StrView)          # the layer that found it names the step
    UnsupportedHash(HashKind)
    Io(Errno)

# Owns the decompressed bytes of one object; the Object it decodes views them.
pub struct ObjectBuf
    bytes: Vec<u8>

impl ObjectBuf
    pub fn new() -> ObjectBuf
        ObjectBuf { bytes: vec_new<u8>() }

    # The bytes, as a view that lives while this buffer does.
    # standard-exempt: raw-alloc: ObjectBuf owns the Vec and is its only view source
    pub fn view(self: @ObjectBuf) -> [u8]
        Span<u8> { ptr: self.bytes.as_ptr(), len: self.bytes.len() }

# Decode `id` into `buf`, clearing it first; the Object views `buf`.
pub trait ObjectStore
    fn read(self: @Self, id: ObjectId, buf: @&ObjectBuf) -> Result<Object, OdbError>
    fn contains(self: @Self, id: ObjectId) -> Result<bool, OdbError>
```

`LooseStore` reads `objects/xx/yyyy…`, inflates with squeeze's idiomatic
decoder into the `ObjectBuf`, and writes by inflating into a temporary file in
the same directory, `fsync`, then `rename`, so a reader never sees a half
object. `PackedStore` maps each pack with `ritzlib.file_mapping`'s `map_read` and
looks the object up in its `.idx`.

```ritz
# pack/reader: one .pack file, mapped, with its .idx.
pub struct PackFile
    file: MappedFile         # the whole pack; unmapped when dropped
    index: PackIndex
    count: i64

impl PackFile
    pub fn open(pack_path: StrView) -> Result<PackFile, PackError>
```

The pack header (`PACK`, version, count) and every object header are checked
against the mapped length and the caps in §4 before a byte is used. A plain
object is copied out of the map into the caller's `ObjectBuf`. A delta chain is
resolved to a base whose kind and size are checked, then `apply`d, with the
depth capped. The `.idx` version is 2 (or the compatible large-offset table):
`\xfftOc`, version, a 256-entry big-endian fanout, sorted IDs, CRCs, 32-bit
offsets with the high bit selecting a 64-bit offset, then the pack and index
checksums. Lookup is a binary search bounded by the fanout; the fanout must be
monotonic and its last entry equal to the count, and the count is checked
against the file size before it is trusted.

The delta codec is a pure library with no I/O and no knowledge of packs:

```ritz
# pack/delta: git's copy/insert delta, applied to a base object.
const MAX_DELTA_DEPTH: i64 = 50
const MAX_OBJECT_BYTES: i64 = 2147483647

pub enum DeltaError
    Truncated
    BaseSizeMismatch
    CopyPastBase(i64, i64)    # offset, size
    InsertPastEnd(i64)
    ResultTooBig(i64)

# `base` and `delta` are untrusted. Reads are checked before every index.
pub fn apply(base: [u8], delta: [u8]) -> Result<Vec<u8>, DeltaError>
```

`apply` reads the base and result sizes as LEB128, rejects a result over
`MAX_OBJECT_BYTES` before allocating, and checks each copy command's
`offset + size <= base.len` and each insert's length against the bytes left in
the delta. An opcode of 0 is an error. It has round-trip tests and hostile
delta tests on its own, before any pack reader uses it.

The writer emits objects, deltas, the count, a SHA-1/SHA-256 trailer, the
matching idx and its trailer; a pack it writes must pass `git verify-pack` and
`git index-pack`, which is the test, not a byte comparison with git's writer.

### Index, refs, config

| Layer | Must do |
|---|---|
| index | Read and write v2, v3 and v4; round-trip real git's entries including stage bits and the skip-worktree / intent-to-add extended flags we do not act on; preserve unknown extensions (`TREE`, `REUC`, `link`, `sdir`) verbatim. A `stat` cache keyed by (path, mtime, size, ino) lets `status` skip hashing unchanged files. |
| refs | Resolve loose refs and `packed-refs` (loose wins); `HEAD` symbolic or detached; append reflogs in git's line format; validate a name exactly as `git check-ref-format` does (no `..`, no control or `~^:?*[\\`, no leading/trailing `/`, no `//`, no `@{`, no trailing `.lock`). Writing a ref is write-temp-then-rename. |
| config | Parse `[section]`, `[section "sub"]`, `key = value`, `#`/`;` comments, quotes, escapes, line continuations and `include.path`; expand includes for lookup with `MAX_CONFIG_INCLUDE_DEPTH` and rewrite one key without losing the rest of the file. Multi-valued keys stay ordered. |

### Linked worktrees

A repository has one main worktree and any number of linked ones, laid out
as git lays them out so either tool reads what the other made. A linked
worktree's `.git` is a file, `gitdir: <path>`, naming a record
`worktrees/<id>` in the shared directory; the record's `commondir` leads
back to the shared directory and its `gitdir` back to the `.git` file.
`discover_layout` gives every command a `Layout`: the worktree, its own
directory and the shared one, which are the same directory in a main
worktree. A link is read whether it is absolute or relative to the file that
holds it. It is written absolute unless relative links are asked for
(`--relative-paths`, `worktree.useRelativePaths`); the first relative link
marks the repository `extensions.relativeWorktrees`, as git marks it, so a
git too old to read one refuses the repository instead of misreading it.

| Kept | Where | What |
|---|---|---|
| per worktree | the worktree's own directory | `HEAD` and its reflog, the index, `ORIG_HEAD`, `FETCH_HEAD`, `MERGE_*`, `CHERRY_PICK_HEAD`, `rebase-merge/`, and the refs under `refs/bisect/`, `refs/worktree/` and `refs/rewritten/` |
| shared | the shared directory | objects, config, `packed-refs`, `shallow`, `info/`, every other ref and its reflog |

`RefStore.open_shared` sends each ref name to the directory that owns it.
`gc` and `fsck` take their roots from every worktree (`lib/roots.ritz`):
each one's `HEAD`, the entries of its reflogs, its own refs and what its
index names, so an object only a linked worktree reaches is kept. Counting
every worktree's own refs is more than git does: git's `fsck` counts
`refs/bisect/` and `refs/worktree/` only for the worktree it runs in, and
reports as unreachable what another worktree's hold. Deckard keeps the
safe side for `gc` and uses the same roots for `fsck`.

A worktree has a branch **in use** when its `HEAD` is on it, or its `HEAD`
is detached while a rebase or a bisect there will return to it. One worktree
holds a branch at a time:

| Command | A branch in use elsewhere | Override |
|---|---|---|
| `checkout`, `switch` | refused, naming the worktree | `--ignore-other-worktrees` |
| `worktree add` | refused | `--force` |
| `branch -d`, `-D` | refused, in any worktree | none |
| `branch -m` | the other worktree's `HEAD` follows the new name; refused while the branch is being rebased or bisected | none |
| `fetch` | refused when a refspec would store into it, this worktree's included | `-u`, which `pull` passes |

`deckard worktree add | list | lock | unlock | move | remove | prune |
repair` write the files git writes and print what git prints, on the stream
git prints it, with git's exit codes, for the options and cases the tests
in `test/test_worktree_*.ritz` and `test/test_linked_*.ritz` run side by
side against git. The usage text is Deckard's own, and what is not done or
knowingly differs is listed below.
`worktree add` is three steps, each a module: what the worktree starts
from (`src/worktree_start.ritz`, by the options in
`src/start_options.ritz`), the branch it may make on the way, and the
record, links and files (`src/worktree_add.ritz`). The branch is made as
`branch`, `checkout -b` and `switch -c` make one, by the same code:
`src/branch_create.ritz` plans and creates it, `src/branch_track.ritz`
gives it its upstream, and `src/branch_fault.ritz` words each refusal with
git's hint. What a start refuses is `src/start_error.ritz`. `worktree list`
is `src/worktree_list.ritz`, `move` and `remove`
`src/worktree_move.ritz`, `repair` `src/worktree_repair.ritz`; what a
`<worktree>` argument names and how the two links are written is
`src/worktree_target.ritz`. The verbs are parsed in
`src/cmd_worktree.ritz`. A boolean or an `advice.*` setting is read through
`src/setting.ritz`: a malformed `worktree.guessRemote` or
`worktree.useRelativePaths` stops every `worktree` subcommand, as it stops
git's.

| Step | What git's rules decide |
|---|---|
| start | a new branch named for the path, an existing branch, a new branch following the one remote that has the name (`--guess-remote`, `worktree.guessRemote`, `checkout.defaultRemote`), a detached commit, or an unborn branch (`--orphan`, and inferred in a repository with nothing to start from) |
| branch | `-b` refuses a name that exists and `-B` resets it, unless a worktree has it; the upstream follows `--track` / `--no-track`, else `branch.autoSetupMerge` (`true`, `always`, `inherit`, `simple`) and `branch.autoSetupRebase` |
| files | the record under git's id for the path's last component, numbered when taken; `HEAD`, the links, the index and the checkout; `--lock` keeps the lock the step holds while it works |

Not done, and refused or left out rather than half done:

| Area | What is missing |
|---|---|
| config | per-worktree config (`extensions.worktreeConfig`, `config.worktree`); `core.abbrev` (ids are always seven digits); `core.logAllRefUpdates` (reflogs are always written) |
| repositories | a bare repository's own worktrees; `init` inside a linked worktree, which git lets reinitialize |
| names | a commit-ish in the forms `<rev>^{<type>}`, `<ref>@{<n>}` and `:/<text>` (`@`, `-`, `@{-N}`, `~` and `^` are read); the ref names `main-worktree/<ref>` and `worktrees/<id>/<ref>` |
| options | a unique prefix of a long option (`--det`), `--end-of-options`, and `-h` anywhere but first after the subcommand, which is refused as an unknown switch where git prints its usage on stdout |
| hooks | `post-checkout` is not run after `worktree add` |
| dates | the whole of git's date grammar for `--expire` (`lib/expiry.ritz` takes `now`, `never`, epoch seconds of nine digits or more, RFC 3339 and `<n>.<unit>.ago` up to weeks) |

Where Deckard follows git 2.56 rather than the 2.53.0 oracle. CI's test
job runs git 2.56.1, the builder and the train gate 2.53.0, and the two
answer these cases differently; deckard gives 2.56's answer,
the newer behaviour users get, so the same tests hold on every host. Each
test states 2.56's text (`test/support/git_2_56.ritz`) and compares with
the live git only where it is 2.56 or later (`test/support/git_version.ritz`).
Everywhere else the oracle stays 2.53.0.

| Case | git 2.53 | git 2.56, and Deckard |
|---|---|---|
| HEAD names a branch with no commit while other branches exist | warns, then names the HEAD file and what it holds | warns, then prints an empty line |
| a new branch named for a branch several remotes have, none of them `checkout.defaultRemote` (`add <path> <name>`, or a path's name with `--guess-remote`) | `fatal: invalid reference: <name>` | a hint at `-b <name> <path> <remote>/<name>` (unless quiet or `advice.checkoutAmbiguousRemoteBranchName` is false), then `fatal: '<name>' matched multiple (<n>) remote tracking branches` |
| `add -b <new> <path> <name>` where only a remote has `<name>` | makes the branch `<name>` from the remote's, ignoring `-b` | guesses no remote with a branch option: `fatal: invalid reference: <name>`, and nothing is made |
| a `.git` file naming no git directory, in any command | `not a git repository: <the path it names>` | `gitfile does not point to a valid repository: <the .git file>` |
| `branch -d`/`-D` of a branch a bisect in another worktree started from | `cannot delete branch '<b>' used by worktree at '<path>'` | the same, then ` for bisect`; a bisect is looked for before a checkout |
| `worktree repair` and a `.git` file in the other style | reads the file as a real path, so every file looks absolute: `--relative-paths` relinks even relative ones, and a repair to absolute relinks none | compares the file's own text with the style asked for, both ways: only a file in the other style is relinked, and a plain `repair` makes a relative link absolute |

Where Deckard knowingly differs from git 2.53:

| Case | git | Deckard |
|---|---|---|
| a name that is both a tag and a branch | warns `refname '<x>' is ambiguous.` once each time it resolves the name | warns as git does and takes what git takes in `checkout`, `switch`, `branch` and `worktree add -b` / `--detach`; `worktree add <path> <x>` warns once fewer, `worktree add ../<x>`, where only the path names it, does not warn, and a `-` or `@{-N}` that stands for such a name is warned of by the name, where git's warning repeats `@{-N}` |
| `worktree add ../@` | fails with `could not find created worktree '@'` and leaves an empty record | adds the worktree under the id `@` |
| a refused `worktree add --orphan` | leaves an empty `worktrees/` directory | leaves nothing |
| `worktree add ../p/`, the path ending in a slash | names the branch `p/` and refuses it as no branch name | names the branch `p` |
| `worktree add -b -dash`, or a path whose last part begins with `-` | prints `git branch`'s usage, the name having been passed to it as an option | refuses the name as no branch name |
| `worktree add --detach ../q/..`, a path that resolves to a directory with files in it | makes the directory a worktree | refuses it as existing |
| `worktree list` with `core.quotePath` false and a path with wide or combining characters | pads the path column by display width | pads it by code points |
| `worktree remove` or `move` of a worktree whose `HEAD` holds neither an id nor a ref | refuses both: `validation failed, cannot remove working tree: '<path>/.git' is not a .git file, error code 7` | `remove` fails as well, saying that the status of the worktree could not be read; `move` moves it |
| a malformed `branch.autoSetupMerge`, `branch.autoSetupRebase` or `advice.*` value | dies in every `worktree` subcommand | `worktree add` stops at the two `branch.*` keys and the other subcommands do not read them; a malformed `advice.*` value is read as unset, so the hint is printed |
| `worktree add` into an existing empty directory that cannot be written | `could not open '<path>/.git' for writing: Permission denied`, and an empty `worktrees/` is left | `could not link the new worktree: Permission denied`, and nothing is left |
| a record whose `locked` is a directory | dies, `failed to read '<record>/locked': Is a directory` | lists the worktree as locked |
| a record whose `commondir` is empty | dies in `worktree list`, `failed to read <record>/commondir` | lists the worktree; a command run inside it fails with `not a git repository` |
| a record whose `commondir` names nothing | lists the worktree at the null id | lists it at its branch's commit, read from the repository listing it |
| a record whose `HEAD` is a symbolic link to a ref file | reads through the link | lists the worktree as `(error)` |
| `fsck` and another worktree's `refs/bisect/`, `refs/worktree/` | not roots: what only they reach is reported unreachable | roots, as they are for `gc` |


### Protocol

`lib/proto` is sans-IO. It is fed reply bytes and asked for request bytes; a
transport performs the round trip: `lib/transport/http.ritz` for smart HTTP,
`lib/transport/ssh.ritz` for SSH, `lib/transport/daemon.ritz` for git://. This is
the same shape as `projects/ssh`'s layers.

```ritz
# proto/pktline: git's 4-hex-digit length framing.
const MAX_PKT_LEN: i64 = 65520

pub enum PktError
    Truncated
    TooLong(i64)
    BadHex

pub enum Packet
    Flush
    Delim
    ResponseEnd
    Data([u8])               # views the reader's buffer
    NeedMore

pub struct PktReader
    buf: Vec<u8>
    at: i64

impl PktReader
    pub fn feed(self: @&PktReader, bytes: [u8])
    pub fn next(self: @&PktReader) -> Result<Packet, PktError>
```

`NeedMore` is normal and not an error; a length above `MAX_PKT_LEN` or a
missing frame is. `v2.ritz` speaks protocol v2: the capability
advertisement, the request header every command shares, and `ls-refs`.
`fetch.ritz` holds the `fetch` command (`want`/`have`/`done`, `thin-pack`,
`ofs-delta`, `include-tag`, and for shallow history `shallow`, `deepen`,
`deepen-since` and the answer's `shallow-info`): a `Negotiation` that
writes each round's request as git's fetch-pack does, and a `FetchReader`
for the answer. A shallow repository's boundary is `.git/shallow`
(`lib/shallow.ritz`, git's format); the `ObjectDb` reads it, and every
history walk (log, fsck, merge-base, a push's object walk, the haves a fetch
offers) takes a boundary commit as a root through
`ObjectStore.is_shallow`. `push.ritz`
holds `push` (`update`/`delete`, `report-status-v2`) over receive-pack's
protocol v0. Each reader takes one
decoded packet at a time and caps every count the server controls. The
side-band demultiplexer routes channel 1 to pack data, 2 to progress and 3 to
a fatal error. The tests replay real git-upload-pack sessions captured under
`test/fixtures/proto/`. The HTTP driver (`lib/transport/http.ritz`, over the
`http` package's client that grab is built on) and the SSH driver
(`git-upload-pack` over `projects/ssh`) only move bytes. The HTTP driver
streams each response body into a `PktReader` and hands a fetch's pack frames
to a `PackSink`; its tests run against `git http-backend` on 127.0.0.1. It
speaks http or https to an IP literal or a host name: the caller's
`Connector` (`dial.ritz`) resolves the name and opens the connection, TLS
included, so `connect.ritz` is Linux's (Happy Eyeballs over ritzlib sockets,
`dns.system`, `http.tls`) and Harland can bring its own. The SSH driver
takes `ssh://[user@]host[:port]/path` and git's scp-like `[user@]host:path`
(`ssh_url.ritz`), and runs `git-upload-pack '<path>'` (with
`GIT_PROTOCOL=version=2`) or `git-receive-pack '<path>'` on one session
channel each, kept open for the remote's life (`ssh.linux.exec`: ssh_config,
known_hosts, the agent and key files, as `ssh` reaches a host). Requests
are the bytes the HTTP driver posts; answers go through the same readers
(`answer.ritz`). GIT_SSH_COMMAND or `core.sshCommand` is read with ssh's own
grammar (`-i`, `-p`, `-o`, `-F`, `-l`). When ssh fails to start the
command it says why on stderr and the command ends as git's does, with
"Could not read from remote repository"; when the channel fails later, the
fatal message is ssh's reason, which the connection keeps (`ssh_exec.ritz`,
shared by Linux's `ssh.linux.exec` and Harland's `ssh.harland.exec`) and
the `Connector`'s `failure` hands the pipe. Its tests are twins against git through a throwaway sshd on
127.0.0.1 (`test/support/sshd.ritz`). The git daemon driver takes
`git://host[:port]/path` (`daemon_url.ritz`: port 9418 by default, the path
percent-decoded and `/~user` home-relative as git reads it, control bytes
and strange hosts refused) and opens one TCP connection per service through
the same `Connector` dial as http, so Linux and Harland both carry it. Each
opens with the request pkt-line `git-upload-pack /path\0host=<host>\0`
(`\0version=2\0` after it for upload-pack); from there the service is the
ssh driver's, on the shared `pipe.ritz`. A daemon's `ERR` refusal ends the
command as git's does, `fatal: remote error: <why>`, exit 128. Its tests
are twins against git through a throwaway `git daemon` on 127.0.0.1
(`test/support/daemon.ritz`, `test/test_daemon_cmd.ritz`): clone, fetch, a
glob refspec, a push round trip, a refused non-fast-forward and a refused
repository, `git fsck --strict` on each result.

### Commands

`src/cli.ritz` parses argv and dispatches; one file per command group. The
first milestones need `init`, `add`, `rm`, `status`, `commit`,
`checkout`/`switch`, `branch`, `tag`, `log`, `diff`/`show`, `hash-object`,
`cat-file`, `fsck`, `gc`, `merge-base`, `rev-list`, `merge`, `rebase`,
`cherry-pick`, `remote`, `clone`, `fetch`, `pull`, `push`, `ls-remote`,
`worktree`. The network commands run through the function each platform's entry gives
`run_cli`: `src/main.ritz` runs them
over Linux's connections (`lib/transport/connect.ritz`), and
`src/main_harland.ritz` over Harland's (`lib/transport/harland_connect.ritz`:
libnet's TCP through netd, resolvd's DNS, TLS over the stream, and ssh
remotes through `ssh.harland.exec`, which has no agent). `clone`, `fetch` and `pull` share one engine
(`src/remote_fetch.ritz`): no ref moves until the pack is verified and
installed, then each moves only by fast-forward unless its refspec forces it.
A fetch that deepens (`clone --depth`/`--shallow-since`, `fetch --depth`,
`--unshallow`) wants every fetched tip, present or not, and writes the
boundary the server answers before any ref moves; `--depth` implies
`--single-branch`, whose refspec names only the branch it took, as git's.

A room host checks the monorepo out once per host and once more per room
(`projects/indium/docs/ROOM_HOST.md` §7). `clone --bare` makes the mirror:
the directory is the git directory, every branch is fetched under its own
name, and a fetch of `+refs/heads/*:refs/heads/*` refreshes it.
`clone --shared --no-checkout` makes a room: no object is copied,
`objects/info/alternates` names the mirror's objects directory, the refs are
written as a clone's fetch maps them (`src/clone_head.ritz` points HEAD),
and `switch -c` with no index yet writes every file, git's first checkout.
`lib/odb/alternates.ritz` reads the alternates, relative or absolute, to
git's nesting depth; `ObjectDb` searches them last for every read, prefix and
count, `fsck` checks their objects too, and new objects are written only in
the room's own store, so a room needs only read on the mirror. A shared
clone's source may be a main or linked worktree or a bare repository
(`repository_at`): the alternate names its shared directory's objects.

A bare repository is found by the one discovery every command uses
(`discover_layout`): a directory with no `.git` that is a git directory
itself gives a `Layout` whose worktree, own directory and shared directory
are that directory, marked bare. What bare support covers, and what it does
not:

| Covered | Not covered |
|---|---|
| `clone --bare`, and `fetch` into the bare repository, which logs a move only of a ref that already has a reflog (core.logAllRefUpdates' default for a bare repository) | `init --bare`; `clone --mirror` (all refs, `remote.origin.mirror`) |
| the read commands (`log`, `show`, `cat-file`, `merge-base`, `rev-parse`-style names, `fsck`, `gc`) and `ls-remote`, `push` from it | a bare repository's linked worktrees (`worktree add` from one), listed under "Linked worktrees" |
| `core.bare` read first, the discovery's answer when it is unset | `GIT_DIR` and `--git-dir`, which name a git directory without discovery |
| `add`, `status`, `commit`, `checkout`, `switch`, `rm`, `merge`, `cherry-pick`, `rebase`, `pull` refuse with git's `this operation must be run in a work tree` | other commands that write the worktree are not checked one by one |

## 2. Ownership and memory

- **An object borrows its buffer.** `ObjectBuf` owns the decompressed bytes;
  `Object`, tree entry names and commit headers are `StrView`/`[u8]` views into
  it. The field comment says the buffer must outlive the value. A command reads
  one object at a time through one reused `ObjectBuf` (`clear`, decode, use) so
  a `log` walk allocates one buffer, not one per commit. A bulk walk that needs
  several live at once uses an arena, not leaked buffers.
- **Pack bytes are mapped, not read.** `PackFile` owns an `mmap` `Span` and
  unmaps in `Drop`; its bytes are copied into the caller's `ObjectBuf` only
  when an object is decoded. A platform without `mmap` uses bounded `pread`
  into a fixed buffer, with the same length checks. Pages read are given
  back every 16 MiB (`ReadWindow`, `MappedFile.release`), so a pack read at
  random does not stay resident whole.
- **A fetched pack is spooled, not held.** Past 1 MiB a received pack goes
  to a `tmp_pack_<n>` file in `objects/pack` as it arrives, checksummed on
  the way, and is verified from a mapping of it; the spool is renamed into
  place once verified and removed by its `Drop` otherwise.
- **No raw pointers outside the owning type.** `Span` construction from a
  `Vec` happens once, in `ObjectBuf::view`, and the `mmap`/`munmap` pair lives
  in `ritzlib.mapping`'s `MappedMemory`. Every other signature takes `[u8]`, `StrView`,
  `@T`, `@&T` or returns a value.
- **One owner frees.** `PackFile`, `Repo` and `Checkout` implement `Drop` for
  what they map or open. A temporary file is released by a `defer` on the line
  after it is created.
- **Values are handles.** Tree entries and index entries are values in a
  `Vec`; nothing points between them.

## 3. Errors and exit codes

Every layer has one error enum naming each failure its caller can act on, and
every fallible function returns `Result<T, E>`; absence is `Option<T>`.
Nothing returns `-1`, `null` or an `i32` status, and a library never exits or
prints. Each enum has `describe() -> String`, so an error is rendered one way.

`src/main.ritz` is the only place that decides to exit. It maps a layer error
into git's message and status where a script may depend on them:

| Situation | stderr | Exit |
|---|---|---|
| success | — | 0 |
| `diff --exit-code` with differences; a merge left conflicts | the diff / conflict report | 1 |
| usage error | `usage: …` | 129 |
| bad object name, corrupt repository, unsafe path, transport failure | `fatal: …` | 128 |

`cat-file` on a missing object prints `fatal: Not a valid object name <x>` and
exits 128; `diff --exit-code` exits 1 only when the trees differ; a refused
unsafe tree entry is `fatal:` and 128. These strings and the codes are part of
the differential tests in §5.

```ritz
# src/main: the one exit point.
const EXIT_DIFF: i32 = 1
const EXIT_FATAL: i32 = 128
const EXIT_USAGE: i32 = 129

pub fn main(args: Span<StrView>) -> i32
    match dispatch(args)
        Ok(code) => code
        Err(e) =>
            eprint("fatal: {e.describe().as_view()}\n")
            EXIT_FATAL
```

## 4. Safety: untrusted repositories and wires

The rule for every length, offset, count and depth from a file, a pack or a
socket: **check it against what remains and against a named cap before
indexing, allocating or recursing**. Compute in `i64` from already ranged
values, reject `< 0` as well as too large, convert wire bytes to enums through
`from` and handle the `None`, and parse the whole input (trailing bytes are an
error unless the format allows them). Fail closed.

Named caps:

| Constant | Value | Why |
|---|---|---|
| `MAX_OBJECT_BYTES` | 2147483647 | the most Deckard inflates or resolves for one object; a larger declared size is an error, not an allocation |
| `MAX_PACK_OBJECTS` | 2^28 | the header count is a memory request |
| `MAX_DELTA_DEPTH` | 50 | git's repack depth; a deeper chain is an error, not a loop |
| `DELTA_CACHE_BYTES` | 96 MiB | bound on resolved bases kept while reading a pack, git's `core.deltaBaseCacheLimit`; when full the oldest go and the newest half stays |
| `MAX_PKT_LEN` | 65520 | pkt-line's hard maximum, header included |
| `MAX_REF_NAME` | 1024 | a ref name from a wire or a file |
| `MAX_CONFIG_INCLUDE_DEPTH` | 10 | matches git's include limit |
| `MAX_SYMREF_DEPTH` | 5 | symbolic-ref resolution |
| `MAX_PATH_BYTES` | 4096 | a tree path before it reaches the filesystem |
| `MAX_GIT_FILE` | 1 MiB | a `.git` file that names a linked worktree's directory; git's own limit |
| `MAX_TREE_DEPTH` | 4096 | recursive tree walk depth |
| `MAX_DEPTH` | 2147483647 | the deepest `--depth` a fetch may ask for: upload-pack's infinite depth, which `--unshallow` sends |
| `MAX_SHALLOW_LINES` | 262144 | shallow and unshallow lines in one shallow-info section; each is a boundary commit the client must record |
| `MAX_REFS` | 1048576 | refs in an ls-refs answer or a receive-pack advertisement; every step a fetch takes per ref is a look-up, not a scan, so this many costs time in proportion |
| `MAX_CAPABILITIES` | 256 | capability lines or words a server advertises |
| `MAX_ACKS` | 65536 | ACK lines in one acknowledgments section |
| `MAX_REASON_LEN` | 1024 | an `unpack` or `ng` reason in a push report |
| `MAX_REPORT_OPTIONS` | 4 | report-status-v2 option lines after one ref |
| `MAX_RECEIVED_PACK_BYTES` | 4 GiB | the pack a fetch buffers before it is checked; refused as it arrives, past the limit |
| `MAX_HELPER_ANSWER` | 65536 | the bytes a credential helper's answer may hold (`lib/transport/credential.ritz`); a few `key=value` lines are an answer, more is refused and the helper killed |

### Path safety

Checkout turns untrusted tree entries into filesystem writes, so it is two
steps. `lib/checkout.ritz` first reads the whole tree and refuses it, with
nothing written, unless every name passes `lib/pathsafe.ritz` under
`PathPolicy.git_default()` (git's `core.protectNTFS` default: the NTFS and
HFS+ spellings of `.git` are refused on every host) and each directory lists
a name once and in git's order; `lib/checkout_plan.ritz` then plans git's
two-way checkout and refuses a move that would lose a local change or an
untracked file, or write through a non-directory. It then writes only through ritzlib P2 #5199
(`ConfinedRoot`), which opens each component with `O_NOFOLLOW` under the
worktree, so a symlink planted or raced in cannot redirect a write. The
real-git CVE classes, each with its test (`test/test_checkout_cmd.ritz` for
the command, `test/test_pathsafe.ritz` for the rule):

| Attack | Rule | Test |
|---|---|---|
| `..` or an absolute path in a tree or submodule name (CVE-2018-11235, CVE-2019-1349) | reject the component before joining; never resolve lexically past the root | `test_checkout_refuses_dot_dot`, `test_pathsafe_refuses_absolute` |
| `.git` in any case, Unicode form or NTFS 8.3 short name (CVE-2014-9390, CVE-2019-1353, CVE-2021-21300) | compared case-insensitively, after Unicode NFKC, and against `git~1`, a trailing `.`/` ` and a `:` stream | `test_checkout_refuses_dot_git_in_another_case`, `test_checkout_refuses_fullwidth_dot_git`, `test_checkout_refuses_ntfs_short_name` |
| `.git` spelt with a code point HFS+ ignores, such as U+200C (CVE-2014-9390) | the ignorable code points are dropped before the comparison | `test_checkout_refuses_hfs_ignorable_dot_git`, `test_pathsafe_refuses_hfs_ignorable_git` |
| `.gitmodules`, in any of those spellings, as a symlink (CVE-2018-11235 hardening) | refused for a symlink entry: git reads the file from the worktree | `test_checkout_refuses_symlinked_gitmodules`, `test_pathsafe_refuses_symlinked_gitmodules` |
| a symlink that points out of the worktree, then a write through it (CVE-2021-21300, CVE-2022-39253) | a name listed twice is refused; a non-directory where a parent goes is refused; every write walks with `O_NOFOLLOW` | `test_checkout_refuses_symlink_then_write_through`, `test_checkout_refuses_write_through_a_planted_symlink` |
| two entries that collide only by case | reject when `core.ignorecase` is set | `test_checkout_rejects_case_collision` |
| a repository whose `.git` belongs to another user (CVE-2022-24765) | before any repository config is read, discovery (`lib/ownership.ritz`) checks the owner of the worktree, its `.git` file or directory, the git directory a gitfile names and the shared directory `commondir` names; one not the current user's (root's to root, SUDO_UID's to root under sudo) is refused in git's words, status 128, unless `safe.directory` in the system or global config names it (`*`, `/*` below a path, `.`, `~`, and the empty value's reset as git 2.53 reads them). The repository's own config is never asked; `GIT_TEST_ASSUME_DIFFERENT_OWNER` tests it as git's suite does | `test_open_rejects_foreign_owner`, `test_open_rejects_foreign_owner_through_a_gitfile`, `test_open_rejects_a_commondir_another_user_owns`, `test_a_repository_config_cannot_mark_itself_safe`, `test_a_foreign_repository_config_never_runs_its_commands` |
| a URL, host or ref from a server carrying control bytes (CVE-2020-11008, CVE-2024-52006) | reject control bytes; a credential is read from a helper, never echoed, and a secret is never in an error; a helper value holding a control byte is refused by its key | `test_url_rejects_control_bytes`, `test_http_credential_is_sent_and_never_described`, `test_credential_helpers_refuse_a_control_byte_and_never_name_it` |
| an inflate or delta "bomb" | every declared size checked against its cap before allocating | `test_object_size_cap`, `test_pack_length_caps` |
| an unknown repository format version or extension | refuse the repository rather than guess | `test_open_rejects_unknown_extension` |

Credentials (an HTTPS token, an SSH passphrase) are held only for the round
trip and wiped with `secure_zero` on the way out; a failure names the step, not
the secret.

An HTTPS credential follows git's credential protocol (gitcredentials(7)).
`http.extraHeader`'s Authorization goes on every request; nothing else does
until the server answers 401. Then the URL's own `user:password`
(percent-decoded) is the credential when it names both; else the helpers
`credential.helper` and the `credential.<url>.helper` entries matching the
remote (git's urlmatch: scheme, host with `*` labels, port, path prefix,
user) list, in config order with an empty value clearing the list, are
asked `get` until one answers a username and password, or an authtype and
credential. The request names `protocol`, `host` (with `:port` when the
URL gives one), the URL's username (else `credential.username`) and the
path only under `credential.useHttpPath`. The request is sent once more; a
200 sends `store` to every helper, a second 401 sends `erase` and fails with
git's `Authentication failed for '<url>/'`, exit 128. With nothing to ask, a
401 fails as git does without a terminal: `could not read Username for
'<site>': terminal prompts disabled`. `store [--file <path>]` is built in,
with git-credential-store(1)'s file (`~/.git-credentials`, mode 0600), line
format and match rules, so it works where there is no git (Harland). Any
other helper runs in the platform's shell (`/bin/sh` on Linux, `/bin/rzsh`
on Harland, which ships no `/bin/sh`) through `ritzlib.command`: `!cmd` as
`cmd`, an absolute path as is, any other name as `git credential-<name>`.
A public remote never starts a helper.

### Wire and remote safety

The server, and the URL that names it, are untrusted too. The HTTP driver
follows no redirect: any status but 200 is an error, so a credential never
travels to a host the user did not name. The attacks, each with its test
(`test/test_sec_<module>.ritz`):

| Attack | Rule | Test |
|---|---|---|
| a server's `ERR`, side-band 3, `ng` or `unpack` text carrying terminal escapes (CVE-2024-52005's class) | `server_text` masks each control byte but TAB and LF as `?`, as git's vreportf, where the reader keeps the text; progress (band 2) is never shown | `test_refuse_err_line_refuses_control_bytes_in_the_message`, `test_fetch_reader_refuses_control_bytes_in_a_fatal_band`, `test_report_reader_refuses_control_bytes_in_an_ng_reason` |
| an ssh URL whose login or path reads as an option: `-oProxyCommand=..@host:r`, `host:--upload-pack=..` (CVE-2017-1000117) | a login or an scp-like path starting with `-` is refused: git's "strange hostname" and "strange pathname" | `test_parse_ssh_url_refuses_a_user_that_reads_as_an_option`, `test_parse_ssh_url_refuses_a_path_that_reads_as_an_option` |
| a HEAD line that claims a commit its branch's own line does not hold | a clone checks out only a commit a fetched ref holds | `test_clone_checkout_refuses_a_head_id_its_branch_does_not_hold`, `test_clone_checkout_refuses_a_detached_head_nothing_fetched` |
| a delta chain listed tip first, so each base comes from the cache and a chain of n costs n passes over the pack | each entry's depth is its base's plus one, refused past `MAX_DELTA_DEPTH`, so the passes are bounded by the cap | `test_receive_pack_refuses_a_reversed_chain_past_the_depth_cap`, `test_receive_pack_refuses_a_long_reversed_chain_in_bounded_time` |
| `MAX_REFS` refs, each checked against every earlier one | destinations, wants and followed tags are hash sets | `test_map_refs_survives_the_most_branches_a_server_lists` |
| a password in a remote URL that does not parse | the error names the part of the URL, never its text | `test_http_remote_refuses_a_bad_url_without_quoting_its_password` |

## 5. Compatibility bar

Real git is the oracle. The differential harness lives in
`test/differential/`, runs in a temporary directory, and puts the real git
binary and Deckard on the same inputs.

- **Version.** The oracle is git **2.53.0**, the version on the developer hosts
  and the builder at the time of writing; six cases follow 2.56, which CI
  runs ("Linked worktrees"). The harness records `git --version`
  and fails on drift until the corpus and the pin move together. Deckard reads
  and writes repositories and speaks a wire that git **2.34 and later**
  produces (protocol v2 on by default, SHA-256 interoperable); a repository we
  write uses `repositoryformatversion` 0 (SHA-1) or 1 (SHA-256) with
  `extensions.objectFormat`.
- **Byte-identical** where git's own bytes are the contract: object IDs
  (`hash-object`), object bodies (`cat-file -p`), tree/commit/tag serialisation,
  the index bytes we write (real git must read ours, including stages and
  extended flags), reflog lines, and `diff`/`--no-index` unified output.
- **Accepted, not identical**, where the format allows freedom: a pack we write
  passes `git verify-pack` and `git index-pack`; it need not match git's bytes.
- **Both directions**: git reads a repository Deckard wrote (`git fsck
  --strict`, `git log`, `git status`), and Deckard reads a repository git
  wrote, including a fully packed monorepo clone.

| Oracle | Checks |
|---|---|
| `git hash-object` / `git cat-file` | object IDs and bodies |
| `git fsck --strict` | our repositories are connected and well-formed |
| `git verify-pack -v` / `git index-pack` | our packs and their deltas |
| `git status` / `git diff --no-index` | index and diff round trips |
| `git check-ignore`, `git check-ref-format` | ignore rules and ref names |
| `git merge-base --all` | merge-base, including criss-cross |
| `git worktree` and every command run inside a linked worktree | the records, link files, reflogs and output of each `worktree` subcommand, side by side on twin repositories |

The corpus is this monorepo's own objects (about 57,700 objects, 45 MiB packed
when this was written), a synthetic SHA-256 repository, generated histories
for merge-base, and deliberately corrupted or hostile repositories (truncated
packs, oversized lengths, `..` and `.git` entries) for `fsck` and checkout.
Tests are hermetic; a remote is a local `git http-backend`, a throwaway
sshd or a throwaway `git daemon`, never a public server.

## 6. Performance targets

Measured against the pinned git on this monorepo, optimised build, warm page
cache, median of five runs, with the command, the corpus and the host recorded
beside the number:

| Operation | Ceiling vs git |
|---|---|
| `status` on this monorepo | 2x |
| `add -A` then `commit` on ~10,000 files | 2x |
| `checkout` a clean tree | 2x |
| `log -n 1000` | 2x |
| `cat-file --batch-all-objects` over the pack | 2x |
| `clone` of a local packed repository | 2x |

Measured, a clone of this monorepo from its Gitea over HTTPS (one 99 MB
pack, ~92,000 objects; release build, skronk-3, 2026-12-17, one run each):

| Command | deckard | git 2.53 |
|---|---|---|
| `clone` | 43.0 s, 179 MB peak RSS | 26.4 s, 133 MB |
| `fsck` on the result | 18.2 s, 314 MB | |
| no-op `fetch` | 2.9 s, 118 MB | |

Measured, `tools/monorepo_clone_check.sh` (a localhost `git http-backend`
mirror of the monorepo, 12,810 files; release build, skronk-2, 2026-12-18,
one run, warm page cache):

| Command | deckard | git 2.53 |
|---|---|---|
| `clone` over HTTP from 127.0.0.1 | 23.1 s, 179 MB peak RSS | 4.4 s, 125 MB |

With the network out of the way the clone is 5x git's time, past the 2x
ceiling for a local clone; the memory is within it.

Measured on the Harland guest, `projects/harland/tools/test_deckard_monorepo_boot.sh`
(the monorepo at 6a13f283f, 95 MiB of objects, served by `git http-backend`
over verified HTTPS; debug OS image under ritz1, `-m 2G`, KVM on huburght,
`/home` a Goliath pool on a 4G disk, 2026-12-26, one run). Memory is the
kernel's own count: `/sys/mem/total_pages` less `/sys/mem/low_water`, the
fewest pages free at once since boot, read after each step; 180 MiB were in
use before the mirror clone.

| Command | wall | in use at peak |
|---|---|---|
| `deckard clone --bare https://.../rz.git /home/mirror.git` | 78.5 s | 850 MiB (+670 MiB) |
| `deckard clone --shared --no-checkout` + `switch -c room <base>` | 62.0 s | 850 MiB |
| `deckard -C /home/room fsck` (the mirror's objects included) | 66.3 s | |
| `deckard -C /home/room status --short` | 22.9 s | |

On 2026-12-19 (skronk-3, a plain `deckard clone` into `/home/rz`) the clone
took 455.7 s, its fsck 278.4 s. The room's checkout matches git's clone of
the same commit path for path: bytes,
type, mode and symlink target, against git under umask 0 (Harland has no
umask, so a file gets exactly the mode git's tree gives it).

Measured on the guest from the live Gitea, once, by hand: `deckard clone
https://git.fucken.ninja/ritz-lang/rz.git /home/rz` (main at 02610bcdd, a
111.55 MiB pack, 13,894 files; the name resolved by the guest's resolver
through QEMU's, TLS verified against the host's public CA bundle; debug OS
image under ritz1, `-m 2G`, KVM on bangerang, 2026-12-26). The clone took
129.4 s with 898 MiB in use at the peak (178 MiB before it), `fsck` 71.2 s,
`status --short` 16.9 s. Its checkout matched Linux git's clone of the same
URL path for path, by the same checks. The TCP leg crossed the LAN: from
bangerang, Gitea's public address has no NAT hairpin.

Before the pack was spooled (DM5i) the clone peaked at 387 MB: the pack
held in a growing `Vec`, copied again to install it, every pack page left
resident, and a second delta-cache buffer during eviction.

The design choices that earn them: memory-mapped packs with an idx binary
search, the bounded delta cache, one reused `ObjectBuf`, zero-copy tree and
commit parsing, and the index stat cache so `status` hashes only files whose
size, mtime or inode changed. A claim without a measurement is not a reason to
make a function harder to read.

## 7. Milestones

The epic is #5181. Each milestone's first cards are listed; cards without an
id are the first work the milestone files when it starts.

| Milestone | Card | First cards |
|---|---|---|
| DM1 objects | #5188 | X0 skeleton #5194; K0 this design #5195; K1 SHA-1 #5184; squash decode G3 #5174 and encode Z-enc #5201; K2 ObjectId, codecs and loose store #5202 |
| DM2 packs | #5189 | K3 delta codec #5203; then idx v2 read, pack read (OFS/REF deltas, cache), pack writing, `gc`, `fsck` |
| DM3 working tree | #5190 | P2 confined paths #5199 and D1 line diff #5198; then index, refs, config, `add`/`status`/`commit`/`checkout`/`branch`/`tag`/`log`/`diff`, path-safety tests |
| DM4 merging | #5191 | merge-base (incl. criss-cross); tree-level 3-way merge; line-level merge with diff3 conflict markers and index stages 1/2/3; `rebase` and `cherry-pick` |
| DM5 remotes | #5192 | Shipped: pkt-line and protocol v2 (ls-refs, fetch negotiation, side-band-64k) as a sans-IO library; three transports, smart HTTP(S) on grab's client, SSH (`git-upload-pack`/`git-receive-pack` over projects/ssh, host keys checked against known_hosts) and `git://` (git daemon); `remote`/`clone`/`fetch`/`pull`/`push`; a fetched pack spooled to a file and verified (index-pack's checks) before any ref moves; git's credential protocol (ask on 401, store/erase, the helper list, URL-scoped helpers, nothing logged); every length on the wire capped (§4). The live Gitea SSH-clone and push checks were waived for their hermetic twins (a throwaway sshd, `git http-backend`, `git daemon`) |
| DM6 Harland | #5193 | Shipped: Deckard in Harland's `/bin`; `clone`, `fetch` and `push` from the guest over HTTP(S) and SSH through the same sans-IO core, on netd's TCP; the remote dialled by host name (resolvd) and TLS verified against that name; HTTPS credentials from the URL, the built-in store or a helper; SSH host keys checked against known_hosts; symlinks in a checkout; shallow clone (`--depth`, `--shallow-since`, `--single-branch`) for a small guest; the whole monorepo cloned into the persistent `/home`, matching git's checkout path for path (§6). Acceptance is hermetic: a slice of the clone boots on every train (`session_suite.sh net`, tests `deckard` and `deckard-ssh`), the whole monorepo after every merge (`test_deckard_monorepo_boot.sh`). One clone from the live Gitea on the guest, by hand, matched a Linux clone (§6) |

DM1's "done" is `hash-object`/`cat-file` matching real git and `git fsck`
accepting a repository we wrote. DM2's is `git verify-pack` and `index-pack`
accepting our packs and `fsck` agreeing on good and corrupt ones. DM3's is
day-to-day interchangeable use on a local repo, including path safety. DM4's
is the same merges producing the same trees or conflict set as git, and
conflicted index stages git understands. DM5's is `clone` of this monorepo
whose checkout matches git's byte for byte, over HTTPS and SSH; after every
merge, `tools/monorepo_clone_check.sh` clones a localhost mirror of the commit
with both and fails on any difference. DM6's is that clone on the guest, which
`projects/harland/tools/test_deckard_monorepo_boot.sh` checks the same way.

## 8. Out of scope

The server side (`upload-pack`/`receive-pack`), the reftable backend (the
files backend is the contract), submodule recursion (a gitlink is checked out
as an empty directory and `.gitmodules` is not followed), interactive rebase,
GPG signing and verification (a `gpgsig` header is preserved, not checked),
sparse checkout and partial/promisor clone (their index bits are preserved,
not acted on), fsmonitor, and native Windows and macOS path semantics beyond
the safety tests above.
