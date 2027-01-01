#!/usr/bin/env python3
"""indium_repo.py - publish a channel of the package repository
(docs/PACKAGES.md sections 4 and 7).

A channel is `repo.signed`, the signed repository index, and the packages it
names under `pkgs/`. A builder hands over unsigned packages; this works out
what each must say from its own checkout, refuses one that says anything
else, signs them and the index with the channel's key, and uploads.

    publish     add the packages in a directory, and raise the generation
    refresh     sign the same index again with a later `expires`
    renew       sign every current package again, under a new certificate
    withdraw    take a bad version out of the channel and say so in the index
    verify      check a channel as a machine that follows it would
    policy      print the IAM policy of a login that can publish one channel

Each channel answers to one root, found by its name in --roots: `main` to
repository-root.pub, a release channel to production-root.pub. So the online
key that signs `main` can't sign a release channel.

The store is not trusted. The index last published is kept in --state too,
and a store that shows an older one, or none, is refused. Move that
directory with the publisher.

Exit: 0 done, 1 refused (nothing was published), 2 usage.

Standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))
import indium_build  # noqa: E402
import pkgkeys  # noqa: E402
import repo_store  # noqa: E402
import rzpkg  # noqa: E402

DAY = 86400
MAIN = "main"
RELEASE_CHANNEL = re.compile(r"indium-[0-9]+\.[0-9]+")
INDEX_KEY = "repo.signed"
PACKAGES_DIR = "pkgs/"
# The versions of a package a channel keeps, the current one included.
KEPT_VERSIONS = 5
RENEW_WARNING_DAYS = 7
REPRODUCIBLE = "projects/indium/reproducible.toml"
DEVELOPER_SET = "developer"
# What `rz package --describe` gives for the hash of a file it did not build.
NOT_BUILT = "0" * 64
BUILT_ON = ("linux", "harland")


class RepoError(Exception):
    """A refusal. `reason` is a stable slug tests and callers match on."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


# --- channels ----------------------------------------------------------------


@dataclass(frozen=True)
class Rules:
    """What sets one kind of channel apart."""
    root: str                       # its root record's name in --roots
    index_days: int                 # how long its index lasts
    max_cert_days: int | None       # the longest certificate that may sign it


def channel_rules(channel: str) -> Rules:
    if channel == MAIN:
        return Rules("repository-root.pub", index_days=7, max_cert_days=30)
    if RELEASE_CHANNEL.fullmatch(channel):
        return Rules("production-root.pub", index_days=35, max_cert_days=None)
    raise RepoError("bad-channel", f"{channel!r} is not {MAIN} or indium-<major>.<minor>")


# --- the repository index ----------------------------------------------------


@dataclass(frozen=True)
class Release:
    """One published version of a package."""
    version: str
    sequence: int
    path: str                       # in the channel
    size: int
    sha256: str

    def holds(self, data: bytes) -> bool:
        return len(data) == self.size and hashlib.sha256(data).hexdigest() == self.sha256


@dataclass(frozen=True)
class Listed:
    """A package of the channel."""
    name: str
    units: str                      # units_key of the current version
    current: Release
    older: tuple[Release, ...] = ()     # newest first

    def releases(self) -> tuple[Release, ...]:
        return (self.current, *self.older)


@dataclass(frozen=True)
class Withdrawn:
    """A version nobody should run."""
    name: str
    version: str
    reason: str
    content: str = ""               # content_key of it; "" when it was not there to read


@dataclass(frozen=True)
class Repo:
    channel: str
    generation: int
    created: int
    expires: int
    commit: str
    toolchain: str
    packages: dict[str, Listed]
    sets: dict[str, list[str]]
    withdrawn: tuple[Withdrawn, ...] = ()

    def paths(self) -> set[str]:
        return {r.path for p in self.packages.values() for r in p.releases()}


def _toml(value: str | int | list[str]) -> str:
    # A JSON string, number or list of strings is the same value in TOML.
    return json.dumps(value, ensure_ascii=False)


