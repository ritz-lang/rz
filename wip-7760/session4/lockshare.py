"""lockshare.py FILE: of each gap >=20 ms in own.py's output, the ms the reader's CPU spent in segments that
are only a wait for g_vm_lock (23->24 the runner takes its vCPU, 25->20 it gives it back), and its thread's own stall."""
import re,sys,statistics as s
R={}
for b in re.split(r'\n(?=p7760-)',open(sys.argv[1]).read()):
    m=re.match(r'(\S+) (\w+) gap ([\d.]+)',b)
    if not m or float(m[3])<20: continue
    g=float(m[3]);l=0
    for at,d,k in re.findall(r'SEG CPU\d\* \+(-?[\d.]+) for ([\d.]+) marks (\S+)',b):
        if k in('23->24','25->20'): a,d=float(at),float(d); l+=max(0,min(a+d,g)-max(a,0))
    w=re.search(r'CPU\d\* ran [\d.-]+ waited ([\d.]+)',b)
    R.setdefault(m[2],[]).append((g,l,float(w[1]) if w else None,m[1]))
for r,v in R.items():
    print(r,len(v),'gaps in',len({x[3] for x in v}),'boots; lock segments cover median %.0f%%'%s.median(100*x[1]/x[0] for x in v),'; >=half:',sum(x[1]>=x[0]/2 for x in v),'; under 20 ms without them:',sum(x[0]-x[1]<20 for x in v),'; under 20 ms without own stall:',sum(x[2] is not None and x[0]-x[2]<20 for x in v))
    for x in sorted(v,reverse=True): print('   gap %.1f lock %.1f own stall %s %s'%x)
