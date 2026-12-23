import re,sys,subprocess,collections
cnt=collections.Counter(); skip=False; addr=0
for l in open('runs/pat/cg'):
    if l.startswith('calls='): skip=True; continue
    m=re.match(r'(0x[0-9a-f]+|\+\d+|-\d+|\*) (\S+) (\d+)$',l.rstrip())
    if not m: continue
    a=m[1]
    if a[0]=='0': addr=int(a,16)
    elif a[0]=='+': addr+=int(a[1:])
    elif a[0]=='-': addr-=int(a[1:])
    if skip: skip=False; continue
    cnt[addr]+=int(m[3])
ins=[]
for l in subprocess.run(['objdump','-d','--no-show-raw-insn',sys.argv[1]],capture_output=True,text=True).stdout.splitlines():
    m=re.match(r'\s+([0-9a-f]+):\t(.*?)\s*(#.*)?$',l)
    if m: ins.append((int(m[1],16),re.sub(r'\s+',' ',m[2])))
tot=sum(cnt.values()); shape=collections.Counter(); print('total',tot/1e6)
P=[('zero then cmp',[r'mov \$0x0,%(\w+)',r'cmp %r\w+,%r\w+']),
('xor eax before call',[r'xor %eax,%eax',r'call ']),
('and1 movzbl cmp0',[r'and \$0x1,',r'movzbl',r'cmp \$0x0,']),
('and1',[r'and \$0x1,']),
('movzbl reg cmp0',[r'movzbl %\w+,',r'cmp \$0x0,']),
('movzbl mem cmp0',[r'movzbl .*\(',r'cmp \$0x0,']),
('mov reg + add imm',[r'mov %r\w+,%r\w+',r'add \$']),
('mov reg + sub imm',[r'mov %r\w+,%r\w+',r'sub \$']),
('mov reg + add reg',[r'mov %\w+,%\w+',r'add %']),
('mov reg + shl imm',[r'mov %\w+,%\w+',r'shl \$']),
('mov reg reg',[r'mov %\w+,%\w+$']),
('mov const',[r'mov \$0x\w+,%\w+$']),
('mov 0',[r'mov \$0x0,%\w+$']),
('jmp',[r'jmp ']),('jcc',[r'j(?!mp)\w+ ']),
('load frame',[r'mov\w* -0x\w+\(%rbp\),%']),('store frame',[r'mov\w* %\w+,-0x\w+\(%rbp\)']),
('store const frame',[r'mov\w* \$\S+,-0x\w+\(%rbp\)']),
('lea',[r'lea ']),('frame setup',[r'push %rbp|mov %rsp,%rbp|sub \$\w+,%rsp|mov %rbp,%rsp|pop %rbp']),('ret',[r'ret']),('call',[r'call ']),
('load of just stored',None),('setcc',[r'set\w+ ']),('movslq',[r'movslq']),('movabs',[r'movabs']),
('mov;jmp',[r'mov \$0x[01],',r'jmp ']),('jcc over jmp',[r'j(?!mp)\w+ ',r'jmp '])]
for i,(a,t) in enumerate(ins):
    c=cnt.get(a,0)
    if not c: continue
    for n,ps in P:
        if ps is None:
            if i and re.match(r'mov (\S+),(\S*\(.*\))$',t) and i+1<len(ins):
                x=re.match(r'mov (\S+),(\S*\(.*\))$',t)
                if any(re.match(r'mov '+re.escape(x[2])+',',ins[j][1]) for j in range(i+1,min(i+6,len(ins)))): shape[n]+=c
            continue
        if i+len(ps)<=len(ins) and all(re.match(p,ins[i+k][1]) for k,p in enumerate(ps)): shape[n]+=c
for n,c in shape.most_common(): print(f'{c/1e6:8.1f}M {c/tot*100:5.1f}%  {n}')
