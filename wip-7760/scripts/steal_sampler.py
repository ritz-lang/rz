"""steal_sampler.py RUNDIR OUT: every 5 ms, each vCPU thread's run-queue wait in the qemu
whose command line names RUNDIR; writes monotonic time and waited ns for waits over 1 ms."""
import os,sys,time
run,out=sys.argv[1:3]
def qemu():
    for p in filter(str.isdigit,os.listdir('/proc')):
        try: c=open(f'/proc/{p}/cmdline','rb').read().split(b'\0')
        except OSError: continue
        if b'qemu-system' in c[0] and run.encode() in b' '.join(c): return p
f=open(out,'w',buffering=1); end=time.time()+900
while time.time()<end and os.path.exists(run+'/sampling'):
    p=qemu()
    if not p: time.sleep(.2); continue
    try: born=int(open(f'/proc/{p}/stat').read().rsplit(')',1)[1].split()[19])/os.sysconf('SC_CLK_TCK')-(time.clock_gettime(time.CLOCK_BOOTTIME)-time.monotonic())
    except OSError: continue
    f.write(f'qemu {p}\nborn {born:.2f}\n'); last={}
    while True:
        try: ts=[(t,open(f'/proc/{p}/task/{t}/comm').read().strip()) for t in os.listdir(f'/proc/{p}/task')]
        except OSError: break
        ts=[x for x in ts if x[1].startswith('CPU ')]
        if not os.path.exists(f'/proc/{p}'): break
        stop=time.time()+1
        while time.time()<stop:
            now=time.monotonic()
            for t,n in ts:
                try: r,w,_=map(int,open(f'/proc/{p}/task/{t}/schedstat').read().split())
                except (OSError,ValueError): continue
                if t in last and w-last[t]>1_000_000: f.write(f'{now:.4f} {n.split()[1]} {(w-last[t])//1000}\n')
                last[t]=w
            time.sleep(.005)
