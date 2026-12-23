import re,subprocess,sys,os
T=os.environ["TMPDIR"]; f=sys.argv[1]; s=open(f).read()
ty=dict(re.findall(r'^(%[\w$.]+) = type (.*)$',s,re.M))
dl=[l for l in s.split("\n") if l.startswith("target ")]
def split(b):
    b=b.strip()
    if not b.startswith("{"): return []
    b=b[1:b.rindex("}")];o=[];d=0;c=""
    for ch in b:
        if ch in "{[<(":d+=1
        if ch in "}]>)":d-=1
        if ch==","and d==0:o.append(c);c=""
        else:c+=ch
    return o+([c] if c.strip() else [])
q=[]
for n,b in ty.items():
    if b=="opaque": continue
    q.append((n,"size",f"ptr getelementptr ({n}, ptr null, i32 1)"))
    for i in range(len(split(b))): q.append((n,i,f"ptr getelementptr ({n}, ptr null, i32 0, i32 {i})"))
src="\n".join(dl+[f"{n} = type {b}" for n,b in ty.items()]+[f"@q = global [{len(q)} x i64] ["+", ".join(f"i64 ptrtoint ({e} to i64)" for _,_,e in q)+"]"])
open(T+"/ty.ll","w").write(src+"\n")
r=[]
for cc in(["clang","-Wno-override-module"],[T+"/rllvm-base"]):
    p=subprocess.run(cc+["-c","-O2",T+"/ty.ll","-o",T+"/ty.o"],capture_output=True,text=True)
    if p.returncode: print(p.stderr[:400]);sys.exit(1)
    subprocess.run(["objcopy","-O","binary","-j",".data",T+"/ty.o",T+"/ty.bin"],check=True);d=open(T+"/ty.bin","rb").read()
    r.append([int.from_bytes(d[k*8:k*8+8],"little") for k in range(len(q))])
bad=[(q[k][:2],r[0][k],r[1][k]) for k in range(len(q)) if r[0][k]!=r[1][k]]
print(f, len(q),"checked; differ:",bad[:12])
