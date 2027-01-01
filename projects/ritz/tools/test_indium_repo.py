#!/usr/bin/env python3
"""The package repository's publisher, projects/indium/tools/indium_repo.py
(projects/indium/docs/PACKAGES.md sections 4 and 7).

Each scenario has a World of its own: a git checkout of a small workspace
whose `rz` says what each package's index must be, a builder that packs
unsigned packages, two roots made for the test, and a repository in a
directory. The S3 store runs against a stand-in `aws` that keeps objects in a
directory; nothing here reaches a network.

Every scenario is a row of one test (case_table.py): the
tools/ suite's collected count is capped (tools_budget.toml).

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_repo.py -q
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "projects" / "indium" / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "tools"))

import indium_repo  # noqa: E402
import pkgkeys  # noqa: E402
import repo_store  # noqa: E402
import rzpkg  # noqa: E402

pytestmark = pytest.mark.integration

DAY = 86400
T0 = 1_800_000_000
TOOLCHAIN = "0123456789abcdef"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_CONFIG_SYSTEM": "/dev/null", "PATH": os.environ["PATH"]}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def index_text(name, version, sequence, commit, built_on, files) -> str:
    """A format 1 index as rz writes it; `files` is [(path, sha256, unit)]."""
    paths = ", ".join(f'"{path}"' for path, _, _ in files)
    text = (f'format = 1\nname = "{name}"\nversion = "{version}"\nsequence = {sequence}\n'
            f'replaces = [{paths}]\n\n[build]\ncommit = "{commit}"\ndirty = false\n'
            f'tree = "{sha(name.encode())}"\ntoolchain = "{TOOLCHAIN}"\nprofile = "release"\n'
            f'target = "x86_64-unknown-none"\nbuilt_on = "{built_on}"\n')
    for path, digest, unit in files:
        text += (f'\n[[file]]\npath = "{path}"\nsha256 = "{digest}"\nmode = "exec"\n'
                 f'unit = "{unit}"\n')
    return text


def ustar(members) -> bytes:
    """An archive of (name, mode, data) members, without tarfile's record padding."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, mode, data in members:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
        end = tar.offset
    return out.getvalue()[:end] + bytes(1024)


