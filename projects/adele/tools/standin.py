#!/usr/bin/env python3
# tools/standin.py - one hermetic TLS server that stands in for both the
# Claude Messages API, as steven calls it, and the Adele server, as
# `adele agent` uses it, for a Harland boot test.
#
# It binds 127.0.0.1 (a slirp guest reaches it as 10.0.2.2) on one port and
# serves the certificate and key named on the command line. Port 0 picks a
# port, which is printed on stdout and written to --port-file. It serves
# until killed or --lifetime passes; each request is one line in --log, its
# query left out (a room join carries its token in the query).
#
# The Messages API, POST /v1/messages, answers each request by its last
# message: a user text gets a tool_use of steven's Bash tool running
# `echo standin-tool-<n>`; that call's tool_result gets the end_turn text
# `pong <n>`; a text holding NO_TOOL gets `pong <n>` at once. n counts the
# turns, from 1. `stream: true` is answered as an event stream (message_start,
# content_block_start/delta/stop, message_delta, message_stop), anything
# else as one JSON message. Any bearer is accepted. count_tokens and
# /v1/models are answered too, though steven calls neither today.
#
# The Adele side: the room websocket /ws/<room>/<peer>/ (RFC 6455, the
# server's half), which is sent a room_state on joining and answers both
# control pings and JSON pings; GET /api/conversations/<room>/messages/ (an
# empty list in the server's shape); GET /api/whoami/; the room's MCP server
# at /mcp and an AGAST stand-in at /agast/mcp (Streamable HTTP: initialize,
# notifications are 202, tools/list is empty, anything else a JSON-RPC
# error); and the host-token login's three POSTs. An approval card adele
# posts is answered by --approve (allow, the default; deny; none).
#
# The test's own endpoints, plain JSON on the same port:
#   POST /standin/chat {"room": R, "text": T}  a human's chat to every socket
#                                              joined to R: {"delivered": k}
#   POST /standin/ping {"room": R}  a websocket ping to the room's one socket:
#                                  {"pong_ms": how long the pong took, or null}
#   GET  /standin/replies?room=R   {"replies": [final answer texts, in order],
#                                   "frames": [every other frame adele sent]}
#   GET  /standin/stats            request counts
#   GET  /standin/requests         with --script, each Messages request:
#                                   {"requests": [{"texts": [every user text, in order],
#                                   "results": [the last message's tool
#                                   results, as text]}]}
#
# --realistic makes the traffic look like the real servers' (the plain mode
# is unchanged without it):
#   - every Messages reply is an event stream in chunked transfer encoding,
#     one chunk per event, flushed, on a kept-alive HTTP/1.1 connection (the
#     client's Connection: close is ignored); a connection idle for --idle
#     seconds (30, as Cloudflare) is closed. The final answer is `pong <n> `
#     and ~40 KB of padding, sent as ~200-byte text_delta events 5 ms apart
#     with an `event: ping` every 20; a tool_use's input arrives as several
#     input_json_delta pieces. A tool_use reply carries no text, so the
#     turn's final text adele posts still starts with `pong `.
#   - a turn is: user text -> tool_use of the room's MCP tool
#     (mcp__adele-context__get_conversation_context, or the name the request
#     offers ending in __get_conversation_context) -> its tool_result ->
#     tool_use Bash `echo standin-tool-<n>` -> its tool_result -> end_turn.
#     NO_TOOL still answers at once.
#   - /mcp lists that one tool; tools/call answers as text/event-stream: one
#     `event: message` whose result text is ~20 KB, then `: keep-alive`
#     every 500 ms for 2 s before the body ends.
#
#   standin.py --cert F --key F [--port N] [--port-file F] [--log F]
#              [--lifetime SECS] [--approve allow|deny|none]
#              [--realistic] [--idle SECS]
#              [--tool-command CMD]  the Bash command a turn runs ({n}: its
#                                    number; `echo standin-tool-{n}`)
#              [--script FILE]       JSON {word: [{"name": tool, "input": {..}}]}:
#                                    a chat holding `word` makes those calls,
#                                    one a request, then answers `pong <n>`
#              [--tool-background]   the Bash call runs in the background
#              [--tool-timeout-ms MS]  the Bash call's timeout, so steven
#                                    kills a long command mid-turn
#              [--stall-after-tool]  a request with a tool_result is never
#                                    answered, so steven goes silent mid-turn
#              [--silent-port-file F]  also a port that accepts and never
#                                    answers (a server gone quiet), written
#                                    to F; its accepts are in the stats
#   standin.py --self-test         both modes, against itself (openssl)

import argparse
import base64
import hashlib
import json
import os
import re
import select
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MODEL = "claude-standin"
BASH_TOOL = "Bash"
TOOL_ID_PREFIX = "toolu_standin_"
STEP_ID = "toolu_script_%d_%d"           # a --script call: its turn and its place in it
NO_TOOL = "NO_TOOL"
TOOL_COMMAND = "echo standin-tool-{n}"   # what a turn's Bash call runs
STALL_S = 900                            # how long --stall-after-tool holds a request
MCP_PROTOCOL = "2025-06-18"
MAX_BODY = 16 * 1024 * 1024
MAX_FRAME = 16 * 1024 * 1024
# The peer a human's chat claims to come from: anything but adele's own id.
CHAT_FROM = "standin-human"
CHAT_SENDER = "Standin"

# --realistic: the room's MCP tool as steven names it (mcp__<server>__<tool>,
# the server named by adele lib/room_tools.ritz CONTEXT_SERVER), and the
# sizes and pacing of the real servers' replies.
CONTEXT_TOOL = "get_conversation_context"
CONTEXT_TOOL_FULL = "mcp__adele-context__" + CONTEXT_TOOL
CONTEXT_ID_PREFIX = "toolu_standin_ctx_"
ANSWER_BYTES = 40 * 1024
DELTA_BYTES = 200
PING_EVERY = 20
DELTA_SLEEP_S = 0.005
JSON_PIECE = 6
MCP_TEXT_BYTES = 20 * 1024
MCP_HOLD_S = 2.0
MCP_KEEPALIVE_S = 0.5
IDLE_S = 30
ROOM_IN_PROMPT = re.compile(r"You answer the Adele room (.+?)\. Its adele-context")

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


