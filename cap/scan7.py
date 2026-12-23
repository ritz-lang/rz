import subprocess,sys,os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
CAP=Path(__file__).resolve().parent;T=CAP.parent
def one(ll):
    fl=ll.with_suffix(".flags").read_text().split();o=[]
    for t in(sys.argv[1],sys.argv[2]):
        p=ll.with_suffix("."+t+".o");r=subprocess.run([str(T/t),*fl,str(ll),"-o",str(p)],capture_output=True);o.append((r.returncode,p.read_bytes() if r.returncode==0 else b""))
    return ll,o,fl
with ThreadPoolExecutor(6) as ex: rows=list(ex.map(one,sorted((CAP/"mods").glob("*.ll"))))
d=[r for r in rows if r[1][0]!=r[1][1]]
print("modules",len(rows),"differ",len(d),"refused",[sum(r[1][k][0]!=0 for r in rows) for k in(0,1)])
for ll,o,fl in d[:30]: print(" ",ll.with_suffix(".name").read_text().strip()[-70:],[f for f in fl if f.startswith("-O") or "target" in f],len(o[0][1]),len(o[1][1]))
