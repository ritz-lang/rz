"""`clang` for the suite's link steps, without clang's startup (AGAST #2793).

Why: the matrices link one tiny program per case with
`clang [-w] [start.o] main.ll -o main -nostdlib [-no-pie]`.  clang spends
~50 ms of that loading itself (an idle 12-thread host; 150-200 ms under the
gate's load); compiling a 6 KB module is ~2.5 ms of LLVM and linking it ~3 ms
of `ld`.  Thousands of cases paid the startup each.

How: `clang(cmd, **kw)` is a drop-in for `subprocess.run(cmd, **kw)`.

* For the shapes the matrices use — `.ll`/`.o` inputs, `-o`, `-c`, `-w`,
  `--target=<triple>`, `-nostdlib`, `-no-pie`, `-O0`, and nothing else — each
  `.ll` is compiled to an object by a helper process that has llvmlite
  loaded (LLVM aborts the process on a fatal error, so not in the pytest
  worker), the way clang's cc1 job would: the triple clang reports for that
  --target (its default without one), its target CPU, PIC, -O0.  The objects
  are then linked by the exact `ld` command clang itself would run, read
  once from `clang -###`.
* Anything else, or any failure on the way — IR that does not parse or
  verify, a helper that died, `ld` refusing — runs the original command
  with `subprocess.run`.  So every refusal a test sees, and its message, is
  real clang's; the fast path only ever stands in for a success.
* `RITZ_TEST_LINK=clang` sends everything to clang.

What it does not cover: llvmlite's LLVM is not clang's (22 vs 21 today).
IR that LLVM 22 accepts and clang 21 rejects would link here.  The gate's
example builds, regression matrix and differential corpus all link with
clang, and every test that asserts a link *fails* calls clang directly.
"""

from __future__ import annotations

import atexit
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

STATS = {"fast": 0, "fallback": 0}

# -O0 is clang's default and the level the helper compiles at (AGAST #2808).
_FLAGS = {"-w", "-nostdlib", "-no-pie", "-c", "-O0"}
# subprocess.run keywords the fast path can honour.
_KWARGS = {"cwd", "capture_output", "text", "check", "timeout"}
# A helper answer slower than this is treated as dead.
_HELPER_TIMEOUT = 120

_lock = threading.Lock()
_helper: subprocess.Popen | None = None
# Per --target (None: clang's default): {"triple", "cpu", "ld": {pie: [argv]}},
# or {} if unusable.  One helper serves one target; a command for another
# restarts it.
_probes: dict = {}
_helper_target: object = None

