import re,glob,sys
from pathlib import Path
# functions whose by-value parameter `p` has its address taken as `@p.` / `@p[`, and that return a view, span, ref or pointer
for f in Path(sys.argv[1]).rglob("*.ritz"):
    if "/build/" in str(f) or ".ritz-cache" in str(f): continue
    L=f.read_text(errors="replace").split("\n"); i=0
    while i<len(L):
        m=re.match(r"\s*(pub )?(async )?fn (\w+)(<[^(]*>)?\((.*)\) -> (.+)$",L[i])
        if m:
            ind=len(L[i])-len(L[i].lstrip()); j=i+1
            while j<len(L) and (not L[j].strip() or len(L[j])-len(L[j].lstrip())>ind): j+=1
            if re.search(r"StrView|Span|\[|^@|\*|Option<@",m.group(6)):
                body="\n".join(L[i+1:j])
                for p,t in re.findall(r"(\w+): ([A-Z]\w*|\[\w+\]\w+)(?=[,)<]|$)",m.group(5)):
                    if t in("StrView","Span"):continue
                    h=re.search(r"@&?%s(\.|\[)"%p,body)
                    if h: print(f"{f}:{i+1}: {L[i].strip()}")
            i=j;continue
        i+=1
