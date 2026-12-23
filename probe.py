import sys,os,subprocess
from pathlib import Path
T=Path(os.environ["TMPDIR"]);sys.path[:0]=[str(T/"dev/projects/rllvm/tests")]
from test_loops import *
import tempfile
def go(tag,text,lvl):
    d=Path(tempfile.mkdtemp(dir=T))
    try: return same_as_clang(str(T/f"rllvm-{tag}"),d,"p",text,lvl)
    except AssertionError as e: return None
def f(lbl): return HEAD+PRINTF+f"""
@seen = global i64 0
define i64 @f(i64 %x, i64 %y) noinline {{
entry:{STALE[lbl]}
  br i1 %z, label %none, label %some
none:
  ret i64 -1
some:
  ret i64 %p
}}
"""+main_of("@f(i64 4, i64 4)")
for l in("label","width"):
    print(l,objdump(go("t6b",f(l),"-O1"),"f"))
def press(n,w,sg):
    phis="".join(f"  %p{k} = phi i64 [ {k+1}, %entry ], [ %q{k}, %body ]\n" for k in range(n))
    upd="".join(f"  %q{k} = add i64 %p{(k+1)%n}, {k+3}\n" for k in range(n))
    fold="  %s0 = add i64 %p0, 0\n"+"".join(f"  %s{k} = xor i64 %s{k-1}, %p{k}\n  %t{k} = mul i64 %s{k}, 3\n".replace(f"%s{k-1},",f"%s{k-1},") for k in range(1,n))
    return HEAD+PRINTF+f"""define i64 @f(i{w} %n, i64 %z) noinline {{
entry:
  br label %head
head:
  %i = phi i{w} [ 0, %entry ], [ %i1, %body ]
{phis}  %in = icmp {sg}lt i{w} %i, %n
  br i1 %in, label %body, label %out
body:
{upd}  %i1 = add i{w} %i, 1
  br label %head
out:
{fold}  ret i64 %s{n-1}
}}
"""+main_of(f"@f(i{w} 3, i64 1)",f"@f(i{w} 0, i64 1)",f"@f(i{w} 6, i64 1)")
for tag in("t6b","m6-reg","m6-sext"):
    print(tag,[(n,w,sg,l) for n in range(2,15) for w in(8,64) for sg in"su" for l in("-O0","-O2") if go(tag,press(n,w,sg),l) is None])
