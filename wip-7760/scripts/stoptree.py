"""Stop this tree's smoke run: every descendant of the smoke-plan root, and any process working inside the tree that is not this session's own."""
import os,signal,time
W="/home/aaron/dev/ritz-lang/rz-task-7472"
def st():
    m={}
    for p in filter(str.isdigit,os.listdir('/proc')):
        try:
            s=open(f'/proc/{p}/stat').read(); a=open(f'/proc/{p}/cmdline').read().replace('\0',' ').strip(); c=os.readlink(f'/proc/{p}/cwd')
            m[int(p)]=(int(s.rsplit(')',1)[1].split()[1]),a,c)
        except OSError: pass
    return m
def anc(m,p):
    r=set()
    while p in m and p not in r: r.add(p); p=m[p][0]
    return r
def mine(m):
    me=anc(m,os.getpid())
    claude={p for p in me if 'claude' in m[p][1].split(' ')[0]}
    roots={p for p,(pp,a,c) in m.items() if 'smoke-plan.sh run' in a and c.startswith(W) and p not in me}
    out={p for p in m if anc(m,p)&roots}
    out|={p for p,(pp,a,c) in m.items() if (c==W or c.startswith(W+'/')) and not anc(m,p)&claude and p not in me}
    return out-me
for sig in (signal.SIGTERM,signal.SIGTERM,signal.SIGKILL):
    m=st(); t=mine(m)
    print(sig.name,len(t))
    for p in t:
        try: os.kill(p,sig)
        except OSError: pass
    time.sleep(4)
m=st()
for p in mine(m): print("LEFT",p,m[p][1][:120])