class World:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.tree = tmp / "rz"
        self.repo = tmp / "www"
        self.store = f"dir:{self.repo}"
        self.state = tmp / "state"
        self.roots = tmp / "roots"
        self.extra: list[str] = []
        self.count = 0
        self.sources: dict[str, str] = {}
        self.roots.mkdir()
        for name in ("repository", "production"):
            pkgkeys.generate_key_file(tmp / f"{name}.key")
            signer = pkgkeys.open_signer(f"file:{tmp / name}.key")
            (self.roots / f"{name}-root.pub").write_bytes(pkgkeys.make_root(signer, False, T0))
        self.certify("main", "repository", 1, T0)
        (self.tree / "described").mkdir(parents=True)
        (self.tree / ".gitignore").write_text("/described/\n")
        self.put("rz.toml", '[workspace]\nname = "w"\nmembers = ["projects/*"]\n')
        self.put("rz", '#!/bin/sh\nexec cat "$(dirname "$0")/described/$2"\n')
        (self.tree / "rz").chmod(0o755)
        self.put("projects/ritz/tools/builder_src_key.py", f'print("{TOOLCHAIN}")\n')
        self.reproducible([])
        self.git("init", "-q", "-b", "main")

    def put(self, path: str, text: str) -> None:
        (self.tree / path).parent.mkdir(parents=True, exist_ok=True)
        (self.tree / path).write_text(text)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.tree, env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def reproducible(self, names: list[str]) -> None:
        self.put("projects/indium/reproducible.toml", f"packages = {json.dumps(names)}\n")

    def certify(self, key: str, root: str, sequence: int, start: int, days: int = 30) -> None:
        """A release key `key` and its certificate from `root`."""
        pkgkeys.generate_key_file(self.tmp / f"{key}.key")
        public = pkgkeys.open_signer(f"file:{self.tmp / key}.key").public_key()
        cert = pkgkeys.issue_release((self.roots / f"{root}-root.pub").read_bytes(),
                                     pkgkeys.open_signer(f"file:{self.tmp / root}.key"),
                                     public, sequence, start, start + days * DAY)
        (self.tmp / f"{key}.cert").write_bytes(cert)

    def land(self, **sources: str) -> None:
        """Commit a change of each named package's source to main."""
        self.sources |= sources
        for name, text in self.sources.items():
            tier = '[indium]\ntier = "base"\n' if name == "rzsh" else ""
            self.put(f"projects/{name}/ritz.toml",
                     f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[[bin]]\nname = "{name}"\n'
                     f'entry = "main::main"\ntarget_os = "harland"\n\n{tier}')
            self.put(f"projects/{name}/main.ritz", text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "land")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.count += 1
        for name in self.sources:
            (self.tree / "described" / name).write_text(self.index(name, "0" * 64, "linux"))

    def version(self) -> str:
        return f"0.1.0+g{self.git('rev-parse', 'HEAD')[:12]}"

    def index(self, name: str, digest: str, built_on: str) -> str:
        return index_text(name, self.version(), self.count << 16, self.git("rev-parse", "HEAD"),
                          built_on, [(f"/bin/{name}", digest, sha(self.sources[name].encode()))])

    def program(self, name: str) -> bytes:
        return f"ELF {self.sources[name]}".encode() * 40

    def build(self, *names: str, into: str = "packages", built_on: str = "harland",
              edit=lambda text: text, program: bytes | None = None) -> Path:
        """Unsigned packages of `names`, the only ones in the directory."""
        out = self.tmp / into
        out.mkdir(exist_ok=True)
        for old in out.iterdir():
            old.unlink()
        for name in names:
            data = self.program(name) if program is None else program
            text = edit(self.index(name, sha(data), built_on))
            (out / f"{name}-{self.version()}.rzpkg").write_bytes(
                ustar([("index.toml", 0o644, text.encode()), (f"files/bin/{name}", 0o755, data)]))
        return out

    def run(self, cmd: str, *args: str, channel: str = "main", key: str = "main",
            now: int = T0) -> int:
        argv = [cmd, "--channel", channel, "--store", self.store, "--roots", str(self.roots)]
        if cmd != "verify":
            argv += ["--state", str(self.state), "--cert", str(self.tmp / f"{key}.cert"),
                     "--signer", f"file:{self.tmp / key}.key"]
        if cmd == "publish":
            argv += ["--packages", str(self.tmp / "packages"), "--checkout", str(self.tree)]
        return indium_repo.main([*argv, *args], now=now)

    def publish(self, *names: str, now: int = T0, key: str = "main", new: bool = False) -> None:
        self.build(*names)
        assert self.run("publish", *(["--new-channel"] if new else []), now=now, key=key) == 0

    def start(self, **sources: str) -> None:
        self.land(**sources)
        self.publish(*sources, new=True)

    def toml(self, channel: str = "main") -> dict:
        signed = (self.repo / channel / "repo.signed").read_bytes()
        return tomllib.loads(signed[pkgkeys.INDEX_HEAD_LEN:-64].decode())

    def packages(self) -> dict[str, dict]:
        return {p["name"]: p for p in self.toml()["package"]}

    def files(self) -> dict[str, bytes]:
        pkgs = self.repo / "main" / "pkgs"
        return {p.relative_to(pkgs.parent).as_posix(): p.read_bytes()
                for p in pkgs.rglob("*") if p.is_file()}


SCENARIOS: dict[str, list] = {}


def scenario(topic: str):
    """Make a function of (world, capsys, monkeypatch) a row of the test, named under `topic`."""
    def add(fn):
        SCENARIOS.setdefault(topic, []).append(fn)
        return fn
    return add


def run_scenarios(tmp_path: Path, capsys) -> None:
    def check(fn):
        home = tmp_path / fn.__name__
        home.mkdir()
        capsys.readouterr()     # what the scenario before printed
        with pytest.MonkeyPatch.context() as patch:
            patch.delenv("RZ_CLI", raising=False)
            fn(World(home), capsys, patch)

    assert_rows(check, [(f"{topic}: {fn.__name__}", (fn,))
                        for topic, fns in SCENARIOS.items() for fn in fns])


