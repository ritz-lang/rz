#!/usr/bin/env python3
# A TLS 1.3 peer for `adele agent`.
#
# `--role room` answers the host-token exchange and one room websocket: the
# room's state in one frame of JOIN_FRAME bytes, an agent peer's chat that
# does not ask Claude (`--ignored`), then `--turns` human chats of
# `--sentence` (the first with no askClaude flag at all), each sent once the
# Claude lamp for the one before is out. `--answer` is what the room does
# with a card: `allow` or `deny` an approval card, answer a
# question card `blue`, or `none` (leave every card unanswered). Chats after
# the first say `--later` when it is given. With `--kill-pidfile PATH`, the
# process named in PATH is killed before each later chat is sent. With
# `--wait-file PATH`, the first human chat waits until PATH exists.
# GET /api/conversations/<room>/messages/ answers HISTORY, whose answer
# carries `--secret`, and records the request's Authorization header in
# history_auth. Each connection is served on a thread of its own, so the
# history can be fetched while the room's websocket is open.
# With `--ping-ms N`, the room sends a websocket ping N ms after each pong,
# from its first chat on, and keeps the longest wait for a pong, in ms, in
# worst_pong. `--history-ms N` answers the history after N ms. With
# `--overlap yes` the later chat is sent as soon as the first turn's tool
# call is shown, not once its lamp is out.
# `--role trap` records any TCP connection and speaks nothing else: the
# agent is never given this port, so a hit is a request to a second host.
# `--bridge PORT` splices stdin and stdout onto 127.0.0.1:PORT, which is
# what a QEMU guestfwd process can run.
#
# The access token is written only to ws_target in the directory. Nothing
# on stdout or stderr includes it.

import hashlib
import json
import os
import socket
import ssl
import signal
import subprocess
import sys
import threading
import time

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
SENTENCE = "The harbour bell rings at noon."
IGNORED = "Another agent did not ask Claude this."
REPLY = "The bell was heard."
MINTED = "aht_minted_for_test"
SHORT = "short-lived-test-token"
DEADLINE_S = 180
JOIN_FRAME = 289178
EARLIER_CHAT = "Earlier, the bell was cracked."
EARLIER_ANSWER = "Then it was mended."


def history_body(room, secret):
    messages = [
        {"id": 1, "message_type": "join", "peer_name": "Browser", "peer_type": "user",
         "text": "joined", "metadata": {}},
        {"id": 2, "message_type": "chat", "peer_name": "Browser", "peer_type": "user",
         "text": EARLIER_CHAT, "metadata": {}},
        {"id": 3, "message_type": "claude_response", "peer_name": "Steven", "peer_type": "claude",
         "text": "Then it", "metadata": {"partial": True}},
        {"id": 4, "message_type": "claude_response", "peer_name": "Steven", "peer_type": "claude",
         "text": EARLIER_ANSWER + " " + secret, "metadata": {}},
    ]
    return json.dumps({"room_id": room, "count": len(messages), "offset": 0,
                       "limit": 50, "messages": messages})


def wait_for(path, limit_s=30):
    waited = 0.0
    while not os.path.exists(path) and waited < limit_s:
        time.sleep(0.05)
        waited += 0.05


def kill_named(pidfile):
    try:
        with open(pidfile, encoding="utf-8") as handle:
            pid = int(handle.read().strip())
    except (OSError, ValueError):
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    time.sleep(1.5)


def arg(name, default):
    argv = sys.argv
    if name in argv:
        at = argv.index(name)
        if at + 1 < len(argv):
            return argv[at + 1]
    return default


