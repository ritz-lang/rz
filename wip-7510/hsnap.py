#!/usr/bin/env python3
"""#7510: hsnap.py SOCK STEM [ram]: registers, stacks and LAPICs of every CPU,
twice 1 s apart, then with `ram` all 2 GiB of machine RAM with it stopped."""
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("snap", os.path.expanduser("~/dev/ritz-lang/moved/7510/r7510-snap.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
sock, stem = sys.argv[1:3]
mon = m.Monitor(sock)
t0 = time.monotonic()
def regs(stopped):
    n = m.cpus(mon)
    mon.cmd("info registers -a")
    for i in range(n):
        mon.cmd(f"cpu {i}"); mon.cmd("info lapic")
        if stopped: mon.cmd("x/64gx $rsp")
regs(False); time.sleep(1)
mon.cmd("stop")
try:
    regs(True); mon.cmd("info pic"); mon.cmd("info network")
    if "ram" in sys.argv[3:]:
        mon.s.settimeout(300)
        print("pmemsave:", mon.cmd(f'pmemsave 0 0x80000000 "{os.path.abspath(stem)}.hram"').strip() or "ok")
finally:
    mon.cmd("cont")
open(stem + ".txt", "w").write("\n".join(mon.raw) + "\n")
print(f"took {time.monotonic() - t0:.1f}s")
