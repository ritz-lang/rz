"""movs.py <tag>: where the executed register copies are (needs runs/pat/cg for <tag>)"""
import re,sys,subprocess,collections
src=open('pat.py').read().split("ins=[]")[0]; exec(src)
fn=None; ins=[]
for l in subprocess.run(['objdump','-d','--no-show-raw-insn',f'm/{sys.argv[1]}/ritz1'],capture_output=True,text=True).stdout.splitlines():
    h=re.match(r'[0-9a-f]+ <(.*)>:',l)
    if h: fn=h[1]; continue
    m=re.match(r'\s+([0-9a-f]+):\t(.*?)\s*(#.*)?$',l)
    if m: ins.append((int(m[1],16),re.sub(r'\s+',' ',m[2]),fn))
tot=sum(cnt.values()); kind=collections.Counter(); byfn=collections.Counter(); same=0
for i,(a,t,f) in enumerate(ins):
    c=cnt.get(a,0); m=re.match(r'mov (%\w+),(%\w+)$',t)
    if not c or not m or 'bp' in t or 'rsp' in t: continue
    byfn[f]+=c
    j=i+1
    while j<len(ins) and re.match(r'mov %\w+,%\w+$',ins[j][1]): j+=1
    n=ins[j][1].split()[0]
    p=i-1
    while re.match(r'mov %\w+,%\w+$',ins[p][1]): p-=1
    pv=ins[p][1].split()[0]
    if m[1]==m[2]: k='self copy (zext)'
    elif n=='call': k='args'
    elif n=='ret' or n=='pop' or (n=='mov' and '(%rbp)' in ins[j][1] and m[2] in('%rax','%eax')): k='result'
    elif pv=='call': k='after call'
    elif n[0]=='j': k='before jump'
    elif pv in('push','sub') or pv[0]!='j' and ins[p][1].endswith('(%rbp)'): k='after store/prologue'
    else: k='other: next '+n
    kind[k]+=c
for k,c in kind.most_common(18): print(f'{c/1e6:7.1f}M {c/tot*100:5.1f}% {k}')
for k,c in byfn.most_common(14): print(f'{c/1e6:7.1f}M {k}')
if len(sys.argv)>2:
    for a,t,f in ins:
        if f and f.startswith(sys.argv[2]): print(f'{cnt.get(a,0):10d} {t}')
