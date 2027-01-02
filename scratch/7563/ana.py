import sys, statistics as st
from pathlib import Path
sys.path.insert(0,'.')
import report as r
rows={}
for p in sorted(Path(sys.argv[1]).glob('[0-9]*')):
    if not (p/'clean.log').exists(): continue
    n,name,stage=p.name.split('-',2)
    steps,snaps=r.parse_run(p); d=dict(steps)
    if 'init' not in d or not snaps.get('init'): print('BAD',p.name); continue
    sealed=any(r.SEALED_HOME in s['datasets'] for s in snaps.values())
    assert sealed==(stage=='bench-sealed'),p.name
    c=r.step_costs(snaps['version'],snaps['init'])
    psi=[int(l.split('total=')[1]) for l in (p/'psi.txt').read_text().splitlines()]
    nc={}
    for k in snaps['init']['tallies']:
        v=r.sub(snaps['init'],snaps['version'],k)
        if v[2] and not k[0].startswith('dataset '): nc[k]=v
    x=dict(wall=d['init']/1e3,crypt=c['crypt_ms']/1e3,reop=c['reopens'],opens=c['open_calls'],save1=c['save1_ms']/1e3,nsmib=c['ns_per_mib']/1e6,load=r.loads(p),psi=(psi[1]-psi[0])/1e3,total=(d['setup']+d['version']+d['init'])/1e3)
    rows.setdefault((name,stage),[]).append(x)
    print(p.name,{k:(round(v,2) if isinstance(v,float) else v) for k,v in x.items()})
for k,v in sorted(rows.items()):
    print(k,len(v),{f:tuple(round(q,2) for q in (min(a),st.median(a),max(a))) for f in ('wall','crypt','nsmib','opens','reop','save1') for a in [[x[f] for x in v]]})
print(nc)
