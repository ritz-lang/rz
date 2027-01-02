"""The host servers, repositories and accounts a session suite's guest uses.

A `Host` is one boot's worth of them: `work` is a scratch directory, `image`
the mkinitramfs.py arguments that put the guest's side in the image, and
each FIXTURES entry starts one fixture and leaves what a test needs on the
Host (its ports, logs and paths). Every server is on the host's loopback,
which QEMU's user network gives the guest as 10.0.2.2. Nothing outlives
`Host.stop`.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import services_session
import shutdown_session
from deckard_session import AUTH_SECRET_ENV, AUTH_USER, git
from session_guest import free_port
from ssh_elevation_session import INSTALLED, MANIFEST, SERVICE, SHARED
from ssh_logins_session import LONERS, loner_manifest

TOOLS = Path(__file__).resolve().parent
PROJECTS = TOOLS.parents[1]
ROOT = PROJECTS.parent
HOST_ADDRESS = "10.0.2.2"
# What each DNS fixture answers an A question with: the default one the
# host itself, so a name also reaches the host's servers; the other an
# address (TEST-NET-1) only it gives, so an answer shows who was asked.
DEFAULT_ANSWER = HOST_ADDRESS
CORP_ANSWER = "192.0.2.2"
SLIRP = "user,id=net0"
STORAGE_BYTES = 256 << 20
# The disk served_pool leaves to a service, and where on the bus it is.
SERVED_BYTES = 256 << 20
SERVED_SLOT = "09.0"
# The accounts ssh logs in to, and the administrator who makes them: each
# one's name is also its password.
ACCOUNT = "harland"
SECOND = "jimmy"
ADMIN = "operator"

DNS_READY = r"^fixture: listening on 127\.0\.0\.1:(\d+),"
DNS_ON_V6 = "fixture: also on [::1]:{port} over UDP"
STALLED_READY = r"^stalled: listening on 127\.0\.0\.1:(\d+),"
PORT_LINE = r"^(\d+)$"

# The long timeout keeps lookups at stalled_dns's server hanging while another
# name is asked for, and for longer than svcd waits for a Ping (resolvd.toml).
SLIRP_RESOLVE = """\
[default]
servers = ["{host}:{default}"]
timeout = 6500

[[profile]]
id = 1
name = "corp"
rules = ["example.test"]
servers = ["{host}:{corp}"]
"""
# fakelan's servers (projects/fakelan/lib/lan.ritz); the default is the lease's.
LAN_RESOLVE = """\
[[rule]]
suffix = "split.test"
servers = ["10.0.2.6"]

[[profile]]
id = 1
name = "corp"
rules = ["corp.test"]
servers = ["10.0.2.5"]
"""


class FixtureFailed(Exception):
    """A fixture could not be made or started."""


@dataclass
class ServerLog:
    """A server's log, read from where a test began: the server is shared,
    and earlier tests' lines are not this one's."""
    path: Path
    start: int = 0

    def mark(self) -> ServerLog:
        return ServerLog(self.path, self.path.stat().st_size)

    def text(self) -> str:
        with open(self.path, "rb") as f:
            f.seek(self.start)
            return f.read().decode(errors="replace")


class Host:
    """One boot's fixtures. `bin_dir` holds the image's programs; `timeout`
    caps each server's start."""

    def __init__(self, work: Path, bin_dir: Path, timeout: float):
        self.work = work
        self.bin_dir = bin_dir
        self.timeout = timeout
        self.image: list[str] = []
        self.netdev = SLIRP
        self.disks: list[str] = []      # QEMU's arguments for more disks
        self.procs: list[subprocess.Popen] = []
        self.kernel_words: list[str] = []   # of the command line, before its `--`

    def server(self, name: str, argv: list, ready: str, cwd: Path | None = None
               ) -> tuple[re.Match, ServerLog]:
        """Start `argv`, its output in `name`.log, and wait for the line
        `ready` matches."""
        log = self.work / f"{name}.log"
        with open(log, "wb") as out:
            proc = subprocess.Popen([str(a) for a in argv], stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=subprocess.STDOUT, cwd=cwd)
        self.procs.append(proc)
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            running = proc.poll() is None
            text = log.read_text(errors="replace")
            if m := re.search(ready, text, re.M):
                return m, ServerLog(log)
            if not running:
                raise FixtureFailed(f"{name} exited {proc.returncode} before it listened\n{text}")
            time.sleep(0.05)
        raise FixtureFailed(f"{name} did not listen within {self.timeout:.0f}s\n"
                            f"{log.read_text(errors='replace')}")

    def run(self, argv: list, stdin: str | None = None, env: dict | None = None) -> None:
        """Run a command that prepares a fixture."""
        r = subprocess.run([str(a) for a in argv], input=stdin, env=env, text=True,
                           capture_output=True)
        if r.returncode != 0:
            raise FixtureFailed(f"`{' '.join(map(str, argv))}` exited {r.returncode}\n"
                                f"{r.stdout}{r.stderr}")

    def add_file(self, src: Path, dest: str) -> None:
        self.image += ["--file", f"{src}:{dest}"]

    def add_dir(self, src: Path, dest: str) -> None:
        self.image += ["--dir", f"{src}:{dest}"]

    def stop(self) -> None:
        for proc in self.procs:
            proc.send_signal(signal.SIGTERM)
        for proc in self.procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def built(path: Path) -> Path:
    if not path.is_file():
        raise FixtureFailed(f"not built: {path}")
    return path


