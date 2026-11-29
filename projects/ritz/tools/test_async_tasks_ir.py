"""async/tasks.ritz compiles to an object at -O0 within bound (AGAST #5032).

THE DEFECT

`ritzlib/async/tasks.ritz` declares `Task` with two `[8192]u8` buffers
(~16 KB) and `TaskPool` as a `[256]Task` array (~4 MB). ritz0 read three
sites through a whole struct value instead of a GEP:

    if self.tasks[i].state == TASK_IDLE       # load %Task + extractvalue
    if self.tasks[i].id == task_id            # load %Task + extractvalue
    if self.pool.active_count >= ...          # load %TaskPool + extractvalue

`self.pool.active_count` loaded the whole 4 MB `%TaskPool` because `self` is a
`@&TaskServer` reference param: the read-through-a-place path covered locals
and globals (AGAST #1914), not `@T`/`@&T` reference params, so the struct
field `pool` was materialised as a value. clang -O0 then expands the aggregate
into one SelectionDAG node per scalar — over 300 s and 3.5 GB — which the CAS
cache hides on a warm host but times out any `--no-cache` or cold build.

THE FIX

ritz0 addresses an array's struct element and a `@T`/`@&T` reference param in
place, so a field read GEPs to the field and loads only it. clang -O0 on the
emitted `.ll` drops from >300 s to well under a second.

These tests pin that `tasks.ll` has no first-class `%Task`/`%TaskPool`
load/store, and that clang -O0 object-compiles it within 30 s with no cache.
"""

import re
import resource
import subprocess
import sys
import time
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parent.parent
RITZ0 = RITZ_ROOT / "ritz0" / "ritz0.py"
TASKS = RITZ_ROOT / "ritzlib" / "async" / "tasks.ritz"

# A healthy compile takes well under a second. The defect ran past 300 s.
O0_BOUND_S = 30
CLANG_MEM_BYTES = 4096 * 1024 * 1024

# `%Task`, `%TaskPool` and `%TaskServer` are the module's structs big enough
# that a whole-value load/store is the defect (Task ~16 KB, TaskPool ~4 MB).
BIG = r'%"?(?:struct\.[\w.]*\.)?(?:Task|TaskPool|TaskServer)"?'
FIRST_CLASS_BIG = re.compile(rf"(?:= load {BIG},|store {BIG} )")


@pytest.fixture(scope="module")
def tasks_ll(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("async_tasks") / "tasks.ll"
    r = subprocess.run(
        [sys.executable, str(RITZ0), str(TASKS), "-o", str(out),
         "--no-runtime", "--project-root", str(RITZ_ROOT)],
        capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"ritz0 failed on async/tasks.ritz:\n{r.stderr[-3000:]}"
    return out


@pytest.mark.integration
def test_tasks_ll_has_no_first_class_big_struct(tasks_ll):
    bad = [line.strip()[:160] for line in tasks_ll.read_text().splitlines()
           if FIRST_CLASS_BIG.search(line)]
    assert bad == [], ("first-class %Task/%TaskPool load/store; clang -O0 "
                       "expands these into one DAG node per scalar:\n"
                       + "\n".join(bad))


def _cap_address_space():
    resource.setrlimit(resource.RLIMIT_AS, (CLANG_MEM_BYTES, CLANG_MEM_BYTES))


@pytest.mark.integration
def test_tasks_compiles_at_O0_within_bound(tasks_ll):
    obj = tasks_ll.with_suffix(".o")
    start = time.monotonic()
    try:
        r = subprocess.run(
            ["clang", "-c", "-O0", "-fPIC", "-ffreestanding", "-fno-builtin",
             "--target=x86_64-unknown-linux-gnu", str(tasks_ll), "-o", str(obj)],
            capture_output=True, text=True, timeout=O0_BOUND_S,
            preexec_fn=_cap_address_space)
    except subprocess.TimeoutExpired:
        pytest.fail(f"clang -c -O0 on async/tasks.ll ran past {O0_BOUND_S}s")
    elapsed = time.monotonic() - start
    assert r.returncode == 0, r.stderr[-3000:]
    assert obj.exists()
    assert elapsed < O0_BOUND_S
