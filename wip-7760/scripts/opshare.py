"""Over all kept runs: disk4/disk1 ops share beside the loop with steal, and the path-walk gap, per run."""
import re,glob,os
R=os.environ['TMPDIR']+'/runs'
ops=re.compile(r"l4: beside (\w+) ops (\d+) beside the loop, (\d+) with it asleep"); st=re.compile(r"\[host\] beside (\w+) steal (\d+)%")
walk=re.compile(r"l4: calls beside path walks gap (\d+) us, (\d+) walks up to (\d+) us")
head={}
for d in sorted(glob.glob(R+'/*/')):
    n=os.path.basename(d[:-1]); l=R+'/'+n+'.log'
    h=open(l,errors='replace').readline().strip() if os.path.exists(l) else ''
    m=re.search(r'burners=(\d+)',h); c=re.search(r'start \S+ (\w+)',h); head[n]=(m[1] if m else '?',c[1] if c else '?')
print("== ops share (beside/asleep)")
for f in sorted(glob.glob(R+'/*/logs/lx.disk*.log')+glob.glob(R+'/*/logs/lx.faults*.log')):
    n=f.split('/')[-3]; t=open(f,errors='replace').read(); s=dict(st.findall(t))
    for k,a,b in ops.findall(t): print(f"{n:22} b={head[n][0]} {head[n][1][:9]} {os.path.basename(f)[3:-4]:13} {k:6} {a:>3}/{b:<3} {100*int(a)//max(1,int(b)):>4}% steal {s.get(k,'-')}", "<33" if int(a)*100<33*int(b) else "")
print("== path walks")
rows=[]
for f in sorted(glob.glob(R+'/*/logs/lx.threads*.log')):
    n=f.split('/')[-3]
    for g,w,u in walk.findall(open(f,errors='replace').read()): rows.append((int(g),int(w),int(u),head[n],n,'alone' if 'alone' in f else 'suite'))
import collections
by=collections.defaultdict(list)
for r in rows: by[r[3][0]].append(r[0])
for b,g in sorted(by.items()): print("burners",b,"n",len(g),"over20ms",sum(x>=20000 for x in g),"max",max(g))
for r in sorted(rows,reverse=True)[:14]: print(r)