def _lifetime(h: Host) -> int:
    """How long a server that ends by itself lives: longer than any suite."""
    return int(h.timeout) * 60


def dns(h: Host) -> None:
    """Two DNS fixtures, resolvd's default and its `corp` profile's."""
    fixture = built(PROJECTS / "dns/build/debug/fixture")
    m, h.default_dns = h.server("dns-default", [fixture, 0, DEFAULT_ANSWER], DNS_READY)
    h.default_port = int(m[1])
    m, h.corp_dns = h.server("dns-corp", [fixture, 0, CORP_ANSWER], DNS_READY)
    h.corp_port = int(m[1])
    h.dns_on_v6 = DNS_ON_V6.format(port=h.corp_port) in h.corp_dns.text()
    conf = h.work / "resolve.toml"
    conf.write_text(SLIRP_RESOLVE.format(host=HOST_ADDRESS, default=h.default_port,
                                         corp=h.corp_port))
    h.add_file(conf, "/etc/resolve.toml")


def stalled_dns(h: Host) -> None:
    """A DNS server that truncates over UDP and never answers a SYN."""
    m, h.stalled_dns = h.server("dns-stalled", [sys.executable, "-I", "-u", TOOLS / "stalled_dns.py"],
                                STALLED_READY)
    h.stalled_port = int(m[1])


def lan(h: Host) -> None:
    """fakelan in place of the user network: its lease names the default
    DNS server, and resolvd's file adds a split rule and a profile."""
    fakelan = built(PROJECTS / "fakelan/build/debug/fakelan")
    listen, guest = free_port(), free_port()
    _, h.lan = h.server("fakelan", [fakelan, listen, guest], "^fakelan: listening")
    h.netdev = (f"dgram,id=net0,local.type=inet,local.host=127.0.0.1,local.port={guest},"
                f"remote.type=inet,remote.host=127.0.0.1,remote.port={listen}")
    conf = h.work / "resolve.toml"
    conf.write_text(LAN_RESOLVE)
    h.add_file(conf, "/etc/resolve.toml")


def hello(h: Host) -> None:
    """A plain HTTP server with one file."""
    www = h.work / "www"
    www.mkdir()
    (www / "hello").write_text("hello from the host\n")
    m, h.hello_log = h.server("http", [sys.executable, "-I", "-u", "-m", "http.server", "--bind",
                                       "127.0.0.1", "--directory", www, 0],
                              r"^Serving HTTP on .* port (\d+) ")
    h.hello_port = int(m[1])


def pages(h: Host) -> None:
    """tempest's page server: a redirect, a gzipped page and a 404."""
    m, _ = h.server("pages", [sys.executable, "-I", ROOT / "projects/tempest/test/page_server.py",
                              "--lifetime", _lifetime(h)], PORT_LINE)
    h.page_port = int(m[1])


def _key(h: Host, stem: str) -> Path:
    key = h.work / f"{stem}.key"
    h.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", key])
    return key


def _authority(h: Host, stem: str, name: str) -> None:
    """A throwaway CA: `stem`.pem and `stem`.key."""
    h.run(["openssl", "req", "-new", "-x509", "-key", _key(h, stem), "-out",
           h.work / f"{stem}.pem", "-days", "2", "-subj", f"/CN={name}"])