def refused(capsys, world: World, reason: str, cmd: str, *args: str, **kw) -> str:
    """The command fails for `reason` and leaves the repository as it was;
    what it printed."""
    before = {p: p.read_bytes() for p in world.repo.rglob("*") if p.is_file()}
    capsys.readouterr()
    rc = world.run(cmd, *args, **kw)
    err = capsys.readouterr().err
    assert rc == 1 and f"indium_repo: {reason}: " in err, f"rc {rc}: {err}"
    after = {p: p.read_bytes() for p in world.repo.rglob("*") if p.is_file()}
    assert after == before, "a refusal changed the repository"
    return err


@scenario("publishing")
def a_first_publish_signs_and_lays_out_every_package(world, capsys, monkeypatch):
    world.start(rzsh="a", steven="b")
    repo = world.toml()
    assert [repo[k] for k in ("channel", "generation", "created", "expires", "toolchain")] == [
        "main", 1, T0, T0 + 7 * DAY, TOOLCHAIN]
    assert repo["commit"] == world.git("rev-parse", "HEAD")
    assert repo["sets"] == {"base": ["rzsh"], "developer": ["steven"]}
    steven = world.packages()["steven"]
    path = f"pkgs/steven/steven-{world.version()}.rzpkg"
    data = world.files()[path]
    assert [steven[k] for k in ("version", "sequence", "path", "size", "sha256")] == [
        world.version(), 1 << 16, path, len(data), sha(data)]
    package = rzpkg.unpack(data)
    root = (world.roots / "repository-root.pub").read_bytes()
    index = pkgkeys.verify_signed_index(package.index, [root], T0).index.decode()
    assert package.index_name == "index.signed"
    assert index == world.index("steven", sha(world.program("steven")), "harland")
    assert package.files == (rzpkg.File("/bin/steven", "exec", world.program("steven")),)
    assert world.run("verify") == 0


@scenario("publishing")
def a_second_publish_adds_only_what_changed(world, capsys, monkeypatch):
    world.start(rzsh="a", steven="b")
    before, files = world.packages(), world.files()
    world.land(steven="b2")
    world.publish("rzsh", "steven")
    after = world.packages()
    assert world.toml()["generation"] == 2
    assert world.toml()["commit"] == world.git("rev-parse", "HEAD")
    assert after["rzsh"] == before["rzsh"], "an unchanged unit key republishes nothing"
    assert after["steven"]["version"] == world.version()
    assert [o["version"] for o in after["steven"]["older"]] == [before["steven"]["version"]]
    new = world.files().keys() - files.keys()
    assert new == {after["steven"]["path"]}
    assert all(world.files()[p] == data for p, data in files.items())


@scenario("publishing")
def a_publish_with_no_packages_moves_the_channel_to_the_commit(world, capsys, monkeypatch):
    world.start(rzsh="a")
    before = world.packages()
    world.land()
    world.publish()
    assert world.packages() == before
    assert [world.toml()["generation"], world.toml()["commit"]] == [
        2, world.git("rev-parse", "HEAD")]


@scenario("publishing")
def five_versions_are_kept_and_the_rest_deleted(world, capsys, monkeypatch):
    world.start(rzsh="0")
    versions = [world.version()]
    for i in range(1, 7):
        world.land(rzsh=str(i))
        world.publish("rzsh")
        versions.append(world.version())
    listed = world.packages()["rzsh"]
    assert [listed["version"], *(o["version"] for o in listed["older"])] == versions[:1:-1]
    assert world.files().keys() == {f"pkgs/rzsh/rzsh-{v}.rzpkg" for v in versions[2:]}


@scenario("publishing")
def a_package_main_no_longer_ships_leaves_the_channel(world, capsys, monkeypatch):
    world.start(rzsh="a", steven="b")
    world.git("rm", "-rq", "projects/steven")
    del world.sources["steven"]
    world.land()
    world.publish()
    assert world.packages().keys() == {"rzsh"}
    assert world.toml()["sets"] == {"base": ["rzsh"], "developer": []}
    assert not [p for p in world.files() if "steven" in p]


