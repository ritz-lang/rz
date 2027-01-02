"""diskwhy.py [-v] RUN...: each traced slow disk op: what the reader's vCPU and its CPU, and every CPU, did in it."""
import re,sys,os
from collections import Counter
T=os.environ['TMPDIR'];v='-v' in sys.argv;per=2600.0
NAME={(23,24):'LOCKtake',(25,20):'LOCKgive'}
def iv(L):
    L=sorted(L);t=0;e=-1
    for a,b in L:
        a=max(a,e)
        if b>a:t+=b-a;e=b
    return t
for run in [a for a in sys.argv[1:] if a!='-v']:
    f=f'{T}/runs/{run}/logs/lx.disk4.log'
    if not os.path.exists(f): continue
    x=open(f,errors='replace').read().replace('\r','')
    ops=re.findall(r'POP \d+ (-?\d+) \d+ (\d+) (\d+) (\d+)',x)
    print('==',run,re.findall(r'beside (\w+) ops (\d+) beside the loop, (\d+)',x),re.findall(r'FAIL \d+',x))
    for b in re.split(r'(?=PSLOW )',x)[1:]:
        b=b.split('PDONE')[0]
        n,turn,vc,a,mid,z=map(int,re.match(r'PSLOW (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)',b).groups())
        ms=lambda c:c/per/1000
        seg=[tuple(map(int,s.split())) for s in re.findall(r'PSEG ([\d ]+)\n',b)];seg=[s for s in seg if len(s)==5]
        run_=[tuple(map(int,s.split())) for s in re.findall(r'PRUN ([\d ]+)\n',b)];run_=[r for r in run_ if len(r)==15 and r[0]==vc]
        cpu=Counter(r[1] for r in run_)
        line=f'  op {n} {"BOTH" if turn==0 else "ALONE"} {ms(z-a):.0f} ms (write {ms(mid-a):.0f}) vcpu{vc} on {dict(cpu)}'
        clip=lambda s:(max(s[1],a),min(s[2],z))
        locks=[s for s in seg if (s[3],s[4]) in NAME]
        home=[clip(s) for s in locks if s[0] in cpu]
        anyl=[clip(s) for s in locks]
        print(line,f'lock on its CPU {ms(iv(home)):.0f}, on any CPU {ms(iv(anyl)):.0f}, sum {ms(sum(q-p for p,q in anyl)):.0f}')
        if v:
            for r in sorted(run_,key=lambda r:r[2]): print(f'     RUN +{ms(r[2]-a):.1f}..{ms(r[3]-a):.1f} cpu{r[1]} guest {ms(r[4]):.1f} host {ms(r[5]):.1f} longest {ms(r[6]):.1f}/{ms(r[7]):.1f} after {r[8]:#x} {r[9:]}')
            for s in sorted(seg,key=lambda s:s[1]): print(f'     SEG cpu{s[0]}{"*" if s[0] in cpu else " "} +{ms(s[1]-a):.1f} for {ms(s[2]-s[1]):.1f} {NAME.get((s[3],s[4]),"")} {s[3]}->{s[4]}')