class Log:
    """One line per request, to a file or to stderr."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.out = open(path, "a", encoding="utf-8") if path else sys.stderr

    def line(self, text):
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            self.out.write("%s %s\n" % (stamp, text))
            self.out.flush()


class State:
    """Everything the test reads back, behind one lock."""

    def __init__(self, approve, realistic=False, tool_command=TOOL_COMMAND):
        self.lock = threading.Lock()
        self.approve = approve
        self.realistic = realistic
        self.tool_command = tool_command
        self.tool_background = False    # --tool-background: Bash's run_in_background
        self.tool_timeout_ms = 0        # --tool-timeout-ms: Bash's timeout, 0 for its default
        self.stall_after_tool = False   # --stall-after-tool: a tool_result gets no reply
        self.script = {}                # --script: a chat's word -> its tool calls
        self.playing = {}               # turn -> the calls it makes
        self.requests = []              # with a script: what each request held
        self.turns = 0
        self.rooms = {}             # room -> [Peer]
        self.replies = {}           # room -> [final answer text]
        self.frames = {}            # room -> [frame adele sent, parsed]
        self.stats = {
            "api_requests": 0, "api_streamed": 0, "api_tool_use": 0, "api_end_turn": 0,
            "api_no_bearer": 0, "api_errors": 0, "count_tokens": 0, "models": 0,
            "ws_joins": 0, "ws_open": 0, "ws_frames": 0, "chats_delivered": 0,
            "approvals_answered": 0, "mcp_calls": 0, "agast_calls": 0,
            "history_calls": 0, "whoami_calls": 0, "login_calls": 0,
            "api_mcp_tool_use": 0, "mcp_tool_calls": 0, "api_mcp_tool_offered": 0,
            "silent_accepts": 0, "api_stalled": 0,
        }
        self.tool_names = []        # the tools the last Messages request offered

    def bump(self, key, by=1):
        with self.lock:
            self.stats[key] = self.stats.get(key, 0) + by

    def next_turn(self):
        with self.lock:
            self.turns += 1
            return self.turns

    def keep_request(self, body):
        """Record a Messages request, when a script is played."""
        users = [m for m in body["messages"] if isinstance(m, dict) and m.get("role") == "user"]
        texts = [str(b.get("text", "")) for m in users for b in blocks_of(m)
                 if b.get("type") == "text"]
        results = [text_of(b) for b in blocks_of(last_message(body))
                   if b.get("type") == "tool_result"]
        with self.lock:
            if self.script:
                self.requests.append({"texts": texts, "results": results})

    def join(self, room, peer):
        with self.lock:
            self.rooms.setdefault(room, []).append(peer)
            self.stats["ws_joins"] += 1
            self.stats["ws_open"] += 1

    def leave(self, room, peer):
        with self.lock:
            peers = self.rooms.get(room, [])
            if peer in peers:
                peers.remove(peer)
                self.stats["ws_open"] -= 1

    def peers(self, room):
        with self.lock:
            return list(self.rooms.get(room, []))

    def record(self, room, value):
        with self.lock:
            self.stats["ws_frames"] += 1
            if value.get("type") == "claude_response" and value.get("partial") is False:
                self.replies.setdefault(room, []).append(value.get("text", ""))
            else:
                self.frames.setdefault(room, []).append(value)

    def snapshot(self, room):
        with self.lock:
            return {"room": room, "replies": list(self.replies.get(room, [])),
                    "frames": list(self.frames.get(room, []))}

    def counts(self):
        with self.lock:
            out = dict(self.stats)
            out["turns"] = self.turns
            out["tool_names"] = list(self.tool_names)
            out["rooms"] = {room: len(peers) for room, peers in self.rooms.items()}
            return out


# --- the Messages API -------------------------------------------------------

def last_message(body):
    messages = body.get("messages") or []
    if not messages or not isinstance(messages[-1], dict):
        return {}
    return messages[-1]


def blocks_of(message):
    content = message.get("content", "")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def text_of(block):
    """A tool_result's content as text, whether a string or text blocks."""
    return "".join(str(b.get("text", "")) for b in blocks_of(block))


def scripted_call(state, n, k):
    """Turn n's call k from the script, or None when it has no more."""
    calls = state.playing.get(n, [])
    if k >= len(calls):
        return None
    state.bump("api_tool_use")
    return [{"type": "tool_use", "id": STEP_ID % (n, k), "name": calls[k]["name"],
             "input": calls[k]["input"]}], "tool_use"


def turn_of_result(block):
    """The n a tool_result answers, from the id this server gave its call."""
    tool_id = str(block.get("tool_use_id", ""))
    if tool_id.startswith(TOOL_ID_PREFIX):
        try:
            return int(tool_id[len(TOOL_ID_PREFIX):])
        except ValueError:
            return None
    return None


def script(state, body):
    """The reply's blocks and stop reason for a Messages request."""
    blocks = blocks_of(last_message(body))
    for block in blocks:
        if block.get("type") == "tool_result":
            step = re.fullmatch(r"toolu_script_(\d+)_(\d+)", str(block.get("tool_use_id", "")))
            if step:
                n = int(step[1])
                call = scripted_call(state, n, int(step[2]) + 1)
                if call is not None:
                    return call
            else:
                n = turn_of_result(block)
            if n is None:
                n = state.turns
            state.bump("api_end_turn")
            return [{"type": "text", "text": "pong %d" % n}], "end_turn"
    text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
    n = state.next_turn()
    if NO_TOOL in text:
        state.bump("api_end_turn")
        return [{"type": "text", "text": "pong %d" % n}], "end_turn"
    for word, calls in state.script.items():
        if word in text and calls:
            state.playing[n] = calls
            return scripted_call(state, n, 0)
    state.bump("api_tool_use")
    call = {"type": "tool_use", "id": "%s%d" % (TOOL_ID_PREFIX, n), "name": BASH_TOOL,
            "input": {"command": tool_command(state, n),
                      "description": "standin turn %d" % n}}
    if state.tool_background:
        call["input"]["run_in_background"] = True
    if state.tool_timeout_ms:
        call["input"]["timeout"] = state.tool_timeout_ms
    return [call], "tool_use"


def answers_a_tool(body):
    """Whether a Messages request's last message carries a tool_result."""
    return any(b.get("type") == "tool_result" for b in blocks_of(last_message(body)))


def tool_command(state, n):
    """The Bash command turn n runs: --tool-command with {n} filled in."""
    return state.tool_command.replace("{n}", str(n))


def usage_of(body, blocks):
    size = len(json.dumps(body.get("messages", [])))
    return {"input_tokens": max(1, size // 4), "output_tokens": 8 * len(blocks),
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}


def message_json(msg_id, model, blocks, stop, usage):
    return {"id": msg_id, "type": "message", "role": "assistant", "model": model,
            "content": blocks, "stop_reason": stop, "stop_sequence": None, "usage": usage}


def sse(event, data):
    return "event: %s\ndata: %s\n\n" % (event, json.dumps(data, separators=(",", ":")))


def event_stream(msg_id, model, blocks, stop, usage):
    start_usage = dict(usage, output_tokens=1)
    out = [sse("message_start", {"type": "message_start",
                                 "message": message_json(msg_id, model, [], None, start_usage)}),
           sse("ping", {"type": "ping"})]
    for index, block in enumerate(blocks):
        if block["type"] == "text":
            out.append(sse("content_block_start", {"type": "content_block_start", "index": index,
                                                   "content_block": {"type": "text", "text": ""}}))
            text = block["text"]
            half = len(text) // 2
            for piece in (text[:half], text[half:]):
                out.append(sse("content_block_delta", {
                    "type": "content_block_delta", "index": index,
                    "delta": {"type": "text_delta", "text": piece}}))
        else:
            head = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
            out.append(sse("content_block_start", {"type": "content_block_start", "index": index,
                                                   "content_block": head}))
            raw = json.dumps(block["input"], separators=(",", ":"))
            half = len(raw) // 2
            for piece in (raw[:half], raw[half:]):
                out.append(sse("content_block_delta", {
                    "type": "content_block_delta", "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": piece}}))
        out.append(sse("content_block_stop", {"type": "content_block_stop", "index": index}))
    out.append(sse("message_delta", {"type": "message_delta",
                                     "delta": {"stop_reason": stop, "stop_sequence": None},
                                     "usage": {"output_tokens": usage["output_tokens"]}}))
    out.append(sse("message_stop", {"type": "message_stop"}))
    return "".join(out)