_HELPER_SRC = r"""
import json, sys
import llvmlite.binding as llvm
llvm.initialize_native_target()
llvm.initialize_native_asmprinter()
llvm.initialize_native_asmparser()
triple, cpu = sys.argv[1], sys.argv[2]
tm = llvm.Target.from_triple(triple).create_target_machine(
    cpu=cpu, opt=0, reloc="pic", codemodel="small")
layout = str(tm.target_data)
for line in sys.stdin:
    req = json.loads(line)
    try:
        with open(req["ll"]) as f:
            m = llvm.parse_assembly(f.read())
        m.verify()
        m.triple = triple
        if not m.data_layout:
            m.data_layout = layout
        elif m.data_layout != layout:
            raise ValueError("data layout differs from the target's")
        data = tm.emit_object(m)
        with open(req["obj"], "wb") as f:
            f.write(data)
        resp = {"ok": True}
    except Exception as e:
        resp = {"ok": False, "err": str(e)}
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


def _note_spawn(what: str) -> None:
    """A fast link is still a link: tell spawn_guard, as ritz0_inproc does."""
    guard = sys.modules.get("spawn_guard")
    if guard is not None:
        guard.note_spawn(what)


def _parse(cmd) -> dict | None:
    """The plan for `cmd` if the fast path models it, else None."""
    argv = [os.fspath(a) for a in cmd]
    if not argv or Path(argv[0]).name != "clang":
        return None
    out, inputs, flags, target = None, [], set(), None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "-o":
            if i + 1 >= len(argv) or out is not None:
                return None
            out = argv[i + 1]
            i += 2
            continue
        if a in _FLAGS:
            flags.add(a)
        elif a.startswith("--target=") and target is None:
            target = a.split("=", 1)[1]
        elif not a.startswith("-") and a.endswith((".ll", ".o")):
            inputs.append(a)
        else:
            return None
        i += 1
    if out is None or not inputs:
        return None
    if "-c" in flags:
        if len(inputs) != 1 or not inputs[0].endswith(".ll"):
            return None
    elif "-nostdlib" not in flags:
        return None  # crt files and libc: clang's business
    return {"clang": argv[0], "target": target, "out": out, "inputs": inputs,
            "compile_only": "-c" in flags, "pie": "-no-pie" not in flags}


def _probe_clang(clang: str, target: str | None) -> dict:
    """Read the triple, CPU and ld command clang would use for `target`
    (its default when None), from `clang -###`."""
    tflag = [f"--target={target}"] if target else []
    try:
        with tempfile.TemporaryDirectory(prefix="fast-link-probe-") as d:
            ll = os.path.join(d, "probe.ll")
            obj = os.path.join(d, "__FAST_LINK_IN__.o")
            open(ll, "w").close()
            open(obj, "w").close()
            cc1 = subprocess.run([clang, "-###", *tflag, "-c", ll, "-o", obj + ".out"],
                                 capture_output=True, text=True, cwd=d)
            job = shlex.split(cc1.stderr.strip().splitlines()[-1])
            triple = job[job.index("-triple") + 1]
            cpu = job[job.index("-target-cpu") + 1]
            ld = {}
            for pie in (True, False):
                cmd = [clang, "-###", *tflag, "-nostdlib", obj, "-o", "__FAST_LINK_OUT__"]
                if not pie:
                    cmd.insert(2, "-no-pie")
                r = subprocess.run(cmd, capture_output=True, text=True, cwd=d)
                job = shlex.split(r.stderr.strip().splitlines()[-1])
                if job.count(obj) != 1 or job.count("__FAST_LINK_OUT__") != 1:
                    return {}
                ld[pie] = job
            return {"triple": triple, "cpu": cpu, "ld": ld}
    except (OSError, ValueError, IndexError):
        return {}


def _get_probe(clang: str, target: str | None) -> dict:
    if target not in _probes:
        _probes[target] = _probe_clang(clang, target)
    return _probes[target]


def _start_helper(probe: dict) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-I", "-c", _HELPER_SRC, probe["triple"], probe["cpu"]],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, bufsize=1)


def _stop_helper() -> None:
    global _helper
    h, _helper = _helper, None
    if h is not None:
        try:
            h.kill()
            h.wait(timeout=5)
        except Exception:
            pass


atexit.register(_stop_helper)


def _helper_for_tests() -> subprocess.Popen | None:
    return _helper


def _codegen(probe: dict, ll: str, obj: str) -> bool:
    """Compile `ll` to `obj` in the helper. False on any failure."""
    global _helper
    for _ in range(2):  # a helper found dead is restarted once, for the next call
        if _helper is None or _helper.poll() is not None:
            if _helper is not None:
                _stop_helper()
                return False  # died since last time: this call goes to clang
            _helper = _start_helper(probe)
        try:
            _helper.stdin.write(json.dumps({"ll": ll, "obj": obj}) + "\n")
            _helper.stdin.flush()
            ready, _, _ = select.select([_helper.stdout], [], [], _HELPER_TIMEOUT)
            line = _helper.stdout.readline() if ready else ""
        except (OSError, ValueError):
            line = ""
        if not line:
            _stop_helper()
            return False
        return json.loads(line).get("ok") is True
    return False


def _fast(plan: dict, cwd) -> bool:
    """Run `plan` the fast way. True if it produced the output."""
    global _helper_target
    probe = _get_probe(plan["clang"], plan["target"])
    if not probe:
        return False
    if _helper is not None and _helper_target != plan["target"]:
        _stop_helper()
    _helper_target = plan["target"]
    base = Path(cwd) if cwd is not None else Path.cwd()
    out = str(base / plan["out"])
    inputs = [str(base / p) for p in plan["inputs"]]
    if plan["compile_only"]:
        return _codegen(probe, inputs[0], out)
    with tempfile.TemporaryDirectory(prefix="fast-link-") as d:
        objs = []
        for n, p in enumerate(inputs):
            if p.endswith(".o"):
                objs.append(p)
                continue
            obj = os.path.join(d, f"{n}.o")
            if not _codegen(probe, p, obj):
                return False
            objs.append(obj)
        ld = probe["ld"][plan["pie"]]
        argv = []
        for a in ld:
            if a.endswith("__FAST_LINK_IN__.o"):
                argv.extend(objs)
            elif a == "__FAST_LINK_OUT__":
                argv.append(out)
            else:
                argv.append(a)
        r = subprocess.run(argv, capture_output=True, cwd=str(base))
        return r.returncode == 0


# A freestanding test link has no ritzlib.memory to define the allocator
# primitives a Drop impl's glue calls, and no ritzlib.str for the read a
# move-only element's release makes: a single-file test program imports
# ritzlib as declarations only. Once Vec and String got Drop impls their
# scope-end drops referenced `free` (AGAST #2159), and once Vec's drop
# released the elements it holds they reference `memcpy` through ptr_read.
# Weak stubs stand in, so a link that does carry ritzlib's real ones uses
# those. The no-op `free` is enough for a codegen test, whose fake Vecs
# usually point at stack memory anyway (a real free would reject those); the
# `memcpy` is a real byte copy, since a test may read a moved value. Only
# expected-success links come through this module (module doc), so no
# refusal is masked.
_RUNTIME_STUB_SRC = """\
target triple = "x86_64-unknown-linux-gnu"

