"""fnbis.py <rllvm> <x.ll> <module> <file>: which functions break ritz1 when lowered by rllvm -O0, the rest by clang"""
import re,subprocess,sys,os,tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
H=Path(__file__).resolve().parent; rl,ll,mod,file=sys.argv[1:5]
R="/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz"
t=re.sub(r"^define (internal|linkonce_odr|weak_odr) ","define ",open(ll).read(),flags=re.M)
fns=re.findall(r"^define [^\n]*?(@[\w.$\"]+)\(",t,re.M)
def only(names,keep):  # keep bodies of names (keep) or all but names
    def f(m):
        n=re.search(r"(@[\w.$\"]+)\(",m[0])[1]
        if (n in names)==keep: return m[0]
        head=m[0].split("\n")[0]; head=re.sub(r"^define","declare",head); head=re.sub(r"\s*(comdat)?\s*(!dbg !\d+)?\s*\{$","",head)
        return head+"\n"
    return re.sub(r"^define .*?^}\n",f,t,flags=re.M|re.S)
W=Path(tempfile.mkdtemp(prefix="fn-",dir=H/"runs"))
base=[str(p) for p in sorted((H/"m/s2e").glob("*.o")) if p.name!=mod+"_sh.o"]
def run(n):
    d=W/re.sub(r"\W","_",n); d.mkdir()
    (d/"a.ll").write_text(only({n},True)); (d/"b.ll").write_text(only({n},False))
    r=subprocess.run([rl,"--target=x86_64-unknown-linux-gnu","-c","-O0",str(d/"a.ll"),"-o",str(d/"a.o")],capture_output=True,text=True)
    if r.returncode: return "rllvm "+r.stderr[:150]
    r=subprocess.run(["clang","--target=x86_64-unknown-linux-gnu","-c","-O0",str(d/"b.ll"),"-o",str(d/"b.o")],capture_output=True,text=True)
    if r.returncode: return "clang "+r.stderr[:150]
    o=base+[str(d/"a.o"),str(d/"b.o")]; lib=[x for x in o if "/ritzlib_" in x]; rest=[x for x in o if "/ritzlib_" not in x]
    r=subprocess.run(["ld","--allow-multiple-definition","-dynamic-linker","/lib64/ld-linux-x86-64.so.2","-lc","-o",str(d/"r"),str(H/"ir/ritz_start.x86_64.o"),*lib,*rest],capture_output=True,text=True)
    if r.returncode: return "ld "+r.stderr[:200]
    r=subprocess.run([str(d/"r"),file,"-o",str(d/"o")],env={**os.environ,"RITZ_PATH":R,"RITZ_CACHE_DIR":str(d/"c"),"HOME":str(d)},cwd=R+"/ritz1",capture_output=True,timeout=120)
    return f"rc {r.returncode} {r.stderr[-90:]}" if r.returncode else None
with ThreadPoolExecutor(12) as ex:
    for n,x in zip(fns,ex.map(run,fns)):
        if x: print(n,x)
print(len(fns),"functions")
