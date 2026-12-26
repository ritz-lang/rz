"""The lx boot tests' local servers cannot hang a boot.

`test_lx_linux_boot.sh` starts `alpine_mirror.py` and `lx_net_fixture.py`
and waits for their `ready` line.  Three ways a stuck server used to hold a
boot for its whole --lifetime (AGAST #6455), each pinned here:

- a fetch from dl-cdn that stalls: `alpine_tree.fetch` gives up after a
  bounded number of timed-out tries, and leaves no `.part` behind;
- a server whose `ready` line nobody reads any more: printing it breaks the
  pipe, and the server must exit then, not wait out its lifetime Timer;
- a server that never says `ready`: `server_ready.sh`'s `await_ready`
  stops it within its deadline and fails, instead of waiting for it.

Nothing here touches the network: the mirror's cache is seeded and every
fetch goes to a loopback server.  Each test is a table (case_table), to
keep the tools/ suite under its collected-test cap.
"""

from __future__ import annotations

import http.server
import importlib.util
import io
import socket
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import pytest
from case_table import assert_rows

pytestmark = pytest.mark.integration

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"
SERVER_READY = TOOLS / "server_ready.sh"

# Far longer than any test may take: a server that waits out its lifetime
# fails the test's own deadline instead.
LIFETIME = 120


