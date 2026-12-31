import glob,statistics as st,collections,sys
for k in ('plain','sealed'):
    R=collections.defaultdict(lambda: collections.defaultdict(list)); order=[]
    for f in sorted(glob.glob(f'runs/{k}.*.csv')):
        for l in open(f):
            if not l.startswith('ROW'): continue
            c=l.strip().split(',')
            if c[1] not in order: order.append(c[1])
            for i,v in enumerate(c[2:]): R[c[1]][i].append(int(v))
    print('==',k); print(f"{'phase':16}{'cpu_us/op':>10}{'min':>9}{'max':>9} {'hash%':>6}{'crypt%':>7}{'io%':>6}{'rest%':>6} hashKB writes wKB flush alloc")
    for w in order:
        r=R[w]; m=lambda i: st.median(r[i])
        h,c,i=m(4)/10,m(5)/10,m(6)/10
        print(f"{w:16}{m(2)/1e3:10.1f}{min(r[2])/1e3:9.1f}{max(r[2])/1e3:9.1f} {h:6.1f}{c:7.1f}{i:6.1f}{100-h-c-i:6.1f} {m(7)/1024/m(0):8.1f} {m(9)/m(0):.2f} {m(10)/1024/m(0):.1f} {m(11):.0f} {m(12)/m(0):.2f}")
