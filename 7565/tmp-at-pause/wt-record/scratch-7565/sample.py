import socket,json,re,sys,time,collections
s=socket.socket(socket.AF_UNIX); s.connect('/tmp/r7565-qmp.sock'); f=s.makefile('rw')
def cmd(c,**a):
    f.write(json.dumps({"execute":c,"arguments":a})+"\n"); f.flush()
    while True:
        r=json.loads(f.readline())
        if 'return' in r or 'error' in r: return r
f.readline(); cmd('qmp_capabilities')
n=int(sys.argv[1]); cnt=collections.Counter()
for i in range(n):
    out=cmd('human-monitor-command',**{'command-line':'info registers -a'})['return']
    for m in re.finditer(r'CPU#(\d+)(.*?)(?=CPU#|\Z)',out,re.S):
        b=m.group(2); rip=re.search(r'RIP=(\w+)',b).group(1); cpl=re.search(r'CPL=(\d)',b).group(1); hlt=re.search(r'HLT=(\d)',b).group(1)
        cr3=re.search(r'CR3=(\w+)',b).group(1)
        cnt[(m.group(1),cpl,hlt,rip)]+=1
    time.sleep(0.01)
json.dump([list(k)+[v] for k,v in cnt.items()],open(sys.argv[2],'w'))
c=collections.Counter()
for (cpu,cpl,h,rip),v in cnt.items(): c[(cpu,cpl,h)]+=v
print(sorted(c.items()))
for k,v in cnt.most_common(25): print(v,k)
