"""Flag a caller-saved register read after a call with no write since: a value left in it across the call."""
import re,sys
CS="rax rcx rdx rsi rdi r8 r9".split()
sub={}
for r in CS:
    l=[r]
    if r[1:].isdigit(): l+= [r+"d",r+"w",r+"b"]
    else:
        b=r[1:]; l+=["e"+b,b,(b[0]+"l" if b.endswith("x") else b+"l")]
    for x in l: sub[x]=r
fn=None; live=set()
for line in open(sys.argv[1]):
    m=re.match(r"[0-9a-f]+ <(.+)>:",line)
    if m: fn=m[1]; stale=set(); continue
    m=re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)",line)
    if not m: continue
    op,a=m[2],m[3]
    if op=="call": stale=set(CS)-{"rax","rdx","rcx"}; continue
    if op.startswith("j") : 
        stale=set(); continue
    regs=[sub[x] for x in re.findall(r"%(\w+)",a) if x in sub]
    parts=re.split(r",(?![^(]*\))",a); dst=parts[-1] if parts else ""
    pure=op.startswith(("mov","lea")) and re.fullmatch(r"%\w+",dst)
    reads=[sub[x] for x in re.findall(r"%(\w+)",",".join(parts[:-1]) if pure else a) if x in sub]
    if op=="xor" and len(set(parts))==1: reads=[]
    for r in reads:
        if r in stale: print(fn,m[1],line.strip()); stale.discard(r)
    if re.fullmatch(r"%\w+",dst): stale.discard(sub.get(dst[1:]))
