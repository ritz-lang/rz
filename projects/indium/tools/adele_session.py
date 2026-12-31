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

After each round the shell also reads /sys/pool: the kernel's system-wide
pools (pipes, processes, jobs, net exchanges, shm objects, channels), each
`<in use> <cap>`.

ADELE_SCENARIO picks what a turn meets:
  answer      (default) the stand-in answers; every turn must end `pong <n>`
  dead-api    the API's address answers nothing (DEAD_HOST): steven's
              connect never completes
  silent-api  the API's port accepts and never speaks (STANDIN_SILENT_PORT,
              the stand-in's --silent-port-file)
  kill-tool   the Bash tool runs a pipeline that outlasts its 5 s timeout
              (the stand-in's --tool-command and --tool-timeout-ms):
              steven kills it, not adele, whose progress keeps it from
              looking hung; the stand-in then answers, so the turn ends
              `pong <n>`
  kill-steven that pipeline in the background, then the API never answers
              the tool's result: steven goes silent with the pipeline
              running, and adele's hung limit stops steven with it
  live        one room with `--state`, run by svcd (adele_live/room.toml):
              a turn writes a file, edits it and runs a compound command
              (adele_live/script.json, the stand-in's --script); a chat and
              pings that come while a turn runs are taken at once; then
              steven is killed and the next turn is answered, then adele is
              killed and svcd starts it again. Every turn is of one steven
              session, and the state file says so
In every scenario but answer and live, adele runs with ADELE_HUNG_LIMIT_S (default
8) and ROUNDS defaults to 8. In dead-api, silent-api and kill-steven
adele stops each silent steven and starts a fresh one on the next turn,
so ROUNDS x ROOMS turns are that many steven restarts, and each turn must
end in adele's error frame or steven's report, never a pong. After the
last round one more room, pointed at the working API, must still answer
a turn.

Checks, each one PASS or FAIL line:
  every adele joins its room
  every turn of every room ends within TURN_S: in `pong <n>` (answer; a
    lost connect answer costs steven its 120 s connect timeout, and the
    turn fails; kill-tool), or in adele's error frame (the others)
  the shell can still start a program and a pipeline after each round
  each pool, and the process count, after the last round is no higher
    than after the first: nothing a turn starts outlives it
  (failure scenarios) a fresh room still answers a turn afterwards

Exit 0 when every check passed, 1 otherwise, 3 when QEMU could not start.
"""

from __future__ import annotations

import json
import os
import re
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

SCENARIOS = ("answer", "live", "dead-api", "silent-api", "kill-tool", "kill-steven")
SCENARIO = os.environ.get("ADELE_SCENARIO", "answer")
FAILING = SCENARIO not in ("answer", "live")
# The scenarios whose turns end in the stand-in's answer.
ANSWERED = SCENARIO in ("answer", "kill-tool")
ROOMS = int(os.environ.get("ADELE_ROOMS", "3"))
ROUNDS = int(os.environ.get("ADELE_ROUNDS", "8" if FAILING else "5"))
HUNG_S = int(os.environ.get("ADELE_HUNG_LIMIT_S", "8"))
# On the guest's slirp network, but no host has it: nothing answers.
DEAD_HOST = "10.0.2.99"
POOLS = ("pipes", "procs", "jobs", "exchanges", "shm", "channels")
RECOVERY_ROOM = "rok"
LIVE_ROOM = "live"
LIVE_FIRST = "MEND the bell"    # adele_live/script.json has this chat's calls
LIVE_DIR = "/tmp/live"          # the room's workspace, and where its state file is
LIVE_STATE = f"{LIVE_DIR}/adele.state"
LIVE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "adele_live", "script.json")
# A state file that names a session; both `rg` in the guest and Python read it
LIVE_SESSION = r'"session": "[0-9]+"'
# What the MEND turn's Bash call prints of the state file mid-turn
LIVE_WORKING = re.compile(r'"connected": true, "turn": "working", ' + LIVE_SESSION)
# adele writes its state file once it has read the line that names the session,
# which steven prints as his turn starts, so the session can reach the file
# after that. The MEND call's @WAIT_FOR_SESSION@ waits out that lag: a loop
# that looks once a second, LIVE_WAIT_TRIES times after the first look. It
# counts with the shell's arguments: rzsh has no arithmetic, and `shift` fails
# once none are left.
LIVE_WAIT_TRIES = 10
LIVE_WAIT_MARK = "@WAIT_FOR_SESSION@"
LIVE_HOLD = "HOLD the bell"     # adele_live/script.json: a tool call that lasts seconds
LIVE_HEARD = "adele: heard in a turn, to answer next: "
LIVE_PINGS = 5
LIVE_PONG_MS = 1000             # the most a pong may take while a turn runs


def live_script(path: str = LIVE_SCRIPT) -> dict:
    """adele_live/script.json, with the MEND call's wait for the session."""
    with open(path, encoding="utf-8") as f:
        script = json.load(f)
    count = " ".join(str(n + 1) for n in range(LIVE_WAIT_TRIES))
    wait = (f"set -- {count}; until rg -q '{LIVE_SESSION}' adele.state; "
            "do shift || break; sleep 1; done")
    marked = [c for c in script["MEND"] if LIVE_WAIT_MARK in c["input"].get("command", "")]
    if len(marked) != 1:
        raise ValueError(f"{path}: want one MEND call holding {LIVE_WAIT_MARK}, got {len(marked)}")
    marked[0]["input"]["command"] = marked[0]["input"]["command"].replace(LIVE_WAIT_MARK, wait)
    return script
PROC_NAME = 10                  # /sys/proc/table's name column; the pid is the first
NO_TOOL = "NO_TOOL"     # the stand-in answers such a chat at once, with no tool call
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

    def requests(self) -> list[dict]:
        """What each Messages request held (the stand-in's --script)."""
        return self.call("GET", "/standin/requests").get("requests", [])

    def ended(self, room: str) -> int:
        """Turns of `room` that ended: final answers and adele's error frames."""
        got = self.call("GET", f"/standin/replies?room={room}")
        errors = [f for f in got.get("frames", [])
                  if f.get("type") == "claude_thinking" and f.get("status") == "error"]
        return len(got.get("replies", [])) + len(errors)

    def pong_ms(self, room: str) -> int | None:
        """How long the room's adele takes to answer a ping; None for too long."""
        return self.call("POST", "/standin/ping", {"room": room}).get("pong_ms")

    def calling(self, room: str) -> int:
        """The tool calls `room` has been shown."""
        frames = self.call("GET", f"/standin/replies?room={room}").get("frames", [])
        return len([f for f in frames if f.get("type") == "claude_tool_use"
                    and f.get("status") == "executing"])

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


def pool_counts(run) -> dict[str, int]:
    """In-use counts of the /sys/pool files the kernel has."""
    counts = {}
    for name in POOLS:
        for line in run(f"cat /sys/pool/{name}", None) or []:
            words = line.split()
            if len(words) == 2 and words[0].isdigit() and words[1].isdigit():
                counts[name] = int(words[0])
    return counts


def api_url(standin: Standin) -> str:
    """Where this scenario's stevens find the Messages API."""
    if SCENARIO == "dead-api":
        return f"https://{DEAD_HOST}:443"
    if SCENARIO == "silent-api":
        return f"https://{STANDIN_HOST}:{os.environ['STANDIN_SILENT_PORT']}"
    return f"https://{STANDIN_HOST}:{standin.port}"


def start_room(run, room: str):
    # rzsh backgrounds only a simple command: the redirections go inside.
    run(f"rzsh -c 'adele agent --room {room} --model haiku > /tmp/adele-{room}.log 2>&1' &", None)


def pids_of(run, name: str) -> list[str]:
    """The pids of the processes named `name`."""
    rows = [line.split("\t") for line in run("cat /sys/proc/table", None) or []]
    return [row[0] for row in rows
            if len(row) > PROC_NAME and os.path.basename(row[PROC_NAME]).removesuffix(".elf") == name]


def live_state(run) -> dict:
    """What the state file says; {} when it does not read."""
    for line in run(f"cat {LIVE_STATE}", None) or []:
        try:
            return json.loads(line)
        except ValueError:
            continue
    return {}


def live_kill(run, name: str) -> int:
    """End the one process named `name`, through the killer service."""
    pids = pids_of(run, name)
    rc = _ok(len(pids) == 1, f"one {name} runs", " ".join(pids).encode())
    if rc != 0:
        return rc
    run(f"echo {pids[0]} > {LIVE_DIR}/kill", None)
    run("svc restart killer", None)
    gone = wait_until(lambda: pids[0] not in pids_of(run, name), 30)
    return _ok(bool(gone), f"the killed {name} is gone", b"")


def live_joined(run, standin: Standin, times: int) -> int:
    """The room's adele has joined for the `times`th time, and says so."""
    joined = wait_until(lambda: standin.stats().get("ws_joins", 0) == times, JOIN_S)
    said = wait_until(lambda: live_state(run).get("connected"), 30) if joined else None
    return (_ok(bool(joined), f"adele joins its room (join {times})", b"")
            | _ok(bool(said), "the state file says connected", b""))


def live_settled(run, session: str, when: str) -> int:
    """The state file, once the turn is over; `session` "" is any."""
    wait_until(lambda: live_state(run).get("turn") == "idle", 30)
    state = live_state(run)
    named = state.get("session", "")
    return _ok(named != "" and session in ("", named)
               and state.get("connected") is True and state.get("turn") == "idle",
               f"{when}, the state file says connected, idle and the session",
               json.dumps(state).encode())


def live_answered(standin: Standin, text: str, what: str) -> int:
    """The room's chat is answered, in a session that began with LIVE_FIRST."""
    before = len(standin.replies(LIVE_ROOM))
    standin.chat(LIVE_ROOM, text)
    got = wait_until(lambda: standin.replies(LIVE_ROOM)[before:], TURN_S)
    answer = got[0] if got else ""
    rc = _ok(answer.startswith("pong "), what, answer.encode())
    texts = " ".join((standin.requests() or [{"texts": []}])[-1]["texts"])
    return rc | _ok(LIVE_FIRST in texts and text in texts,
                    "and its request holds the room's first chat", texts[-300:].encode())


def live_overlap(run, standin: Standin) -> int:
    """While a turn's tool runs, the room's chat and pings are taken at once."""
    before, calls = len(standin.replies(LIVE_ROOM)), standin.calling(LIVE_ROOM)
    standin.chat(LIVE_ROOM, LIVE_HOLD)
    held = wait_until(lambda: standin.calling(LIVE_ROOM) > calls, TURN_S, 0.2)
    if not held:
        return _ok(False, "the held turn's tool call is shown", b"")
    second = f"meanwhile {NO_TOOL}"
    standin.chat(LIVE_ROOM, second)
    pongs = [standin.pong_ms(LIVE_ROOM) for _ in range(LIVE_PINGS)]
    log = run(f"cat {LIVE_DIR}/adele.log", None) or []
    running = len(standin.replies(LIVE_ROOM)) == before
    rc = _ok(running and any(line.startswith(LIVE_HEARD + second) for line in log),
             "a chat that comes while a turn runs is heard in that turn",
             "\n".join(log[-5:]).encode())
    rc |= _ok(all(ms is not None and ms < LIVE_PONG_MS for ms in pongs),
              f"each ping in that turn is answered within {LIVE_PONG_MS} ms ({pongs})", b"")
    got = wait_until(lambda: len(standin.replies(LIVE_ROOM)) >= before + 2, TURN_S)
    return rc | _ok(bool(got), "both chats are answered, one after the other",
                    str(standin.replies(LIVE_ROOM)[before:]).encode())


def live_room(run, standin: Standin) -> int:
    """One room's life: work, a killed steven, a killed adele."""
    run(f"mkdir -p {LIVE_DIR}", None)
    run(f"echo {STANDIN_HOST}:{standin.port} > {LIVE_DIR}/host", None)
    run("svc restart room", None)
    if live_joined(run, standin, 1) != 0:
        return 1

    rc = live_answered(standin, LIVE_FIRST,
                       "a turn that edits a file and runs a compound command is answered")
    results = [r for request in standin.requests() for r in request["results"]]
    told = results[-1] if results else ""
    rc |= _ok("now: The bell is mended." in told and "caught" in told and "lost" not in told,
              "steven's compound command ran `&&`, `||` and `$(...)` as written", told.encode())
    rc |= _ok(LIVE_WORKING.search(told) is not None,
              "in the turn, the state file says connected, working and the session", told.encode())
    shown = run(f"cat {LIVE_DIR}/bell.txt", None) or []
    rc |= _ok("The bell is mended." in shown, "the file holds the edit", str(shown).encode())
    rc |= live_settled(run, "", "after the turn")
    session = live_state(run).get("session", "")
    rc |= live_overlap(run, standin)

    rc |= live_kill(run, "steven")
    rc |= live_answered(standin, "ring it again",
                        "after steven is killed, adele starts another, which answers")
    rc |= live_settled(run, session, "after the restart")

    stevens = pids_of(run, "steven")
    rc |= live_kill(run, "adele")
    ended = wait_until(lambda: not set(stevens) & set(pids_of(run, "steven")), 30)
    rc |= _ok(bool(ended), "steven ends with the adele that started it", b"")
    rc |= live_joined(run, standin, 2)
    rc |= _ok(live_state(run).get("session") == session,
              "the next adele takes up the session the state file names", session.encode())
    rc |= live_answered(standin, "ring it once more", "the next adele's steven answers")
    rc |= live_settled(run, session, "after the next adele's turn")
    return rc


def live_session(run, standin: Standin) -> int:
    rc = live_room(run, standin)
    if rc != 0:
        run("cat /sys/proc/table", None)
        run(f"cat {LIVE_DIR}/adele.log", None)
    return rc


def recovered(run, standin: Standin) -> int:
    """A room started after the failures, on the working API, answers."""
    run(f"export ANTHROPIC_BASE_URL=https://{STANDIN_HOST}:{standin.port}", None)
    start_room(run, RECOVERY_ROOM)
    joined = wait_until(lambda: standin.stats().get("ws_open", 0) >= ROOMS + 1, JOIN_S)
    rc = _ok(bool(joined), "a room started after the failures joins", b"")
    if not joined:
        return rc
    standin.chat(RECOVERY_ROOM, f"after the failures: say pong {NO_TOOL}")
    got = wait_until(lambda: standin.replies(RECOVERY_ROOM), TURN_S)
    answer = got[-1] if got else ""
    return rc | _ok(answer.startswith("pong "),
                    f"after {ROUNDS * ROOMS} {SCENARIO} turns a fresh steven answers over TLS",
                    answer.encode())


def session(run, standin: Standin) -> int:
    if SCENARIO not in SCENARIOS:
        print(f"FAIL: ADELE_SCENARIO={SCENARIO}: not one of {', '.join(SCENARIOS)}")
        return 1
    size = "one room" if SCENARIO == "live" else f"{ROOMS} rooms, {ROUNDS} rounds"
    print(f"INFO: scenario {SCENARIO}, {size}")
    if SCENARIO == "live":
        return live_session(run, standin)
    rc = 0
    setup = [
        "export SSL_CERT_FILE=/etc/standin/ca.pem",
        f"export ANTHROPIC_BASE_URL={api_url(standin)}",
        f"export ADELE_SERVER=wss://{STANDIN_HOST}:{standin.port}",
        "export ADELE_TOKEN_FILE=/etc/standin/adele-token",
        "export STEVEN_ACCOUNT=/etc/standin/account.env",
        "export STEVEN_CONFIG_DIR=/tmp/steven",
        "export HOME=/tmp",
    ]
    if FAILING:
        setup.append(f"export ADELE_HUNG_LIMIT_S={HUNG_S}")
    for line in setup:
        run(line, None)
    for i in range(ROOMS):
        start_room(run, room_name(i))

    joined = wait_until(lambda: standin.stats().get("ws_open", 0) >= ROOMS, JOIN_S)
    rc |= _ok(bool(joined), f"{ROOMS} adele agents join their rooms on the stand-in",
              json.dumps(standin.stats()).encode())
    if not joined:
        for i in range(ROOMS):
            run(f"cat /tmp/adele-{room_name(i)}.log", None)
        return 1

    first_procs = None
    procs = None
    first_pools: dict[str, int] = {}
    pools: dict[str, int] = {}
    for rnd in range(1, ROUNDS + 1):
        before = {room_name(i): standin.ended(room_name(i)) for i in range(ROOMS)}
        started = time.monotonic()
        for i in range(ROOMS):
            standin.chat(room_name(i), f"round {rnd}: run the tool, then say pong")
        for i in range(ROOMS):
            room = room_name(i)
            left = TURN_S - (time.monotonic() - started)
            got = wait_until(lambda: standin.ended(room) > before[room], max(left, 1.0))
            if not ANSWERED:
                # Ended: adele's error frame, or steven's own report of the
                # failure; never a pong, which the API it cannot reach sends.
                answered = [r for r in standin.replies(room) if r.startswith("pong ")]
                rc |= _ok(bool(got) and not answered,
                          f"round {rnd}, room {room}: the failed turn ends within {TURN_S:.0f}s",
                          json.dumps(standin.call("GET", f"/standin/replies?room={room}"))[-400:].encode())
            else:
                answer = standin.replies(room)[-1] if got else ""
                rc |= _ok(answer.startswith("pong "),
                          f"round {rnd}, room {room}: steven's turn is answered within {TURN_S:.0f}s",
                          answer.encode())
        took = time.monotonic() - started
        print(f"INFO: round {rnd} took {took:.1f}s")
        run("cat /sys/net/procs", None)
        lines = run("ls /sys/proc", None)
        procs = proc_count(lines or [])
        pools = pool_counts(run)
        if rnd == 1:
            first_procs = procs
            first_pools = pools
        shown = " ".join(f"{k}={v}" for k, v in pools.items())
        print(f"INFO: round {rnd}: {procs} processes; pools {shown}")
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
    rc |= _ok(set(first_pools) == set(POOLS), "the kernel reports every /sys/pool count",
              json.dumps(first_pools).encode())
    for name in POOLS:
        if name in first_pools and name in pools:
            rc |= _ok(pools[name] <= first_pools[name],
                      f"no {name} outlive their turn ({first_pools[name]} after round 1, "
                      f"{pools[name]} after round {ROUNDS})", b"")
    if FAILING:
        rc |= recovered(run, standin)
    if rc != 0:
        run("cat /sys/proc/table", None)
        for i in range(ROOMS):
            run(f"cat /tmp/adele-{room_name(i)}.log", None)
    return rc


def main(argv: list[str]) -> int:
    if argv == ["live-script"]:
        json.dump(live_script(), sys.stdout, indent=2)
        print()
        return 0
    if len(argv) < 6 or argv[4] != "--":
        print("usage: adele_session.py LOG TIMEOUT PORT CA_PEM -- QEMU_ARGV...\n"
              "       adele_session.py live-script   (the live room's stand-in script)",
              file=sys.stderr)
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