def _table(header: str, **fields: str | int | list[str]) -> str:
    return "\n".join([header, *(f"{key} = {_toml(value)}" for key, value in fields.items())])


def _release_fields(r: Release) -> dict[str, str | int]:
    return {"version": r.version, "sequence": r.sequence, "path": r.path, "size": r.size,
            "sha256": r.sha256}


def render(repo: Repo) -> bytes:
    """The repo.toml of `repo`."""
    top = {"channel": repo.channel, "generation": repo.generation, "created": repo.created,
           "expires": repo.expires, "commit": repo.commit, "toolchain": repo.toolchain}
    tables = ["\n".join(f"{key} = {_toml(value)}" for key, value in top.items()),
              _table("[sets]", **repo.sets)]
    for w in repo.withdrawn:
        content = {"content": w.content} if w.content else {}
        tables.append(_table("[[withdrawn]]", name=w.name, version=w.version, reason=w.reason,
                             **content))
    for name in sorted(repo.packages):
        p = repo.packages[name]
        tables.append(_table("[[package]]", name=name, units=p.units, **_release_fields(p.current)))
        tables += [_table("[[package.older]]", **_release_fields(r)) for r in p.older]
    return ("\n\n".join(tables) + "\n").encode()


def _release(table: dict) -> Release:
    return Release(table["version"], table["sequence"], table["path"], table["size"],
                   table["sha256"])


def parse(text: bytes, channel: str) -> Repo:
    """The repository index `render` wrote, for `channel`."""
    try:
        doc = tomllib.loads(text.decode())
        packages = {t["name"]: Listed(t["name"], t["units"], _release(t),
                                      tuple(_release(o) for o in t.get("older", [])))
                    for t in doc.get("package", [])}
        withdrawn = tuple(Withdrawn(**t) for t in doc.get("withdrawn", []))
        repo = Repo(doc["channel"], doc["generation"], doc["created"], doc["expires"],
                    doc["commit"], doc["toolchain"], packages, doc["sets"], withdrawn)
    except (ValueError, KeyError, TypeError) as err:
        raise RepoError("bad-index", f"{type(err).__name__}: {err}") from None
    if repo.channel != channel:
        raise RepoError("wrong-channel", f"the index is {repo.channel!r}'s, not {channel!r}'s")
    return repo


# --- package indexes ---------------------------------------------------------


def _digest(lines: list[str]) -> str:
    return hashlib.sha256("".join(f"{line}\n" for line in sorted(lines)).encode()).hexdigest()


def units_key(index: dict) -> str:
    """Names what a package is built from: every file's path, mode and build
    key. Two packages with one key need not both be published."""
    return _digest([f"{f['path']} {f['mode']} {f['unit']}" for f in index["file"]])


def content_key(index: dict) -> str:
    """Names what a package installs: every file's path, mode and bytes."""
    return _digest([f"{f['path']} {f['mode']} {f['sha256']}" for f in index["file"]])


def _changed_key(want: dict, got: dict, at: str = "") -> str | None:
    """The first key the two differ at, with what each says."""
    for key in dict.fromkeys([*want, *got]):
        here = f"{at}{key}"
        a, b = want.get(key), got.get(key)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            return _changed_key(a, b, f"{here}.")
        if key == "file" and isinstance(a, list) and isinstance(b, list):
            for one, other in zip(a, b):
                if one != other:
                    return _changed_key(one, other, f"{one.get('path')}: ")
        return f"{here} is {b!r}, and this checkout says {a!r}"
    return None


@dataclass(frozen=True)
class Candidate:
    """An unsigned package that says what this checkout says it must."""
    package: rzpkg.Package
    index: dict
    built_on: str

    @property
    def name(self) -> str:
        return self.index["name"]


