"""The rz skills use one bulk MCP call per batch (AGAST #5405).

Measured over rz + rz-planning: claim/complete/archive/scratchpad-check calls
ran in bursts of 43-55, one tool call per item. The bulk tools (#5398, #5399)
do a whole batch in one call. These tests hold the skills to that, and hold
them to the safety rules the bulk reply depends on:

  * a run of finished tickets is one ``batch_tasks`` call with ``close`` ops
    (claim + complete in one step), not a claim + complete per ticket;
  * a reap-queue read is one ``check_scratchpad_items`` call for every index,
    and ``get_scratchpad(unchecked_only=True)`` for the open queue;
  * a batch of rooms is one ``archive_rooms`` call;
  * a fan-out is one ``send_room_messages`` call, ``sender_name`` set;
  * a run of tickets is one ``create_tasks`` / ``get_rollups`` call;
  * per-op failures are reported, and a ticket whose claim would be refused
    is never bulk-closed.

Run with:
    python3 -m pytest projects/ritz/tools/test_bulk_mcp_skills.py -q
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
CLAUDE = REPO_ROOT / ".claude"
ITERATE = CLAUDE / "skills" / "rz-iterate"
DOCS = {
    # The coordinator skill is SKILL.md plus the pages it opens on an event,
    # and the AGAST conventions it defers to.
    "skill": [ITERATE / "SKILL.md", ITERATE / "trains.md", ITERATE / "spawn.md",
              ITERATE / "hosts.md", CLAUDE / "skills" / "agast" / "SKILL.md"],
    "room": CLAUDE / "skills" / "rz-iterate" / "ROOM.md",
    "spawn": CLAUDE / "commands" / "spawn-ritz-room.md",
    "reap": CLAUDE / "commands" / "reap-ritz-room.md",
}


def doc(name: str) -> str:
    paths = DOCS[name] if isinstance(DOCS[name], list) else [DOCS[name]]
    return "\n".join(p.read_text() for p in paths)


def flat(text: str) -> str:
    """One line, so a phrase split across a wrap still matches."""
    return " ".join(text.split())


def section(name: str, head: str, next_head: str = "\n## ") -> str:
    text = doc(name)
    assert head in text, f"{head!r} missing from {DOCS[name]}"
    return text.split(head, 1)[1].split(next_head, 1)[0]


def invocation(tool: str) -> re.Pattern[str]:
    """`tool(` as a call, not `tool_s(` or a bare mention with no arguments.

    No leading ``\\b``: the call is often written fully qualified
    (``mcp__adele-context__check_scratchpad_item(...)``), where ``_`` and
    ``c`` are both word characters and no boundary exists before the name.
    """
    return re.compile(rf"{re.escape(tool)}\s*\(")


def per_item(text: str, tool: str) -> list[str]:
    """Lines that pair a 'for each / per ...' instruction with a call."""
    hits = []
    for m in re.finditer(r"(?i)\b(for each|one per|per (?:ticket|item|room))\b", text):
        window = text[m.start(): m.start() + 240]
        if invocation(tool).search(window):
            hits.append(window.splitlines()[0])
    return hits


@pytest.mark.parametrize("name", list(DOCS))
def test_no_singular_scratchpad_check(name):
    """A 45-item queue is one `check_scratchpad_items` call, never a loop."""
    assert not invocation("check_scratchpad_item").search(doc(name)), DOCS[name]
    assert not per_item(doc(name), "check_scratchpad_item"), DOCS[name]


@pytest.mark.parametrize("name", list(DOCS))
def test_no_singular_room_archive(name):
    """A batch of rooms is one `archive_rooms` call, never one per room."""
    assert not invocation("archive_room").search(doc(name)), DOCS[name]
    assert not per_item(doc(name), "archive_room"), DOCS[name]


def test_reap_queue_read_is_one_unchecked_only_call():
    text = doc("skill")
    assert re.search(r"get_scratchpad\(\s*room_id=\"rz\"\s*,\s*unchecked_only=True", text)
    assert re.search(r"check_scratchpad_items\(\s*room_id=\"rz\"\s*,\s*indices=", text)
    reap = doc("reap")
    assert re.search(r"get_scratchpad\([^)]*unchecked_only=True", reap)
    assert re.search(r"check_scratchpad_items\([^)]*indices=", reap)
    # The FIFO is worked one reap at a time, but the ticks are one call.
    assert not per_item(doc("skill"), "check_scratchpad_item")
    assert not per_item(reap, "check_scratchpad_item")


def test_finished_tickets_close_as_one_batch_tasks_call():
    """`close` claims and completes in one op; a run is one call."""
    skill = doc("skill")
    assert re.search(r"batch_tasks\(\s*ops=", skill)
    assert '"op": "close"' in skill
    assert not per_item(skill, "complete_task")
    assert not per_item(doc("reap"), "complete_task")
    # `close` is documented as claim + complete in one step, not a pair.
    assert "claims and completes in one step" in flat(skill)


def test_archives_are_one_bulk_call_after_a_land():
    text = doc("skill")
    assert re.search(r"archive_rooms\(\s*room_ids=", text)
    assert re.search(r"archive_rooms\(\s*room_ids=", doc("reap"))


def test_fan_out_is_one_send_room_messages_call():
    spawn = doc("spawn")
    assert re.search(r"send_room_messages\(", spawn)
    assert "sender_name=" in spawn
    assert re.search(r'"sender_name"\s*:', spawn)
    assert "ask_claude" in spawn
    # A batch spawn sends no message per room: each briefing goes in with
    # its own `adele room spawn --briefing-file` (#6101), and anything sent
    # to the batch afterwards is one send_room_messages call.
    batch = section("spawn", "## Batch Spawning")
    assert "--briefing-file" in batch
    assert re.search(r"send_room_messages\(", batch)
    assert not invocation("send_room_message").search(batch)
    # A fan-out in the coordinator skill says so too.
    assert re.search(r"send_room_messages\(", doc("skill"))


def test_runs_of_tickets_use_bulk_agast_calls():
    skill = doc("skill")
    assert re.search(r"create_tasks\(", skill)
    assert re.search(r"get_rollups\(", skill)
    # One create call per survey, and one roll-up call for a run of goals.
    assert not per_item(skill, "create_task")
    assert not per_item(skill, "get_rollup")


def test_bulk_safety_rules_are_stated():
    """Per-op failures are reported; a refused claim is never bulk-closed."""
    text = flat(doc("skill"))
    assert re.search(r"(?i)per-op|each op\b|every op\b", text)
    assert re.search(r"(?i)claim would be refused", text)
    assert re.search(r"(?i)report .*fail", text)
