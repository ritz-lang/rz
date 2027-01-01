"""Per v7708 boot: each guest run's ready gap, its host steal, and which check failed."""
import re,sys,glob,os,collections
R=re.compile(r"l4: ready beside a long call gap (\d+) us"); S=re.compile(r"\[host\] ready beside a long call steal (\d+) us.*in the (\d+) ms")
rows=[]; tot=collections.defaultdict(collections.Counter)
for f in sorted(glob.glob(f"{os.environ['TMPDIR']}/runs/v7708-*.log")):
    n=os.path.basename(f)[6:-4]
    if len(sys.argv)>1 and not re.search(sys.argv[1],n): continue
    t=open(f,errors="replace").read(); arm="-".join(n.split("-")[:2])
    v=re.search(r"^ *(ok|BAD|\S+) +lx/threads +(.*?) secs",t,re.M); v=(v[1]+" "+v[2].strip()) if v else "RUNNING"
    tot[arm][v]+=1
    seen=set()
    for p in glob.glob(f[:-4]+"/**/*",recursive=True):
        if not os.path.isfile(p): continue
        x=open(p,errors="replace").read(); g=R.findall(x); s=S.findall(x)
        for i,a in enumerate(g): seen.add((int(a),)+((int(s[i][0]),int(s[i][1])) if i<len(s) else (None,None)))
    gs=sorted({a for a in seen if a[1] is not None}|{a for a in seen if a[1] is None and not any(b[0]==a[0] and b[1] is not None for b in seen)})
    print(n,"|",v,"| gap,steal,window ms:",gs)
for a,c in tot.items(): print(a,dict(c))
