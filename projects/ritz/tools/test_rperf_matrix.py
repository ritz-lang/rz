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
import inspect
import json
import struct
import sys
import tempfile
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
sys.path.insert(0, str(ROOT / "projects" / "harland" / "tools"))
from shell_session import PROMPT  # noqa: E402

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
    wait = mx.server_args("udp-rr")
    assert int(wait[wait.index("-t") + 1]) >= 60, "it counts from the bind: a client guest boots first"


def _nested_host():
    assert mx.cpu_info("model name\t: Xeon\nflags\t\t: fpu vmx hypervisor sse\n") == ("Xeon", True)
    assert mx.cpu_info("model name\t: EPYC\nflags\t\t: fpu svm sse\n") == ("EPYC", False)


class _Console:
    """A shell console that says `output` once and ends each read at `what`."""

    def __init__(self, output: bytes):
        self.left = output

    def type_line(self, line):
        pass

    def expect(self, what, timeout):
        """`what` is bytes or a pattern such as PROMPT; the output starts a line."""
        if isinstance(what, bytes):
            head, found, tail = self.left.partition(what)
            if not found:
                return None
            self.left = tail
            return head + found
        found = what.search(b"\n" + self.left)
        if found is None:
            return None
        out, self.left = self.left[: found.end() - 1], self.left[found.end() - 1:]
        return out


def _background_server():
    def starts(output):
        shell = object.__new__(mx.ShellGuest)
        shell.con, shell.prompt = _Console(output), PROMPT
        return shell.start("rperf -s &", b"rperf: listening", 5)

    assert starts(b"[1] 16\r\n/> rperf: listening 5201\r\n"), "after the prompt"
    assert starts(b"[1] 16\r\nrperf: listening 5201\r\n/> "), "before the prompt"
    assert not starts(b"[1] 16\r\n/> rperf: Address in use\r\n"), "never"


def _lx_accelerator():
    vmx, svm = "flags\t\t: fpu vmx sse\n", "flags\t\t: fpu svm sse\n"
    tcg = ("tcg", mx.LX_TCG_CPU)
    assert mx.lx_machine("kvm", vmx) == ("kvm", "host")
    assert mx.lx_machine("kvm", svm) == ("kvm", "host")
    assert mx.lx_machine("kvm", "flags\t\t: fpu sse\n") == tcg, "KVM with neither"
    assert mx.lx_machine("tcg", vmx) == tcg, "TCG lends no VMX"
    assert mx.lx_machine("kvm", "vmx flags\t: x\n") == tcg, "only the flags line counts"


def _row_accelerator():
    vmx = "flags\t\t: fpu vmx sse\n"
    row = mx.ROW_BY_KEY
    assert mx.row_accel(row["harland-linux"], "kvm", vmx) == "kvm", "a plain row: the bench's"
    assert mx.row_accel(row["native-lx"], "kvm", vmx) == "kvm", "lx on VMX"
    assert mx.row_accel(row["native-lx"], "kvm", "flags\t\t: svm\n") == "kvm", "lx on SVM"
    assert mx.row_accel(row["native-lx"], "kvm", "flags\t\t: sse\n") == "tcg", "lx with neither"
    # test_lx_vf_boot.sh forces TCG: a VF's interrupt binds to SVM's vCPUs only.
    assert mx.row_accel(row[mx.LX_VF_KEY], "kvm", vmx) == "tcg", "the VF row is always TCG"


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
        ("the accelerator lx runs on", (_lx_accelerator,)),
        ("the accelerator a row reports", (_row_accelerator,)),
        ("a background server's first line", (_background_server,)),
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
def test_a_before_row_is_labeled_in_the_table():
    doc = _doc("bridge-harland-host", "2026-01-01T00:00:00Z", 1000)
    doc["row"] = "bridge-harland-host-before"
    table = mx.render_table([doc])
    assert "Harland ↔ host Linux (tap bridge) (before)" in table
    plain = mx.render_table([_doc("bridge-harland-host", "2026-01-01T00:00:00Z", 1000)])
    assert "(before)" not in plain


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


# Rows the matrix had before the tap bridge. They stay committed.
BASE_ROWS = ("linux-loopback", "harland-linux", "harland-harland", "native-lx")


def _base_row(row: str) -> str:
    if row.endswith("-before"):
        return row[: -len("-before")]
    return row


