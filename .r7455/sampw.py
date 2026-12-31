# all-CPU kernel stack sampler over QMP
import re,os,sys,collections
src=open(os.environ['TMPDIR']+'/samp.py').read().split("self_=collections")[0]
exec(src)
self_=collections.Counter(); st=collections.Counter(); incl=collections.Counter(); n=0; t0=time.time(); raw=collections.Counter()
want=re.compile(r'Persist_write_at|sys_write_handler|save_held')
try:
  while time.time()-t0<float(sys.argv[3]):
    q('stop'); r=h('info registers')
    for blk in [r]:
        m=re.search(r'RIP=([0-9a-f]+)',blk); cpl=re.search(r'CPL=(\d)',blk); hlt=re.search(r'HLT=(\d)',blk); bp=re.search(r'RBP=([0-9a-f]+)',blk)
        if not(m and cpl[1]=='0' and hlt[1]=='0'): continue
        a=int(m[1],16)
        ch=[nm(a) or m[1]]; b=int(bp[1],16)
        for _ in range(30):
            if b<0xffff800000000000: break
            x=re.findall(r'0x([0-9a-f]{16})',h('x/2gx 0x%x'%b))
            if len(x)<2: break
            k=nm(int(x[1],16))
            if not k: break
            ch.append(k); b=int(x[0],16)
        if not any(want.search(c) for c in ch): continue
        if 'overflow' in ch[0]: raw[m[1]]+=1
        n+=1; self_[ch[0]]+=1; st[' < '.join((c.lstrip('_').split('__')[0]) for c in ch[:12])]+=1
        for k in set(ch): incl[k]+=1
    q('cont'); time.sleep(.004)
except Exception as e: print('end',e)
print('kernel',n)
print('SELF'); [print(v,k[:110]) for k,v in self_.most_common(25)]
print('RAW'); [print(v,k) for k,v in raw.most_common(12)]
print('STACKS'); [print(v,k[:260]) for k,v in st.most_common(45)]
print('INCL'); [print(v,k[:110]) for k,v in incl.most_common(50)]
