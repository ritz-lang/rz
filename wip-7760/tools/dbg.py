import re,os
T=os.environ['TMPDIR']; run='p7760-probe4-ran0-1'
t=open(f'{T}/runs/{run}/logs/boot-suite.log',errors='replace').read()
st=[l.split() for l in open(f'{T}/runs/{run}/steal.txt')]
q=[i for i,w in enumerate(st) if w[0]=='Q']; st=st[q[0]:(q+[len(st)])[1]]
T_=[(int(w[1]),int(w[2])) for w in st if w[0]=='T' and len(w)==3]; off=min(h-g for h,g in T_)
print('offsets spread ms',sorted(round((h-g-off)/3e6,1) for h,g in T_)[:30])
S=[int(w[1]) for w in st if w[0]=='S']; print('samples',len(S),'span s',(S[-1]-S[0])/3e9)
holes=[(a,b) for a,b in zip(S,S[1:]) if b-a>3e6*3]; print('holes>3ms',[(round((a-S[0])/3e6),round((b-a)/3e6,1)) for a,b in holes][:40])
print('G',[(round((int(w[1])-S[0])/3e6),round((int(w[2])-int(w[1]))/3e6,1)) for w in st if w[0]=='G'][:40])
for m in re.finditer(r'PGAP (\d+) (\d+) (\d+) (\d+) window (\d+) (\d+)',t):
    g,h,a,z,wa,wz=map(int,m.groups()); print(g,[round((x+off-S[0])/3e6,1) for x in (a,z,wa,wz)])