# --- the Messages API, --realistic --------------------------------------------

def padding(size, seed):
    """`size` bytes of ASCII prose, in lines, the same for the same seed."""
    words = ("the harbour bell rings at noon and the ferry leaves on time while "
             "gulls circle the pier and the tide turns slowly under grey skies").split()
    out, line, i = [], [], seed
    total = 0
    while total < size + 1:
        word = words[i % len(words)]
        i += 7
        line.append(word)
        total += len(word) + 1
        if len(line) == 12:
            out.append(" ".join(line))
            line = []
    out.append(" ".join(line))
    return "\n".join(out)[:size]


def room_of(body):
    system = body.get("system", "")
    if isinstance(system, list):
        system = " ".join(str(b.get("text", "")) for b in system if isinstance(b, dict))
    found = ROOM_IN_PROMPT.search(str(system))
    return found.group(1) if found else "standin"


def context_tool_name(state, body):
    """The name the request offers the room's context tool by, or the default."""
    names = [str(t.get("name", "")) for t in body.get("tools") or [] if isinstance(t, dict)]
    offered = [n for n in names if n.startswith("mcp__") and n.endswith("__" + CONTEXT_TOOL)]
    if offered:
        state.bump("api_mcp_tool_offered")
        return sorted(offered, key=lambda n: "adele" not in n)[0]
    return CONTEXT_TOOL_FULL


def result_turn(block, prefix):
    tool_id = str(block.get("tool_use_id", ""))
    if not tool_id.startswith(prefix):
        return None
    try:
        return int(tool_id[len(prefix):])
    except ValueError:
        return None


def final_answer(state, n):
    state.bump("api_end_turn")
    head = "pong %d " % n
    return [{"type": "text", "text": head + padding(ANSWER_BYTES - len(head), n)}], "end_turn"


def bash_call(state, n):
    state.bump("api_tool_use")
    return [{"type": "tool_use", "id": "%s%d" % (TOOL_ID_PREFIX, n), "name": BASH_TOOL,
             "input": {"command": tool_command(state, n),
                       "description": "standin turn %d" % n}}], "tool_use"


def script_realistic(state, body):
    """user text -> the context tool -> Bash -> pong <n> and padding."""
    blocks = blocks_of(last_message(body))
    for block in blocks:
        if block.get("type") != "tool_result":
            continue
        n = result_turn(block, CONTEXT_ID_PREFIX)
        if n is not None:
            return bash_call(state, n)
        n = result_turn(block, TOOL_ID_PREFIX)
        return final_answer(state, state.turns if n is None else n)
    text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
    n = state.next_turn()
    if NO_TOOL in text:
        return final_answer(state, n)
    state.bump("api_mcp_tool_use")
    return [{"type": "tool_use", "id": "%s%d" % (CONTEXT_ID_PREFIX, n),
             "name": context_tool_name(state, body),
             "input": {"room_id": room_of(body)}}], "tool_use"


def paced_events(msg_id, model, blocks, stop, usage):
    """(event text, seconds to wait after it) as the real API paces them."""
    start_usage = dict(usage, output_tokens=1)
    yield sse("message_start", {"type": "message_start",
                                "message": message_json(msg_id, model, [], None, start_usage)}), 0
    yield sse("ping", {"type": "ping"}), 0
    for index, block in enumerate(blocks):
        if block["type"] == "text":
            yield sse("content_block_start", {"type": "content_block_start", "index": index,
                                              "content_block": {"type": "text", "text": ""}}), 0
            text = block["text"]
            for k, at in enumerate(range(0, len(text), DELTA_BYTES)):
                if k and k % PING_EVERY == 0:
                    yield sse("ping", {"type": "ping"}), 0
                yield sse("content_block_delta", {
                    "type": "content_block_delta", "index": index,
                    "delta": {"type": "text_delta", "text": text[at:at + DELTA_BYTES]}}), DELTA_SLEEP_S
        else:
            head = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
            yield sse("content_block_start", {"type": "content_block_start", "index": index,
                                              "content_block": head}), 0
            raw = json.dumps(block["input"], separators=(",", ":"))
            pieces = [""] + [raw[at:at + JSON_PIECE] for at in range(0, len(raw), JSON_PIECE)]
            for piece in pieces:
                yield sse("content_block_delta", {
                    "type": "content_block_delta", "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": piece}}), DELTA_SLEEP_S
        yield sse("content_block_stop", {"type": "content_block_stop", "index": index}), 0
    yield sse("message_delta", {"type": "message_delta",
                                "delta": {"stop_reason": stop, "stop_sequence": None},
                                "usage": {"output_tokens": usage["output_tokens"]}}), 0
    yield sse("message_stop", {"type": "message_stop"}), 0


# --- MCP (Streamable HTTP) --------------------------------------------------

CONTEXT_TOOL_SPEC = {
    "name": CONTEXT_TOOL,
    "description": "The room's recent conversation, with hourly and daily summaries.",
    "inputSchema": {"type": "object",
                    "properties": {"room_id": {"type": "string", "description": "the room"}},
                    "required": ["room_id"]},
}


def context_text(room):
    head = "Recent conversation in room %s:\n" % room
    return head + padding(MCP_TEXT_BYTES - len(head), 3)


def mcp_answer(message, realistic=False):
    """The JSON-RPC response to one message, or None for a notification."""
    if not isinstance(message, dict) or "method" not in message:
        return None if isinstance(message, dict) and "id" not in message else {
            "jsonrpc": "2.0", "id": None,
            "error": {"code": -32600, "message": "invalid request"}}
    if "id" not in message:
        return None
    method = message["method"]
    rid = message["id"]
    if method == "initialize":
        params = message.get("params") or {}
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": params.get("protocolVersion", MCP_PROTOCOL),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "standin", "version": "1"}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid,
                "result": {"tools": [CONTEXT_TOOL_SPEC] if realistic else []}}
    if method == "tools/call" and realistic:
        params = message.get("params") or {}
        if params.get("name") == CONTEXT_TOOL:
            room = str((params.get("arguments") or {}).get("room_id", ""))
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": context_text(room)}], "isError": False}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": "method not found: %s" % method}}


# --- the websocket ----------------------------------------------------------

def accept_value(key):
    return base64.b64encode(hashlib.sha1(key.encode("ascii") + GUID).digest()).decode("ascii")


def server_frame(opcode, payload):
    """An unmasked, final frame with the shortest length form."""
    n = len(payload)
    if n < 126:
        head = struct.pack("!BB", 0x80 | opcode, n)
    elif n < 65536:
        head = struct.pack("!BBH", 0x80 | opcode, 126, n)
    else:
        head = struct.pack("!BBQ", 0x80 | opcode, 127, n)
    return head + payload


class ProtocolError(Exception):
    pass


