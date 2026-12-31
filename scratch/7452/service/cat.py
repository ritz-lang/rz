import sys,re,bisect,collections
sys.argv=[sys.argv[0]]+sys.argv[1:]
src=open(__file__.replace('cat.py','sym.py')).read().split("rows=")[0]; exec(src)
rows=[l.split() for l in open(sys.argv[1])]; t0=float(rows[0][0]); rows=[r for r in rows if r[1]=='0' and float(r[0])-t0<float(sys.argv[4])]
c=collections.Counter()
for r in rows:
    a=int(r[2],16)
    if r[4]=='1': c['idle']+=1
    elif a>=1<<47:
        n=K[bisect.bisect_right(ka,a)-1][1]; c['kernel: IPI kick (wrmsr)' if n=='wrmsr' else 'kernel: other']+=1
    else:
        n=U[bisect.bisect_right(ua,a-0x100000000)-1][1]
        if re.match(r'authority|Looper|decode$|StoreServer|store_|Server|parked|occupancy|syscall|service_',n): c['user: protocol']+=1
        elif re.match(r'PciDisk|cpu_relax|Blk|virtq|Virt',n): c['user: device driver, polling']+=1
        elif re.search(r'blake3|Blake3|hash_256',n): c['user: hash']+=1
        else: c['user: engine and rest']+=1
b=sum(v for k,v in c.items() if k!='idle'); print(sys.argv[1].split('/')[-1],'cpu0 samples',len(rows),'busy',b)
for k,v in c.most_common(): print(f'  {k:32}{v:6}{100*v/b:7.1f}% of busy')
