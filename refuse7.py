"""Every captured module through two rllvm builds: refusals, changed objects, text size, and jo/jno counts."""
import subprocess, sys, hashlib, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
H = Path(__file__).resolve().parent
OUT = H / "ref7"; OUT.mkdir(exist_ok=True)
def go(a):
    tag, ll = a
    o = OUT / f"{tag}-{ll.stem}.o"
    fl = ll.with_suffix(".flags").read_text().split()
    r = subprocess.run([str(H / f"rllvm-{tag}"), *fl, "-c", str(ll), "-o", str(o)], capture_output=True, text=True)
    if r.returncode: return ll.name, None, r.stderr[-150:], 0, 0
    size = int(subprocess.run(["size", str(o)], capture_output=True, text=True).stdout.split("\n")[1].split()[0])
    d = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(o)], capture_output=True, text=True).stdout
    n = len(re.findall(r"\tjn?o\b", d)); h = hashlib.sha1(o.read_bytes()).hexdigest(); o.unlink()
    return ll.name, h, "", size, n
mods = sorted((H / "cap/mods").glob("*.ll"))
res = {}
for tag in sys.argv[1:3]:
    with ThreadPoolExecutor(6) as ex: res[tag] = list(ex.map(go, [(tag, m) for m in mods]))
    r = res[tag]
    print(tag, "modules", len(r), "refused", sum(x[1] is None for x in r), "text", sum(x[3] for x in r), "jo/jno", sum(x[4] for x in r), flush=True)
a, b = res[sys.argv[1]], res[sys.argv[2]]
print("changed", sum(x[1] != y[1] for x, y in zip(a, b)), "newly refused", [y[0] for x, y in zip(a, b) if x[1] and not y[1]][:5])
for x in b:
    if x[1] is None: print(x[0], x[2]); break
