"""Rotate <=5-minute fuzz slices over every target until END; log each one."""
import json, os, re, subprocess, sys, threading, time, shutil, itertools
from pathlib import Path
R=Path('/home/aaron/dev/ritz-lang/rz-task-7657'); T=Path(os.environ['TMPDIR']); F=T/'fz'
END=float(sys.argv[1]); N=int(sys.argv[2]); HEAVY=set('ssh http imaging audio media squeeze oci dns wx harland.netstack harland'.split())
def data(n):
    p,s=n.split('__'); return R/'projects'/p.replace('.','/')/'fuzz'/s
tg=[]
for b in sorted((F/'bin').iterdir()):
    d=data(b.name); w=F/'work'/b.name; (w/'crashes').mkdir(parents=True,exist_ok=True)
    if not (w/'corpus').exists():
        (w/'corpus').mkdir()
        for sub in ('corpus','crashes'):
            if (d/sub).is_dir():
                for f in (d/sub).iterdir(): shutil.copy(f,w/'corpus'/f.name)
    k=len(re.findall(r'^\[\[fuzz\]\]',d.with_suffix('.ritz').read_text(),re.M))
    tg.append((b,w,d/'dict',k,d.with_suffix('.ritz')))
order=[t for t in tg if t[0].name.split('__')[0] in HEAVY or t[0].name=='ritz__elf']
seq=itertools.cycle([x for pair in (order,tg,order) for x in pair]); lk=threading.Lock(); cnt=itertools.count(7657000)
log=open(F/'slices.jsonl','a',buffering=1)
def work():
    while time.time()<END-300 and not (F/'stop').exists():
        with lk: b,w,dic,k,_=next(seq); seed=next(cnt)*100+int(time.time())%100
        a=[str(T/'batch.sh'),str(b),'--runs','1000000000','--time',str(max(1,240//k)),'--seed',str(seed),'--corpus',str(w/'corpus'),'--crashes',str(w/'crashes')]
        if dic.is_file(): a+=['--dict',str(dic)]
        t=time.time(); p=subprocess.run(a,capture_output=True,text=True,errors='replace')
        res=re.findall(r'fuzz: (\w+): (\d+) execution\(s\), (\d+) finding\(s\), (\d+) edge',p.stdout)
        with lk: log.write(json.dumps(dict(t=b.name,seed=seed,rc=p.returncode,secs=round(time.time()-t),res=res,err=p.stderr[-1500:]))+'\n')
        if p.returncode==98: return
th=[threading.Thread(target=work) for _ in range(N)]
[x.start() for x in th]; [x.join() for x in th]
