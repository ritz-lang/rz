import sys,os,subprocess,re
from red import run,T,D
sys.path.insert(0,str(T/"dev/projects/rllvm/tests"))
import test_loops as L
grab={}
def fake(b,p,stem,text,level="-O2"): grab["t"]=text
L.same_as_clang=fake
L.test_the_jump_back_keeps_the_values_it_just_copied(None,None,6,"slot","-O2")
lines=grab["t"].split("\n")
R=str(T/sys.argv[1])
def bad(ls):
    t="\n".join(ls)
    a=run("clang","-O0",t)
    if not isinstance(a,list) or not a: return False
    if run("clang","-O2",t)!=a: return False
    b=run(R,"-O2",t)
    return isinstance(b,list) and b!=a
def bad2(ls):
    try: return bad(ls)
    except subprocess.CalledProcessError: return False
assert bad2(lines)
def simp(ls):
    # drop a line, replacing uses of its value with a constant
    n=len(ls);ch=True
    while ch:
        ch=False;i=len(ls)-1
        while i>=0:
            m=re.match(r"\s+(%\w+) = (\S+)",ls[i]);cands=[ls[:i]+ls[i+1:]]
            if m:
                for c in("0","1","%a"): cands.append([re.sub(re.escape(m[1])+r"\b",c,l) for l in ls[:i]+ls[i+1:]])
            for c in cands:
                if bad2(c): ls=c;ch=True;break
            i-=1
    return ls
o=simp(lines);(T/"dd.ll").write_text("\n".join(o));print("\n".join(o))
for x in("clang","rllvm-f2"):
    for l in("-O0","-O2"): print(x,l,run(x if x=="clang" else str(T/x),l,"\n".join(o)))