@pytest.mark.integration
def test_committed_results_cover_the_matrix():
    """The original rows stay committed. A newer row is committed only once
    it has been measured, and then every mode the row names is present. A
    run fails only in a correctness-only row, and says why. Each file is
    named for its date, host and row."""
    docs = mx.load_results(mx.RESULTS_DIR)
    assert set(BASE_ROWS) <= set(mx.ROW_BY_KEY)
    assert set(BASE_ROWS) <= {d["row"] for d in docs}
    assert set(BASE_ROWS) <= {d["row"] for d in mx.committed_results()}, "the ratchet reads HEAD's"
    for doc in docs:
        assert _base_row(doc["row"]) in mx.ROW_BY_KEY, doc["row"]
        assert doc["host"]["virt"] in ("nested", "bare-metal")
        assert {r["mode"] for r in doc["runs"]} == set(mx.ROW_BY_KEY[_base_row(doc["row"])].modes), doc["row"]
        for run in doc["runs"]:
            what = f"{doc['row']} {run['direction']} {run['mode']}"
            if run["status"] != "ok":
                assert doc["correctness_only"], f"{what} failed in a performance row"
                assert run.get("why"), f"{what} failed without saying why"
            elif doc["row"] in mx.PERFORMANCE_ROWS:
                client = run["client"]
                if run["mode"] == "tcp-bulk":
                    assert client["bytes"] > 0, what
                else:
                    assert client["count"] > 0, what
    for path in mx.RESULTS_DIR.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") == mx.SCHEMA:
            assert path.name == mx.result_name(doc["started"][:10], doc["host"]["name"], doc["row"])


def _ok(direction: str, mode: str, **client) -> dict:
    return {"direction": direction, "mode": mode, "status": "ok", "client": client}


@pytest.mark.unit
def test_bridge_ratios_and_the_regression_ratchet(monkeypatch, tmp_path):
    """Exactly 15%, 80%, 50% and 2x pass. One step past fails."""
    _ratchet_holds_a_row_to_its_own_committed_result()
    _rounds_keep_the_median_and_any_failure()
    _a_regressed_run_fails_and_is_not_written(monkeypatch, tmp_path)
    assert mx.regressed(1000, 849, higher_is_worse=False)
    assert not mx.regressed(1000, 850, higher_is_worse=False)
    assert mx.regressed(1000, 1151, higher_is_worse=True)
    assert not mx.regressed(1000, 1150, higher_is_worse=True)
    assert not mx.regressed(0, 1, higher_is_worse=False)

    harland = {"runs": [
        _ok(mx.DIR_HARLAND_TO_HOST, "tcp-bulk", bits_per_sec=80),
        _ok(mx.DIR_HOST_TO_HARLAND, "tcp-bulk", bits_per_sec=100),
        _ok(mx.DIR_HARLAND_TO_HOST, "tcp-rr", p50_ns=200, p99_ns=400),
        _ok(mx.DIR_HOST_TO_HARLAND, "tcp-rr", p50_ns=100, p99_ns=200),
    ]}
    guest = {"runs": [
        _ok(mx.DIR_LINUX_TO_HOST, "tcp-bulk", bits_per_sec=160),
        _ok(mx.DIR_HOST_TO_LINUX, "tcp-bulk", bits_per_sec=200),
        _ok(mx.DIR_LINUX_TO_HOST, "tcp-rr", p50_ns=100, p99_ns=200),
        _ok(mx.DIR_HOST_TO_LINUX, "tcp-rr", p50_ns=50, p99_ns=100),
    ]}
    on_the_line = mx.bridge_ratios(harland, guest)
    assert on_the_line["tx_balance"] == 0.80
    assert on_the_line["bulk_harland_to_host_over_linux"] == 0.50
    assert on_the_line["rr_harland_to_host_p50_times"] == 2.0
    assert on_the_line["rr_harland_to_host_p99_times"] == 2.0
    assert mx.ratio_failures(on_the_line) == []

    harland["runs"][0]["client"]["bits_per_sec"] = 79
    short = mx.bridge_ratios(harland, guest)
    assert short["tx_balance"] < 0.80
    assert any("tx balance" in item for item in mx.ratio_failures(short))
    harland["runs"][0]["client"]["bits_per_sec"] = 80
    harland["runs"][2]["client"]["p50_ns"] = 201
    slow = mx.bridge_ratios(harland, guest)
    assert any(item.startswith("rr_harland_to_host_p50_times") for item in mx.ratio_failures(slow))

    linux = {"runs": [_ok(mx.DIR_LINUX_LINUX, "tcp-bulk", bits_per_sec=200)]}
    guests = {"runs": [
        _ok(mx.DIR_HARLAND_TO_LINUX, "tcp-bulk", bits_per_sec=100),
        _ok(mx.DIR_LINUX_TO_HARLAND, "tcp-bulk", bits_per_sec=99),
    ]}
    ratios = mx.guest_ratios(guests, linux)
    assert ratios["bulk_harland_to_guest_over_linux"] == 0.50
    assert [m.split()[0] for m in mx.ratio_failures(ratios)] == ["bulk_guest_to_harland_over_linux"]
    assert mx.guest_ratios(guests, {"runs": []}) == {}

    for key in mx.PERFORMANCE_ROWS:
        assert key in mx.ROW_BY_KEY
        topo = mx.ROW_BY_KEY[key].topology
        if key.startswith("bridge"):
            assert "tap bridge" in topo, key
        if key == "bridge-linux-guest":
            assert "same virtio" in topo
        if key.startswith("internet"):
            assert "remote" in topo, key


