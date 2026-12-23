import sys,os,subprocess
from pathlib import Path
T=Path(os.environ["TMPDIR"]);D=T/"red";D.mkdir(exist_ok=True)
def ir(ph,trip,body,out,held=0,calls=(0,1,4)):
    heads="".join(f"  %p{k} = phi i64 [ {k+1}, %entry ], [ {k+20}, %body ]\n" for k in range(ph))
    reads="".join(f"  %u{k} = xor i64 %p{k}, 64\n  store volatile i64 %u{k}, ptr @seen\n" for k in range(ph)) if body else ""
    s="  %o0 = add i64 %i, 0\n"+"".join(f"  %x{k} = mul i64 %o{k}, 7\n  %o{k+1} = add i64 %x{k}, %p{k}\n" for k in range(ph))
    return 'target triple = "x86_64-unknown-linux-gnu"\n@fmt = private constant [6 x i8] c"%lld\\0A\\00"\ndeclare i32 @printf(ptr, ...)\n'+f"""@seen = global i64 0
define i64 @f(i64 %n) noinline {{
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
{heads}  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
{reads}  %i1 = add i64 %i, 1
  br label %head
out:
{s}  ret i64 %o{ph}
}}
define i32 @main() {{
entry:
"""+"".join(f"  %r{j} = call i64 @f(i64 {c})\n  %q{j} = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r{j})\n" for j,c in enumerate(calls))+"  ret i32 0\n}\n"
def run(cc,l,text):
    (D/"a.ll").write_text(text);r=subprocess.run([cc,"-c",l,str(D/"a.ll"),"-o",str(D/"a.o")],capture_output=True,text=True)
    if r.returncode: return r.stderr[:80]
    subprocess.run(["clang","-no-pie",str(D/"a.o"),"-o",str(D/"a")],check=True,capture_output=True)
    return subprocess.run([str(D/"a")],capture_output=True,text=True).stdout.split()
def want(ph,c):
    o=min(max(c,0),c)
    for k in range(ph): o=o*7+(k+1 if c<=0 else k+20)
    return str(o)
if __name__=="__main__":
    for ph in range(1,12):
        t=ir(ph,0,1,1);w=[want(ph,c) for c in(0,1,4)]
        print(ph,"clangO0",run("clang","-O0",t)==w,"clangO2",run("clang","-O2",t)==w,*[f"{x}{l} {run(str(T/x),l,t)==w}" for x in("rllvm-base","rllvm-f2") for l in("-O0","-O1","-O2")])
