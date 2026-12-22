#!/usr/bin/env python3
"""The iperf3 rows of the benchmark matrix, projects/rperf/tools/iperf3.py.

The runner boots guests, which these tests do not: they pin how it reads
iperf3's JSON reports, that a run which moved nothing is a failure, and
that NETWORK_FASTPATH.md's iperf3 table is what the committed result
documents render to.

Run with:
    python3 -m pytest projects/ritz/tools/test_rperf_iperf3.py -q
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from case_table import assert_rows

ROOT = Path(__file__).resolve().parents[3]
IPERF3_PY = ROOT / "projects" / "rperf" / "tools" / "iperf3.py"


def _load():
    spec = importlib.util.spec_from_file_location("rperf_iperf3", IPERF3_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rperf_iperf3"] = mod
    spec.loader.exec_module(mod)
    return mod


ip = _load()

TCP = {"end": {
    "sum_sent": {"seconds": 5.0, "bytes": 1300, "bits_per_second": 30e6, "retransmits": 3},
    "sum_received": {"seconds": 5.1, "bytes": 1250, "bits_per_second": 25e6},
}}
UDP = {"end": {
    "sum": {"seconds": 5.0, "bytes": 700, "bits_per_second": 1.05e6, "jitter_ms": 0.4,
            "lost_packets": 2, "packets": 400, "lost_percent": 0.5},
}}


def _tcp_is_what_arrived():
    assert ip.report_of("tcp", TCP) == {"bytes": 1250, "bits_per_sec": 25_000_000, "retransmits": 3}


def _udp_counts_loss():
    assert ip.report_of("udp", UDP) == {
        "bytes": 700, "bits_per_sec": 1_050_000, "lost": 2, "packets": 400, "jitter_us": 400}


def _udp_takes_the_receivers_sum():
    both = {"end": dict(UDP["end"], sum_received=dict(UDP["end"]["sum"], bytes=600))}
    assert ip.report_of("udp", both)["bytes"] == 600


def _outcome_ok():
    run = ip.outcome(ip.Mode("tcp", 4, True), "server", TCP, "")
    assert run["status"] == "ok" and run["direction"] == "guest → host" and run["streams"] == 4


def _a_guest_client_sends_to_the_host():
    assert ip.outcome(ip.Mode("tcp", 1, False), "client", TCP, "")["direction"] == "guest → host"
    assert ip.outcome(ip.Mode("tcp", 1, True), "client", TCP, "")["direction"] == "host → guest"


def _iperf3s_error_is_the_reason():
    run = ip.outcome(ip.Mode("udp", 1, False), "server", {"error": "unable to connect"}, "")
    assert run["status"] == "fail" and run["why"] == "unable to connect"


def _nothing_received_fails():
    empty = {"end": {"sum": dict(UDP["end"]["sum"], packets=0, bytes=0)}}
    assert ip.outcome(ip.Mode("udp", 1, False), "server", empty, "")["why"] == "no data arrived"
    lost = {"end": {"sum": dict(UDP["end"]["sum"], packets=9, lost_packets=9)}}
    assert ip.outcome(ip.Mode("udp", 1, False), "server", lost, "")["why"] == "no data arrived"


def _a_document_on_the_guests_console():
    console = '/bin/lx /opt/iperf3 iperf3 -J\n\x1b]5465;linux\x07{\n\t"end": {}\n}\n\x1b]5465;native\x07'
    assert ip.json_report(console) == {"end": {}}
    assert ip.json_report("iperf3: error") is None


def _another_tier_fails():
    run = ip.outcome(ip.MODES[0], "client", TCP, "")
    assert ip.on_tier(run, "1g", "lx: vm exits 9148 net 1g\n") == run
    assert ip.on_tier(run, "1g", "lx: vm exits 12 net 2g\n")["why"] == "the guest took 2g"
    assert ip.on_tier(run, "2g", "")["status"] == "fail"


def _no_report_fails():
    run = ip.outcome(ip.Mode("tcp", 1, False), "server", None, "no prompt")
    assert run["status"] == "fail" and run["why"] == "no prompt"


def test_reading_iperf3():
    assert_rows(lambda check: check(), [
        ("tcp is what arrived", (_tcp_is_what_arrived,)),
        ("udp counts loss", (_udp_counts_loss,)),
        ("udp takes the receivers sum", (_udp_takes_the_receivers_sum,)),
        ("outcome ok", (_outcome_ok,)),
        ("a guest client sends to the host", (_a_guest_client_sends_to_the_host,)),
        ("iperf3s error is the reason", (_iperf3s_error_is_the_reason,)),
        ("nothing received fails", (_nothing_received_fails,)),
        ("a document on the guests console", (_a_document_on_the_guests_console,)),
        ("another tier fails", (_another_tier_fails,)),
        ("no report fails", (_no_report_fails,)),
    ])


def _client_words():
    words = ip.client_args(ip.Mode("udp", 4, True), "10.0.2.2", 5201, 5)
    assert words == ["-c", "10.0.2.2", "-p", "5201", "-t", "5", "-P", "4", "-R", "-u", "-l", "1400"]
    assert ip.client_args(ip.Mode("tcp", 1, False), "h", 9, 5) == ["-c", "h", "-p", "9", "-t", "5", "-P", "1"]


def _every_mode_both_ways():
    assert len(ip.MODES) == 8 and len(set(ip.MODES)) == 8


def test_what_is_run():
    assert_rows(lambda check: check(), [
        ("client words", (_client_words,)),
        ("every mode both ways", (_every_mode_both_ways,)),
    ])


def _doc(started: str, runs: list[dict], row: str = "iperf3-lx-2g") -> dict:
    r = ip.ROW_BY_KEY[row]
    return {"schema": ip.SCHEMA, "row": r.key, "pair": r.pair, "tier": r.tier, "topology": "slirp",
            "correctness_only": True, "started": started, "runs": runs,
            "host": {"name": "h", "virt": "nested", "accel": "tcg"}}


def _one_line_per_role_and_direction():
    runs = [ip.outcome(m, "server", TCP if m.transport == "tcp" else UDP, "") for m in ip.MODES]
    lines = ip.render_table([_doc("2026-12-22T00:00:00Z", runs)]).splitlines()
    assert len(lines) == 4, lines
    assert "| 25.0 | 25.0 | 1.05 (0.5% lost) | 1.05 (0.5% lost) |" in lines[2]


def _the_newest_document_wins():
    old = _doc("2026-12-21T00:00:00Z", [ip.outcome(ip.MODES[0], "server", None, "stale")])
    new = _doc("2026-12-22T00:00:00Z", [ip.outcome(ip.MODES[0], "server", TCP, "")])
    table = ip.render_table([new, old])
    assert "stale" not in table and "25.0" in table


def _a_failure_shows_its_reason():
    assert "fail: no prompt" in ip.render_table(
        [_doc("2026-12-22T00:00:00Z", [ip.outcome(ip.MODES[0], "server", None, "no prompt")])])


def test_the_table():
    assert_rows(lambda check: check(), [
        ("one line per role and direction", (_one_line_per_role_and_direction,)),
        ("the newest document wins", (_the_newest_document_wins,)),
        ("a failure shows its reason", (_a_failure_shows_its_reason,)),
    ])


def test_committed_results_cover_both_rows():
    docs = {d["row"]: d for d in ip.load_results(ip.RESULTS_DIR)}
    assert set(docs) == set(ip.ROW_BY_KEY)
    for doc in docs.values():
        served = {(r["transport"], r["streams"], r["direction"]) for r in doc["runs"]
                  if r["guest"] == "server" and r["status"] == "ok"}
        assert len(served) == len(ip.MODES), f"{doc['row']}: {served}"


def test_the_doc_table_is_the_committed_results():
    text = ip.DOC_PATH.read_text(encoding="utf-8")
    assert ip.fill_doc(text, ip.render_table(ip.load_results(ip.RESULTS_DIR))) == text
