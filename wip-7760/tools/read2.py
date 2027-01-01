"""read.py RUN...: each repeat's gap on the probe image: the reader's lock waits in it, who held the lock in
what host call, and each QEMU vCPU thread's wait for a host CPU over the same stretch (host TSC)."""
import bisect,glob,os,re,sys
T=os.environ['TMPDIR']
def cover(spans,a,b):
    """Total of [a,b] inside the union of spans."""
    got=0; end=a
    for f,t in sorted(spans):
        f,t=max(f,end),min(t,b)
        if t>f: got+=t-f; end=t
    return got
def boots(run):
    """Each serial log with the sampler's part for it."""
    st=f'{T}/runs/{run}/steal.txt'; parts={}; cur=None
    for l in open(st):
        w=l.split()
        if w[0]=='Q': cur=parts.setdefault(os.path.basename(w[3]) if len(w)>3 else '?',{'S':[], 'T':[], 'G':[]})
        elif cur is not None: cur[w[0]].append(tuple(int(x) if x.isdigit() else x for x in w[1:]))
    for name,p in parts.items():
        f=f'{T}/runs/{run}/logs/{name}'
        if os.path.exists(f): yield name,open(f,errors='replace').read(),p
def main():
    tot=over=0; rows={}
    for run in sys.argv[1:]:
        for name,text,p in boots(run):
            off=min((h-g for h,g in [x for x in p["T"] if len(x)==2]),default=None)
            stolen={}; last={}; runs={}; asleep={}
            blocks=re.split(r'(?=PGAP )',text)[1:]
            per=int(re.search(r'per_us (\d+)',text)[1]) if blocks else 0
            for t,c,ran,w,st in [(*x,'?')[:5] for x in p['S']]:
                if st=='S': asleep.setdefault(c,[]).append(t)
                runs.setdefault(c,[]).append((t,ran)); 
                if c in last and w>last[c]: stolen.setdefault(c,[]).append((t-(w-last[c])*per//1000,t))
                last[c]=w
            for i,b in enumerate(blocks):
                m=re.match(r'PGAP (\d+) (\d+) (\d+) (\d+) window (\d+) (\d+)',b)
                gap,home,a,z,wa,wz=map(int,m.groups()); tot+=1; a=min(a,z-gap*per)  # a stall after the clock's own TSC read ends before `was`
                ev=[(k,*map(int,x)) for k,*x in re.findall(r'(PWAIT|PHOLD) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)',b.split('PEND')[0])]
                end=re.search(r'PEND (\d+) (\d+)',b); u=lambda c:c/per/1000
                waits=[e for e in ev if e[0]=='PWAIT' and e[1]==home and e[3]>a and e[2]<z]
                holds=[e for e in ev if e[0]=='PHOLD' and e[3]>a and e[2]<z]
                n=sum(1 for e in ev if e[0]=='PHOLD')
                r=re.search(r'per_us \d+ row (\w+)',b); row=r[1] if r else 'walks'; flag='OVER' if gap>=20000 else '    '; over+=gap>=20000; rows.setdefault(row,[0,0,0.0]); rows[row][0]+=1; rows[row][1]+=gap>=20000; rows[row][2]=max(rows[row][2],gap/1000)
                if gap<15000: print(f'{run} {name} #{i} {row} gap {gap/1000:.1f} ms'); continue
                print(f'{run} {name} #{i} {row} {flag} gap {gap/1000:.1f} ms; reader vcpu{home} waited {u(cover([(e[2],e[3]) for e in waits],a,z)):.1f} ms in {len(waits)} waits {[(e[4],e[5]) for e in waits]}; events {end and end.groups()}')
                for e in sorted(holds,key=lambda e:e[2]): print(f'      hold vcpu{e[1]} at +{u(e[2]-a):.1f} for {u(e[3]-e[2]):.1f} ms, host calls {u(e[5]):.1f} (longest nr {e[4]} {u(e[6]):.1f})')
                for e in sorted((e for e in ev if e[0]=='PWAIT' and e[1]!=home and e[3]>a and e[2]<z),key=lambda e:e[2]): print(f'      wait vcpu{e[1]} at +{u(e[2]-a):.1f} for {u(e[3]-e[2]):.1f} ms, {e[5]} ahead')
                if off is None: print('      no sync'); continue
                A,Z=a+off,z+off
                print('      host stall in the gap, ms: '+', '.join(f'CPU{c} {u(cover(s,A,Z)):.1f} (longest {max([u(min(t,Z)-max(f,A)) for f,t in s if t>A and f<Z],default=0):.1f})' for c,s in sorted(stolen.items())),'; sampler late', [round(u(t-f),1) for f,t in p['G'] if t>A and f<Z])
                def at(c,t):
                    L=runs[c]; k=bisect.bisect(L,(t,0)); k=min(max(k,1),len(L)-1); (t0,r0),(t1,r1)=L[k-1],L[k]
                    return r0+(r1-r0)*min(max((t-t0)/(t1-t0),0),1)
                def nsl(c): L=asleep.get(c,[]); n=bisect.bisect(L,Z)-bisect.bisect(L,A); R=runs[c]; m=bisect.bisect(R,(Z,0))-bisect.bisect(R,(A,0)); return f'{n}/{m}'
                print('      in the gap, ran ms / samples asleep: '+', '.join(f'CPU{c} {(at(c,Z)-at(c,A))/1e6:.1f} {nsl(c)}' for c in sorted(runs)))
                W=wa+off,wz+off
                print('      whole window stall %: '+', '.join(f'CPU{c} {100*cover(s,*W)/(W[1]-W[0]):.0f}' for c,s in sorted(stolen.items())))
    print(f'{tot} repeats, {over} over 20 ms', rows)
main()
