"""ex.py <bin> <regex> [n]: hottest instances of an instruction with its neighbours"""
import re,sys,subprocess,collections
src=open('pat.py').read().split("ins=[]")[0]; exec(src)
ins=[];fn=''
for l in subprocess.run(['objdump','-d','--no-show-raw-insn',sys.argv[1]],capture_output=True,text=True).stdout.splitlines():
    m=re.match(r'^[0-9a-f]+ <(.*)>:',l)
    if m: fn=m[1]; continue
    m=re.match(r'\s+([0-9a-f]+):\t(.*?)\s*(#.*)?$',l)
    if m: ins.append((int(m[1],16),re.sub(r'\s+',' ',m[2]),fn))
hits=[(cnt.get(a,0),i) for i,(a,t,f) in enumerate(ins) if re.search(sys.argv[2],t+' ; '+(ins[i+1][1] if i+1<len(ins) else ''))]
hits.sort(reverse=True)
for c,i in hits[:int(sys.argv[3]) if len(sys.argv)>3 else 5]:
    print(f'--- {c/1e6:.1f}M {ins[i][2]}'); print(' | '.join(x[1] for x in ins[i-4:i+5]))
