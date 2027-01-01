import re,sys
N={0:'read',1:'write',2:'open',3:'close',4:'stat',5:'fstat',6:'lstat',7:'poll',8:'lseek',9:'mmap',10:'mprotect',11:'munmap',12:'brk',13:'rt_sigaction',14:'rt_sigprocmask',16:'ioctl',20:'writev',21:'access',22:'pipe',23:'select',24:'sched_yield',33:'dup2',35:'nanosleep',39:'getpid',56:'clone',57:'fork',58:'vfork',59:'execve',60:'exit',61:'wait4',63:'uname',72:'fcntl',77:'ftruncate',79:'getcwd',80:'chdir',82:'rename',87:'unlink',89:'readlink',202:'futex',217:'getdents64',218:'set_tid_address',231:'exit_group',257:'openat',262:'newfstatat',263:'unlinkat',269:'faccessat',270:'pselect6',271:'ppoll'}
ST={0:'USER (ring 3)',1:'slice tick',2:'ipi',3:'resume+schedule',4:'page fault',5:'fault leaves',6:'IDLE, nothing to run',7:'parked, a task ready',15:'calls past 287'}
t=open(sys.argv[1],errors='replace').read().replace('\r','')
R=[];wall=0;name=''
def out():
    if not R: return
    st=[(i,n,c) for k,i,n,c in R if k=='state']; tot=sum(c for _,_,c in st); hz=tot/wall/4 if wall else 1
    print(f'\n== {name}: {wall:.0f} s wall, 4 vCPUs; tsc ~{hz/1e9:.2f} GHz')
    for i,n,c in sorted(st,key=lambda r:-r[2])[:20]: print(f'  {ST.get(i) or N.get(i-16,"call %d"%(i-16)):22} n={n:<9} {100*c/tot:5.1f}%  {c/hz/n*1e6 if n else 0:10.1f} us each')
    h=[(i,n,c) for k,i,n,c in R if k=='host']; print(f'  -- within those: host calls {100*sum(c for *_,c in h)/tot:.1f}%, kernel lock waits {100*sum(c for k,_,_,c in R if k=="lock")/tot:.1f}% (n={sum(n for k,_,n,_ in R if k=="lock")})')
    for i,n,c in sorted(h,key=lambda r:-r[2])[:10]: print(f'     host {i:4} n={n:<9} {100*c/tot:5.1f}%  {c/hz/n*1e6:10.1f} us each')
    print('  ',[(k,n) for k,_,n,_ in R if k in('zeroed','copied')])
for l in t.split('\n'):
    m=re.search(r'MARK (\w+)',l)
    if m and 'echo' not in l: out(); R=[]; name=m[1]
    m=re.search(r'STEP (\w+) (\d+)\.\d* (\d+)',l)
    if m: wall=max(1,int(m[3])-int(m[2]))
    m=re.search(r'\[px\] (\w+) (\d+) (\d+) (\d+)',l)
    if m: R.append((m[1],*map(int,m.groups()[1:])))
out()