@scenario("untrusted")
def an_index_that_is_not_the_checkouts_is_refused(world, capsys, monkeypatch):
    """The builder's word is not taken for any of it."""
    world.start(rzsh="a")
    world.land(rzsh="b")
    unit = sha(b"b")

    def check(old: str, new: str, why: str):
        world.build("rzsh", edit=lambda text: text.replace(old, new))
        assert why in refused(capsys, world, "index-differs", "publish")

    assert_rows(check, [
        ("path", ("/bin/rzsh", "/bin/authd", "/bin/authd")),
        ("unit", (unit, "f" * 64, "unit")),
        ("version", ("0.1.0+g", "0.1.1+g", "version")),
        ("sequence", (f"sequence = {2 << 16}", "sequence = 999999999", "sequence")),
        ("mode", ('mode = "exec"', 'mode = "data"', "mode")),
        ("commit", ("dirty = false", "dirty = true", "build.dirty")),
        ("sha256", (sha(world.program("rzsh")), "0" * 64, "sha256")),
        ("built_on", ('built_on = "harland"', 'built_on = "plan9"', "built_on")),
        ("unknown key", ("format = 1\n", "format = 1\nextra = 1\n", "extra")),
        ("spelling", ("format = 1\n", "format = 1 # one\n", "spelled another way")),
    ])


@scenario("untrusted")
def an_archive_that_is_not_canonical_is_refused(world, capsys, monkeypatch):
    world.start(rzsh="a")
    world.land(rzsh="b")
    data = world.program("rzsh")
    index = ("index.toml", 0o644, world.index("rzsh", sha(data), "harland").encode())
    program = ("files/bin/rzsh", 0o755, data)

    def link() -> bytes:
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, mode, content in (index, program):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(content), mode
                tar.addfile(info, io.BytesIO(content))
            info = tarfile.TarInfo("files/bin/sh")
            info.type, info.linkname = tarfile.SYMTYPE, "/bin/rzsh"
            tar.addfile(info)
        return out.getvalue()

    def check(reason: str, archive: bytes):
        file = world.build("rzsh") / f"rzsh-{world.version()}.rzpkg"
        file.write_bytes(archive)
        refused(capsys, world, reason, "publish")

    good = ustar([index, program])
    assert_rows(check, [
        ("not tar", ("bad-package", b"not a tar")),
        ("index second", ("bad-package", ustar([program, index]))),
        ("signed already", ("bad-package", ustar([("index.signed", *index[1:]), program]))),
        ("link", ("bad-package", link())),
        ("outside files/", ("bad-package", ustar([index, program, ("etc/x", 0o644, b"x")]))),
        ("twice", ("bad-package", ustar([index, program, program]))),
        ("setuid", ("bad-package", ustar([index, ("files/bin/rzsh", 0o4755, data)]))),
        ("bytes after it", ("bad-package", good + b"x")),
        ("extra file", ("index-differs", ustar([index, ("files/bin/a", 0o755, b"a"), program]))),
        ("no file", ("index-differs", ustar([index]))),
    ])
    file = world.build("rzsh") / f"rzsh-{world.version()}.rzpkg"
    assert file.read_bytes() == good, "the rows differ from a good archive"
    assert world.run("publish") == 0


@scenario("certificates")
def a_package_index_is_refused_as_the_repository_index(world, capsys, monkeypatch):
    """repo.toml signed as RZPKSIDX, by the channel's own key."""
    world.start(rzsh="a")
    path = world.repo / "main" / "repo.signed"
    signed = path.read_bytes()
    text = signed[pkgkeys.INDEX_HEAD_LEN:-64]
    signer = pkgkeys.open_signer(f"file:{world.tmp / 'main.key'}")
    path.write_bytes(pkgkeys.sign_index((world.tmp / "main.cert").read_bytes(), signer, text, T0))
    refused(capsys, world, "bad-magic", "verify")
    refused(capsys, world, "bad-magic", "refresh")
    path.write_bytes(signed)
    assert world.run("verify") == 0


@scenario("certificates")
def each_channel_answers_to_its_own_root(world, capsys, monkeypatch):
    """The online key can't sign a release channel, nor a release key main."""
    world.land(rzsh="a")
    world.git("tag", "indium-v1.0.0")
    world.build("rzsh")
    world.certify("release", "production", 1, T0, days=3650)
    new = "--new-channel"
    refused(capsys, world, "untrusted-root", "publish", new, channel="indium-1.0", key="main")
    refused(capsys, world, "cert-too-long", "publish", new, key="release")
    world.certify("short", "production", 2, T0)
    refused(capsys, world, "untrusted-root", "publish", new, key="short")
    refused(capsys, world, "bad-channel", "publish", new, channel="../main")
    assert world.run("publish", new, channel="indium-1.0", key="release") == 0
    assert world.toml("indium-1.0")["expires"] == T0 + 35 * DAY
    world.land(rzsh="b")
    world.build("rzsh")
    refused(capsys, world, "wrong-commit", "publish", channel="indium-1.0", key="release")


