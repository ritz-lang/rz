"""Harland's wall clock: the CMOS RTC decoded once at boot (AGAST #5172).

The kernel reads the MC146818 through ports 0x70/0x71 after the ACPI FADT
(which may name a century register) and the TSC calibration, records
(realtime_at_boot, monotonic_at_boot), and answers CLOCK_REALTIME as that base
plus the monotonic elapsed time. The arithmetic lives in
drivers/cmos_calc.ritz (no imports, no hardware), which the behaviour test
compiles into a host program; its exit code names the failed claim. The
source-level tests pin the wiring: the kernel handler, the boot read, and
ritzlib.time's Harland now().
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
KERNEL_SRC = RITZ_ROOT.parent / "harland" / "kernel" / "src"
RTC_CALC = KERNEL_SRC / "drivers" / "cmos_calc.ritz"
RTC = KERNEL_SRC / "drivers" / "rtc.ritz"
TIME_RT = KERNEL_SRC / "syscall" / "runtime" / "time.ritz"
MAIN = KERNEL_SRC / "main.ritz"
ACPI = KERNEL_SRC / "drivers" / "acpi" / "tables.ritz"
RITZLIB_TIME = RITZ_ROOT / "ritzlib" / "time.ritz"

PROGRAM = """\
import drivers.cmos_calc

fn main() -> i32
    # BCD: each nibble is a decimal digit
    if bcd_to_bin(0x00) != 0 or bcd_to_bin(0x09) != 9 or bcd_to_bin(0x59) != 59 or bcd_to_bin(0x99) != 99
        return 1
    # the same byte is 59 in BCD, 59 binary for 0x3B
    if decode_value(0x59, false) != 59 or decode_value(0x3B, true) != 59
        return 2
    if decode_value(0x00, true) != 0 or decode_value(0x7F, true) != 127
        return 3
    # 12-hour: 12 AM is 0, 12 PM is 12, 1 PM is 13, 11 PM is 23
    if hour_24(0x12, false, false) != 0
        return 4
    if hour_24(0x92, false, false) != 12
        return 5
    if hour_24(0x01, false, false) != 1 or hour_24(0x81, false, false) != 13
        return 6
    if hour_24(0x11, false, false) != 11 or hour_24(0x91, false, false) != 23
        return 7
    # binary 12-hour: 12 AM is 0x0C, 12 PM adds the PM bit (0x80)
    if hour_24(0x0C, true, false) != 0 or hour_24(0x8C, true, false) != 12
        return 8
    # 24-hour ignores the PM bit path: BCD 0x23 and binary 23 are 23
    if hour_24(0x23, false, true) != 23 or hour_24(0x17, true, true) != 23
        return 9
    # leap years: 2000 yes, 1900 no, 2024 yes, 2100 no
    if not is_leap(2000) or is_leap(1900) or not is_leap(2024) or is_leap(2100) or is_leap(2023)
        return 10
    if days_in_month(2000, 2) != 29 or days_in_month(1900, 2) != 28 or days_in_month(2023, 2) != 28
        return 11
    if days_in_month(2024, 1) != 31 or days_in_month(2024, 4) != 30 or days_in_month(2024, 12) != 31
        return 12
    # civil-from-days
    if days_from_civil(1970, 1, 1) != 0
        return 13
    if days_from_civil(2000, 2, 29) != 11016
        return 14
    if days_from_civil(2038, 1, 19) != 24855
        return 15
    # epoch seconds: 2000-02-29, the 2038 boundary, 2024-01-01
    if unix_seconds(2000, 2, 29, 0, 0, 0) != 951782400
        return 16
    if unix_seconds(2038, 1, 19, 3, 14, 8) != 2147483648
        return 17
    if unix_seconds(2024, 1, 1, 0, 0, 0) != 1704067200
        return 18
    if unix_seconds(1970, 1, 1, 0, 0, 0) != 0
        return 19
    # field validation: 2000-02-29 is real, 2023-02-29 is not; bad fields
    if not fields_valid(2000, 2, 29, 0, 0, 0) or fields_valid(2023, 2, 29, 0, 0, 0)
        return 20
    if fields_valid(2024, 13, 1, 0, 0, 0) or fields_valid(2024, 1, 1, 24, 0, 0)
        return 21
    if fields_valid(2024, 1, 1, 0, 60, 0) or fields_valid(2024, 1, 1, 0, 0, 60)
        return 22
    if not fields_valid(1970, 1, 1, 0, 0, 0) or fields_valid(1969, 12, 31, 23, 59, 59)
        return 23
    # one offset word: realtime = now + (base - monotonic base), modulo 2^64
    if wall_clock_at(wall_clock_offset(1000000000, 500), 1500) != 1000001000
        return 24
    if wall_clock_at(wall_clock_offset(2000000000, 1000), 1000) != 2000000000
        return 25
    0
