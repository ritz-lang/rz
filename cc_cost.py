"""Instructions rllvm itself spends on three ritz1 modules, per build."""
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
H = Path(__file__).parent; R = str(H / "ir") + "/"
(H / "cc").mkdir(exist_ok=True)
def go(a):
    tag, mod = a
    cg = H / "cc" / f"{tag}-{mod}.cg"
    subprocess.run(["valgrind", "--tool=callgrind", f"--callgrind-out-file={cg}", str(H / f"rllvm-{tag}"), "--target=x86_64-unknown-linux-gnu", "-c", "-O2", R + mod + "_sh.ll", "-o", str(cg) + ".o"], capture_output=True, check=True)
    return int([l for l in open(cg) if l.startswith(("summary:", "totals:"))][-1].split()[1])
mods = ["lexer", "emitter_match", "parser_gen"]
for tag in sys.argv[1:]:
    with ThreadPoolExecutor(3) as ex:
        print(tag, *[f"{m} {n/1e6:.0f}M" for m, n in zip(mods, ex.map(go, [(tag, m) for m in mods]))], flush=True)
