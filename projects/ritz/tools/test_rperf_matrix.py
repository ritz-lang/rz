#!/usr/bin/env python3
"""rperf's benchmark matrix runner, projects/rperf/tools/matrix.py.

The runner boots guests, which these tests do not: they pin what it does
with the output. The parsers read the exact lines rperf prints; the
static-PIE copy that lx runs refuses an ELF whose interpreter would have had
work to do; and NETWORK_FASTPATH.md's table is exactly what the committed
result documents render to, so a result and the doc cannot drift apart.
Each test runs its cases as table rows (case_table.py), under the tools/
suite's test cap.

Run with:
    python3 -m pytest projects/ritz/tools/test_rperf_matrix.py -q
"""

from __future__ import annotations

import importlib.util
import json
import struct
import sys
from pathlib import Path

import pytest
from case_table import assert_rows

ROOT = Path(__file__).resolve().parents[3]
MATRIX_PY = ROOT / "projects" / "rperf" / "tools" / "matrix.py"


def _load():
    spec = importlib.util.spec_from_file_location("rperf_matrix", MATRIX_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rperf_matrix"] = mod
    spec.loader.exec_module(mod)
    return mod


mx = _load()

RR_LINE = ("rperf: rr tcp size 64 count 6358 elapsed_ns 3000064998 p50_ns 283447 "
           "p99_ns 3373227 p99_9_ns 6075809 packets_per_sec 2119 packets_per_sec_64 2119")
RR_CYCLES = ("rperf: rr udp size 64 count 8577 elapsed_ns 3000208915 p50_ns 335320 p99_ns 459768 "
             "p99_9_ns 749381 packets_per_sec 2858 packets_per_sec_64 2858 cycles_per_packet 944442")
BULK = ("rperf: 10 bytes 0.001 s 80000 bits/sec sent\n"
        "rperf: 276731904 bytes 3.078 s 719251212 bits/sec sent\n"
        "rperf: 276731904 bytes 3.080 s 718784781 bits/sec received\n")
LX_CONSOLE = ("\x1b]5465;linux\x07rperf: No such device\n"
              "\x1b]5465;native\x1b\\rperf: timed out\n")


# ---------------------------------------------------------------------------
# Reading what rperf and lx print


def _parsed_rr():
    assert mx.parse_rr("noise\n" + RR_LINE + "\n") == {
        "transport": "tcp", "size": 64, "count": 6358, "elapsed_ns": 3000064998,
        "p50_ns": 283447, "p99_ns": 3373227, "p99_9_ns": 6075809,
        "packets_per_sec": 2119, "packets_per_sec_64": 2119,
    }


def _harland_cycles():
    assert mx.parse_rr(RR_CYCLES)["cycles_per_packet"] == 944442


def _server_count_is_no_report():
    assert mx.parse_rr("rperf: rr server tcp count 1042\n") is None


def _summary_by_flow():
    assert mx.parse_summary(BULK, "sent") == {"bytes": 276731904, "elapsed_ms": 3078,
                                              "bits_per_sec": 719251212}
    assert mx.parse_summary(BULK, "received")["elapsed_ms"] == 3080
    assert mx.parse_summary("rperf: 8 bytes 1.000 s 64 bits/sec received\n", "sent") is None


def _one_console_splits():
    console = "rperf: 8 bytes 2.000 s 32 bits/sec received\nrperf: 8 bytes 1.000 s 64 bits/sec sent\n"
    run = mx.outcome("tcp-bulk", "x", console, console)
    assert run["status"] == "ok"
    assert run["client"]["bits_per_sec"] == 64 and run["server"]["bits_per_sec"] == 32


def _failure_says_why():
    run = mx.outcome("tcp-rr", "x", "rperf: Connection timed out\n", "rperf: listening 5201\n")
    assert run["status"] == "fail" and run["client"] is None
    assert run["why"] == "Connection timed out"
    text = ("rperf: listening 5201\nlx: 10 words; the guest takes at most 8\n"
            "rperf: timed out\nrperf: timed out\nrperf: rr server udp count 0\n")
    assert mx.failure_of(text) == "10 words; the guest takes at most 8; timed out"
    assert mx.failure_of("") == "no report"


def _lx_titles_are_skipped():
    assert mx.outcome("udp-rr", "x", LX_CONSOLE, LX_CONSOLE)["why"] == "No such device; timed out"
    rr = "\x1b]5465;linux\x07" + RR_LINE + "\n"
    assert mx.outcome("tcp-rr", "x", rr, "")["client"]["count"] == 6358


def _arguments_per_mode():
    assert mx.client_args("tcp-bulk", 5, 64) == ["-t", "5"]
    assert mx.client_args("udp-rr", 3, 128) == ["--rr", "udp", "--size", "128", "--duration", "3"]
    assert mx.client_args("tcp-rr", 3, 64) == ["--rr", "tcp", "--duration", "3"], "the default size is implied"
    assert mx.server_args("tcp-bulk") == []
    assert mx.server_args("tcp-rr") == ["--rr", "tcp"]


def _nested_host():
    assert mx.cpu_info("model name\t: Xeon\nflags\t\t: fpu vmx hypervisor sse\n") == ("Xeon", True)
    assert mx.cpu_info("model name\t: EPYC\nflags\t\t: fpu svm sse\n") == ("EPYC", False)


@pytest.mark.unit
def test_output_parsing():
    assert_rows(lambda check: check(), [
        ("rr report", (_parsed_rr,)),
        ("Harland cycles per packet", (_harland_cycles,)),
        ("the server's count is no report", (_server_count_is_no_report,)),
        ("bulk summary by flow", (_summary_by_flow,)),
        ("one console, sender and receiver", (_one_console_splits,)),
        ("a failed run says why", (_failure_says_why,)),
        ("lx terminal titles", (_lx_titles_are_skipped,)),
        ("arguments per mode", (_arguments_per_mode,)),
        ("a host under a hypervisor is nested", (_nested_host,)),
    ])


# ---------------------------------------------------------------------------
# The static-PIE copy lx runs


def _elf(*, needed: bool = False, rela: int = 0) -> bytes:
    """A minimal ELF64 PIE: PT_INTERP, PT_DYNAMIC, and one section header."""
    ehdr, phent, shent = 64, 56, 64
    phnum = 2
    phoff = ehdr
    dyn_off = phoff + phnum * phent
    dyn = struct.pack("<qQ", mx.DT_NEEDED, 1) if needed else b""
    dyn += struct.pack("<qQ", 0, 0)
    shoff = dyn_off + len(dyn)
    out = bytearray(b"\x7fELF" + bytes([2, 1, 1]) + bytes(9))
    out += struct.pack("<HHIQQQIHHHHHH", mx.ET_DYN, 62, 1, 0, phoff, shoff, 0,
                       ehdr, phent, phnum, shent, 1, 0)
    out += struct.pack("<IIQQQQQQ", mx.PT_INTERP, 4, 0, 0, 0, 0, 0, 1)
    out += struct.pack("<IIQQQQQQ", mx.PT_DYNAMIC, 6, dyn_off, 0, 0, len(dyn), len(dyn), 8)
    out += dyn
    out += struct.pack("<IIQQQQIIQQ", 0, mx.SHT_RELA, 0, 0, 0, rela, 0, 0, 8, 24)
    return bytes(out)


def _refuses(elf: bytes, why: str):
    try:
        mx.without_interp(elf)
    except mx.NotStaticReady as e:
        assert why in str(e), str(e)
        return
    raise AssertionError(f"accepted an ELF that {why}")


def _nulls_only_interp():
    got = mx.without_interp(_elf())
    phoff = struct.unpack_from("<Q", got, 32)[0]
    types = [struct.unpack_from("<I", got, phoff + 56 * i)[0] for i in range(2)]
    assert types == [mx.PT_NULL, mx.PT_DYNAMIC]
    assert len(got) == len(_elf())


@pytest.mark.unit
def test_without_interp():
    assert_rows(lambda check: check(), [
        ("nulls only PT_INTERP", (_nulls_only_interp,)),
        ("refuses a library import", (lambda: _refuses(_elf(needed=True), "shared library"),)),
        ("refuses relocations", (lambda: _refuses(_elf(rela=24), "relocation"),)),
        ("refuses a non-ELF", (lambda: _refuses(b"#!/bin/sh\n" + bytes(64), "ELF64"),)),
    ])


# ---------------------------------------------------------------------------
# Result documents and the doc table


def _doc(row: str, started: str, p50: int, virt: str = "nested") -> dict:
    rr = {"transport": "tcp", "size": 64, "count": 1, "elapsed_ns": 1, "p50_ns": p50,
          "p99_ns": 2 * p50, "p99_9_ns": 3 * p50, "packets_per_sec": 1234, "packets_per_sec_64": 1234}
    return {
        "schema": mx.SCHEMA, "row": row, "pair": mx.ROW_BY_KEY[row].pair,
        "tier": mx.ROW_BY_KEY[row].tier, "topology": "t", "correctness_only": False,
        "started": started, "host": {"name": "h", "virt": virt, "accel": "kvm"},
        "runs": [
            {"direction": "a → b", "mode": "tcp-rr", "status": "ok", "client": rr},
            {"direction": "a → b", "mode": "tcp-bulk", "status": "ok",
             "client": {"bytes": 1, "elapsed_ms": 1, "bits_per_sec": 2_500_000_000}},
            {"direction": "a → b", "mode": "udp-rr", "status": "fail", "client": None, "why": "timed out"},
        ],
    }


def _newest_wins():
    table = mx.render_table([_doc("harland-linux", "2026-01-01T00:00:00Z", 100_000),
                             _doc("harland-linux", "2026-02-01T00:00:00Z", 50_000)])
    assert "| 50 / 100 / 150 (1,234 pps) |" in table
    assert "| 100 / 200" not in table


def _virt_kept_apart():
    table = mx.render_table([_doc("harland-linux", "2026-01-01T00:00:00Z", 1000, "nested"),
                             _doc("harland-linux", "2026-01-01T00:00:00Z", 1000, "bare-metal")])
    assert "h (nested, kvm)" in table and "h (bare-metal, kvm)" in table


def _cells():
    line = mx.render_table([_doc("harland-harland", "2026-01-01T00:00:00Z", 8_500)]).splitlines()[2]
    assert "| 2.50 |" in line, "bulk is Gbit/s"
    assert "| 8.5 / 17 / 26 (1,234 pps) |" in line, "rr below 10 µs keeps a decimal"
    assert line.endswith("| fail: timed out |"), "a failed run says so, and why"


def _matrix_order():
    body = mx.render_table([_doc("harland-harland", "2026-01-01T00:00:00Z", 1),
                            _doc("linux-loopback", "2026-01-01T00:00:00Z", 1)]).splitlines()[2:]
    assert "loopback" in body[0] and "Harland ↔ Harland" in body[1]


def _fill_between_markers():
    text = f"intro\n{mx.TABLE_BEGIN}\nstale\n{mx.TABLE_END}\noutro\n"
    once = mx.fill_doc(text, "| new |\n")
    assert once == f"intro\n{mx.TABLE_BEGIN}\n| new |\n{mx.TABLE_END}\noutro\n"
    assert mx.fill_doc(once, "| new |\n") == once, "idempotent"
    try:
        mx.fill_doc("no table here\n", "| x |\n")
    except ValueError:
        return
    raise AssertionError("a doc without markers was filled")


@pytest.mark.unit
def test_render_and_fill():
    assert_rows(lambda check: check(), [
        ("the newest document per row and host", (_newest_wins,)),
        ("bare-metal and nested apart", (_virt_kept_apart,)),
        ("cells", (_cells,)),
        ("matrix order", (_matrix_order,)),
        ("fill between the markers", (_fill_between_markers,)),
    ])


# ---------------------------------------------------------------------------
# The committed results and the doc


@pytest.mark.unit
def test_committed_results_cover_the_matrix():
    """Every row has a document; each measured every mode the row names; a run fails only
    in a correctness-only row, and says why; each file is named for its
    date, host and row."""
    docs = mx.load_results(mx.RESULTS_DIR)
    assert {d["row"] for d in docs} == set(mx.ROW_BY_KEY)
    for doc in docs:
        assert doc["host"]["virt"] in ("nested", "bare-metal")
        assert {r["mode"] for r in doc["runs"]} == set(mx.ROW_BY_KEY[doc["row"]].modes), doc["row"]
        for run in doc["runs"]:
            what = f"{doc['row']} {run['direction']} {run['mode']}"
            if run["status"] != "ok":
                assert doc["correctness_only"], f"{what} failed in a performance row"
                assert run.get("why"), f"{what} failed without saying why"
    for path in mx.RESULTS_DIR.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") == mx.SCHEMA:
            assert path.name == mx.result_name(doc["started"][:10], doc["host"]["name"], doc["row"])


@pytest.mark.unit
def test_the_doc_table_is_the_committed_results():
    doc = mx.DOC_PATH.read_text(encoding="utf-8")
    want = mx.fill_doc(doc, mx.render_table(mx.load_results(mx.RESULTS_DIR)))
    assert doc == want, "run `python3 projects/rperf/tools/matrix.py fill`"
