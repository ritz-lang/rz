import socket,json,re,sys,time,os,collections,bisect,subprocess
S=os.environ['TMPDIR']+'/qmp.sock'
elf=sys.argv[1]
syms=[]
for l in subprocess.run(['nm','-C',elf],capture_output=True,text=True).stdout.split('\n'):
    p=l.split(' ',2)
    if len(p)==3 and p[1] in 'tTwWvV': syms.append((int(p[0],16),p[2]))
syms.sort(); A=[a for a,_ in syms]
lo,hi=A[0],A[-1]+4096
def nm(a):
    i=bisect.bisect_right(A,a)-1
    return syms[i][1] if i>=0 and lo<=a<hi else None
while not os.path.exists(S): time.sleep(.2)
time.sleep(float(sys.argv[2]))
s=socket.socket(socket.AF_UNIX); s.connect(S); f=s.makefile('rw')
f.readline()
def q(c,**a):
    f.write(json.dumps({'execute':c,'arguments':a})+'\n'); f.flush()
    while True:
        r=json.loads(f.readline())
        if 'return' in r: return r['return']
        if 'error' in r: return ''
def h(c): return q('human-monitor-command',**{'command-line':c})
q('qmp_capabilities')
self_=collections.Counter(); incl=collections.Counter(); st=collections.Counter(); n=0; t0=time.time(); tot=0
try:
  while time.time()-t0<float(sys.argv[3]):
    q('stop'); r=h('info registers'); tot+=1
    m=re.search(r'RIP=([0-9a-f]+)',r); cpl=re.search(r'CPL=(\d)',r); hlt=re.search(r'HLT=(\d)',r); bp=re.search(r'RBP=([0-9a-f]+)',r)
    if m and cpl and cpl[1]=='0' and hlt[1]=='0':
        ch=[nm(int(m[1],16)) or m[1]]; b=int(bp[1],16)
        for _ in range(40):
            if b<0xffff800000000000: break
            x=re.findall(r'0x([0-9a-f]{16})',h('x/2gx 0x%x'%b))
            if len(x)<2: break
            b2,ra=int(x[0],16),int(x[1],16); k=nm(ra)
            if not k: break
            ch.append(k)
            if b2<=b and b2-b<0: b=b2 if abs(b2-b)<1<<40 else 0
            else: b=b2
        n+=1; self_[ch[0]]+=1; st[' < '.join(ch[:7])]+=1
        for k in set(ch): incl[k]+=1
    q('cont'); time.sleep(.001)
except Exception as e: print('end',e)
print('samples',tot,'kernel',n)
print('SELF'); [print(v,k[:110]) for k,v in self_.most_common(40)]
print('INCL'); [print(v,k[:110]) for k,v in incl.most_common(90)]