def _leaf(h: Host, ca: str, stem: str, name: str, serial: int, dns_name: bool) -> None:
    """A certificate for `name` signed by `ca`; `dns_name` also makes it the
    leaf's one subjectAltName."""
    h.run(["openssl", "req", "-new", "-key", _key(h, stem), "-out", h.work / f"{stem}.csr",
           "-subj", f"/CN={name}"])
    extra = []
    if dns_name:
        ext = h.work / f"{stem}.ext"
        ext.write_text(f"subjectAltName = DNS:{name}\n")
        extra = ["-extfile", ext]
    h.run(["openssl", "x509", "-req", "-in", h.work / f"{stem}.csr", "-CA", h.work / f"{ca}.pem",
           "-CAkey", h.work / f"{ca}.key", "-set_serial", serial, *extra,
           "-out", h.work / f"{stem}.pem", "-days", "2"])


def grab(h: Host) -> None:
    """grab's HTTP and HTTPS fixture, its leaf issued to 10.0.2.2."""
    _authority(h, "grab-ca", "Ritz Grab Boot CA")
    _leaf(h, "grab-ca", "grab-leaf", HOST_ADDRESS, 1, dns_name=False)
    script = ROOT / "projects/grab/test/tls_fixture_server.py"
    m, _ = h.server("grab", [sys.executable, "-u", script.name,
                             "--cert", h.work / "grab-leaf.pem", "--key", h.work / "grab-leaf.key",
                             "--ca", h.work / "grab-ca.pem", "--lifetime", _lifetime(h)],
                    r"^(\d+)\n(\d+)$", cwd=script.parent)
    h.grab_http, h.grab_tls = int(m[1]), int(m[2])


@dataclass
class Repo:
    """A repository a server hands out, and the clone it was made from."""
    bare: Path
    src: Path


