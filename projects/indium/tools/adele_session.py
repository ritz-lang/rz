#!/usr/bin/env python3
"""Drive `adele agent` rooms on Harland against the hermetic stand-in.

    adele_session.py LOG TIMEOUT PORT CA_PEM -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
lease, then starts ROOMS `adele agent`s in the background, one room each.
Each adele joins projects/adele/tools/standin.py (the Adele server and the
Claude API in one TLS server on the host's 127.0.0.1, the guest's 10.0.2.2)
and starts its own steven. Then ROUNDS rounds: a chat to every room, and
each room's turn must end in `pong <n>` within TURN_S. Every turn's
steven connects to the API over TLS twice (the tool_use, then the answer)
and runs the Bash tool once, so a turn exercises steven's connect and its
spawns. After each round the shell samples /sys/net/procs and /sys/proc,
and runs a program and a pipeline, which need a process slot and a pipe.

Checks, each one PASS or FAIL line:
  every adele joins its room
  every turn of every room is answered within TURN_S (a lost connect
    answer costs steven its 120 s connect timeout, and the turn fails)
  the shell can still start a program and a pipeline after each round
  the process count after the last round is no higher than after the
    first: nothing a turn starts outlives it

Exit 0 when every check passed, 1 otherwise, 3 when QEMU could not start.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import http.client

HARLAND_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "harland", "tools")
sys.path.insert(0, os.path.abspath(HARLAND_TOOLS))
from shell_session import (  # noqa: E402
    Console, NETD_CONFIGURED, PROMPT, _lines, _listing, _ok, before_prompt,
)

ROOMS = int(os.environ.get("ADELE_ROOMS", "3"))
ROUNDS = int(os.environ.get("ADELE_ROUNDS", "5"))
# Longer than one turn takes, shorter than steven's 120 s connect timeout
# plus a turn: a turn that waits out a connect fails.
TURN_S = float(os.environ.get("ADELE_TURN_S", "100"))
JOIN_S = 120.0
STANDIN_HOST = os.environ.get("STANDIN_HOST", "10.0.2.2")


class Standin:
    """The stand-in's test endpoints, over TLS to the host's loopback."""

    def __init__(self, port: int, ca_pem: str):
        self.port = port
        self.ctx = ssl.create_default_context(cafile=ca_pem)
        self.ctx.check_hostname = False     # the leaf names 10.0.2.2, the guest's view

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        conn = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.ctx, timeout=10)
        try:
            data = json.dumps(body).encode() if body is not None else None
            headers = {"Content-Type": "application/json"} if data else {}
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            return json.loads(resp.read() or b"{}")
        finally:
            conn.close()

    def stats(self) -> dict:
        return self.call("GET", "/standin/stats")

    def replies(self, room: str) -> list[str]:
        return self.call("GET", f"/standin/replies?room={room}").get("replies", [])

    def chat(self, room: str, text: str) -> int:
        return int(self.call("POST", "/standin/chat", {"room": room, "text": text}).get("delivered", 0))


def room_name(i: int) -> str:
    return f"r{i + 1}"


def wait_until(check, limit_s: float, step_s: float = 1.0):
    """check()'s first true value within limit_s, or None."""
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        got = check()
        if got:
            return got
        time.sleep(step_s)
    return None


def proc_count(lines: list[str]) -> int | None:
    """The pids an `ls /sys/proc` listed."""
    pids = [w.rstrip("/") for line in lines for w in line.split() if w.rstrip("/").isdigit()]
    return len(pids) if pids else None


def session(run, standin: Standin) -> int:
    rc = 0
    setup = [
        "export SSL_CERT_FILE=/etc/standin/ca.pem",
        f"export ANTHROPIC_BASE_URL=https://{STANDIN_HOST}:{standin.port}",
        f"export ADELE_SERVER=wss://{STANDIN_HOST}:{standin.port}",
        "export ADELE_TOKEN_FILE=/etc/standin/adele-token",
        "export STEVEN_ACCOUNT=/etc/standin/account.env",
        "export STEVEN_CONFIG_DIR=/tmp/steven",
        "export HOME=/tmp",
    ]
    for line in setup:
        run(line, None)
    for i in range(ROOMS):
        room = room_name(i)
        # rzsh backgrounds only a simple command: the redirections go inside.
        run(f"rzsh -c 'adele agent --room {room} --model haiku > /tmp/adele-{room}.log 2>&1' &", None)

    joined = wait_until(lambda: standin.stats().get("ws_open", 0) >= ROOMS, JOIN_S)
    rc |= _ok(bool(joined), f"{ROOMS} adele agents join their rooms on the stand-in",
              json.dumps(standin.stats()).encode())
    if not joined:
        for i in range(ROOMS):
            run(f"cat /tmp/adele-{room_name(i)}.log", None)
        return 1

    first_procs = None
    procs = None
    for rnd in range(1, ROUNDS + 1):
        before = {room_name(i): len(standin.replies(room_name(i))) for i in range(ROOMS)}
        started = time.monotonic()
        for i in range(ROOMS):
            standin.chat(room_name(i), f"round {rnd}: run the tool, then say pong")
        for i in range(ROOMS):
            room = room_name(i)
            left = TURN_S - (time.monotonic() - started)
            got = wait_until(lambda: len(standin.replies(room)) > before[room], max(left, 1.0))
            answer = standin.replies(room)[-1] if got else ""
            rc |= _ok(answer.startswith("pong "),
                      f"round {rnd}, room {room}: steven's turn is answered within {TURN_S:.0f}s",
                      answer.encode())
        took = time.monotonic() - started
        print(f"INFO: round {rnd} took {took:.1f}s")
        run("cat /sys/net/procs", None)
        lines = run("ls /sys/proc", None)
        procs = proc_count(lines or [])
        if rnd == 1:
            first_procs = procs
        print(f"INFO: round {rnd}: {procs} processes")
        spawned = run("cat /sys/cpu/count", None) or []
        rc |= _ok(any(line.strip().isdigit() for line in spawned),
                  f"round {rnd}: the shell still starts a program",
                  "\n".join(spawned).encode())
        piped = run("cat /sys/cpu/count | cat", None) or []
        rc |= _ok(any(line.strip().isdigit() for line in piped),
                  f"round {rnd}: the shell still runs a pipeline",
                  "\n".join(piped).encode())

    rc |= _ok(first_procs is not None and procs is not None and procs <= first_procs,
              f"no process outlives its turn ({first_procs} after round 1, {procs} after round {ROUNDS})",
              b"")
    if rc != 0:
        for i in range(ROOMS):
            run(f"cat /tmp/adele-{room_name(i)}.log", None)
    return rc


def main(argv: list[str]) -> int:
    if len(argv) < 6 or argv[4] != "--":
        print("usage: adele_session.py LOG TIMEOUT PORT CA_PEM -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    standin = Standin(int(argv[2]), argv[3])
    qemu = argv[5:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_adele_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={sock_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3

    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            print("FAIL: QEMU never connected its serial port")
            return 1
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if con.expect(PROMPT, timeout) is None:
                print(f"FAIL: no rzsh prompt within {timeout:.0f}s")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            time.sleep(1.0)

            def run(command: str, _what) -> list[str] | None:
                con.type_line(command)
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    return None
                lines = _listing(_lines(before_prompt(out)))
                for line in lines:
                    print(f"  | {line}")
                return lines

            return session(run, standin)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(sock_path)
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