@pytest.fixture
def alpine(tmp_path, monkeypatch):
    """alpine_tree with its cache under tmp_path and short fetch limits."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    spec = importlib.util.spec_from_file_location("alpine_tree_fetch_under_test", TOOLS / "alpine_tree.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "FETCH_TIMEOUT", 0.5)
    monkeypatch.setattr(mod, "FETCH_BACKOFF", 0)
    return mod


class Origin(http.server.ThreadingHTTPServer):
    """A loopback dl-cdn: answers each request with the next of `replies`
    (a status, a body and the length it claims), the last one repeating."""

    daemon_threads = True

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = 0
        super().__init__(("127.0.0.1", 0), OriginHandler)

    def url(self):
        return "http://127.0.0.1:%d/pkg.apk" % self.server_address[1]


class OriginHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        status, body, length = server.replies[min(server.requests, len(server.replies) - 1)]
        server.requests += 1
        self.send_response(status)
        self.send_header("Content-Length", str(length))
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Stalled:
    """A loopback port that accepts connections and never answers."""

    requests = None

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)

    def url(self):
        return "http://127.0.0.1:%d/pkg.apk" % self.sock.getsockname()[1]

    def shutdown(self):
        pass

    def server_close(self):
        self.sock.close()


def origin(*replies):
    server = Origin([reply if len(reply) == 3 else reply + (len(reply[1]),) for reply in replies])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_fetch(alpine, tmp_path):
    """Each row: the server, then the body fetch leaves in dest (None: none,
    and no .part either), the error it exits with, and the requests made
    (None: not counted)."""
    tries = alpine.FETCH_TRIES

    def check(name, start, body, error, requests):
        server = start()
        dest = tmp_path / name / "pkg.apk"
        dest.parent.mkdir()
        outcome = []

        def run():
            try:
                outcome.append(("ok", alpine.fetch(server.url(), str(dest))))
            except SystemExit as e:
                outcome.append(("exit", str(e)))

        # A fetch with no timeout is still blocked when the join gives up.
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(tries * 0.5 + 5)
        server.shutdown()
        server.server_close()
        assert not worker.is_alive(), "the fetch is still waiting on the server"
        if error is None:
            assert outcome == [("ok", str(dest))]
            assert dest.read_bytes() == body
        else:
            assert outcome[0][0] == "exit" and error in outcome[0][1], outcome
            assert list(dest.parent.iterdir()) == []
        assert requests is None or server.requests == requests

    assert_rows(check, [(row[0], row) for row in [
        ("body", lambda: origin((200, b"apk bytes")), b"apk bytes", None, 1),
        ("5xx-retried", lambda: origin((503, b"busy"), (200, b"apk bytes")), b"apk bytes", None, 2),
        ("4xx-not-retried", lambda: origin((404, b"no such file")), None, "404", 1),
        ("truncated", lambda: origin((200, b"apk by", 9)), None, "IncompleteRead", tries),
        ("stalled", Stalled, None, "timed out", None),
    ]])


def test_two_fetches_of_one_file_at_once(alpine, tmp_path, monkeypatch):
    """Two boots' makes fetch the same cache file together: neither may
    write into or rename the other's partial file. Each response is read
    only once both fetches have opened theirs, so with one shared name the
    second rename finds it gone and fetches again."""
    both_open = threading.Barrier(2, timeout=10)
    calls = []

    class Response(io.BytesIO):
        def read(self, *args):
            both_open.wait()
            return super().read(*args)

    def urlopen(url, timeout=None):
        calls.append(url)
        return Response(b"apk bytes")

    monkeypatch.setattr(alpine.urllib.request, "urlopen", urlopen)
    dest = tmp_path / "pkg.apk"
    outcome = []
    workers = [threading.Thread(target=lambda: outcome.append(alpine.fetch("http://origin/pkg.apk", str(dest))),
                                daemon=True) for _ in range(2)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(20)
    assert outcome == [str(dest), str(dest)]
    assert dest.read_bytes() == b"apk bytes"
    assert len(calls) == 2, "a fetch lost its partial file to the other and fetched again"
    assert list(tmp_path.glob("*.part")) == []


def tgz(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def mirror_argv(tmp_path):
    """alpine_mirror.py serve on an ephemeral port with a long lifetime,
    serving one package from a seeded cache, and its environment."""
    cache = tmp_path / "cache" / "ritz" / "alpine"
    cache.mkdir(parents=True)
    index = tgz({"APKINDEX": b"P:hello\nV:1.0-r0\n\n"})
    for repo in ("main", "community"):
        (cache / ("APKINDEX-v3.25-" + repo + ".tar.gz")).write_bytes(index)
    (cache / "hello-1.0-r0.apk").write_bytes(b"apk bytes")
    rootfs = tmp_path / "minirootfs.tar.gz"
    rootfs.write_bytes(tgz({"etc/alpine-release": b"3.25.0\n", "lib/apk/db/installed": b"P:musl\nV:1-r0\n\n"}))
    argv = [sys.executable, "-I", str(TOOLS / "alpine_mirror.py"), "serve", "--port", "0",
            "--log", str(tmp_path / "mirror.log"), "--minirootfs", str(rootfs),
            "--lifetime", str(LIFETIME), "hello"]
    return argv, {"XDG_CACHE_HOME": str(tmp_path / "cache"), "PATH": "/usr/bin:/bin"}


def fixture_argv(tmp_path):
    """lx_net_fixture.py serve likewise (it needs openssl and git, as the
    boot test does)."""
    tmp_path.mkdir()
    certs = str(tmp_path / "certs")
    subprocess.run([sys.executable, "-I", str(TOOLS / "lx_net_fixture.py"), "certs", certs], check=True)
    argv = [sys.executable, "-I", str(TOOLS / "lx_net_fixture.py"), "serve", "--certs", certs, "--port", "0",
            "--log", str(tmp_path / "fixture.log"), "--lifetime", str(LIFETIME)]
    return argv, None


def test_a_server_whose_ready_line_is_not_read_exits(tmp_path):
    """Each server, once read to its `ready` line (so the deaf run fails for
    the broken pipe, not for a server that never starts), then run with
    nobody reading its stdout (the boot script's `read -t` timed out): it
    must exit, not wait out its lifetime Timer."""

    def deaf(name, make):
        argv, env = make(tmp_path / name)
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
        try:
            assert proc.stdout.readline().startswith("ready"), proc.stderr.read()
        finally:
            proc.kill()
            proc.wait()
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        proc.stdout.close()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise AssertionError("it waited out its lifetime Timer") from None

    assert_rows(deaf, [("mirror", ("mirror", mirror_argv)), ("fixture", ("fixture", fixture_argv))])


AWAIT = """
    . "$1"
    exec 4< <(exec sh -c "$2")
    pid=$!
    await_ready "$pid" 4 "$3"
    rc=$?
    exec 4<&-
    if kill -0 "$pid" 2>/dev/null; then echo "still running"; kill "$pid"; fi
    echo "rc=$rc"
"""


def test_await_ready():
    """Each row: a server (a shell command) started as the boot script starts
    its servers, await_ready's SECONDS and READY_GRACE, then what the run
    reports (whether the server outlived await_ready, its status)."""

    def check(server, seconds, grace, want):
        start = time.monotonic()
        out = subprocess.run(["bash", "-c", AWAIT, "bash", str(SERVER_READY), server, str(seconds)],
                             capture_output=True, text=True, timeout=60,
                             env={"READY_GRACE": str(grace), "PATH": "/usr/bin:/bin"})
        assert out.stdout.strip() == want
        assert time.monotonic() - start < 10

    assert_rows(check, [
        ("ready", ("echo ready /alpine/main; exec sleep 60", 5, 10, "still running\nrc=0")),
        ("never-ready", ("exec sleep 60", 1, 10, "rc=143")),
        ("exits-3", ("exit 3", 30, 10, "rc=3")),
        # The mirror's port-taken exit: stdout closes a moment before the
        # status (3) the boot script reports as a setup error.
        ("exits-3-after-eof", ("exec >&-; sleep 0.5; exit 3", 30, 10, "rc=3")),
        ("lingers-after-eof", ("exec >&-; exec sleep 60", 30, 1, "rc=143")),
        ("says-something-else", ("echo starting; exec sleep 60", 30, 1, "rc=143")),
        ("exits-0-unready", ("echo bye", 30, 10, "rc=1")),
    ])