def read_exact(rfile, n):
    data = b""
    while len(data) < n:
        chunk = rfile.read(n - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def read_frame(rfile, need_mask=True):
    """(fin, opcode, payload) of one frame read from `rfile` (the self-test's
    client reads the server's unmasked frames with need_mask False)."""
    b0, b1 = read_exact(rfile, 2)
    if b0 & 0x70:
        raise ProtocolError("reserved bits set")
    masked = bool(b1 & 0x80)
    if need_mask and not masked:
        raise ProtocolError("client frame not masked")
    n = b1 & 0x7F
    if n == 126:
        (n,) = struct.unpack("!H", read_exact(rfile, 2))
    elif n == 127:
        (n,) = struct.unpack("!Q", read_exact(rfile, 8))
    if n > MAX_FRAME:
        raise ProtocolError("frame too large")
    mask = read_exact(rfile, 4) if masked else b""
    payload = read_exact(rfile, n)
    if masked:
        payload = bytes(c ^ mask[i & 3] for i, c in enumerate(payload))
    return bool(b0 & 0x80), b0 & 0x0F, payload


def take_frame(buf):
    """(fin, opcode, payload, size) of the masked frame at the front of
    `buf`, or None while it is incomplete."""
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    if b0 & 0x70:
        raise ProtocolError("reserved bits set")
    if not b1 & 0x80:
        raise ProtocolError("client frame not masked")
    n, at = b1 & 0x7F, 2
    if n == 126:
        if len(buf) < 4:
            return None
        (n,) = struct.unpack_from("!H", buf, 2)
        at = 4
    elif n == 127:
        if len(buf) < 10:
            return None
        (n,) = struct.unpack_from("!Q", buf, 2)
        at = 10
    if n > MAX_FRAME:
        raise ProtocolError("frame too large")
    if len(buf) < at + 4 + n:
        return None
    mask = bytes(buf[at:at + 4])
    payload = bytes(c ^ mask[i & 3] for i, c in enumerate(buf[at + 4:at + 4 + n]))
    return bool(b0 & 0x80), b0 & 0x0F, payload, at + 4 + n


PONG_LIMIT_S = 8                # how long /standin/ping waits for the pong


class Peer:
    """One joined websocket. One SSL object must not be read and written at
    once from two threads, so every read and write holds `lock`; the
    reader waits for data outside it."""

    def __init__(self, conn, room, peer_id):
        self.conn = conn
        self.room = room
        self.peer_id = peer_id
        self.lock = threading.Lock()
        self.ponged = threading.Event()

    def ping(self, limit_s):
        """Ping the peer: how long its pong took in ms, or None past limit_s."""
        self.ponged.clear()
        sent = time.monotonic()
        self.send(OP_PING, b"standin")
        if not self.ponged.wait(limit_s):
            return None
        return int((time.monotonic() - sent) * 1000)

    def send(self, opcode, payload):
        with self.lock:
            self.conn.sendall(server_frame(opcode, payload))

    def recv(self):
        """What has arrived, b"" once the peer has closed, None for nothing yet."""
        if not self.conn.pending():
            ready, _w, _x = select.select([self.conn], [], [], 0.25)
            if not ready:
                return None
        with self.lock:
            try:
                return self.conn.recv(65536)
            except (socket.timeout, ssl.SSLWantReadError):
                return None

    def send_json(self, value):
        self.send(OP_TEXT, json.dumps(value).encode("utf-8"))


def chat_value(text, ask=True, sender_type="user", sender=CHAT_SENDER, from_id=CHAT_FROM):
    """A human's chat as the Adele server relays it (adele lib/chat.ritz)."""
    value = {"type": "chat", "message": text, "sender": sender,
             "sender_type": sender_type, "from": from_id}
    if ask is not None:
        value["askClaude"] = ask
    return value


def card_answer(value, approve):
    """The room's answer to an approval or question card, or None."""
    card = value.get("tool_use_id")
    if card is None or approve == "none":
        return None
    if value.get("type") == "tool_approval_request":
        return {"type": "tool_approval_answer", "tool_use_id": card,
                "approved": approve == "allow", "answered_by": CHAT_FROM}
    if value.get("type") == "ask_user_question" and approve == "allow":
        answers = {}
        for q in value.get("questions") or []:
            if isinstance(q, dict):
                options = q.get("options") or [{}]
                first = options[0] if isinstance(options[0], dict) else {}
                answers[q.get("question", "")] = first.get("label", "yes")
        return {"type": "user_question_answer", "tool_use_id": card,
                "answers": answers, "answered_by": CHAT_FROM}
    return None


# --- the server -------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "standin/1"
    state = None
    log = None

    # The query is never logged: a join carries the room token in it.
    def log_request(self, code="-", size="-"):
        path = urlsplit(self.path).path
        self.log.line("%s %s %s %s" % (self.client_address[0], self.command, path, code))

    def log_message(self, fmt, *args):
        self.log.line("%s %s" % (self.client_address[0], fmt % args))

    # The TLS handshake gets the long limit a slow guest needs; the
    # connection then waits `timeout` (--idle when realistic) for each request.
    def setup(self):
        self.request.settimeout(600)
        self.request.do_handshake()
        super().setup()

    def start_chunked(self, status, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-cache")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.flush()

    def chunk(self, text):
        data = text.encode("utf-8") if isinstance(text, str) else text
        if data:
            self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
            self.wfile.flush()

    def end_chunked(self):
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    # Realistic: the connection stays up whatever the client asked for.
    def keep_alive(self):
        if self.state.realistic:
            self.close_connection = False

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_BODY:
            raise ValueError("body length")
        return self.rfile.read(n) if n else b""

    def json_body(self):
        raw = self.body()
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeError, ValueError):
            return None

    def reply(self, status, payload, content_type="application/json", extra=None):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload)
        raw = payload.encode("utf-8") if isinstance(payload, str) else payload
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if raw and self.command != "HEAD":
            self.wfile.write(raw)

    def not_found(self):
        self.reply(404, {"detail": "Not found."})

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        query = parse_qs(url.query)
        if path.startswith("/ws/") and self.headers.get("Upgrade", "").lower() == "websocket":
            return self.websocket(path)
        if path.startswith("/api/conversations/") and path.rstrip("/").endswith("/messages"):
            self.state.bump("history_calls")
            room = unquote(path[len("/api/conversations/"):].rstrip("/")[:-len("/messages")])
            limit = int((query.get("limit") or ["50"])[0] or 50)
            return self.reply(200, {"room_id": room, "count": 0, "offset": 0,
                                    "limit": limit, "messages": []})
        if path.rstrip("/") == "/api/whoami":
            self.state.bump("whoami_calls")
            return self.reply(200, {"id": 1, "username": "standin", "email": "",
                                    "peer_type": "user", "is_authenticated": True})
        if path.rstrip("/") == "/v1/models":
            self.state.bump("models")
            return self.reply(200, {"data": [{"type": "model", "id": MODEL,
                                              "display_name": "Standin",
                                              "created_at": "2026-01-01T00:00:00Z"}],
                                    "has_more": False, "first_id": MODEL, "last_id": MODEL})
        if path == "/standin/replies":
            room = (query.get("room") or [""])[0]
            return self.reply(200, self.state.snapshot(room))
        if path == "/standin/requests":
            with self.state.lock:
                return self.reply(200, {"requests": list(self.state.requests)})
        if path == "/standin/stats":
            return self.reply(200, self.state.counts())
        if path.rstrip("/") in ("/mcp", "/agast/mcp"):
            return self.reply(405, {"detail": "no server-sent stream"}, extra={"Allow": "POST"})
        self.not_found()

    def do_DELETE(self):
        if urlsplit(self.path).path.rstrip("/") in ("/mcp", "/agast/mcp"):
            return self.reply(200, b"")
        self.not_found()

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if path.rstrip("/") == "/v1/messages":
                return self.messages()
            if path.rstrip("/") == "/v1/messages/count_tokens":
                self.state.bump("count_tokens")
                body = self.json_body() or {}
                size = len(json.dumps(body.get("messages", [])))
                return self.reply(200, {"input_tokens": max(1, size // 4)})
            if path.rstrip("/") == "/mcp":
                return self.mcp("mcp_calls")
            if path.rstrip("/") == "/agast/mcp":
                return self.mcp("agast_calls")
            if path == "/standin/chat":
                return self.deliver()
            if path == "/standin/ping":
                return self.ping_room()
            if path.startswith("/oauth/token"):
                self.state.bump("login_calls")
                self.body()
                return self.reply(200, {"access_token": "standin-short", "token_type": "Bearer"})
            if path.startswith("/api/host-tokens"):
                self.state.bump("login_calls")
                self.body()
                return self.reply(201, {"token": "standin-host-token"})
            if path.startswith("/oauth/revoke_token"):
                self.state.bump("login_calls")
                self.body()
                return self.reply(200, {})
        except ValueError:
            return self.reply(400, {"detail": "bad request body"})
        self.body()
        self.not_found()

    def messages(self):
        state = self.state
        state.bump("api_requests")
        if not (self.headers.get("Authorization") or self.headers.get("x-api-key")):
            state.bump("api_no_bearer")
        body = self.json_body()
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
            state.bump("api_errors")
            return self.reply(400, {"type": "error", "error": {
                "type": "invalid_request_error", "message": "messages: expected a list"}})
        state.keep_request(body)
        if state.stall_after_tool and answers_a_tool(body):
            return self.stall()
        names = [t.get("name", "") for t in body.get("tools") or [] if isinstance(t, dict)]
        with state.lock:
            state.tool_names = names
        realistic = state.realistic
        blocks, stop = (script_realistic if realistic else script)(state, body)
        model = str(body.get("model") or MODEL)
        msg_id = "msg_standin_%d_%d" % (state.turns, state.stats["api_requests"])
        usage = usage_of(body, blocks)
        if realistic:
            usage["output_tokens"] = max(1, sum(len(json.dumps(b)) for b in blocks) // 4)
            extra = {"request-id": "req_" + msg_id}
            if body.get("stream"):
                state.bump("api_streamed")
                self.start_chunked(200, "text/event-stream; charset=utf-8", extra)
                for text, wait in paced_events(msg_id, model, blocks, stop, usage):
                    self.chunk(text)
                    if wait:
                        time.sleep(wait)
                self.end_chunked()
            else:
                self.reply(200, message_json(msg_id, model, blocks, stop, usage), extra=extra)
            return self.keep_alive()
        extra = {"request-id": "req_" + msg_id, "Connection": "close"}
        self.close_connection = True
        if body.get("stream"):
            state.bump("api_streamed")
            text = event_stream(msg_id, model, blocks, stop, usage)
            return self.reply(200, text, "text/event-stream; charset=utf-8", extra)
        self.reply(200, message_json(msg_id, model, blocks, stop, usage), extra=extra)

    def stall(self):
        """Say nothing, until the client goes or STALL_S passes: a steven
        waiting on it is silent, and adele's hung limit stops it."""
        self.state.bump("api_stalled")
        self.close_connection = True
        self.connection.settimeout(1.0)
        until = time.monotonic() + STALL_S
        while time.monotonic() < until:
            try:
                if not self.connection.recv(1):
                    return
            except socket.timeout:
                continue
            except OSError:
                return

    def mcp(self, counter):
        self.state.bump(counter)
        message = self.json_body()
        if message is None:
            return self.reply(400, {"jsonrpc": "2.0", "id": None,
                                    "error": {"code": -32700, "message": "parse error"}})
        session = {"Mcp-Session-Id": "standin-session"}
        realistic = self.state.realistic and counter == "mcp_calls"
        if realistic:
            self.keep_alive()
        if isinstance(message, list):
            answers = [a for a in (mcp_answer(m, realistic) for m in message) if a is not None]
            if not answers:
                return self.reply(202, b"", extra=session)
            return self.reply(200, answers, extra=session)
        answer = mcp_answer(message, realistic)
        if answer is None:
            return self.reply(202, b"", extra=session)
        if realistic and message.get("method") == "tools/call":
            self.state.bump("mcp_tool_calls")
            return self.mcp_event_stream(answer, session)
        self.reply(200, answer, extra=session)

    # One `event: message` carrying the reply, then the stream held open
    # with comments, as a Streamable HTTP server that might send more does.
    def mcp_event_stream(self, answer, session):
        self.start_chunked(200, "text/event-stream", session)
        self.chunk("event: message\ndata: %s\n\n" % json.dumps(answer, separators=(",", ":")))
        held = 0.0
        while held < MCP_HOLD_S:
            time.sleep(MCP_KEEPALIVE_S)
            held += MCP_KEEPALIVE_S
            self.chunk(": keep-alive\n\n")
        self.end_chunked()

    def deliver(self):
        body = self.json_body()
        if not isinstance(body, dict) or not body.get("room") or not body.get("text"):
            return self.reply(400, {"detail": "want {\"room\": R, \"text\": T}"})
        value = chat_value(str(body["text"]), body.get("ask", True),
                           str(body.get("sender_type", "user")))
        sent = 0
        for peer in self.state.peers(str(body["room"])):
            try:
                peer.send_json(value)
                sent += 1
            except OSError:
                pass
        self.state.bump("chats_delivered", sent)
        self.reply(200, {"delivered": sent})

    def ping_room(self):
        """How long the room's one peer takes to answer a websocket ping."""
        body = self.json_body() or {}
        peers = self.state.peers(str(body.get("room", "")))
        if len(peers) != 1:
            return self.reply(409, {"detail": "%d peers in the room" % len(peers)})
        self.reply(200, {"pong_ms": peers[0].ping(PONG_LIMIT_S)})

    def websocket(self, path):
        parts = [unquote(p) for p in path.split("/") if p]
        key = self.headers.get("Sec-WebSocket-Key", "")
        if len(parts) != 3 or not key or self.headers.get("Sec-WebSocket-Version") != "13":
            return self.reply(400, {"detail": "want /ws/<room>/<peer>/ and a version 13 key"})
        room, peer_id = parts[1], parts[2]
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept_value(key))
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        self.connection.settimeout(60)
        peer = Peer(self.connection, room, peer_id)
        self.state.join(room, peer)
        self.log.line("%s WS joined %s as %s" % (self.client_address[0], room, peer_id))
        try:
            peer.send_json({"type": "room_state", "room_id": room, "messages": [],
                            "peers": [{"peer_id": peer_id, "peer_type": "claude"}]})
            self.ws_loop(peer)
        except (EOFError, OSError, ssl.SSLError):
            pass
        except ProtocolError as why:
            self.log.line("%s WS %s refused: %s" % (self.client_address[0], room, why))
            try:
                peer.send(OP_CLOSE, struct.pack("!H", 1002))
            except OSError:
                pass
        finally:
            self.state.leave(room, peer)
            self.log.line("%s WS left %s" % (self.client_address[0], room))

    def ws_loop(self, peer):
        parts = []
        buf = bytearray()
        while True:
            found = take_frame(buf)
            if found is None:
                data = peer.recv()
                if data == b"":
                    return
                if data:
                    buf += data
                continue
            fin, opcode, payload, size = found
            del buf[:size]
            if opcode == OP_CLOSE:
                peer.send(OP_CLOSE, payload[:2])
                return
            if opcode == OP_PING:
                peer.send(OP_PONG, payload)
                continue
            if opcode == OP_PONG:
                peer.ponged.set()
                continue
            if opcode in (OP_TEXT, OP_BINARY):
                parts = [payload]
            elif opcode == OP_CONT and parts:
                parts.append(payload)
            else:
                raise ProtocolError("opcode %d" % opcode)
            if fin:
                self.ws_message(peer, b"".join(parts))
                parts = []

    def ws_message(self, peer, payload):
        try:
            value = json.loads(payload.decode("utf-8"))
        except (UnicodeError, ValueError):
            value = {"type": "unparsed", "text": payload.decode("utf-8", "replace")}
        if not isinstance(value, dict):
            value = {"type": "unparsed", "value": value}
        if value.get("type") == "ping":
            peer.send_json({"type": "pong"})
        self.state.record(peer.room, value)
        answer = card_answer(value, self.state.approve)
        if answer is not None:
            self.state.bump("approvals_answered")
            peer.send_json(answer)


class TlsServer(ThreadingHTTPServer):
    daemon_threads = True
    context = None

    # The handshake runs on the request's own thread, so a slow guest does
    # not hold up the accept loop.
    def get_request(self):
        sock, addr = self.socket.accept()
        sock.settimeout(600)
        return self.context.wrap_socket(sock, server_side=True,
                                        do_handshake_on_connect=False), addr

    # A peer that refuses the certificate, or drops a socket, is not a
    # server fault.
    def handle_error(self, request, client_address):
        Handler.log.line("%s connection error: %s" % (client_address[0], sys.exc_info()[1]))


def make_server(cert, key, port, log, approve, realistic=False, idle=IDLE_S,
                tool_command=TOOL_COMMAND):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    Handler.state = State(approve, realistic, tool_command)
    Handler.log = log
    Handler.timeout = idle if realistic else 600
    server = TlsServer(("127.0.0.1", port), Handler)
    server.context = context
    return server


def silent_listener(state):
    """A port that accepts every connection and never says a word: a server
    gone quiet. Its sockets are kept open, so the peer waits, not resets.
    Returns the port; the accept loop runs on a daemon thread."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    held = []

    def accept_loop():
        while True:
            conn, _ = sock.accept()
            held.append(conn)
            state.bump("silent_accepts")

    threading.Thread(target=accept_loop, daemon=True).start()
    return sock.getsockname()[1]


def write_port(path, port):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("%d\n" % port)
    os.replace(tmp, path)


# --- the self-test ----------------------------------------------------------

class WsClient:
    """A tiny masking client, enough to play adele."""

    def __init__(self, port, ctx, target):
        raw = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.sock = ctx.wrap_socket(raw, server_hostname="127.0.0.1")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\n"
                           "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n" % (target, port, key)).encode())
        self.rfile = self.sock.makefile("rb")
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self.rfile.read(1)
        assert head.startswith(b"HTTP/1.1 101"), head
        assert accept_value(key).encode() in head, head

    def send(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        body = bytes(c ^ mask[i & 3] for i, c in enumerate(payload))
        self.sock.sendall(head + mask + body)

    def send_json(self, value):
        self.send(OP_TEXT, json.dumps(value).encode("utf-8"))

    def recv(self):
        fin, opcode, payload = read_frame(self.rfile, need_mask=False)
        assert fin
        return opcode, payload

    def recv_json(self):
        opcode, payload = self.recv()
        assert opcode == OP_TEXT, opcode
        return json.loads(payload)


def self_test():
    if shutil.which("openssl") is None:
        print("self-test: SKIP (no openssl)")
        return 0
    work = tempfile.mkdtemp(prefix="standin-")
    try:
        cert, key = make_test_cert(work)
        run_self_test(work, cert, key)
        run_realistic_test(work, cert, key)
        run_failure_knobs_test()
        run_script_test()
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def make_test_cert(work):
    cert, key = os.path.join(work, "cert.pem"), os.path.join(work, "key.pem")
    subprocess.check_call(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-keyout", key, "-out", cert, "-days", "1", "-nodes", "-subj", "/CN=10.0.2.2",
         "-addext", "subjectAltName=IP:10.0.2.2,IP:127.0.0.1"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return cert, key


def sse_reply(data):
    """The blocks and stop reason an event stream assembles to, and its
    event names."""
    blocks, partial, stop, kinds = {}, {}, None, []
    for event in data.decode().split("\n\n"):
        line = [text for text in event.split("\n") if text.startswith("data: ")]
        if not line:
            continue
        value = json.loads(line[0][6:])
        kinds.append(value["type"])
        if value["type"] == "content_block_start":
            blocks[value["index"]] = dict(value["content_block"])
            partial[value["index"]] = ""
        elif value["type"] == "content_block_delta":
            d = value["delta"]
            if d["type"] == "text_delta":
                blocks[value["index"]]["text"] += d["text"]
            else:
                partial[value["index"]] += d["partial_json"]
        elif value["type"] == "content_block_stop" and partial[value["index"]]:
            blocks[value["index"]]["input"] = json.loads(partial[value["index"]])
        elif value["type"] == "message_delta":
            stop = value["delta"]["stop_reason"]
    assert kinds[0] == "message_start" and kinds[-1] == "message_stop", kinds
    return [blocks[i] for i in sorted(blocks)], stop, kinds


def run_self_test(work, cert, key):
    log_path = os.path.join(work, "standin.log")
    server = make_server(cert, key, 0, Log(log_path), "allow")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = ssl.create_default_context(cafile=cert)
    import http.client

    def call(method, path, body=None, headers=None):
        conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=10)
        raw = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, raw, dict({"Content-Type": "application/json"}, **(headers or {})))
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, resp.getheader("Content-Type", ""), data

    auth = {"Authorization": "Bearer x", "anthropic-version": "2023-06-01"}
    tools = [{"name": "Bash", "input_schema": {"type": "object"}}]
    hello = {"model": "opus", "stream": True, "tools": tools,
             "messages": [{"role": "user", "content": "hello"}]}
    status, ctype, data = call("POST", "/v1/messages", hello, auth)
    assert status == 200 and ctype.startswith("text/event-stream"), (status, ctype)
    blocks, stop, _kinds = sse_reply(data)
    assert stop == "tool_use" and blocks[0]["name"] == "Bash", blocks
    assert blocks[0]["input"]["command"] == "echo standin-tool-1", blocks
    result = {"model": "opus", "stream": True, "messages": [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": blocks},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": blocks[0]["id"],
                                      "content": "standin-tool-1\n"}]}]}
    blocks, stop, _kinds = sse_reply(call("POST", "/v1/messages", result, auth)[2])
    assert stop == "end_turn" and blocks[0]["text"] == "pong 1", blocks
    direct = {"model": "opus", "stream": True, "messages": [
        {"role": "user", "content": [{"type": "text", "text": "say NO_TOOL"}]}]}
    blocks, stop, _kinds = sse_reply(call("POST", "/v1/messages", direct, auth)[2])
    assert stop == "end_turn" and blocks[0]["text"] == "pong 2", blocks
    plain = json.loads(call("POST", "/v1/messages", dict(direct, stream=False), auth)[2])
    assert plain["content"][0]["text"] == "pong 3" and plain["stop_reason"] == "end_turn", plain
    assert call("POST", "/v1/messages", {"messages": "x"}, auth)[0] == 400
    assert "input_tokens" in json.loads(call("POST", "/v1/messages/count_tokens", direct)[2])
    assert json.loads(call("GET", "/v1/models")[2])["data"][0]["id"] == MODEL

    for path in ("/mcp", "/agast/mcp"):
        init = json.loads(call("POST", path, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                              "params": {"protocolVersion": MCP_PROTOCOL}})[2])
        assert init["result"]["protocolVersion"] == MCP_PROTOCOL, init
        status, _ctype, data = call("POST", path, {"jsonrpc": "2.0",
                                                   "method": "notifications/initialized"})
        assert status == 202 and data == b"", (status, data)
        listed = json.loads(call("POST", path, {"jsonrpc": "2.0", "id": 2,
                                                "method": "tools/list"})[2])
        assert listed["result"]["tools"] == [], listed
        other = json.loads(call("POST", path, {"jsonrpc": "2.0", "id": 3,
                                               "method": "tools/call"})[2])
        assert other["error"]["code"] == -32601, other

    history = json.loads(call("GET", "/api/conversations/r1/messages/?limit=50")[2])
    assert history["messages"] == [] and history["room_id"] == "r1", history
    assert json.loads(call("GET", "/api/whoami/")[2])["username"] == "standin"
    assert call("GET", "/nowhere")[0] == 404

    ws = WsClient(port, ctx, "/ws/r1/steven-harland/?peer_type=claude&peer_name=Steven&token=SECRET")
    assert ws.recv_json()["type"] == "room_state"
    status, _ctype, data = call("POST", "/standin/chat", {"room": "r1", "text": "hello"})
    assert json.loads(data)["delivered"] == 1, data
    chat = ws.recv_json()
    assert chat == chat_value("hello"), chat
    ws.send(OP_PING, b"live")
    assert ws.recv() == (OP_PONG, b"live")
    ws.send_json({"type": "ping"})
    assert ws.recv_json() == {"type": "pong"}
    ws.send_json({"type": "claude_thinking", "status": "started"})
    ws.send_json({"type": "tool_approval_request", "tool_use_id": "toolu_1", "tool_name": "Bash"})
    answer = ws.recv_json()
    assert answer["type"] == "tool_approval_answer" and answer["approved"] is True, answer
    ws.send_json({"type": "claude_response", "text": "pong", "partial": True})
    big = "pong 1 " + "x" * 70000
    ws.send_json({"type": "claude_response", "text": big, "partial": False})
    ws.send_json({"type": "claude_thinking", "status": "complete"})
    deadline = time.time() + 5
    while time.time() < deadline:
        seen = json.loads(call("GET", "/standin/replies?room=r1")[2])
        if len(seen["frames"]) >= 5:
            break
        time.sleep(0.05)
    assert seen["replies"] == [big], seen["replies"][:1]
    assert [f["type"] for f in seen["frames"]][-1] == "claude_thinking", seen["frames"]
    ws.send(OP_CLOSE, struct.pack("!H", 1000))
    assert ws.recv()[0] == OP_CLOSE
    ws.sock.close()

    time.sleep(0.2)
    stats = json.loads(call("GET", "/standin/stats")[2])
    want = {"api_requests": 5, "api_tool_use": 1, "api_end_turn": 3, "ws_joins": 1,
            "ws_open": 0, "mcp_calls": 4, "agast_calls": 4, "approvals_answered": 1,
            "chats_delivered": 1, "history_calls": 1}
    for name, value in want.items():
        assert stats[name] == value, (name, stats)
    server.shutdown()
    server.server_close()
    with open(log_path, encoding="utf-8") as handle:
        logged = handle.read()
    assert "SECRET" not in logged, "the join token reached the log"
    assert "/v1/messages 200" in logged, logged
    print("self-test: plain PASS (port %d)" % port)


def run_realistic_test(work, cert, key):
    import http.client
    log_path = os.path.join(work, "realistic.log")
    server = make_server(cert, key, 0, Log(log_path), "allow", realistic=True, idle=1.5)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = ssl.create_default_context(cafile=cert)
    # One connection for every request: the server must keep it up even
    # though each asks for close, as steven's do.
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=20)

    def call(method, path, body=None):
        conn.request(method, path, json.dumps(body).encode() if body is not None else None,
                     {"Content-Type": "application/json", "Connection": "close",
                      "Authorization": "Bearer x"})
        resp = conn.getresponse()
        data = resp.read()
        assert not resp.will_close or resp.getheader("Connection") is None
        return resp, data

    full = CONTEXT_TOOL_FULL
    tools = [{"name": "Bash"}, {"name": full}]
    system = [{"type": "text", "text": "You answer the Adele room r9. Its adele-context MCP "
                                       "tools take this room as room_id \"r9\"."}]
    history = [{"role": "user", "content": "hello"}]
    request = {"model": "opus", "stream": True, "tools": tools, "system": system}

    resp, data = call("POST", "/v1/messages", dict(request, messages=history))
    assert resp.getheader("Transfer-Encoding") == "chunked", resp.getheaders()
    blocks, stop, kinds = sse_reply(data)
    assert stop == "tool_use" and blocks == [
        {"type": "tool_use", "id": CONTEXT_ID_PREFIX + "1", "name": full,
         "input": {"room_id": "r9"}}], blocks
    assert kinds.count("content_block_delta") > 3, kinds
    history += [{"role": "assistant", "content": blocks},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": blocks[0]["id"],
                                              "content": "ctx"}]}]
    blocks, stop, kinds = sse_reply(call("POST", "/v1/messages", dict(request, messages=history))[1])
    assert stop == "tool_use" and blocks[0]["name"] == "Bash", blocks
    assert blocks[0]["input"]["command"] == "echo standin-tool-1", blocks
    history += [{"role": "assistant", "content": blocks},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": blocks[0]["id"],
                                              "content": "standin-tool-1"}]}]
    before = time.time()
    blocks, stop, kinds = sse_reply(call("POST", "/v1/messages", dict(request, messages=history))[1])
    took = time.time() - before
    text = blocks[0]["text"]
    assert stop == "end_turn" and text.startswith("pong 1 ") and len(text) == ANSWER_BYTES, text[:20]
    deltas = kinds.count("content_block_delta")
    assert deltas == ANSWER_BYTES // DELTA_BYTES + 1, deltas
    assert kinds.count("ping") == 1 + (deltas - 1) // PING_EVERY, kinds.count("ping")
    assert took >= deltas * DELTA_SLEEP_S, took
    blocks, stop, _kinds = sse_reply(call("POST", "/v1/messages", dict(
        request, messages=[{"role": "user", "content": "NO_TOOL please"}]))[1])
    assert stop == "end_turn" and blocks[0]["text"].startswith("pong 2 "), blocks[0]["text"][:9]

    listed = json.loads(call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1])
    assert [t["name"] for t in listed["result"]["tools"]] == [CONTEXT_TOOL], listed
    before = time.time()
    resp, data = call("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                       "params": {"name": CONTEXT_TOOL,
                                                  "arguments": {"room_id": "r9"}}})
    assert time.time() - before >= MCP_HOLD_S, "the stream was not held open"
    assert resp.getheader("Content-Type") == "text/event-stream", resp.getheaders()
    text = data.decode()
    assert text.startswith("event: message\ndata: ") and text.count(": keep-alive") == 4, text[-80:]
    answer = json.loads(text.split("\n")[1][6:])
    assert answer["id"] == 2 and len(answer["result"]["content"][0]["text"]) == MCP_TEXT_BYTES
    bad = call("POST", "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "nope"}})[1].decode()
    bad = json.loads(bad.split("\n")[1][6:])
    assert bad["error"]["code"] == -32601, bad
    agast = json.loads(call("POST", "/agast/mcp", {"jsonrpc": "2.0", "id": 4,
                                                   "method": "tools/list"})[1])
    assert agast["result"]["tools"] == [], agast

    # Idle past --idle: the server hangs up.
    time.sleep(2.5)
    assert conn.sock.recv(1) == b"", "the idle connection was kept"
    conn.close()
    stats = json.loads(http_get(port, ctx, "/standin/stats"))
    want = {"api_requests": 4, "api_mcp_tool_use": 1, "api_tool_use": 1, "api_end_turn": 2,
            "mcp_tool_calls": 2, "api_mcp_tool_offered": 1}
    for name, value in want.items():
        assert stats[name] == value, (name, stats)
    server.shutdown()
    server.server_close()
    print("self-test: realistic PASS (port %d, final answer %.1f s)" % (port, took))


def run_failure_knobs_test():
    """--tool-command fills in the turn's number; the silent port accepts
    and then says nothing."""
    state = State("allow", tool_command="sleep 300 | cat # {n}")
    blocks, stop = script(state, {"messages": [{"role": "user", "content": "go"}]})
    assert stop == "tool_use", stop
    assert blocks[0]["input"]["command"] == "sleep 300 | cat # 1", blocks
    assert "timeout" not in blocks[0]["input"], blocks
    state.tool_timeout_ms = 5000
    blocks, _ = script(state, {"messages": [{"role": "user", "content": "go"}]})
    assert blocks[0]["input"]["timeout"] == 5000, blocks
    state.tool_timeout_ms = 0
    port = silent_listener(state)
    conn = socket.create_connection(("127.0.0.1", port), timeout=5)
    conn.settimeout(1.0)
    try:
        conn.recv(1)
        raise AssertionError("the silent port spoke")
    except socket.timeout:
        pass
    conn.close()
    assert state.stats["silent_accepts"] == 1, state.stats
    state.tool_background = True
    blocks, _ = script(state, {"messages": [{"role": "user", "content": "go"}]})
    assert blocks[0]["input"].get("run_in_background") is True, blocks
    result = {"messages": [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": blocks[0]["id"], "content": "started"}]}]}
    assert answers_a_tool(result), result
    assert not answers_a_tool({"messages": [{"role": "user", "content": "go"}]})
    print("self-test: failure knobs PASS")


def run_script_test():
    """--script: a chat's word picks its calls, made one a request."""
    state = State("allow")
    state.script = {"MEND": [{"name": "Write", "input": {"file_path": "a"}},
                             {"name": "Bash", "input": {"command": "cat a"}}]}
    body = {"messages": [{"role": "user", "content": "MEND it"}]}
    for name in ("Write", "Bash"):
        state.keep_request(body)
        blocks, stop = script(state, body)
        assert stop == "tool_use" and blocks[0]["name"] == name, blocks
        body["messages"] += [
            {"role": "assistant", "content": blocks},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": blocks[0]["id"],
                                          "content": [{"type": "text", "text": "did " + name}]}]}]
    state.keep_request(body)
    assert script(state, body) == ([{"type": "text", "text": "pong 1"}], "end_turn")
    assert [r["results"] for r in state.requests] == [[], ["did Write"], ["did Bash"]], state.requests
    assert state.requests[2]["texts"] == ["MEND it"], state.requests
    blocks, _ = script(state, {"messages": [{"role": "user", "content": "go"}]})
    assert blocks[0]["input"]["command"] == "echo standin-tool-2", blocks
    print("self-test: script PASS")


