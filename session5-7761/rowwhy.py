"""rowwhy.py: each probed gap of the two rows: lxk lock waits of the reader's vCPU in it (by entry reason), its chunks, its thread's host wait."""
import glob,os,re,sys
sys.argv=[sys.argv[0]]
exec(open(os.environ['TMPDIR']+'/p7760/own.py').read().split('out={}')[0])
tot=[]
for d in sorted(glob.glob(T+'/runs/prow-*/')):
    run=d.rstrip('/').split('/')[-1]
    for name,text,p in parse(run):
        text=text.replace('\r','');off=min((h-g for h,g in p['T']),default=None)
        W=[list(map(int,m.groups())) for m in re.finditer(r'PWAIT (\d+) (\d+) (\d+) (\d+) (\d+) \d+',text)]
        H=[list(map(int,m.groups())) for m in re.finditer(r'PHOLD (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)',text)]
        R=[list(map(int,m.groups())) for m in re.finditer(r'PRUN (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) ',text)]
        for m in re.finditer(r'PGAP (\d+) (\d+) (\d+) (\d+) window (\d+) (\d+) per_us (\d+) row (\w+)(?: op (\w+))?',text):
            gap,home,a,z,wa,wz,per=map(int,m.groups()[:7])
            if gap<5000: continue
            ms=lambda c:c/per/1000
            w=[x for x in W if x[0]==home and x[1]<z and x[2]>a]
            cov=sum(min(x[2],z)-max(x[1],a) for x in w)
            r=[x for x in R if x[0]==home and x[2]<z and x[3]>a];cpus={x[1] for x in r}
            hw=None
            if off is not None and len(cpus)==1:
                L=sorted(p['S'].get(list(cpus)[0],[]))
                if len(L)>1: hw=((at(L,z+off,2)-at(L,a+off,2))/1e6,(at(L,z+off,1)-at(L,a+off,1))/1e6)
            print(f'{run} {m[8]:5} {m[9] or "":8} gap {gap/1000:5.1f} op {ms(wz-wa):5.1f} lxk-lock wait {ms(cov):5.1f} why {[(x[3],x[4]) for x in w]} guest/host {[(round(ms(x[4]),1),round(ms(x[5]),1)) for x in r]} thread waited/ran {None if hw is None else tuple(round(h,1) for h in hw)}')