def expected_index(described: str, files: dict[str, rzpkg.File], built_on: str) -> str:
    """The index text of a package of `files` built on `built_on`, from what
    `rz package --describe` said of it."""
    paths = [f["path"] for f in tomllib.loads(described)["file"]]
    pieces = described.split(NOT_BUILT)
    if len(pieces) != len(paths) + 1:
        raise RepoError("bad-description", "rz package --describe gave no hash place per file")
    text = pieces[0]
    for path, piece in zip(paths, pieces[1:]):
        digest = hashlib.sha256(files[path].data).hexdigest() if path in files else NOT_BUILT
        text += digest + piece
    return re.sub(r'(?m)^built_on = "[a-z]+"$', f'built_on = "{built_on}"', text, count=1)


def check_unsigned(file: Path, checkout: Checkout) -> Candidate:
    """The package in `file`. Nothing in it is believed: its index must be,
    byte for byte, the one the checkout gives for the files it holds."""
    try:
        package = rzpkg.unpack(file.read_bytes())
    except rzpkg.PackageFormatError as err:
        raise RepoError("bad-package", f"{file.name}: {err}") from None
    if package.index_name != rzpkg.UNSIGNED_INDEX:
        raise RepoError("bad-package", f"{file.name}: it is signed already")
    try:
        got = tomllib.loads(package.index.decode())
        name, built_on = got["name"], got["build"]["built_on"]
    except (ValueError, KeyError, TypeError) as err:
        raise RepoError("bad-package", f"{file.name}: its index does not read: {err}") from None
    if built_on not in BUILT_ON:
        raise RepoError("index-differs", f"{file.name}: built_on is {built_on!r}")
    files = {f.path: f for f in package.files}
    want = expected_index(checkout.describe(name), files, built_on)
    if package.index != want.encode():
        why = _changed_key(tomllib.loads(want), got) or "it is spelled another way"
        raise RepoError("index-differs", f"{file.name}: {why}")
    listed = {f["path"]: f["mode"] for f in got["file"]}
    if {f.path: f.mode for f in package.files} != listed:
        raise RepoError("index-differs", f"{file.name}: its files are not the ones it lists")
    return Candidate(package, got, built_on)


def candidates(directory: Path, checkout: Checkout) -> dict[str, Candidate]:
    """Each package in `directory`, by name."""
    if not directory.is_dir():
        raise RepoError("no-packages", f"{directory} is not a directory")
    found: dict[str, Candidate] = {}
    for file in sorted(directory.glob(f"*{rzpkg.SUFFIX}")):
        one = check_unsigned(file, checkout)
        if one.name in found:
            raise RepoError("bad-package", f"{file.name}: {one.name} is in {directory} twice")
        found[one.name] = one
    return found


def check_builds(found: dict[str, Candidate], others: dict[str, Candidate],
                 reproducible: set[str]) -> None:
    """Hold each package to the other system's build of it. One that is not
    reproducible yet has nothing to be held to, so only Indium's is taken."""
    for name, one in found.items():
        if name not in reproducible:
            if one.built_on != "harland":
                raise RepoError("linux-build", f"{name} is a Linux build, and {REPRODUCIBLE} "
                                               "does not list it")
            continue
        other = others.get(name)
        if other is None or other.built_on == one.built_on:
            raise RepoError("no-comparison", f"{name}: --compare has no build of it from the "
                                             f"system that is not {one.built_on}")
        if content_key(one.index) != content_key(other.index):
            differs = [a["path"] for a, b in zip(one.index["file"], other.index["file"])
                       if a["sha256"] != b["sha256"]]
            raise RepoError("builds-differ", f"{name}: the Linux and Indium builds of "
                                             f"{', '.join(differs)} are different bytes")


# --- the publisher's own checkout --------------------------------------------


