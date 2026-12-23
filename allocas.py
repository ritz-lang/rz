"""How the struct allocas of ritz1's modules are used: which use shape keeps each from being split."""
import re,glob,collections
C=collections.Counter(); T=0
for f in glob.glob("ir/*_sh.ll"):
    types=dict(re.findall(r"^(%[\w.$\"<>, ]+?) = type (.*)$",open(f).read(),re.M))
    for fn in re.findall(r"^define.*?^}",open(f).read(),re.M|re.S):
        al={}
        for m in re.finditer(r"^\s+(%[\w.]+) = alloca (%[\w.$\"]+|\{[^}]*\})(,.*)?$",fn,re.M): al[m[1]]=(m[2],set())
        if not al: continue
        geps={}
        lines=fn.split("\n")
        for l in lines:
            for n in re.findall(r"%[\w.]+",l):
                if n in al and not re.match(rf"\s+{re.escape(n)} = alloca",l):
                    ty=al[n][0]
                    if re.search(rf"store {re.escape(ty)} .*, ptr {re.escape(n)}\b",l): k="wstore"
                    elif re.search(rf"load {re.escape(ty)}, ptr {re.escape(n)}\b",l): k="wload"
                    elif (g:=re.match(rf"\s+(%[\w.]+) = getelementptr {re.escape(ty)}, ptr {re.escape(n)}, i32 0, i32 \d+(, !dbg.*)?$",l)): k="gep"; geps[g[1]]=n
                    elif "call" in l: k="CALL"
                    elif "getelementptr" in l: k="GEPX"
                    elif "store" in l: k="STOREX"
                    elif "load" in l: k="LOADX"
                    else: k="OTHER"
                    al[n][1].add(k)
        for l in lines:
            for n in re.findall(r"%[\w.]+",l):
                if n in geps and not re.match(rf"\s+{re.escape(n)} = ",l):
                    a=geps[n]
                    if re.search(rf"(store .*, ptr {re.escape(n)}\b|load [^,]+, ptr {re.escape(n)}\b)",l): k="field"
                    elif "call" in l: k="FCALL"
                    elif "getelementptr" in l: k="FGEP"
                    else: k="FOTHER"
                    al[a][1].add(k)
        for n,(ty,u) in al.items():
            T+=1; bad=sorted(x for x in u if x.isupper()); C["splittable" if not bad else "+".join(bad)]+=1
print(T); [print(v,k) for k,v in C.most_common(12)]
