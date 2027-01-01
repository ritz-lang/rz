"""For each miss: lock waits >=1 ms on any vCPU in the window the gap can really occupy
([from-gap, to]), and the most host wait any one vCPU thread had in any window of the gap's length + 10 ms
within 3 s of VM-start-predicted time (the alignment is only that good)."""
import glob,re
W={0:'other',1:'clock',2:'syscall',3:'tick',4:'ipi',5:'idle'}
for f in sorted(glob.glob('runs/ab-*/logs/lx.threads.log')):
    t=open(f,errors='replace').read(); run=f.split('/')[1]
    waits=[tuple(map(int,x)) for x in re.findall(r'LOCKWAIT cpu (\d+) why (\d+) from (\d+) to (\d+)',t)]
    b=open(f'runs/{run}/steal.txt').read().split('qemu ')[1:]
    rows=[r.split() for r in b[0].splitlines()[1:]]; rows=[(float(r[0]),r[1],int(r[2])/1000) for r in rows if len(r)==3]
    for m in re.finditer(r'ready beside a long call gap (\d+) us, (\d+) calls up to (\d+) us, vcpu (\d+) then (\d+).*?PROBE (\d+) rc \d+ .*?gap from (\d+) to (\d+) per_us (\d+)',t,re.S):
        gap,calls,lng,h,e,i,a,z,per=map(int,m.groups())
        if gap<20000: continue
        lo=min(a,z-gap*per)-2000*per
        hit=[(W[w],c,(min(z,y)-max(lo,x))//per) for c,w,x,y in waits if min(z,y)>max(lo,x)]
        g=z/per/1e6+rows[0][0]; win=gap/1e6+.010; best=(0,None,None)
        for s,_,_ in rows:
            if abs(s-g)>3: continue
            by={}
            for q,c,w in rows:
                if s<=q<=s+win: by[c]=by.get(c,0)+w
            for c,v in by.items():
                if v>best[0]: best=(v,c,round(s-g,2))
        print(f'{run} rep {i}: gap {gap/1000:.1f} ms, tsc {(z-a)//per} us, reader end vcpu {e}, holder longest {lng/1000:.0f} ms; lock waits in true window (why,cpu,us): {hit or "none"}; best single-thread steal {best[0]:.1f} ms cpu {best[1]} at {best[2]} s -> unexplained {gap/1000-best[0]:.1f} ms')