class Checkout:
    """The tree the packages were built from, as the publisher has it."""

    def __init__(self, root: Path):
        self._root = root
        try:
            plan = indium_build.make_plan(root)
        except indium_build.PlanError as err:
            raise RepoError("bad-checkout", str(err)) from None
        names = {indium_build.package_name(root, d): config["package"]["name"]
                 for d, config in indium_build.workspace_packages(root)}
        # Each package that ships, and what `rz package` calls it.
        self._projects = {names[p.name]: p.name for p in plan.packages}
        if len(self._projects) != len(plan.packages):
            raise RepoError("bad-checkout", "two packages that ship have one name")
        base = {names[u.package] for u in plan.units if u.tier == indium_build.BASE_TIER}
        self.sets = {indium_build.BASE_TIER: sorted(base),
                     DEVELOPER_SET: sorted(self._projects.keys() - base)}
        self.commit = self._git("rev-parse", "HEAD")
        listed = tomllib.loads((root / REPRODUCIBLE).read_text())
        self.reproducible = set(listed["packages"])

    def _run(self, *argv: str) -> str:
        ran = subprocess.run(argv, cwd=self._root, capture_output=True, text=True)
        if ran.returncode != 0:
            raise RepoError("checkout-failed", f"{' '.join(argv)}: {ran.stderr.strip()}")
        return ran.stdout

    def _git(self, *args: str) -> str:
        return self._run("git", *args).strip()

    def ships(self, name: str) -> bool:
        return name in self._projects

    def check_source(self, channel: str) -> None:
        """Refuse a tree with edits, or a commit the channel isn't made from."""
        if self._git("status", "--porcelain", "--untracked-files=no"):
            raise RepoError("dirty-checkout", f"{self._root} has edits")
        if channel == MAIN:
            if not self.follows(self.commit, "origin/main"):
                raise RepoError("wrong-commit", f"{self.commit[:12]} is not on origin/main")
            return
        tag = channel.replace("indium-", "indium-v", 1) + "."
        tags = self._git("tag", "--points-at", "HEAD").split()
        if not any(t.startswith(tag) for t in tags):
            raise RepoError("wrong-commit", f"{self.commit[:12]} has no {tag}<patch> tag")

    def follows(self, older: str, newer: str = "HEAD") -> bool:
        ran = subprocess.run(["git", "merge-base", "--is-ancestor", older, newer],
                             cwd=self._root, capture_output=True)
        return ran.returncode == 0

    def toolchain(self) -> str:
        script = "projects/ritz/tools/builder_src_key.py"
        return self._run(sys.executable, script, "--toolchain", self.commit).strip()

    def describe(self, name: str) -> str:
        """The unsigned index of `name`, its hashes NOT_BUILT."""
        if name not in self._projects:
            raise RepoError("unknown-package", f"{name!r} is no package this checkout ships")
        rz = os.environ.get("RZ_CLI", str(self._root / "rz"))
        return self._run(rz, "package", self._projects[name], "--describe")


# --- signing -----------------------------------------------------------------


@dataclass(frozen=True)
class Signer:
    """The channel's key and certificate, and the root they answer to."""
    key: object                     # a pkgkeys signer
    cert: bytes
    root: bytes

    @property
    def sequence(self) -> int:
        return pkgkeys.decode_cert(self.cert).sequence


def read_root(directory: Path, rules: Rules) -> bytes:
    path = directory / rules.root
    if not path.is_file():
        raise RepoError("no-root", f"{path} is not there")
    return path.read_bytes()


def open_signer(uri: str, cert: bytes, root: bytes, rules: Rules, now: int) -> Signer:
    """The channel's signer, once a signature of it verifies under `root`."""
    fields = pkgkeys.decode_cert(cert)
    days = (fields.not_after - fields.not_before) / DAY
    if rules.max_cert_days is not None and days > rules.max_cert_days:
        raise RepoError("cert-too-long", f"the certificate lasts {days:.0f} days, past "
                                         f"{rules.max_cert_days}")
    signer = Signer(pkgkeys.open_signer(uri), cert, root)
    pkgkeys.verify_signed_repo(pkgkeys.sign_repo(cert, signer.key, b"", now), [root], now)
    left = (fields.not_after - now) // DAY
    if left < RENEW_WARNING_DAYS:
        print(f"indium_repo: warning: the certificate ends in {left} days: renew it",
              file=sys.stderr)
    return signer


