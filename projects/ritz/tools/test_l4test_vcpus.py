"""l4test's word on how its vCPUs run, "at once" or "take turns" (AGAST #7798).

Suite lx fails when it is not the backend's way, so a busy host must not be
able to change it. This builds projects/lx/guest/l4test.c for the host, with
HOST below as the machine under its two threads.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from case_table import assert_rows

REPO = Path(__file__).resolve().parents[3]
L4TEST = REPO / "projects/lx/guest/l4test.c"

# argv[1] is how the threads get CPUs:
#   own     each its own
#   stolen  each its own, but the echoing one waits 600 ms for it, as on a
#           host that runs something else there first
#   one     both the same, so they really take turns
HOST = r"""
#define _GNU_SOURCE
#include <sched.h>
#include <string.h>
#include <unistd.h>
static int lend_cpu(pid_t pid, size_t size, const cpu_set_t *asked);
#define sched_setaffinity lend_cpu
#define main l4test_main
#include L4TEST
#undef main
#undef sched_setaffinity

enum { STOLEN_US = 600000 };
static const char *way;
static cpu_set_t ours;

static int lend_cpu(pid_t pid, size_t size, const cpu_set_t *asked) {
    if (CPU_COUNT(asked) > 1) return sched_setaffinity(pid, size, &ours);
    int echoing = gettid() != getpid();
    int skip = echoing && strcmp(way, "one") ? 1 : 0;
    cpu_set_t lent;
    CPU_ZERO(&lent);
    for (int cpu = 0; cpu < CPU_SETSIZE; cpu++)
        if (CPU_ISSET(cpu, &ours) && skip-- == 0) CPU_SET(cpu, &lent);
    if (echoing && !strcmp(way, "stolen")) usleep(STOLEN_US);
    return sched_setaffinity(pid, size, &lent);
}

int main(int argc, char **argv) {
    (void)argc;
    way = argv[1];
    if (sched_getaffinity(0, sizeof ours, &ours)) return 1;
    return how_vcpus_run();
}
"""


@pytest.mark.integration
def test_a_busy_host_does_not_make_vcpus_take_turns(tmp_path):
    if len(os.sched_getaffinity(0)) < 2:
        pytest.skip("two threads run at once only on two CPUs")
    source, probe = tmp_path / "host.c", tmp_path / "probe"
    source.write_text(HOST)
    subprocess.run(["gcc", "-O2", "-pthread", f'-DL4TEST="{L4TEST}"', "-o", str(probe), str(source)],
                   check=True, capture_output=True, timeout=120)

    def check(way, want):
        ran = subprocess.run([str(probe), way], capture_output=True, text=True, timeout=120)
        assert (ran.returncode, ran.stdout) == (0, f"l4: vcpus {want}\n")

    assert_rows(check, [
        ("a CPU each", ("own", "run at once")),
        ("a CPU each, one taken by the host for 600 ms", ("stolen", "run at once")),
        ("one CPU for both", ("one", "take turns")),
    ])
