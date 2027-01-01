# cost.py LOG: groups of the two schema runs, and counts that bound the cost of an exit
import re,sys
t=open(sys.argv[1],errors='replace').read().replace('\r','')
S={};K={};C={}
run=0
for l in t.split('\n'):
    m=re.search(r'\[px\] (\w+) (\d+) (\d+) (\d+)',l)
    if m: S[(m[1],int(m[2]))]=(int(m[3]),int(m[4]))
    m=re.search(r'\[kx\] (\w+) (\d+) n=(\d+) c=(-?\d+)',l)
    if m: K[(m[1],int(m[2]))]=(int(m[3]),int(m[4]))
    m=re.search(r'bench-step (\S+) rc=(-?\d+) ms=(\d+)',l)
    if m:
        if m[1]=='schema':
            hz=K[('wall',0)][1]/(int(m[3])/1000); st={i:(n,c/hz) for (k,i),(n,c) in S.items() if k=='state'}
            tot=sum(c for _,c in st.values()); g=lambda i:st.get(i,(0,0))
            rest=tot-sum(g(i)[1] for i in(0,3,4,6,7,16,218))
            print(f"run ms={m[3]} states={tot:.2f}s",{n:(g(i)[0],round(g(i)[1],2),f'{100*g(i)[1]/tot:.0f}%') for n,i in dict(read=16,fault=4,ring3=0,idle=6,ready=7,resume=3,futex=218).items()},'rest',round(rest,2))
            ex=sum(c for (k,i),(n,c) in K.items() if k=='exit')/hz
            print('  guest entries',K[('guest',0)][0],'exit handling s',round(ex,2),'close call us',round(st[19][1]/st[19][0]*1e6,1),'nanosleep us',round(st[51][1]/st[51][0]*1e6,1))
        S={};K={}
