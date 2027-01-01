# For every probed gap: the clock's gap against the same gap on the TSC.
import re,glob,os,sys
T=os.environ['TMPDIR']; row={}
for pat in sys.argv[1:]:
    for f in sorted(glob.glob(f'{T}/runs/{pat}/logs/boot-suite*.log')):
        for m in re.finditer(r'PGAP (\d+) (\d+) (\d+) (\d+) window (\d+) (\d+) per_us (\d+)(?: row (\w+))?',open(f,errors='replace').read()):
            g,a,z,per=int(m[1]),int(m[3]),int(m[4]),int(m[7]); row.setdefault(m[8] or 'walks-alone',[]).append((g/1000,(z-a)/per/1000))
for k,v in row.items():
    o=[x for x in v if x[0]>=20]; j=[x for x in o if x[0]-x[1]>=5]
    print(f'{k}: {len(v)} repeats, {len(o)} over 20 ms by the clock, of those {len(j)} where the TSC says 5+ ms less; over 20 ms by the TSC {sum(x[1]>=20 for x in v)}')
    print('   clock/TSC ms:',' '.join(f'{a:.1f}/{b:.1f}' for a,b in o[:30]))