def signed_then(signed: bytes, root: bytes, now: int) -> int:
    """`now`, or the last second the envelope's certificate was valid if that
    has passed: for bytes already known to be the ones published."""
    return min(now, pkgkeys.decode_cert(pkgkeys.envelope_cert(signed)).not_after - 1)


# --- a channel ---------------------------------------------------------------


@dataclass(frozen=True)
class Published:
    """The channel as it was last published."""
    repo: Repo
    cert: bytes
    tag: str                        # the store's, of its repo.signed


@dataclass
class Change:
    """A new index, and the packages it names that the store lacks."""
    repo: Repo
    uploads: dict[str, bytes]


class Channel:
    """One channel: its store, its signer and the publisher's own record."""

    def __init__(self, name: str, rules: Rules, store, signer: Signer, state: Path, now: int):
        self.name = name
        self.rules = rules
        self.store = store
        self.signer = signer
        self.now = now
        self._state = state / name / INDEX_KEY

    # Reading

    def load(self) -> Published | None:
        """The channel as published, or None when it is new to both the store
        and this publisher."""
        held = self.store.get(INDEX_KEY)
        ours = self._state.read_bytes() if self._state.is_file() else None
        if held is None:
            if ours is not None:
                raise RepoError("index-missing", f"{self.name} was published from here, and the "
                                                 f"store has no {INDEX_KEY}")
            return None
        root = self.signer.root
        at = signed_then(held.data, root, self.now) if held.data == ours else self.now
        got = pkgkeys.verify_signed_repo(held.data, [root], at)
        repo = parse(got.index, self.name)
        if ours is not None:
            known = parse(pkgkeys.verify_signed_repo(
                ours, [root], signed_then(ours, root, self.now)).index, self.name)
            if (repo.generation, repo.expires) < (known.generation, known.expires):
                raise RepoError("index-older", f"the store has generation {repo.generation}, and "
                                               f"{known.generation} was published from here")
        cert = pkgkeys.envelope_cert(held.data)
        if cert != self.signer.cert and got.cert.sequence >= self.signer.sequence:
            raise RepoError("old-cert", f"{self.name} is signed under certificate "
                                        f"{got.cert.sequence}, and this is another, "
                                        f"{self.signer.sequence}")
        return Published(repo, cert, held.tag)

    def existing(self) -> Published:
        published = self.load()
        if published is None:
            raise RepoError("no-channel", f"{self.name} has never been published")
        return published

    def existing_under_cert(self) -> Published:
        published = self.existing()
        if published.cert != self.signer.cert:
            raise RepoError("cert-changed", "the channel's packages are signed under another "
                                            "certificate: run `renew` first")
        return published

    def read(self, name: str, release: Release) -> tuple[rzpkg.Package, bytes, dict]:
        """A published package, its index's text and its index, as it was
        signed here."""
        held = self.store.get(release.path)
        if held is None or not release.holds(held.data):
            raise RepoError("package-changed", f"{release.path} is not the file published")
        package = rzpkg.unpack(held.data)
        at = signed_then(package.index, self.signer.root, self.now)
        text = pkgkeys.verify_signed_index(package.index, [self.signer.root], at).index
        index = tomllib.loads(text.decode())
        hashes = {f.path: hashlib.sha256(f.data).hexdigest() for f in package.files}
        if index["name"] != name or hashes != {f["path"]: f["sha256"] for f in index["file"]}:
            raise RepoError("package-changed", f"{release.path} does not hold what it lists")
        return package, text, index

    # Changing

    def sign(self, index: dict, text: bytes, files: tuple[rzpkg.File, ...],
             suffix: str = "") -> tuple[Release, bytes]:
        """The signed package of `text` and `files`, and its entry."""
        signed = pkgkeys.sign_index(self.signer.cert, self.signer.key, text, self.now)
        data = rzpkg.pack(rzpkg.Package(rzpkg.SIGNED_INDEX, signed, files))
        name, version = index["name"], index["version"]
        path = f"{PACKAGES_DIR}{name}/{name}-{version}{suffix}{rzpkg.SUFFIX}"
        return Release(version, index["sequence"], path, len(data),
                       hashlib.sha256(data).hexdigest()), data

    def resign(self, name: str, release: Release, change: Change) -> Release:
        """`release` signed under this certificate, in a new file: the old
        one stays as it was published."""
        package, text, index = self.read(name, release)
        if pkgkeys.envelope_cert(package.index) == self.signer.cert:
            return release
        again, data = self.sign(index, text, package.files, f".cert{self.signer.sequence}")
        change.uploads[again.path] = data
        return again

    def renewed(self, published: Published, change: Change) -> None:
        """Sign every current package under this certificate. A machine that
        installs one package under it refuses every older certificate's."""
        if published.cert == self.signer.cert:
            return
        for name, listed in change.repo.packages.items():
            if listed.current.path in change.uploads:
                continue        # this publish signed it
            current = self.resign(name, listed.current, change)
            change.repo.packages[name] = replace(listed, current=current)
            print(f"  {name} {current.version}: signed again under certificate "
                  f"{self.signer.sequence}")

    def next_of(self, repo: Repo, **changes) -> Change:
        """The next generation of `repo`."""
        return Change(replace(repo, generation=repo.generation + 1, created=self.now,
                              expires=self.now + self.rules.index_days * DAY,
                              packages=dict(repo.packages), **changes), {})

    def put(self, change: Change, tag: str | None, prune: bool = True) -> None:
        """Upload `change`: the packages, then the index that names them, and
        only then delete what it no longer names."""
        names = change.repo.packages
        repo = replace(change.repo, sets={
            s: [n for n in members if n in names] for s, members in change.repo.sets.items()})
        signed = pkgkeys.sign_repo(self.signer.cert, self.signer.key, render(repo), self.now)
        for path, data in change.uploads.items():
            self._add(path, data)
        self.store.replace(INDEX_KEY, signed, tag)
        self._state.parent.mkdir(parents=True, exist_ok=True)
        partial = self._state.with_suffix(".partial")
        partial.write_bytes(signed)
        os.replace(partial, self._state)
        if prune:
            for path in self.store.keys(PACKAGES_DIR):
                if path not in repo.paths():
                    self.store.delete(path)
        print(f"{self.name}: generation {repo.generation}, {len(names)} packages, "
              f"{len(change.uploads)} uploaded")

    def _add(self, path: str, data: bytes) -> None:
        """Add a file, unless a publish that did not finish left the same one."""
        try:
            self.store.add(path, data)
        except repo_store.Conflict:
            held = self.store.get(path)
            if held is None or held.data != data:
                raise RepoError("would-overwrite", f"{path} is there with other bytes: a "
                                                   "published file is never replaced") from None


