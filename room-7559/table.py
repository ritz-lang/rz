# table.py LOG: one block per guest, seconds from [kx] (Harland) and [px] (lxk) cycles
import re,sys
t=re.sub(r'\x1b\[[0-9;]*[A-Za-z]','',open(sys.argv[1],errors='replace').read().replace('\r',''))
HZ=float(sys.argv[2]) if len(sys.argv)>2 else 0
EX={0:'exception/vmmcall',1:'host interrupt',7:'irq window',10:'cpuid',12:'hlt',18:'vmcall',28:'cr',31:'rdmsr',32:'wrmsr',48:'EPT violation'}
ST={0:'ring 3',1:'slice tick',2:'ipi',3:'resume+schedule',4:'page fault',5:'fault leaves',6:'PARKED idle',7:'PARKED ready'}
px,kx,cpu=[],[],{}
for l in t.split('\n'):
    m=re.search(r'\[px\] (\w+) (\d+) (\d+) (\d+)',l)
    if m: px.append((m[1],*map(int,m.groups()[1:])))
    m=re.search(r'\[kx\] (\w+) (\d+) n=(\d+) c=(-?\d+)',l)
    if m: kx.append((m[1],*map(int,m.groups()[1:])))
    m=re.search(r'bench-step (\w+) rc=(-?\d+) ms=(\d+)',l)
    if m:
        wall=int(m[3])/1000; w=next((c for k,_,_,c in kx if k=='wall'),0)
        hz=HZ or (w/wall if w and wall else 1)
        print(f'\n=== {m[1]} rc={m[2]} {wall:.1f} s  (tsc {hz/1e9:.3f} GHz)')
        for k,i,n,c in sorted(kx,key=lambda r:-r[3]):
            if k!='end': print(f'  kernel {k:8} {EX.get(i,i) if k=="exit" else i!s:18} n={n:<10} {c/hz:8.2f} s  {c/hz/n*1e6 if n else 0:9.1f} us each')
        for k,i,n,c in sorted([p for p in px if p[0] in('state','pid')],key=lambda r:(r[0]!='state',-r[3]))[:45]:
            name=ST.get(i,f'call {i-16}') if k=='state' else f'pid {i}'
            print(f'  lxk    {k:6} {name:18} n={n:<10} {c/hz:8.2f} s  {c/hz/n*1e6 if n else 0:9.1f} us each')
        print('  ',{k:n for k,_,n,_ in px if k not in('state','pid')})
        px,kx=[],[]
    m=re.search(r'bench-cpu (\w+) (before|after) (\d) (busy_ns|idle_ns|steal_ns|forwards) (\d+)',l)
    if m:
        key=(m[1],m[3],m[4])
        if m[2]=='before': cpu[key]=int(m[5])
        else:
            d=int(m[5])-cpu.get(key,0); print(f'   cpu{m[3]} {m[4]:9} {d/1e9 if "ns" in m[4] else d:.2f}')