@scenario("untrusted")
def the_checkout_must_be_a_clean_commit_of_main(world, capsys, monkeypatch):
    world.start(rzsh="a")
    world.put("projects/rzsh/main.ritz", "edited")
    refused(capsys, world, "dirty-checkout", "publish")
    world.git("checkout", "-q", "--", ".")
    world.git("commit", "-q", "--allow-empty", "-m", "a branch's")
    refused(capsys, world, "wrong-commit", "publish")
    world.git("reset", "-q", "--hard", "HEAD^")
    world.land(rzsh="b")
    world.publish("rzsh")
    world.git("checkout", "-q", "HEAD^")
    world.build()
    refused(capsys, world, "wrong-commit", "publish")       # main, but behind the channel


@scenario("certificates")
def refresh_moves_expires_and_nothing_else(world, capsys, monkeypatch):
    world.start(rzsh="a")
    before, files = world.toml(), world.files()
    assert world.run("refresh", now=T0 + DAY) == 0
    assert world.toml() == before | {"expires": T0 + 8 * DAY}
    assert world.files() == files


@scenario("certificates")
def an_expired_channel_fails_verify_until_refreshed(world, capsys, monkeypatch):
    world.start(rzsh="a")
    refused(capsys, world, "expired", "verify", now=T0 + 7 * DAY)
    assert world.run("refresh", now=T0 + 7 * DAY) == 0
    assert world.run("verify", now=T0 + 7 * DAY) == 0


@scenario("certificates")
def a_renewed_certificate_signs_every_current_package_again(world, capsys, monkeypatch):
    """`verify` holds every package to the newest certificate, as a machine
    that has installed one package under it does."""
    world.start(rzsh="a", steven="b")
    before, files = world.packages(), world.files()
    later = T0 + 29 * DAY
    world.certify("next", "repository", 2, later)
    refused(capsys, world, "cert-changed", "refresh", key="next", now=later)
    assert world.run("renew", key="next", now=later) == 0
    after_old_cert = T0 + 31 * DAY
    assert world.run("verify", now=later) == 0
    assert world.run("refresh", key="next", now=after_old_cert) == 0
    assert world.run("verify", now=after_old_cert) == 0, "the old certificate has expired"
    for name, was in before.items():
        now = world.packages()[name]
        assert now["path"] == was["path"].replace(".rzpkg", ".cert2.rzpkg"), "a new file name"
        assert [now[k] for k in ("version", "sequence", "units")] == [
            was[k] for k in ("version", "sequence", "units")]
        old, new = rzpkg.unpack(files[was["path"]]), rzpkg.unpack(world.files()[now["path"]])
        assert new.files == old.files
        assert new.index[184:-64] == old.index[184:-64], "the same index"
    refused(capsys, world, "same-cert", "renew", key="next", now=later)
    refused(capsys, world, "old-cert", "refresh", now=later)


@scenario("certificates")
def a_publish_under_a_renewed_certificate_renews_the_rest(world, capsys, monkeypatch):
    world.start(rzsh="a", steven="b")
    later = T0 + 29 * DAY
    world.certify("next", "repository", 2, later)
    world.land(steven="b2")
    world.publish("steven", now=later, key="next")
    assert world.packages()["rzsh"]["path"].endswith(".cert2.rzpkg")
    assert world.packages()["steven"]["path"] == f"pkgs/steven/steven-{world.version()}.rzpkg"
    assert world.run("verify", now=later) == 0


@scenario("certificates")
def a_channel_whose_certificate_expired_can_still_be_renewed(world, capsys, monkeypatch):
    """The publisher's own copy of the index says the store's is genuine."""
    world.start(rzsh="a")
    late = T0 + 40 * DAY
    world.certify("next", "repository", 2, late)
    assert world.run("renew", key="next", now=late) == 0
    assert world.run("verify", now=late) == 0


