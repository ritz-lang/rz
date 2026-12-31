import sys,subprocess,bisect,collections,re
def syms(f):
    r=[]
    for l in subprocess.run(['nm','-C','--defined-only',f],capture_output=True,text=True).stdout.split('\n'):
        p=l.split(' ',2)
        if len(p)==3 and p[1] in 'tT': r.append((int(p[0],16),re.sub(r'__[0-9a-f]{6,16}$','',p[2])))
    r.sort(); return r
K=syms(sys.argv[2]); U=syms(sys.argv[3]); ka=[a for a,_ in K]; ua=[a for a,_ in U]
rows=[l.split() for l in open(sys.argv[1])]
t0=float(rows[0][0]); lim=float(sys.argv[4]) if len(sys.argv)>4 else 9
rows=[r for r in rows if float(r[0])-t0<lim]
n=len({r[0] for r in rows}); print('samples',n)
cs=collections.Counter((r[1],r[3],r[4]) for r in rows if r[4]=='0'); print(cs.most_common(10))
u=collections.Counter(int(r[2],16)>>21 for r in rows if int(r[2],16)<1<<47 and r[4]=='0'); print([ (hex(k<<21),v) for k,v in u.most_common(6)])
ki=collections.Counter()
for r in rows:
    a=int(r[2],16)
    if r[4]=='0' and a>=1<<47: ki[(r[1]=='0',K[bisect.bisect_right(ka,a)-1][1][:80])]+=1
for k,v in ki.most_common(28): print('kernel cpu0' if k[0] else 'kernel other',v,k[1])
if u:
    # base: try page-aligned candidates so most samples hit text
    aa=[int(r[2],16) for r in rows if int(r[2],16)<1<<47 and r[4]=='0' and r[1]=='0']
    base=int(sys.argv[5],16) if len(sys.argv)>5 else min(aa)&~0x1fffff
    c=collections.Counter(U[bisect.bisect_right(ua,a-base)-1][1][:80] if 0<=a-base<=ua[-1]+4096 else 'other proc' for a in aa)
    print('user on cpu0',len(aa),'base',hex(base),'min',hex(min(aa)),'max',hex(max(aa)))
    for k,v in c.most_common(30): print('user',v,k)