def _measured(bits: int, *, host: str = "box", accel: str = "kvm", mode: str = "tcp-bulk", **over) -> dict:
    client = {"bits_per_sec": bits} if mode == "tcp-bulk" else {"p50_ns": bits}
    return {"row": "bridge-harland-linux", "profile": "release", "rr_size": 64, "correctness_only": False,
            "host": {"name": host, "virt": "nested", "accel": accel},
            "runs": [_ok(mx.DIR_HARLAND_TO_LINUX, mode, **client)], **over}


def _ratchet_holds_a_row_to_its_own_committed_result():
    held = _measured(1000)

    def check(docs: list[dict], new: dict, fails: int) -> None:
        reasons = mx.ratchet_failures(docs, new)
        assert len(reasons) == fails, reasons

    assert_rows(check, [
        ("15% slower is the line", ([held], _measured(850), 0)),
        ("one past it fails", ([held], _measured(849), 1)),
        ("nothing committed", ([], _measured(1), 0)),
        ("another host's result", ([_measured(1000, host="other")], _measured(1), 0)),
        ("another accelerator's", ([_measured(1000, accel="tcg")], _measured(1), 0)),
        ("another profile's", ([_measured(1000, profile="debug")], _measured(1), 0)),
        ("the newest result counts", ([held, _measured(500)], _measured(430), 0)),
        ("a later document without the mode", ([held, _measured(9, mode="tcp-rr")], _measured(849), 1)),
        ("a failed run is no baseline",
         ([held, _measured(0, runs=[{"direction": mx.DIR_HARLAND_TO_LINUX, "mode": "tcp-bulk",
                                     "status": "fail", "client": None}])], _measured(849), 1)),
        ("UDP latency too", ([_measured(100, mode="udp-rr")], _measured(116, mode="udp-rr"), 1)),
        ("a correctness-only row", ([held], _measured(1, correctness_only=True), 0)),
    ])


def _a_regressed_run_fails_and_is_not_written(monkeypatch, tmp_path):
    """The run exits 1 and its document stays in scratch, so a second run
    cannot pass against it; --accept-regression writes it."""
    host = {"name": "box", "virt": "nested", "accel": "kvm"}
    rate = {"now": 849}
    monkeypatch.setattr(mx, "host_facts", lambda accel: dict(host))
    monkeypatch.setattr(mx, "git_commit", lambda: "0" * 40)
    monkeypatch.setattr(mx, "detect_accel", lambda: "kvm")
    monkeypatch.setattr(mx, "RPERF_DIR", tmp_path)
    (tmp_path / "build" / "release").mkdir(parents=True)
    (tmp_path / "build" / "release" / "rperf").write_bytes(b"")
    monkeypatch.setattr(mx, "committed_results",
                        lambda: [dict(_measured(1000), row="linux-loopback", host=host)])
    monkeypatch.setattr(mx, "run_row", lambda b, row, modes, peer=None: [
        _ok(mx.DIR_HARLAND_TO_LINUX, "tcp-bulk", bits_per_sec=rate["now"])])

    def run(*more: str) -> tuple[int, int]:
        results = tmp_path / "results"
        code = mx.main(["run", "--rows", "linux-loopback", "--scratch", str(tmp_path / "scratch"),
                        "--results", str(results), *more])
        written = len(list(results.glob("*.json")))
        for path in results.glob("*.json"):
            path.unlink()
        return code, written

    assert run() == (1, 0)
    assert list((tmp_path / "scratch").glob("*.json")), "the refused document is kept for a look"
    assert run("--accept-regression") == (0, 1)
    rate["now"] = 850
    assert run() == (0, 1)


def _rounds_keep_the_median_and_any_failure():
    def rounds(mode: str, key: str, *values: int) -> dict:
        got = mx.median_runs([[_ok("d", mode, **{key: v})] for v in values])
        assert len(got) == 1
        return got[0]

    assert rounds("tcp-bulk", "bits_per_sec", 9, 1, 5)["client"]["bits_per_sec"] == 5
    assert rounds("tcp-bulk", "bits_per_sec", 9, 1)["client"]["bits_per_sec"] == 1
    assert rounds("tcp-rr", "p50_ns", 9, 1)["client"]["p50_ns"] == 9
    assert rounds("tcp-bulk", "bits_per_sec", 9, 1, 5)["rounds"] == [9, 1, 5]
    assert "rounds" not in rounds("tcp-bulk", "bits_per_sec", 9)
    bad = {"direction": "d", "mode": "tcp-rr", "status": "fail", "client": None, "why": "timed out"}
    assert mx.median_runs([[_ok("d", "tcp-rr", p50_ns=1)], [bad]]) == [bad]


