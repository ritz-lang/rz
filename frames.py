import re,sys,subprocess,collections
exec(open('pat.py').read().split("ins=[]")[0])
fn=None;F={}
for l in subprocess.run(['objdump','-d','--no-show-raw-insn',sys.argv[1]],capture_output=True,text=True).stdout.splitlines():
    m=re.match(r'^[0-9a-f]+ <(.*)>:',l)
    if m: fn=m[1]; F[fn]=[]; continue
    m=re.match(r'\s+([0-9a-f]+):\t(.*?)\s*(#.*)?$',l)
    if m and fn: F[fn].append((int(m[1],16),re.sub(r'\s+',' ',m[2])))
C=collections.Counter();N=collections.Counter();saves=0
for f,b in F.items():
    e=cnt.get(b[0][0],0) if b else 0
    if not e or b[0][1]!='push %rbp': C['no frame today']+=e; continue
    saved=set()
    for a,t in b[2:14]:
        m=re.match(r'mov (%rbx|%r1[2-5]),(-0x\w+\(%rbp\))$',t)
        if m: saved.add(m[2])
    refs=[t for a,t in b[3:] if '(%rbp)' in t and not any(s in t for s in saved)]
    call=any(t.startswith('call') for a,t in b)
    hot=any(t.startswith('call') and cnt.get(a,0) for a,t in b)
    k=('calls' if call else 'leaf')+(' (only cold calls)' if call and not hot else '')+(', slots' if refs else ', no slots')+(', saves' if saved else ', no saves')
    C[k]+=e; N[k]+=1
    dyn=sum(cnt.get(a,0) for a,t in b if '(%rbp)' in t and any(s in t for s in saved)); saves+=dyn
for k,c in C.most_common(): print(f'{c/1e6:7.2f}M entries {N[k]:5} fns  {k}')
print('callee-saved save+restore',saves/1e6)
