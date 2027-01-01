"""Host time of each miss, taking guest TSC 0 as VM start; compares with the steal bursts. The VM start is estimated from the
sampler's first line for that qemu, so the residual (burst minus predicted) must agree across boots to mean anything."""
import glob,re,sys
for f in sorted(glob.glob('runs/ab-*/logs/lx.threads.log')):
    t=open(f,errors='replace').read(); run=f.split('/')[1]
    blocks=open(f'runs/{run}/steal.txt').read().split('qemu ')[1:]
    if not blocks: continue
    rows=[tuple(l.split()) for l in blocks[0].splitlines()[1:]]; rows=[(float(a),b,int(c)/1000) for a,b,c in (r for r in rows if len(r)==3)]
    if not rows: continue
    t0=rows[0][0]
    bins={}
    for a,b,c in rows: bins[round(a*10)]=bins.get(round(a*10),0)+c
    for m in re.finditer(r'ready beside a long call gap (\d+) us.*?PROBE (\d+) rc \d+ .*?gap from (\d+) to (\d+) per_us (\d+)',t,re.S):
        gap,i,a,b,per=map(int,m.groups())
        if gap<20000: continue
        g=b/per/1e6
        top=sorted(bins.items(),key=lambda x:-x[1])[:4]
        print(run,'rep',i,'gap ms',gap/1000,'guest s',round(g,2),'first sample',t0,'| top 100ms bursts: residual s, total ms:',[(round(k/10-t0-g,2),round(v)) for k,v in top],'boot total steal ms',round(sum(bins.values())))