@scenario("withdrawing")
def a_withdrawn_version_is_listed_and_the_one_before_is_current(world, capsys, monkeypatch):
    world.start(rzsh="good")
    good = world.packages()["rzsh"]
    world.land(rzsh="bad")
    world.publish("rzsh")
    bad = world.packages()["rzsh"]
    withdraw = ("withdraw", "--package", "rzsh", "--version", bad["version"])
    assert world.run(*withdraw, "--reason", 'eats "files"') == 0
    repo = world.toml()
    assert repo["generation"] == 3
    assert [(w["name"], w["version"], w["reason"]) for w in repo["withdrawn"]] == [
        ("rzsh", bad["version"], 'eats "files"')]
    assert world.packages()["rzsh"] == good
    assert world.files().keys() == {good["path"]}
    assert world.run("verify") == 0
    refused(capsys, world, "withdrawn-already", *withdraw, "--reason", "again")
    # The same program from a later commit is still the bad one
    world.land()
    world.publish("rzsh")
    assert world.packages()["rzsh"] == good
    world.land(rzsh="fixed")
    world.publish("rzsh")
    assert world.packages()["rzsh"]["version"] == world.version()
    assert world.toml()["withdrawn"] == repo["withdrawn"], "the list stays"


@scenario("withdrawing")
def withdrawing_after_a_renewal_signs_the_version_before_again(world, capsys, monkeypatch):
    world.start(rzsh="good")
    world.land(rzsh="bad")
    world.publish("rzsh")
    bad = world.version()
    later = T0 + 29 * DAY
    world.certify("next", "repository", 2, later)
    assert world.run("renew", key="next", now=later) == 0
    assert world.run("withdraw", "--package", "rzsh", "--version", bad, "--reason", "bad",
                     key="next", now=later) == 0
    assert world.packages()["rzsh"]["path"].endswith(".cert2.rzpkg")
    assert world.run("verify", now=later) == 0


@scenario("withdrawing")
def withdrawing_the_only_version_removes_the_package(world, capsys, monkeypatch):
    world.start(rzsh="bad", steven="b")
    assert world.run("withdraw", "--package", "rzsh", "--version", world.version(),
                     "--reason", "bad") == 0
    assert world.packages().keys() == {"steven"}
    assert world.toml()["sets"]["base"] == []


@scenario("untrusted")
def a_package_from_linux_needs_both_builds_and_the_same_bytes(world, capsys, monkeypatch):
    world.start(rzsh="a")
    world.land(rzsh="b")
    linux = {"built_on": "linux"}
    world.build("rzsh", **linux)
    refused(capsys, world, "linux-build", "publish")
    world.reproducible(["rzsh"])
    world.land()
    compare = ("--compare", str(world.tmp / "other"))
    world.build("rzsh", **linux)
    refused(capsys, world, "no-comparison", "publish")
    world.build("rzsh", into="other", **linux)
    refused(capsys, world, "no-comparison", "publish", *compare)
    world.build("rzsh", into="other", program=b"ELF other bytes")
    refused(capsys, world, "builds-differ", "publish", *compare)
    world.build("rzsh", into="other")
    assert world.run("publish", *compare) == 0
    world.land(rzsh="c")
    world.build("rzsh")
    refused(capsys, world, "no-comparison", "publish")      # Indium's build alone


@scenario("publishing")
def a_published_file_is_never_replaced(world, capsys, monkeypatch):
    world.start(rzsh="a")
    world.land(rzsh="b")
    path = world.repo / "main" / "pkgs" / "rzsh" / f"rzsh-{world.version()}.rzpkg"
    path.write_bytes(b"something else")
    world.build("rzsh")
    refused(capsys, world, "would-overwrite", "publish")


@scenario("publishing")
def a_publish_that_stopped_before_its_index_can_be_run_again(world, capsys, monkeypatch):
    world.start(rzsh="a")
    world.land(rzsh="b")
    world.build("rzsh")

    def stop(*_):
        raise repo_store.StoreError("the network went away")

    with monkeypatch.context() as m:
        m.setattr(repo_store.DirStore, "replace", stop)
        assert world.run("publish") == 1
    assert world.toml()["generation"] == 1, "the channel still serves the old index"
    assert world.run("verify") == 0
    assert world.run("publish") == 0
    assert world.packages()["rzsh"]["version"] == world.version()


