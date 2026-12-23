"""jo_scan.py <tag>...: in every captured module, does each jo/jno follow an add or sub, with only moves between?"""
import subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
H = Path(__file__).resolve().parent
(H / "ref7").mkdir(exist_ok=True)
def go(a):
    tag, ll = a
    o = H / "ref7" / f"j-{tag}-{ll.stem}.o"
    if subprocess.run([str(H / f"rllvm-{tag}"), *ll.with_suffix(".flags").read_text().split(), "-c", str(ll), "-o", str(o)], capture_output=True).returncode:
        return 0, 0
    d = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(o)], capture_output=True, text=True).stdout.splitlines()
    o.unlink()
    ops = [l.split("\t")[1].split()[0] if "\t" in l and l.split("\t")[1].split() else "" for l in d]
    n = bad = 0
    for i, x in enumerate(ops):
        if x in ("jo", "jno"):
            n += 1; k = i - 1
            while ops[k].startswith("mov"): k -= 1
            bad += ops[k] not in ("add", "sub", "inc", "dec", "addl", "addq", "subl", "subq")
    return n, bad
for tag in sys.argv[1:]:
    with ThreadPoolExecutor(6) as ex:
        r = list(ex.map(go, [(tag, l) for l in sorted((H / "cap/mods").glob("*.ll"))]))
    print(tag, "jo/jno", sum(x[0] for x in r), "not on a sum", sum(x[1] for x in r), "in modules", sum(x[1] > 0 for x in r))