def http_get(port, ctx, path):
    import http.client
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=10)
    conn.request("GET", path)
    data = conn.getresponse().read()
    conn.close()
    return data


def main():
    parser = argparse.ArgumentParser(description="Messages API and Adele stand-in, over TLS")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--port-file")
    parser.add_argument("--log")
    parser.add_argument("--lifetime", type=float, default=0, help="seconds; 0 is forever")
    parser.add_argument("--approve", choices=("allow", "deny", "none"), default="allow")
    parser.add_argument("--realistic", action="store_true",
                        help="paced, chunked, kept-alive, long replies; an MCP tool in each turn")
    parser.add_argument("--idle", type=float, default=IDLE_S,
                        help="realistic: seconds an idle connection is kept (30)")
    parser.add_argument("--tool-command", default=TOOL_COMMAND,
                        help="the Bash command each turn runs; {n} is the turn's number")
    parser.add_argument("--script", help="JSON: the tool calls a chat holding a word makes")
    parser.add_argument("--tool-background", action="store_true",
                        help="each turn's Bash call runs in the background")
    parser.add_argument("--tool-timeout-ms", type=int, default=0,
                        help="each turn's Bash call gets this timeout (0: steven's default)")
    parser.add_argument("--stall-after-tool", action="store_true",
                        help="a request carrying a tool_result is never answered")
    parser.add_argument("--silent-port-file",
                        help="also listen on a port that accepts and never answers; write it here")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.cert or not args.key:
        parser.error("--cert and --key are required")
    server = make_server(args.cert, args.key, args.port, Log(args.log), args.approve,
                         args.realistic, args.idle, args.tool_command)
    if args.script:
        with open(args.script, encoding="utf-8") as handle:
            Handler.state.script = json.load(handle)
    Handler.state.tool_background = args.tool_background
    Handler.state.stall_after_tool = args.stall_after_tool
    Handler.state.tool_timeout_ms = args.tool_timeout_ms
    port = server.server_address[1]
    if args.silent_port_file:
        write_port(args.silent_port_file, silent_listener(Handler.state))
    if args.port_file:
        write_port(args.port_file, port)
    print(port, flush=True)
    if args.lifetime > 0:
        threading.Timer(args.lifetime, lambda: os._exit(0)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