def write_file(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def append_file(path, text):
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def ensure_cert(directory):
    cert = os.path.join(directory, "cert.pem")
    key = os.path.join(directory, "key.pem")
    if os.path.isfile(cert) and os.path.isfile(key):
        return cert, key
    subprocess.check_call(
        [
            "openssl", "req", "-x509", "-newkey", "ec",
            "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-keyout", key, "-out", cert,
            "-days", "1", "-nodes", "-subj", "/CN=127.0.0.1",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert, key


def header(head, name):
    want = name.lower()
    for line in head.split("\r\n")[1:]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key.strip().lower() == want:
            return value.strip()
    return ""


def content_length(head):
    raw = header(head, "content-length")
    if raw == "":
        return 0
    return int(raw)


def read_http(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            return None
        data += chunk
        if len(data) > 65536:
            return None
    head_b, rest = data.split(b"\r\n\r\n", 1)
    head = head_b.decode("latin1")
    need = content_length(head)
    while len(rest) < need:
        chunk = conn.recv(4096)
        if not chunk:
            break
        rest += chunk
    return head, rest[:need], rest[need:]


def send_http(conn, status, reason, body, extra):
    raw = body.encode("utf-8")
    lines = [
        "HTTP/1.1 %d %s" % (status, reason),
        "Content-Length: %d" % len(raw),
        "Connection: close",
    ]
    if extra:
        lines.append(extra)
    conn.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + raw)


def accept_value(key):
    digest = hashlib.sha1(key.encode("ascii") + GUID).digest()
    import base64
    return base64.b64encode(digest).decode("ascii")


def server_frame(opcode, payload):
    n = len(payload)
    if n < 126:
        header = bytes([0x80 | opcode, n])
    elif n < 65536:
        header = bytes([0x80 | opcode, 126, (n >> 8) & 0xFF, n & 0xFF])
    else:
        header = bytes([0x80 | opcode, 127]) + n.to_bytes(8, "big")
    return header + payload


def take_frames(buf):
    frames = []
    i = 0
    while i + 2 <= len(buf):
        b0 = buf[i]
        b1 = buf[i + 1]
        opcode = b0 & 0x0F
        masked = (b1 & 0x80) != 0
        n = b1 & 0x7F
        h = 2
        if n == 126:
            if i + 4 > len(buf):
                break
            n = int.from_bytes(buf[i + 2:i + 4], "big")
            h = 4
        elif n == 127:
            if i + 10 > len(buf):
                break
            n = int.from_bytes(buf[i + 2:i + 10], "big")
            h = 10
        if masked:
            if i + h + 4 > len(buf):
                break
            mask = buf[i + h:i + h + 4]
            h += 4
        else:
            mask = b""
        if n < 0 or i + h + n > len(buf):
            break
        payload = buf[i + h:i + h + n]
        if masked:
            payload = bytes(payload[j] ^ mask[j % 4] for j in range(len(payload)))
        frames.append((opcode, payload))
        i += h + n
    return frames, buf[i:]


def frame_json(payload):
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    return value


def chat_frame(sentence, ask, sender_type="user", sender_id="browser-1"):
    value = {
        "type": "chat",
        "message": sentence,
        "sender": "Browser",
        "sender_type": sender_type,
        "from": sender_id,
    }
    if ask is not None:
        value["askClaude"] = ask
    return server_frame(1, json.dumps(value).encode("utf-8"))


def card_answer(value, answer):
    kind = value.get("type")
    card = value.get("tool_use_id")
    if card is None or answer == "none":
        return None
    if kind == "tool_approval_request" and answer in ("allow", "deny"):
        reply = {
            "type": "tool_approval_answer",
            "tool_use_id": card,
            "approved": answer == "allow",
            "answered_by": "browser-1",
        }
    elif kind == "ask_user_question" and answer == "blue":
        questions = value.get("questions") or []
        answers = {q.get("question", ""): "Blue" for q in questions if isinstance(q, dict)}
        reply = {
            "type": "user_question_answer",
            "tool_use_id": card,
            "answers": answers,
            "answered_by": "browser-1",
        }
    else:
        return None
    return server_frame(1, json.dumps(reply).encode("utf-8"))


def join_frame():
    bare = len(json.dumps({"type": "room_state", "messages": ""}))
    value = {"type": "room_state", "messages": "a" * (JOIN_FRAME - bare)}
    return server_frame(1, json.dumps(value).encode("utf-8"))


class Pings:
    """The room's pings: one at a time, and the longest wait for a pong."""

    def __init__(self, conn, every_ms, path):
        self.conn = conn
        self.every_s = every_ms / 1000.0
        self.path = path
        self.sent = None
        self.due = time.monotonic()
        self.worst_ms = 0

    def tick(self):
        now = time.monotonic()
        if self.sent is not None:
            self.waited(now)
        elif now >= self.due:
            self.sent = now
            self.conn.sendall(server_frame(0x9, b"probe"))

    def pong(self):
        now = time.monotonic()
        if self.sent is not None:
            self.waited(now)
        self.sent = None
        self.due = now + self.every_s

    def waited(self, now):
        ms = int((now - self.sent) * 1000)
        if ms > self.worst_ms or not os.path.exists(self.path):
            self.worst_ms = max(ms, self.worst_ms)
            write_file(self.path, "%d\n" % self.worst_ms)


def lamp_out(value):
    return value.get("type") == "claude_thinking" and value.get("status") in ("complete", "error")


def do_websocket(conn, head, target, directory, sentence, ignored, turns, answer, later, kill_pidfile,
                 wait_file):
    write_file(os.path.join(directory, "ws_target"), target)
    key = header(head, "sec-websocket-key")
    accept = accept_value(key)
    preface = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Accept: %s\r\n"
        "\r\n" % accept
    )
    conn.sendall(preface.encode("ascii"))
    conn.sendall(join_frame())
    conn.sendall(chat_frame(ignored, False, "claude", "adele-linux"))
    if wait_file != "":
        wait_for(wait_file)
    conn.sendall(chat_frame(sentence, None))
    left = turns
    ping_ms = int(arg("--ping-ms", "0"))
    pings = Pings(conn, ping_ms, os.path.join(directory, "worst_pong")) if ping_ms else None
    overlap = arg("--overlap", "") == "yes"
    idle_since = time.monotonic()
    conn.settimeout(ping_ms / 1000.0 if ping_ms else 45)
    pending = b""
    frames_path = os.path.join(directory, "frames")
    message_path = os.path.join(directory, "room_message")
    while True:
        if pings is not None:
            pings.tick()
        try:
            chunk = conn.recv(4096)
        except socket.timeout:
            if time.monotonic() - idle_since < 45:
                continue
            return False
        if not chunk:
            return False
        idle_since = time.monotonic()
        pending += chunk
        frames, pending = take_frames(pending)
        for opcode, payload in frames:
            if opcode == 0xA and pings is not None:
                pings.pong()
                continue
            append_file(frames_path, payload.decode("utf-8", "replace") + "\n")
            if opcode == 0x9:
                conn.sendall(server_frame(0xA, payload))
            if opcode != 0x1:
                continue
            value = frame_json(payload)
            if value is None:
                continue
            reply = card_answer(value, answer)
            if reply is not None:
                conn.sendall(reply)
            if overlap and value.get("type") == "claude_tool_use":
                overlap = False
                conn.sendall(chat_frame(later or sentence, True))
            if value.get("type") == "claude_response" and value.get("partial") is False:
                write_file(message_path, str(value.get("text")))
            if lamp_out(value):
                left -= 1
                if left == 0:
                    conn.sendall(server_frame(0x8, b""))
                    return True
                if kill_pidfile != "":
                    kill_named(kill_pidfile)
                if arg("--overlap", "") == "yes":
                    continue
                conn.sendall(chat_frame(later or sentence, True))
    return False


def handle(conn, directory, sentence, minted, short, ignored, turns, answer, later, kill_pidfile, secret,
           wait_file):
    parsed = read_http(conn)
    if parsed is None:
        return False
    head, body, _extra = parsed
    line = head.split("\r\n", 1)[0]
    parts = line.split(" ")
    if len(parts) < 2:
        return False
    method = parts[0]
    target = parts[1]
    path = target.split("?", 1)[0]
    if method == "GET" and path.startswith("/ws/"):
        return do_websocket(conn, head, target, directory, sentence, ignored, turns, answer,
                            later, kill_pidfile, wait_file)
    if method == "GET" and path.startswith("/api/conversations/") and path.endswith("/messages/"):
        append_file(os.path.join(directory, "history_auth"), header(head, "authorization") + "\n")
        time.sleep(int(arg("--history-ms", "0")) / 1000.0)
        room = path[len("/api/conversations/"):-len("/messages/")]
        send_http(conn, 200, "OK", history_body(room, secret), "Content-Type: application/json")
        return False
    if method == "POST" and path.startswith("/oauth/token"):
        send_http(conn, 200, "OK",
                  '{"access_token":"%s","token_type":"Bearer"}' % short, "")
        return False
    if method == "POST" and path.startswith("/api/host-tokens"):
        write_file(os.path.join(directory, "mint_body"), body.decode("utf-8", "replace"))
        send_http(conn, 201, "Created", '{"token":"%s"}' % minted, "")
        return False
    if method == "POST" and path.startswith("/oauth/revoke_token"):
        send_http(conn, 200, "OK", "{}", "")
        return False
    send_http(conn, 404, "Not Found", "{}", "")
    return False


def listen(directory):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    port = sock.getsockname()[1]
    write_file(os.path.join(directory, "port"), "%d\n" % port)
    sys.stdout.write("ready\n")
    sys.stdout.flush()
    return sock


def serve_room(directory, sentence, minted, short, deadline_s, ignored, turns, answer,
               later, kill_pidfile, secret, wait_file):
    cert, key = ensure_cert(directory)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert, key)
    sock = listen(directory)
    deadline = time.time() + deadline_s
    done = threading.Event()

    def serve(raw):
        try:
            tls = ctx.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError):
            raw.close()
            return
        try:
            if handle(tls, directory, sentence, minted, short, ignored, turns, answer,
                      later, kill_pidfile, secret, wait_file):
                done.set()
        except OSError:
            pass
        finally:
            try:
                tls.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            tls.close()

    try:
        while not done.is_set() and time.time() < deadline:
            sock.settimeout(0.5)
            try:
                raw, _addr = sock.accept()
            except socket.timeout:
                continue
            raw.settimeout(None)
            threading.Thread(target=serve, args=(raw,), daemon=True).start()
    finally:
        sock.close()


