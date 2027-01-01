import json,sys,glob
tot={};n=r=0;why={}
for f in glob.glob(sys.argv[1]+'/sum.*.json'):
    t=open(f).read()
    if not t.strip(): continue
    j=json.loads(t); n+=j['programs']; r+=j['refused_by_all']
    for k,v in j['why'].items(): why[k]=why.get(k,0)+v
    for k,v in j['differences'].items():
        a=tot.setdefault(k,[0,[]]); a[0]+=v[0]; a[1]+=v[1]
print(n,r,why)
import re
for k,v in sorted(tot.items(),key=lambda x:-x[1][0]): print(v[0],v[1][:3],re.sub(r'; ritz1 .*','',k)[:300])
