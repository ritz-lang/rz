import sys,os,time
sys.path.insert(0,'projects/harland/tools')
import ltpbench_session as L
lines=[l for l in open(sys.argv.pop(1)).read().splitlines() if l]
def case(con,words,timeout):
    for l in lines:
        t=time.monotonic(); o=L.command(con,l,1500) or b'TIMEOUT'
        print(f"[{time.monotonic()-t:.1f}s] "+o.decode(errors='replace'),flush=True)
    return 0,[]
L.bench_case=case
sys.exit(L.main(sys.argv[1:]))
