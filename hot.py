"""hot.py <tag> <clang tag> [n]: functions by self instructions, against clang's build of the same ritz1"""
import re,sys,collections
from pathlib import Path
H=Path(__file__).resolve().parent
def load(tag):
    tot=collections.Counter()
    for f in (H/"m"/tag/"cg-self").read_text().split():
        names={}; fn=None; skip=False
        for l in open(f):
            if l.startswith("fn="):
                m=re.match(r"fn=\((\d+)\)(?: (.*))?",l); 
                if m[2]: names[m[1]]=m[2].strip()
                fn=names[m[1]]
            elif l.startswith(("cfn=","cfi=","cob=")):
                m=re.match(r"cfn=\((\d+)\) (.*)",l)
                if m: names[m[1]]=m[2].strip()
            elif l.startswith("calls="): skip=True
            elif l[0] in "+-*0123456789" and fn:
                if skip: skip=False; continue
                p=l.split()
                if len(p)>=2: tot[fn]+=int(p[1])
    return tot
a,b=load(sys.argv[1]),load(sys.argv[2]); n=int(sys.argv[3]) if len(sys.argv)>3 else 30
A=sum(a.values()); print(f"total {A/1e6:.0f}M vs {sum(b.values())/1e6:.0f}M")
for f,c in a.most_common(n): print(f"{c/A*100:5.1f}% {c/1e6:8.0f}M clang {b.get(f,0)/1e6:8.0f}M  {f[:70]}")
