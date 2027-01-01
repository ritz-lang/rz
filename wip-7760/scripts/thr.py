import glob,os,re,sys
from collections import defaultdict
arms=defaultdict(list); oth=defaultdict(list)
for f in sorted(glob.glob(os.environ['TMPDIR']+'/runs/thr*/logs/lx.threads.log')):
    a=re.match(r'thr([a-z]+)',f.split('/runs/')[1])[1]+('-b'+re.search(r'-b(\d)-',f)[1])
    s=open(f,errors='replace').read()
    arms[a]+=[(int(g),int(l)) for g,l in re.findall(r'ready beside a long call gap (\d+) us, \d+ calls up to (\d+)',s)]
    oth[a]+=[(k,int(g)) for k,g in re.findall(r'(clock beside lock|alone after the sibling left) gap (\d+)',s)]
for a,v in arms.items():
    g=sorted(x for x,_ in v); print(a,'n',len(g),'median',g[len(g)//2],'max',g[-1],'over20ms',sum(x>=20000 for x in g),[x for x in v if x[0]>=12000])
    print('   other',oth[a])
