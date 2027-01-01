"""stallshare.py: for each wide gap in both.txt, the most any one vCPU thread was stalled by the host, and what is left."""
import os,re,statistics as s
rows={}
for x in re.split(r'\n(?=p7760-)',open(os.environ['TMPDIR']+'/p7760/both.txt').read()):
    m=re.search(r'#\d+ (\w+) OVER gap ([\d.]+) ms',x); h=re.search(r'host stall in the gap, ms: (.*?) ;',x)
    if not m: continue
    rows.setdefault(m[1],[]).append((float(m[2]),max(map(float,re.findall(r'CPU\d+ ([\d.]+) \(',h[1])),default=0) if h else None))
for r,v in rows.items():
    k=[(g,w) for g,w in v if w is not None]
    left=[g-w for g,w in k]
    print(r,'wide',len(v),'with stall data',len(k),'| gap median %.1f max %.1f'%(s.median(g for g,_ in v),max(g for g,_ in v)))
    if k: print('   worst-thread stall median %.1f ms, share median %.0f%%; gap minus it: median %.1f max %.1f, still >=20 ms in %d'%(s.median(w for _,w in k),100*s.median(w/g for g,w in k),s.median(left),max(left),sum(l>=20 for l in left)))