@contextlib.contextmanager
def locked(state: Path, channel: str) -> Iterator[None]:
    """One publisher of a channel at a time on this machine."""
    state.mkdir(parents=True, exist_ok=True)
    with open(state / f"{channel}.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RepoError("busy", f"{channel} is being published already") from None
        yield


def publish(channel: Channel, checkout: Checkout, found: dict[str, Candidate],
            new: bool) -> None:
    published = channel.load()
    if published is None:
        if not new:
            raise RepoError("no-channel", f"{channel.name} has never been published: "
                                          "--new-channel starts it")
        before = Repo(channel.name, 0, 0, 0, "", "", {}, {})
    else:
        if new:
            raise RepoError("channel-exists", f"{channel.name} is published already")
        before = published.repo
        if not checkout.follows(before.commit):
            raise RepoError("wrong-commit", f"{checkout.commit[:12]} does not follow "
                                            f"{before.commit[:12]}, the channel's commit")
    change = channel.next_of(before, commit=checkout.commit, toolchain=checkout.toolchain(),
                             sets=checkout.sets)
    packages = change.repo.packages
    for name in [n for n in packages if not checkout.ships(n)]:
        del packages[name]
        print(f"  {name}: no longer shipped, removed")
    for name, one in found.items():
        was = packages.get(name)
        if was and was.units == units_key(one.index):
            print(f"  {name} {was.current.version}: unchanged")
            continue
        version, bad = one.index["version"], [w for w in before.withdrawn if w.name == name]
        if any(version == w.version or content_key(one.index) == w.content for w in bad):
            print(f"  {name} {version}: withdrawn, not published")
            continue
        if was and one.index["sequence"] <= was.current.sequence:
            raise RepoError("not-newer", f"{name} {version}: sequence {one.index['sequence']} is "
                                         f"not above {was.current.sequence}")
        release, data = channel.sign(one.index, one.package.index, one.package.files)
        change.uploads[release.path] = data
        older = was.releases()[:KEPT_VERSIONS - 1] if was else ()
        packages[name] = Listed(name, units_key(one.index), release, older)
        print(f"  {name} {version}: published")
    if published is not None:
        channel.renewed(published, change)
    channel.put(change, published.tag if published else None)


def refresh(channel: Channel) -> None:
    published = channel.existing_under_cert()
    repo = replace(published.repo, expires=channel.now + channel.rules.index_days * DAY)
    channel.put(Change(repo, {}), published.tag, prune=False)


def renew(channel: Channel) -> None:
    published = channel.existing()
    if published.cert == channel.signer.cert:
        raise RepoError("same-cert", f"{channel.name} is signed under this certificate already")
    change = channel.next_of(published.repo)
    channel.renewed(published, change)
    channel.put(change, published.tag)


def withdraw(channel: Channel, name: str, version: str, reason: str) -> None:
    if not reason.strip() or not reason.isprintable():
        raise RepoError("bad-reason", "the reason is one line of text")
    published = channel.existing_under_cert()
    repo = published.repo
    if any((w.name, w.version) == (name, version) for w in repo.withdrawn):
        raise RepoError("withdrawn-already", f"{name} {version}")
    listed = repo.packages.get(name)
    releases = listed.releases() if listed else ()
    bad = next((r for r in releases if r.version == version), None)
    content = content_key(channel.read(name, bad)[2]) if bad else ""
    if bad is None:
        print(f"  {name} {version}: not in the channel now; listed as withdrawn all the same")
    entry = Withdrawn(name, version, reason, content)
    change = channel.next_of(repo, withdrawn=(*repo.withdrawn, entry))
    if bad is not None:
        del change.repo.packages[name]
        left = [r for r in releases if r is not bad]
        if left:
            current = channel.resign(name, left[0], change)
            units = units_key(channel.read(name, left[0])[2])
            change.repo.packages[name] = Listed(name, units, current, tuple(left[1:]))
            print(f"  {name}: {current.version} is current")
    channel.put(change, published.tag)


def verify(name: str, store, root: bytes, now: int) -> None:
    """Check a channel as a machine that trusts `root` and nothing else would:
    the index, then that every current package installs under its certificate."""
    held = store.get(INDEX_KEY)
    if held is None:
        raise RepoError("no-channel", f"the store has no {name}")
    got = pkgkeys.verify_signed_repo(held.data, [root], now)
    repo = parse(got.index, name)
    if now >= repo.expires:
        raise RepoError("expired", f"the index expired at {repo.expires}")
    for listed in repo.packages.values():
        release = listed.current
        file = store.get(release.path)
        if file is None or not release.holds(file.data):
            raise RepoError("package-changed", f"{release.path} is not the file the index names")
        package = rzpkg.unpack(file.data)
        index = tomllib.loads(pkgkeys.verify_signed_index(
            package.index, [root], now, got.cert.sequence).index.decode())
        if [index["name"], index["version"], index["sequence"]] != [
                listed.name, release.version, release.sequence]:
            raise RepoError("package-changed", f"{release.path} is another package")
        if {f.path: (f.mode, hashlib.sha256(f.data).hexdigest()) for f in package.files} != {
                f["path"]: (f["mode"], f["sha256"]) for f in index["file"]}:
            raise RepoError("package-changed", f"{release.path} does not hold what it lists")
    print(f"OK: {name} generation {repo.generation}, {len(repo.packages)} packages, "
          f"expires {repo.expires}")


# --- the command line --------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    indium = Path(__file__).resolve().parents[1]
    state = Path.home() / ".local" / "state" / "indium-repo"
    ap = argparse.ArgumentParser(description="Publish a channel of the package repository.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("publish", "add packages and raise the generation"),
                        ("refresh", "sign the same index with a later expires"),
                        ("renew", "sign every current package under a new certificate"),
                        ("withdraw", "take a bad version out of the channel"),
                        ("verify", "check a channel as a machine would"),
                        ("policy", "print the IAM policy for publishing one channel")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--channel", required=True, help="main, or indium-<major>.<minor>")
        p.add_argument("--store", required=True, help="dir:<path> or s3://<bucket>[/<prefix>]")
        if name == "policy":
            continue
        p.add_argument("--aws-profile", help="the `aws` login that publishes this channel")
        p.add_argument("--roots", type=Path, default=indium / "keys",
                       help="the directory of root records (default projects/indium/keys)")
        if name == "verify":
            continue
        p.add_argument("--cert", type=Path, required=True, help="the channel key's certificate")
        p.add_argument("--signer", required=True, help="the channel's key, e.g. file:main.key")
        p.add_argument("--state", type=Path, default=state,
                       help="the publisher's record of what it published")
        if name == "publish":
            p.add_argument("--packages", type=Path, required=True,
                           help="a directory of unsigned .rzpkg files")
            p.add_argument("--compare", type=Path,
                           help="the other system's builds of the reproducible packages")
            p.add_argument("--checkout", type=Path, default=indium_build.default_workspace(),
                           help="the tree the packages were built from")
            p.add_argument("--new-channel", action="store_true", help="publish it for the first time")
        if name == "withdraw":
            p.add_argument("--package", required=True)
            p.add_argument("--version", required=True)
            p.add_argument("--reason", required=True, help="what users are told")
    return ap


def _run(args: argparse.Namespace, now: int) -> None:
    rules = channel_rules(args.channel)
    if args.cmd == "policy":
        print(json.dumps(repo_store.s3_policy(args.store, args.channel), indent=2))
        return
    store = repo_store.open_store(args.store, args.channel, args.aws_profile)
    root = read_root(args.roots, rules)
    if args.cmd == "verify":
        verify(args.channel, store, root, now)
        return
    signer = open_signer(args.signer, args.cert.read_bytes(), root, rules, now)
    with locked(args.state, args.channel):
        channel = Channel(args.channel, rules, store, signer, args.state, now)
        if args.cmd == "publish":
            checkout = Checkout(args.checkout.resolve())
            checkout.check_source(args.channel)
            found = candidates(args.packages, checkout)
            others = candidates(args.compare, checkout) if args.compare else {}
            check_builds(found, others, checkout.reproducible)
            publish(channel, checkout, found, args.new_channel)
        elif args.cmd == "refresh":
            refresh(channel)
        elif args.cmd == "renew":
            renew(channel)
        else:
            withdraw(channel, args.package, args.version, args.reason)


def main(argv: list[str] | None = None, now: int | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _run(args, int(time.time()) if now is None else now)
    except (RepoError, pkgkeys.ChainError, repo_store.StoreError, rzpkg.PackageFormatError,
            OSError) as err:
        print(f"indium_repo: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