define weak i32 @free(i8* %p) {
entry:
  ret i32 0
}

define weak i8* @memcpy(i8* %dst, i8* %src, i64 %n) {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %next, %body ]
  %more = icmp ult i64 %i, %n
  br i1 %more, label %body, label %done
body:
  %sp = getelementptr i8, i8* %src, i64 %i
  %dp = getelementptr i8, i8* %dst, i64 %i
  %byte = load i8, i8* %sp
  store i8 %byte, i8* %dp
  %next = add i64 %i, 1
  br label %loop
done:
  ret i8* %dst
}
"""
_runtime_stub_path: Path | None = None


def _runtime_stub() -> Path:
    """The compiled no-op `free` and real `memcpy`, built once per session."""
    global _runtime_stub_path
    if _runtime_stub_path is None:
        directory = tempfile.mkdtemp(prefix="ritz-runtime-stub-")
        atexit.register(shutil.rmtree, directory, ignore_errors=True)
        ll = Path(directory) / "stubs.ll"
        ll.write_text(_RUNTIME_STUB_SRC)
        obj = Path(directory) / "stubs.o"
        # The triple it declares (AGAST #4978): without --target clang
        # compiles for its own default and warns -Woverride-module.
        built = subprocess.run(["clang", "-c", "--target=x86_64-unknown-linux-gnu",
                                str(ll), "-o", str(obj)],
                               capture_output=True, text=True)
        if built.returncode != 0:
            raise RuntimeError(f"runtime stubs would not compile:\n{built.stderr}")
        _runtime_stub_path = obj
    return _runtime_stub_path


def _with_runtime_stub(cmd):
    """`cmd`, a `-nostdlib` link, linking the `free` and `memcpy` stubs too."""
    if not isinstance(cmd, (list, tuple)) or "-nostdlib" not in cmd or "-c" in cmd:
        return cmd
    if os.environ.get("RITZ_TEST_NO_FREE_STUB"):
        return cmd
    stub = _runtime_stub()
    if any(os.fspath(a) == os.fspath(stub) for a in cmd):
        return cmd
    cmd = list(cmd)
    cmd.insert(1, str(stub))
    return cmd


def clang(cmd, **kwargs) -> subprocess.CompletedProcess:
    """`subprocess.run(cmd, **kwargs)` for a clang compile/link (module doc).

    A `-nostdlib` link also links the weak `free` and `memcpy` stubs (see
    _RUNTIME_STUB_SRC)."""
    cmd = _with_runtime_stub(cmd)
    plan = None
    if os.environ.get("RITZ_TEST_LINK", "") != "clang" and set(kwargs) <= _KWARGS:
        plan = _parse(cmd)
    if plan is not None:
        with _lock:
            ok = _fast(plan, kwargs.get("cwd"))
        if ok:
            with _lock:
                STATS["fast"] += 1
            _note_spawn("fast_link " + " ".join(os.fspath(a) for a in cmd))
            captured = kwargs.get("capture_output", False)
            empty = ("" if kwargs.get("text") else b"") if captured else None
            return subprocess.CompletedProcess(list(cmd), 0, empty, empty)
    with _lock:
        STATS["fallback"] += 1
    return subprocess.run(cmd, **kwargs)
