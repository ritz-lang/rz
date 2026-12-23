import subprocess,re
from pathlib import Path
from collections import Counter
T=Path('.')
def ir(b,ll):
    fl=ll.with_suffix('.flags').read_text().split()
    lv=[f for f in fl if f.startswith('-O')] or ['-O2']
    return subprocess.run(['./'+b,lv[-1],str(ll)],capture_output=True,text=True).stdout
def P(t): return {re.search(r'@\S+?\(',f)[0]:f for f in re.split(r'(?m)^define ',t)[1:]}
def bag(f): return Counter(re.sub(r'%[\w.$]+','%',re.sub(r'(?m)^[\w.$]+:','L:',l)).strip() for l in f.splitlines())
same=0;odd=[]
for ll in sorted((T/'cap/mods').glob('*.ll'),key=lambda p:p.stat().st_size)[:1200]:
    a,b=P(ir('irb-m4-hull',ll)),P(ir('irb-t4g',ll))
    for k in a:
        x,y=bag(a[k]),bag(b[k])
        if x==y: same+=1
        else: odd.append((sum(x.values()),sum(y.values()),k,ll.name,list((x-y).items())[:4],list((y-x).items())[:4]))
print('same bag',same,'other',len(odd)); odd.sort(key=lambda r:r[0])
for o in odd[:8]: print(o)
print('lines',sum(o[0] for o in odd),sum(o[1] for o in odd))
