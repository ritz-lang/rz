#!/usr/bin/env python3
"""The idle boot's reading of /bin/sysrate's report: tools/prism_session.py
reports the process section as processes and the SYSCALLS section as
syscalls, so a syscall number is never named as a pid."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

# The report as the terminal shows it after `cat /tmp/idle.txt`.
REPORT = [
    "$ cat /tmp/idle.txt",
    "SYSRATE 5012 ms",
    "8 dash 38.3/s",
    "5 prism_session 19.1/s",
    "SYSCALLS",
    "257 257 83.1/s",
    "259 259 40.9/s",
    "SYSRATE OK",
]


def test_idle_rates_are_the_process_section_only():
    assert prism_session.idle_rates(REPORT) == ["8 dash 38.3", "5 prism_session 19.1"]


def test_idle_syscalls_are_the_syscall_section():
    assert prism_session.idle_syscalls(REPORT) == ["257 83.1", "259 40.9"]


def test_a_report_without_a_syscall_section_is_all_processes():
    lines = ["SYSRATE 5000 ms", "2 netd 10.1/s", "SYSRATE OK"]
    assert prism_session.idle_rates(lines) == ["2 netd 10.1"]
    assert prism_session.idle_syscalls(lines) == []


def test_the_over_list_is_not_a_syscall():
    lines = ["SYSRATE 5000 ms", "5 prism_session 31.2/s", "SYSCALLS", "257 257 83.2/s",
             "SYSRATE OVER", "5 prism_session 31.2/s"]
    assert prism_session.idle_rates(lines) == ["5 prism_session 31.2"]
    assert prism_session.idle_syscalls(lines) == ["257 83.2"]
