# Gap against host stall, over every probed repeat with sampler readings: does stall alone explain the wide ones?
import os,re
T=os.environ['TMPDIR']
t=open(T+'/p7760/ran.txt').read().split('\np7760-')
rows=[]
for b in t:
    m=re.search(r'#\d+ (\w+)\s+(OVER)?\s*gap ([\d.]+) ms; reader vcpu(\d)',b)
    if not m: continue
    st={int(c):float(v) for c,v in re.findall(r'CPU(\d) ([\d.]+) \(longest',b.split('whole')[0])}
    ra={int(c):float(v) for c,v in re.findall(r'CPU(\d) ([\d.]+) \d+/\d+',b)}
    lg=[float(x) for x in re.findall(r'longest ([\d.]+)\)',b.split('in the gap, ran')[0].split('host stall')[1])] if 'host stall' in b else []
    if not st or not ra: continue
    g=float(m[3]); on=[c for c in ra if ra[c]>0.5]
    rows.append((m[1],g,min(st[c] for c in on),max(st[c] for c in on),min(ra[c] for c in on),max(ra[c] for c in on),max(lg or [0])))
for r in sorted(rows,key=lambda r:(r[0],-r[1])): print('%-6s gap %5.1f  stall of any busy vCPU thread %5.1f..%5.1f  ran %5.1f..%5.1f  longest single stall %4.1f'%r)
o=[r for r in rows if r[1]>=20]; print(len(o),'wide; least CPU time any busy thread got in them: min %.1f median %.1f ms; longest single stall max %.1f ms'%(min(r[4] for r in o),sorted(r[4] for r in o)[len(o)//2],max(r[6] for r in o)))