@scenario("certificates")
def a_store_that_went_back_or_was_changed_is_refused(world, capsys, monkeypatch):
    world.start(rzsh="a")
    path = world.repo / "main" / "repo.signed"
    old = path.read_bytes()
    world.land(rzsh="b")
    world.publish("rzsh")
    newest = path.read_bytes()
    path.write_bytes(old)
    refused(capsys, world, "index-older", "refresh")
    path.unlink()
    refused(capsys, world, "index-missing", "publish", "--new-channel")
    path.write_bytes(newest)
    package = world.repo / "main" / world.packages()["rzsh"]["path"]
    package.write_bytes(package.read_bytes()[:-1] + b"x")
    refused(capsys, world, "package-changed", "verify")
    world.certify("next", "repository", 2, T0)
    refused(capsys, world, "package-changed", "renew", key="next")


@scenario("publishing")
def a_channel_is_started_once_and_on_purpose(world, capsys, monkeypatch):
    world.land(rzsh="a")
    world.build("rzsh")
    refused(capsys, world, "no-channel", "publish")
    refused(capsys, world, "no-channel", "refresh")
    refused(capsys, world, "no-channel", "verify")
    assert world.run("publish", "--new-channel") == 0
    refused(capsys, world, "channel-exists", "publish", "--new-channel")


@scenario("publishing")
def a_sequence_below_the_channels_is_refused(world, capsys, monkeypatch):
    """What a shallow clone's commit count would give."""
    world.start(rzsh="a")
    world.count = -1
    world.land(rzsh="b")
    world.build("rzsh")
    refused(capsys, world, "not-newer", "publish")


@scenario("certificates")
def one_release_channels_index_is_refused_as_anothers(world, capsys, monkeypatch):
    world.land(rzsh="a")
    world.git("tag", "indium-v1.0.0")
    world.build("rzsh")
    world.certify("release", "production", 1, T0)
    assert world.run("publish", "--new-channel", channel="indium-1.0", key="release") == 0
    (world.repo / "indium-1.0").rename(world.repo / "indium-1.1")
    refused(capsys, world, "wrong-channel", "verify", channel="indium-1.1")


@scenario("certificates")
def verify_refuses_a_package_left_under_the_old_certificate(world, capsys, monkeypatch):
    world.start(rzsh="a")
    later = T0 + 29 * DAY
    world.certify("next", "repository", 2, later)
    with monkeypatch.context() as m:
        m.setattr(indium_repo.Channel, "resign", lambda _self, _name, release, _change: release)
        assert world.run("renew", key="next", now=later) == 0
    refused(capsys, world, "cert-sequence", "verify", now=later)


# --- the S3 store -------------------------------------------------------------

AWS = r'''#!{python}
"""`aws s3api` over a directory: conditional writes, ETags, and a log."""
import hashlib, json, os, pathlib, sys
root = pathlib.Path(os.environ["FAKE_S3"])
args = sys.argv[1:]
with open(root / "log", "a") as log:
    log.write(json.dumps(args) + "\n")
assert args[0] == "s3api"
op, rest = args[1], args[2:]
opts, out = {{}}, None
while rest:
    if rest[0].startswith("--"):
        opts[rest[0][2:]] = rest[1]
        rest = rest[2:]
    else:
        out = rest.pop(0)
bucket = root / opts["bucket"]
def etag(p): return '"' + hashlib.md5(p.read_bytes()).hexdigest() + '"'
def fail(code, what):
    sys.exit(f"An error occurred ({{code}}) when calling the {{what}} operation: no")
if op == "list-objects-v2":
    keys = [p.relative_to(bucket).as_posix() for p in bucket.rglob("*") if p.is_file()]
    found = [{{"Key": k}} for k in keys if k.startswith(opts["prefix"])]
    print(json.dumps({{"Contents": found}} if found else {{}}))
    sys.exit()
path = bucket / opts["key"]
if op == "get-object":
    if not path.is_file():
        fail("NoSuchKey", "GetObject")
    pathlib.Path(out).write_bytes(path.read_bytes())
    print(json.dumps({{"ETag": etag(path)}}))
elif op == "put-object":
    if "if-none-match" in opts and path.exists():
        fail("PreconditionFailed", "PutObject")
    if "if-match" in opts and (not path.exists() or etag(path) != opts["if-match"]):
        fail("PreconditionFailed", "PutObject")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pathlib.Path(opts["body"]).read_bytes())
    print(json.dumps({{"ETag": etag(path)}}))
elif op == "delete-object":
    path.unlink()
'''


