import re,os,sys,statistics as s
T=os.environ['TMPDIR']
for run in sys.argv[1:]:
    x=open(f'{T}/runs/{run}/logs/lx.disk4.log',errors='replace').read().replace('\r','')
    for part,k in zip(x.split('PDONE')[:2],('fsync','read')):
        o={0:[],2:[]}
        for m in re.finditer(r'POP (\d+) (-?\d+) (\d+) (\d+) (\d+) (\d+)',part):
            t=int(m[2]);
            if t in o:o[t].append((int(m[6])-int(m[4]))/2.6e6)
        print(run,k,*(f'{n}: {len(o[t])} ops median {s.median(o[t]):.0f} ms, five longest {[round(v) for v in sorted(o[t])[-5:]]}' for n,t in(('BOTH',0),('ALONE',2))if o[t]))
