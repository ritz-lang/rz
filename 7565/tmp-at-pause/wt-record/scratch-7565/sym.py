import json,subprocess,bisect,collections,sys
def syms(p):
    o=subprocess.run(['nm','-n',p],capture_output=True,text=True).stdout
    L=[(int(a[0],16),a[2]) for a in (l.split() for l in o.splitlines()) if len(a)==3 and a[1] in 'tTwW']
    return [x[0] for x in L],[x[1] for x in L]
R='out/ritz1/release/'
k=syms(R+'harland.elf'); l=syms('projects/lx/build/debug/lxk.elf')
c=collections.Counter()
for cpu,cpl,h,rip,v in json.load(open(sys.argv[1])):
    r=int(rip,16)
    if h=='1': continue
    if cpl=='0':
        t,n=k if r>=1<<63 else l; pre='K' if r>=1<<63 else 'lxk'
        i=bisect.bisect_right(t,r)-1; name=pre+':'+n[i] if i>=0 else hex(r)
    else: name='user'
    c[(cpu,name)]+=v
for q,v in c.most_common(30): print(v,q)
