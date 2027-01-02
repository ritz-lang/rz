"""own.py RUN...: each wide gap (15 ms+) split over the READER'S OWN host thread: ran, waited runnable, asleep,
and every other vCPU thread's the same; the CPU is the one Harland's run loop says ran the reader's vCPU (PRUN)."""
import bisect,os,re,statistics as s,sys
T=os.environ['TMPDIR']
def parse(run):
    parts={};cur=None
    for l in open(f'{T}/runs/{run}/steal.txt'):
        w=l.split()
        if not w: continue
        if w[0]=='Q': cur=parts.setdefault(os.path.basename(w[3]) if len(w)>3 else '?',{'S':{},'T':[],'G':[]})
        elif cur is None: continue
        elif w[0]=='S' and len(w)==6: cur['S'].setdefault(int(w[2]),[]).append((int(w[1]),int(w[3]),int(w[4]),w[5]))
        elif w[0]=='T' and len(w)==3 and w[2].isdigit(): cur['T'].append((int(w[1]),int(w[2])))
        elif w[0]=='G': cur['G'].append((int(w[1]),int(w[2])))
    for n,p in parts.items():
        f=f'{T}/runs/{run}/logs/{n}'
        if os.path.exists(f): yield n,open(f,errors='replace').read(),p
def at(L,t,k):
    i=min(max(bisect.bisect(L,(t,)),1),len(L)-1);a,b=L[i-1],L[i]
    return a[k]+(b[k]-a[k])*min(max((t-a[0])/(b[0]-a[0]),0),1)
def longest(L,A,Z,per):
    i=bisect.bisect(L,(A,));j=bisect.bisect(L,(Z,));m=0
    for a,b in zip(L[max(i-1,0):j],L[max(i-1,0)+1:j+1]): m=max(m,(b[2]-a[2])/1e6)
    return m
out={}
for run in sys.argv[1:]:
    for name,text,p in parse(run):
        text=text.replace('\r','')
        off=min((h-g for h,g in p['T']),default=None); tot=0
        for b in re.split(r'(?=PGAP )',text)[1:]:
            m=re.match(r'PGAP (\d+) (\d+) (\d+) (\d+) window (\d+) (\d+) per_us (\d+) row (\w+)',b)
            if not m: continue
            gap,home,a,z,wa,wz,per=map(int,m.groups()[:7]);row=m[8];out.setdefault(row,[]);rec={'gap':gap/1000}
            out[row].append(rec)
            if gap<15000: continue
            a=min(a,z-gap*per); ms=lambda c:c/per/1000
            pr=[list(map(int,x.split())) for x in re.findall(r'PRUN ([\d ]+)',b)]
            pr=[x for x in pr if len(x)==15 and x[0]==home and x[3]>a and x[2]<z]
            cpus=sorted({x[1] for x in pr}); print(f'{run} {row} gap {gap/1000:.1f} vcpu{home} on CPU{cpus}')
            for x in pr: print(f'    chunk +{ms(x[2]-a):.1f}..{ms(x[3]-a):.1f} guest {ms(x[4]):.1f} host {ms(x[5]):.1f} longest {ms(x[6]):.1f}/{ms(x[7]):.1f} after {x[8]:#x} exits int/win/hlt/call/npf/other {x[9:]}')
            for x in sorted((list(map(int,x.split())) for x in re.findall(r'PSEG ([\d ]+)',b)),key=lambda x:x[1] if len(x)==5 else 0):
                if len(x)==5 and x[2]>a and x[1]<z: print(f'    SEG CPU{x[0]}{"*" if x[0] in cpus else ""} +{ms(x[1]-a):.1f} for {ms(x[2]-x[1]):.1f} marks {x[3]}->{x[4]}')
            for e in re.findall(r'(?:PHOLD|PWAIT) [\d ]+',b.split('PEND')[0]):
                k,*v=e.split();v=list(map(int,v))
                if len(v)>5 and v[2]>a and v[1]<z: print(f'    {k} vcpu{v[0]} +{ms(v[1]-a):.1f} for {ms(v[2]-v[1]):.1f} nr {v[3]} out {ms(v[4]) if k=="PHOLD" else v[4]}')
            if off is None: print('    no sync'); continue
            A,Z=a+off,z+off
            for c,L in sorted(p['S'].items()):
                if len(L)<2: continue
                r=(at(L,Z,1)-at(L,A,1))/1e6;w=(at(L,Z,2)-at(L,A,2))/1e6;sl=gap/1000-r-w
                me=c in cpus
                print(f'    CPU{c}{"*" if me else " "} ran {r:.1f} waited {w:.1f} (longest {longest(L,A,Z,per):.1f}) asleep {sl:.1f}')
                if me and len(cpus)==1: rec.update(ran=r,wait=w,sleep=sl)
            late=[round(ms(t-f),1) for f,t in p['G'] if t>A and f<Z]
            if late: print('    sampler late',late)
for row,v in out.items():
    o=[x for x in v if x['gap']>=20]; k=[x for x in o if 'ran' in x]
    print(f'{row}: {len(v)} repeats, {len(o)} >=20 ms, {len(k)} tied to one thread')
    if k:
        print('   medians: gap %.1f ran %.1f waited %.1f asleep %.1f'%tuple(s.median(x[q] for x in k) for q in('gap','ran','wait','sleep')))
        print('   still >=20 ms less the reader thread\'s own wait:',sum(x['gap']-x['wait']>=20 for x in k),'max left %.1f'%max(x['gap']-x['wait'] for x in k))