def _repo(h: Host, name: str) -> Repo:
    """A slice of this monorepo in two commits, with a script and symlinks."""
    src, bare = h.work / f"{name}-src", h.work / f"{name}-served" / "repo.git"
    src.mkdir()
    bare.parent.mkdir()
    archive = subprocess.Popen(["git", "-C", ROOT, "archive", "HEAD", "projects/deckard/lib/object",
                                "projects/deckard/docs", "projects/grab/lib"],
                               stdout=subprocess.PIPE)
    unpacked = subprocess.run(["tar", "-x", "-C", src], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() != 0 or unpacked.returncode != 0:
        raise FixtureFailed("git archive of the served slice failed")
    (src / "AGENTS.md").write_text("# Agents\n\nThe file CLAUDE.md links to.\n")
    (src / "CLAUDE.md").symlink_to("AGENTS.md")
    (src / "grablib").symlink_to("projects/grab/lib")
    git("init", "-q", "-b", "main", cwd=src)
    git("add", "-A", cwd=src)
    git("commit", "-q", "-m", "slice of the monorepo", cwd=src)
    with open(src / "projects/deckard/docs/DESIGN.md", "a") as f:
        f.write("\n# edited by the second commit\n")
    (src / "run.sh").write_text("#!/bin/sh\necho hello\n")
    (src / "run.sh").chmod(0o755)
    git("add", "-A", cwd=src)
    git("commit", "-q", "-m", "edit a file, add a script", cwd=src)
    git("clone", "-q", "--bare", str(src), str(bare))
    return Repo(bare, src)


def git_http(h: Host) -> None:
    """`git http-backend` over http, over TLS as git.corp.test, over TLS as
    another name and behind Basic auth, and a server with the CA's bundle."""
    h.http_repo = _repo(h, "http")
    git("-C", str(h.http_repo.bare), "config", "http.receivepack", "true")
    _authority(h, "git-ca", "Ritz Deckard Boot CA")
    _leaf(h, "git-ca", "git-leaf", "git.corp.test", 1, dns_name=True)
    _leaf(h, "git-ca", "git-other", "elsewhere.corp.test", 2, dns_name=True)
    secret = secrets.token_hex(16)
    os.environ[AUTH_SECRET_ENV] = secret
    shared = h.work / "git-ca-served"
    shared.mkdir()
    (shared / "ca.pem").write_bytes((h.work / "git-ca.pem").read_bytes())
    (shared / "credential-answer").write_text(f"username={AUTH_USER}\npassword={secret}\n")
    backend = [sys.executable, "-u", ROOT / "projects/deckard/test/http_backend_server.py",
               h.http_repo.bare.parent, "--lifetime", _lifetime(h)]

    def tls(stem: str) -> list:
        return ["--tls", h.work / f"{stem}.pem", h.work / f"{stem}.key"]

    def port(name: str, argv: list) -> int:
        return int(h.server(f"git-{name}", argv, PORT_LINE)[0][1])

    # In deckard_session's order: http, tls, other, ca, auth.
    h.git_ports = (port("http", backend),
                   port("tls", [*backend, *tls("git-leaf")]),
                   port("other", [*backend, *tls("git-other")]),
                   port("ca", [sys.executable, TOOLS / "static_server.py", shared, _lifetime(h)]),
                   port("auth", [*backend, "--basic", f"{AUTH_USER}:{secret}"]))


def git_ssh(h: Host) -> None:
    """OpenSSH's sshd serving a repository; the image holds the key it
    authorizes and its host key."""
    h.ssh_repo = _repo(h, "ssh")
    work = h.work / "git-sshd"
    work.mkdir()
    m, _ = h.server("git-ssh", [sys.executable, "-I", ROOT / "projects/ssh/test/harness/harness.py",
                                "serve", "--workdir", work],
                    r"^PORT (\d+)\nKEY (.*)\nUSER (.*)\n(?:.*\n)*?READY$")
    h.git_ssh_port, h.git_ssh_user = int(m[1]), m[3]
    h.git_sshd_log = ServerLog(work / "sshd.log")
    kind, key = (work / "host_ed25519.pub").read_text().split()[:2]
    known = h.work / "known_hosts"
    known.write_text(f"[{HOST_ADDRESS}]:{h.git_ssh_port} {kind} {key}\n")
    h.add_file(Path(m[2]), "/keys/id_ed25519")
    h.add_file(known, "/etc/skel/guest/.ssh/known_hosts")


def account(h: Host) -> None:
    """The accounts, and a key each: `good`, which ACCOUNT authorizes,
    `second`, which SECOND does, `admin`, which ADMIN does, and `bad`, which
    nobody does."""
    adduser = built(PROJECTS / "authd/build/debug/adduser")
    store = h.work / "authd"
    store.mkdir()
    h.run([adduser, "--store", store, "--admin", ADMIN], stdin=f"{ADMIN}\n")
    for name in (ACCOUNT, SECOND):
        h.run([adduser, "--store", store, "--as", ADMIN, name], stdin=f"{name}\n{ADMIN}\n")
    h.good_key, h.second_key, h.admin_key, h.bad_key = (
        h.work / name for name in ("good", "second", "admin", "bad"))
    for key in (h.good_key, h.second_key, h.admin_key, h.bad_key):
        h.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", key.name, "-f", key])
    h.add_dir(store, "/etc/authd")
    # init copies it into the home, which a storage disk would hide.
    for key, name in ((h.good_key, ACCOUNT), (h.second_key, SECOND), (h.admin_key, ADMIN)):
        h.add_file(key.with_suffix(".pub"), f"/etc/sshd/authorized_keys/{name}")


def beacon(h: Host) -> None:
    """A system service that only waits, for a session to stop and start."""
    manifest = h.work / f"{SERVICE}.toml"
    manifest.write_text(MANIFEST)
    h.add_file(manifest, f"/etc/services/{SERVICE}.toml")


def loners(h: Host) -> None:
    """Services that ask svcd for what only a login may."""
    for name in LONERS:
        manifest = h.work / f"{name}.toml"
        manifest.write_text(loner_manifest(name))
        h.add_file(manifest, f"/etc/services/{name}.toml")


def scheduled(h: Host) -> None:
    """A client of the updater and a one-shot with a timer, beside the
    image's own services."""
    for name, text in services_session.MANIFESTS.items():
        manifest = h.work / f"{name}.toml"
        manifest.write_text(text)
        h.add_file(manifest, f"/etc/services/{name}.toml")


def ending(h: Host) -> None:
    """The services whose stop shutdown_session.py watches."""
    for name, text in shutdown_session.MANIFESTS.items():
        manifest = h.work / f"{name}.toml"
        manifest.write_text(text)
        h.add_file(manifest, f"/etc/services/{name}.toml")


def silent_channel(h: Host) -> None:
    """The machine follows a channel whose server takes connections and
    never answers."""
    h.silent = socket.create_server(("127.0.0.1", 0))
    conf = h.work / "repo.toml"
    conf.write_text(f'url = "https://{HOST_ADDRESS}:{h.silent.getsockname()[1]}"\n'
                    'channel = "main"\n')
    h.add_file(conf, "/etc/packages/repo.toml")


def storage(h: Host) -> None:
    """A blank disk, which the boot makes its pool: /var and /home are kept."""
    disk = h.work / "storage.img"
    with open(disk, "wb") as f:
        f.truncate(STORAGE_BYTES)
    h.disks += ["-drive", f"file={disk},format=raw,if=none,id=storage",
                "-device", "virtio-blk-pci,drive=storage,disable-legacy=on"]


def served_pool(h: Host) -> None:
    """A blank disk the kernel leaves to goliathd, a service of the image
    that makes a pool on it and serves that."""
    disk, manifest = h.work / "service.img", h.work / f"{shutdown_session.STORE}.toml"
    with open(disk, "wb") as f:
        f.truncate(SERVED_BYTES)
    h.disks += ["-drive", f"file={disk},format=raw,if=none,id=service", "-device",
                f"virtio-blk-pci,drive=service,addr={SERVED_SLOT},disable-legacy=on,"
                "iommu_platform=on"]
    h.kernel_words.append(f"service-disk=00:{SERVED_SLOT}")
    manifest.write_text(shutdown_session.STORE_MANIFEST)
    h.add_file(manifest, f"/etc/services/{shutdown_session.STORE}.toml")


def installable(h: Host) -> None:
    """In SHARED, a system service for a session to install: INSTALLED, a
    copy of sleep, signed by a development chain the image trusts."""
    manifest = PROJECTS / f"harland/svc/test/fixtures/services_install/{INSTALLED}.toml"
    binary = built(h.bin_dir / "sleep.elf")
    keys, index, signed = h.work / "keys", h.work / f"{INSTALLED}.index", h.work / f"{INSTALLED}.sig"
    pkgkeys = [sys.executable, TOOLS / "pkgkeys.py"]
    h.run([*pkgkeys, "dev-root", "--dir", keys])
    index.write_text(f'service = "{INSTALLED}"\nsha256 = "{_sha256(binary)}"\n'
                     f'manifest = "{_sha256(manifest)}"\n')
    h.run([*pkgkeys, "sign-index", "--cert", keys / "release.cert",
           "--signer", f"file:{keys / 'release.key'}", "--index", index, "--out", signed])
    h.image += ["--dev-keys", str(keys)]
    for src, name in ((manifest, f"{INSTALLED}.toml"), (binary, INSTALLED),
                      (signed, f"{INSTALLED}.sig")):
        h.add_file(src, f"{SHARED}/{name}")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def link_inputs(h: Host) -> None:
    """What a build on the guest links and imports, at its image paths."""
    ritz = PROJECTS / "ritz"
    h.add_file(built(ritz / "runtime/ritz_start.harland.x86_64.o"), "/lib/ritz_start.o")
    h.add_file(built(ritz / "runtime/harland/linker_pie.ld"), "/lib/linker_pie.ld")
    h.add_dir(ritz / "ritzlib", "/share/ritzlib")


def rz_workspace(h: Host) -> None:
    """The three-package workspace the guest's rz lists and builds."""
    h.add_dir(PROJECTS / "rz/testdata/fixtures/harland-workspace", "/test/rz-workspace")


def isr_stubs(h: Host) -> None:
    """A kernel .s and the object the host's razm makes of it."""
    source = ROOT / "projects/razm/tests/corpus/kernel/isr_stubs.s"
    made = h.work / "isr_stubs.linux.o"
    h.run([built(PROJECTS / "razm/build/debug/razm"), "--64", "-o", made, source])
    h.add_file(source, "/lib/isr_stubs.s")
    h.add_file(made, "/lib/isr_stubs.linux.o")


def compiler_sources(h: Host) -> None:
    """The compiler's source tree and its manifest at /src/rz."""
    out = h.work / "selfhost"
    stage = TOOLS / "selfhost_src.py"
    h.run([sys.executable, stage, "stage", "--root", ROOT, "--out", out])
    h.run([sys.executable, stage, "check", out / "rz"])
    h.add_dir(out / "rz", "/src/rz")
