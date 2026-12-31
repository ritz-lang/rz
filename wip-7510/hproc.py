#!/usr/bin/env python3
"""#7510: hproc.py ELF SNAP(.hram): Harland's process table, wait sets and
blocked kernel stacks from a dump of machine RAM."""
import mmap,re,struct,subprocess,sys,bisect
elf,ram=sys.argv[1:3]; txt=ram.replace('.hram','.txt')
f=open(ram,'rb'); m=mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ)
cr3=int(re.findall(r'CR3=([0-9a-f]+)',open(txt).read())[-1],16)
syms=[];S={};size={}
for l in subprocess.check_output(['nm','-S','-n',elf],text=True).splitlines():
    p=l.split()
    if len(p)==4: a,s,t,n=p; size[n.split('__')[0]]=int(s,16)
    elif len(p)==3: a,t,n=p
    else: continue
    b=n.rsplit('__',1)[0]; S.setdefault(b,int(a,16))
    if t in 'tT': syms.append((int(a,16),b))
keys=[a for a,_ in syms]
def sym(a):
    i=bisect.bisect(keys,a)-1
    return f'{syms[i][1]}+{a-syms[i][0]:#x}' if i>=0 and a-syms[i][0]<0x8000 else None
def q(p): return struct.unpack_from('<Q',m,p)[0]
def walk(v,cr3=cr3):
    t=cr3&0xffffffffff000
    for sh in (39,30,21,12):
        e=q(t+((v>>sh)&511)*8)
        if not e&1: return None
        if sh in(30,21) and e&0x80: return (e&0xffffffffff000&~((1<<sh)-1))|(v&((1<<sh)-1))
        t=e&0xffffffffff000
    return t|(v&4095)
def rd(v,n):
    o=b''
    while n:
        k=min(n,4096-(v&4095)); p=walk(v)
        if p is None or p+k>len(m): return o+b'\0'*n
        o+=m[p:p+k]; v+=k; n-=k
    return o
def u64(v): return struct.unpack('<Q',rd(v,8))[0]
def u32(v): return struct.unpack('<I',rd(v,4))[0]
N=512; st=size['procs']//N; print('stride',st,'cur',[struct.unpack('<i',rd(S['proc_cur_by_cpu']+4*c,4))[0]-1 for c in range(3)],
 'pc_idle',[u32(S['pc_idle']+4*c) for c in range(3)],'running',list(rd(S['sched_running'],3)),'com1 queued',u32(S['serial_output_count']))
ST=['FREE','RUN','BLOCKED','ZOMBIE','NEW']; BL='none child tty irq WAIT pipe pty job VCPU pool page trace'.split()
from collections import Counter
top=u32(S['proc_slots_top'])
for i in range(top):
    b=S['procs']+i*st; r=rd(b,st); pid,w=struct.unpack_from('<QQ',r,0); s=w&0xffffffff
    if s==0: continue
    par,blk=struct.unpack_from('<iB',r,16)
    mm=re.search(rb'[a-z][\w.\-]{1,30}\0',r[40:160]); nm=mm.group()[:-1].decode() if mm else '?'
    o=40+mm.start() if mm else 0; ksp=[x for x in struct.unpack_from('<8Q',r,24)]
    home,on,last=struct.unpack_from('<iII',r,o-12) if mm else (0,0,0)
    dl=u64(S['waitset_deadline']+8*i)
    print(f'slot {i} pid {pid} {nm} {ST[s] if s<5 else s} {BL[blk] if s==2 else ""} parent {par} home {home} on {on} last {last} deadline {dl} hit {u32(S["waitset_hit"]+4*i)} ptys {u64(S["waitset_pty_watch"]+8*i):#x}')
    if len(sys.argv)>3:
        k=[x for x in ksp if x>>47 and x&7==0]
        for x in k:
            tr=[sym(v) for v in struct.unpack('<160Q',rd(x,1280)) if v>>32==0xffffffff and sym(v)]
            if tr: print('    ksp',hex(x),' < '.join(tr[:26])); break