"""

CLAIMS = {1: "BCD decode", 2: "BCD vs binary decode", 3: "binary decode",
          4: "12 AM is 0", 5: "12 PM is 12", 6: "AM/PM 1", 7: "11 AM/PM",
          8: "binary 12-hour", 9: "24-hour ignores PM", 10: "leap years",
          11: "February length", 12: "month length", 13: "epoch day 0",
          14: "2000-02-29 days", 15: "2038-01-19 days",
          16: "2000-02-29 epoch", 17: "2038 boundary epoch", 18: "2024 epoch",
          19: "1970 epoch", 20: "leap-day validity", 21: "date validity",
          22: "minute/second validity", 23: "year range",
          24: "wall clock from the offset word", 25: "wall clock at the base"}


@pytest.mark.integration
def test_rtc_conversion_arithmetic(tmp_path):
    tree = tmp_path / "tree" / "drivers"
    tree.mkdir(parents=True)
    (tree / "cmos_calc.ritz").write_text(RTC_CALC.read_text())
    (tmp_path / "t.ritz").write_text(PROGRAM)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    objs = []
    for src, name, extra in [(tmp_path / "t.ritz", "t", ()),
                             (tree / "cmos_calc.ritz", "cmos_calc", ("--no-runtime",))]:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe), "-nostdlib", "-no-pie"],
                          capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {CLAIMS.get(rc, 'crash')}"


# --- source level: the kernel and ritzlib are wired to the RTC ---------------

def _code(path):
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _body(code, name):
    m = re.search(rf"^(?:pub\s+)?fn {name}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"fn {name} not found"
    return m.group(0)


@pytest.mark.unit
def test_cmos_calc_is_host_compilable():
    calc = _code(RTC_CALC)
    assert not re.search(r"^import\b", calc, re.M), "cmos_calc.ritz must stay import-free (host-compiled)"
    for fn in ("bcd_to_bin", "decode_value", "hour_24", "is_leap", "days_in_month",
               "days_from_civil", "unix_seconds", "fields_valid", "wall_clock_offset",
               "wall_clock_at"):
        assert re.search(rf"^pub fn {fn}\(", calc, re.M), f"cmos_calc.ritz doesn't export {fn}"


@pytest.mark.unit
def test_rtc_driver_reads_the_mc146818():
    rtc = _code(RTC)
    assert re.search(r"^const CMOS_ADDR: u16 = 0x70$", rtc, re.M), "CMOS address port 0x70"
    assert re.search(r"^const CMOS_DATA: u16 = 0x71$", rtc, re.M), "CMOS data port 0x71"
    # status B bits: 24-hour (bit 1) and binary (bit 2)
    assert re.search(r"^(pub )?const STATUS_B_HOURS_24: u8 = 0x02$", rtc, re.M), "24-hour bit"
    assert re.search(r"^(pub )?const STATUS_B_BINARY: u8 = 0x04$", rtc, re.M), "binary bit"
    # update-in-progress lives in status A bit 7
    assert re.search(r"^(pub )?const STATUS_A_UPDATE_IN_PROGRESS: u8 = 0x80$", rtc, re.M), "UIP bit"
    assert "acpi_fadt_century" in rtc, "the driver doesn't consult the FADT century register"
    for fn in ("rtc_init", "realtime_ns_now", "set_realtime"):
        assert re.search(rf"^pub fn {fn}\(", rtc, re.M), f"rtc.ritz doesn't export {fn}"


@pytest.mark.unit
def test_fadt_exposes_the_century_register():
    acpi = _code(ACPI)
    # ACPI 6.5 table 5.9: CENTURY is FADT offset 108
    assert re.search(r"^const FADT_CENTURY_OFF: u64 = 108$", acpi, re.M), "CENTURY is FADT offset 108"
    assert re.search(r"^pub fn acpi_fadt_century\(", acpi, re.M), "tables.ritz doesn't export acpi_fadt_century"


@pytest.mark.unit
def test_clock_gettime_answers_realtime_from_the_rtc():
    time_rt = _code(TIME_RT)
    handler = _body(time_rt, "sys_clock_gettime_handler")
    assert re.search(r"match clock_now_ns\(rdi\)\n.*\n\s+None => return Errno\.Inval", handler), \
        f"an unset wall clock is still Errno.Inval: {handler}"
    assert "shared_clock_ns(clock_id)" in _body(time_rt, "clock_now_ns")
    # the clocks any CPU reads: the wall clock is the RTC's, the monotonic ones the TSC's
    shared = _body(time_rt, "shared_clock_ns")
    assert re.search(r"ClockId\.Realtime as u64\n\s+return realtime_ns_now\(\)\n", shared), shared
    assert re.search(r"clock_is_monotonic\(clock_id\)\n\s+return Some\(time_ns\(\)\)\n", shared), shared


@pytest.mark.unit
def test_kernel_reads_the_rtc_once_after_acpi():
    main = _code(MAIN)
    assert re.search(r"^import drivers\.rtc \{ rtc_boot \}$", main, re.M), "main.ritz doesn't import rtc_boot"
    boot = _body(_code(RTC), "rtc_boot")
    assert "rtc_init()" in boot, boot
    kernel_main = _body(main, "kernel_main")
    # ACPI init parses the FADT (which names the century register) before the read
    assert kernel_main.index("init_smp(boot_info_addr)") < kernel_main.index("rtc_boot()"), kernel_main


@pytest.mark.unit
def test_ritzlib_time_has_a_harland_wall_clock():
    time = _code(RITZLIB_TIME)
    assert re.search(r'^\[\[target_os = "harland"\]\]\npub fn now\(', time, re.M), \
        "ritzlib.time has no Harland now()"
    harland_now = re.search(r'\[\[target_os = "harland"\]\]\npub fn now\(\).*?(?=^\[\[|^pub fn |\Z)',
                            time, re.M | re.S)
    assert harland_now and "clock_gettime" in harland_now.group(0), "Harland now() isn't on clock_gettime"
    # now_unix_ms() is built on now(), so it serves both targets
    assert re.search(r"^pub fn now_unix_ms\(", time, re.M)