def fake_s3(tmp: Path, monkeypatch) -> Path:
    """The directory that stands for S3, with the fake `aws` first on PATH."""
    root, tools = tmp / "s3", tmp / "tools"
    (root / "bucket").mkdir(parents=True)
    tools.mkdir()
    (tools / "aws").write_text(AWS.format(python=sys.executable))
    (tools / "aws").chmod(0o755)
    monkeypatch.setenv("FAKE_S3", str(root))
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    return root


@scenario("s3")
def a_channel_publishes_to_s3(world, capsys, monkeypatch):
    s3 = fake_s3(world.tmp, monkeypatch)
    world.store = "s3://bucket/indium"
    world.repo = s3 / "bucket" / "indium"
    world.start(rzsh="0")
    for i in range(1, 6):
        world.land(rzsh=str(i))
        world.publish("rzsh")
    assert world.run("verify") == 0
    assert len(world.files()) == 5, "the sixth version's publish deleted the first"
    calls = [json.loads(line) for line in (s3 / "log").read_text().splitlines()]
    puts = [c for c in calls if c[1] == "put-object"]
    assert all("--if-none-match" in c or "--if-match" in c for c in puts)
    last = [c[c.index("--key") + 1].rsplit("/", 1)[1] for c in puts[-2:]]
    assert last == [f"rzsh-{world.version()}.rzpkg", "repo.signed"], "the index goes last"


@scenario("s3")
def s3_store_keeps_what_another_publisher_wrote(world, capsys, monkeypatch):
    s3 = fake_s3(world.tmp, monkeypatch)
    store = repo_store.open_store("s3://bucket", "main", "publisher")
    assert store.get("repo.signed") is None
    store.replace("repo.signed", b"one", None)
    held = store.get("repo.signed")
    with pytest.raises(repo_store.Conflict):
        store.replace("repo.signed", b"two", None)
    store.replace("repo.signed", b"two", held.tag)
    with pytest.raises(repo_store.Conflict):
        store.replace("repo.signed", b"three", held.tag)
    store.add("pkgs/a", b"a")
    with pytest.raises(repo_store.Conflict):
        store.add("pkgs/a", b"b")
    assert store.keys("pkgs/") == ["pkgs/a"]
    assert (s3 / "bucket" / "main" / "pkgs" / "a").read_bytes() == b"a"
    log = (s3 / "log").read_text()
    assert log.count('"--profile", "publisher"') == len(log.splitlines())


@scenario("s3")
def a_failed_aws_call_is_not_an_empty_store(world, capsys, monkeypatch):
    s3 = fake_s3(world.tmp, monkeypatch)
    store = repo_store.open_store("s3://bucket", "main")
    (s3.parent / "tools" / "aws").write_text("#!/bin/sh\necho '(AccessDenied) no' >&2\nexit 254\n")
    with pytest.raises(repo_store.StoreError, match="AccessDenied"):
        store.get("repo.signed")
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(repo_store.StoreError, match="can't run"):
        store.get("repo.signed")


@scenario("s3")
def a_channels_login_reaches_that_channel_only(world, capsys, monkeypatch):
    assert indium_repo.main(["policy", "--channel", "main", "--store", "s3://b-1/indium"]) == 0
    objects, listing = json.loads(capsys.readouterr().out)["Statement"]
    assert objects["Resource"] == "arn:aws:s3:::b-1/indium/main/*"
    assert sorted(objects["Action"]) == ["s3:DeleteObject", "s3:GetObject", "s3:PutObject"]
    assert listing["Action"] == "s3:ListBucket"
    assert listing["Condition"] == {"StringLike": {"s3:prefix": "indium/main/*"}}
    for uri in ("s3://B", "s3://b-1/*", "file:x", "dir:"):
        with pytest.raises(repo_store.StoreError):
            repo_store.open_store(uri, "main")


def test_the_publisher(tmp_path, capsys):
    run_scenarios(tmp_path, capsys)