@pytest.mark.unit
def test_an_internet_peer_is_named_by_host_never_by_address():
    """Results are committed and published; the peer's address is not."""
    assert mx.peer_label("skronk", "aaron@203.0.113.9") == "skronk"
    assert mx.peer_label("", "aaron@skronk") == "skronk"
    assert mx.peer_label("", "skronk") == "skronk"
    assert mx.peer_label("", "") == "the peer"


@pytest.mark.unit
def test_harland_taps_cap_gso_to_one_virtio_buffer():
    """A Harland guest posts 32768-byte buffers and asks for GUEST_TSO4.
    The Linux guest row stays uncapped: its baseline was measured that way."""
    room = 32768 - 12 - 14
    assert mx.live.harland_gso_max("bridge-harland-host") == room
    assert mx.live.harland_gso_max("bridge-harland-harland") == room
    assert mx.live.harland_gso_max("internet-harland") == room
    assert mx.live.harland_gso_max("bridge-linux-guest") is None
    assert mx.live.harland_gso_max("internet-linux") is None
    assert mx.live.HARLAND_GSO_MAX <= room


@pytest.mark.unit
def test_gso_cap_covers_the_bridge_the_route_uses():
    """A socket's size goal is the bridge's, because that is the route.
    Dropping the bridge from the cap brings back one-MSS software segmentation."""
    both = mx.live.gso_cap_commands("rperfbr0", ("rperfa",), 16000)
    assert [cmd[3] for cmd in both] == ["rperfbr0", "rperfa"]
    assert all(cmd[-1] == "16000" for cmd in both)
    two = mx.live.gso_cap_commands("rperfbr0", ("rperfa", "rperfb"), 16000)
    assert [cmd[3] for cmd in two] == ["rperfbr0", "rperfa", "rperfb"]
    assert mx.live.gso_cap_commands("rperfbr0", ("rperfa",), None) == []
    assert "_cap_gso" in inspect.getsource(mx.live.TapBridge._up)
    assert "_cap_gso" in inspect.getsource(mx.live.TapBridge.nic)


@pytest.mark.unit
def test_linux_guest_init_assigns_eth0_before_exec():
    """The guest kernel does not apply ip=. rperf is a child of init,
    so its exit does not panic and drop the summary still in the UART."""
    src = mx.linux_guest_init_c(["-c", "10.99.0.1", "-p", "9", "-t", "5"])
    assert "SIOCSIFADDR" in src
    assert "10.99.0.20" in src
    assert "/sys/class/net/eth0" in src
    assert src.index("SIOCSIFADDR") < src.index('execv("/rperf"')
    assert src.index("fork()") < src.index('execv("/rperf"')
    assert src.index('execv("/rperf"') < src.index("waitpid(")
    assert "pause()" in src
    assert "-t" in src and "5" in src
    assert "10.99.0.21" in mx.live.linux_guest_init_c(["-s"], mx.live.LINUX_PEER_IP)


@pytest.mark.unit
def test_cpio_and_archive_before():
    blob = mx.cpio_newc([("bin/rperf", b"hello", 0o100755)])
    assert blob.startswith(b"070701")
    assert b"TRAILER!!!" in blob
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        src = directory / "2026-12-16-bangerang-bridge-harland-host.json"
        src.write_text(json.dumps({
            "row": "bridge-harland-host",
            "started": "2026-12-16T01:02:03Z",
            "host": {"name": "bangerang"},
        }), encoding="utf-8")
        dest = mx.archive_before(src)
        assert dest is not None
        assert dest.name == "2026-12-16-bangerang-bridge-harland-host-before.json"
        assert json.loads(dest.read_text(encoding="utf-8"))["row"] == "bridge-harland-host-before"
        first = dest.read_text(encoding="utf-8")
        src.write_text(json.dumps({
            "row": "bridge-harland-host",
            "started": "2026-12-16T04:05:06Z",
            "host": {"name": "bangerang"},
            "later": True,
        }), encoding="utf-8")
        again = mx.archive_before(src)
        assert again == dest
        assert dest.read_text(encoding="utf-8") == first
        assert mx.archive_before(dest) is None


@pytest.mark.unit
def test_the_doc_table_is_the_committed_results():
    doc = mx.DOC_PATH.read_text(encoding="utf-8")
    want = mx.fill_doc(doc, mx.render_table(mx.load_results(mx.RESULTS_DIR)))
    assert doc == want, "run `python3 projects/rperf/tools/matrix.py fill`"