def serve_trap(directory):
    sock = listen(directory)
    deadline = time.time() + DEADLINE_S
    try:
        while time.time() < deadline:
            sock.settimeout(0.5)
            try:
                raw, _addr = sock.accept()
            except socket.timeout:
                continue
            append_file(os.path.join(directory, "trap_hit"), "hit\n")
            raw.close()
    finally:
        sock.close()


def bridge(port):
    remote = socket.create_connection(("127.0.0.1", port))
    import fcntl
    import select
    local = sys.stdin.fileno()
    out = sys.stdout.buffer
    for fd in (local, remote.fileno()):
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    while True:
        ready, _w, _x = select.select([local, remote], [], [], 30)
        if not ready:
            continue
        if local in ready:
            data = os.read(local, 65536)
            if not data:
                break
            remote.sendall(data)
        if remote in ready:
            data = remote.recv(65536)
            if not data:
                break
            out.write(data)
            out.flush()
    remote.close()


def main():
    bridge_port = arg("--bridge", "")
    if bridge_port != "":
        bridge(int(bridge_port))
        return 0
    directory = arg("--dir", "")
    if directory == "":
        sys.stderr.write("tls peer: --dir is required\n")
        return 2
    os.makedirs(directory, exist_ok=True)
    role = arg("--role", "room")
    if role == "trap":
        serve_trap(directory)
        return 0
    sentence = arg("--sentence", SENTENCE)
    minted = arg("--minted", MINTED)
    short = arg("--short", SHORT)
    raw_deadline = arg("--deadline", "")
    deadline_s = DEADLINE_S if raw_deadline == "" else int(raw_deadline)
    ignored = arg("--ignored", IGNORED)
    turns = int(arg("--turns", "1"))
    answer = arg("--answer", "none")
    later = arg("--later", "")
    kill_pidfile = arg("--kill-pidfile", "")
    secret = arg("--secret", "")
    wait_file = arg("--wait-file", "")
    serve_room(directory, sentence, minted, short, deadline_s, ignored, turns, answer,
               later, kill_pidfile, secret, wait_file)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.stderr.write("tls peer: %s\n" % type(exc).__name__)
        sys.exit(1)
