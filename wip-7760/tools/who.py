import re,os,collections
b=re.split(r'\n(?=p7760-)',open(os.environ['TMPDIR']+'/p7760/both.txt').read()); c=collections.Counter()
for x in b:
    m=re.search(r'#\d+ (\w+) OVER gap ([\d.]+) ms; reader vcpu(\d+) waited ([\d.]+)',x)
    if not m: continue
    r=m[1]; c[r,'wide']+=1; g=float(m[2]); c[r,'reader waited >1 ms for the lock']+=float(m[4])>1
    h=re.findall(r'hold vcpu(\d+) at \+(-?[\d.]+) for ([\d.]+) ms, host calls ([\d.]+)',x)
    own=[(float(d),float(hc)) for v,at,d,hc in h if v==m[3]]; oth=[v for v,*_ in h if v!=m[3]]
    c[r,'reader itself held it for 80%+ of the gap']+=any(d>=.8*g for d,_ in own); c[r,'of those, host calls under 1 ms']+=any(d>=.8*g and hc<1 for d,hc in own)
    c[r,'another vCPU held it during the gap']+=bool(oth)
    if g>100: print('outlier',r,g)
for k in sorted(c): print(k,c[k])
