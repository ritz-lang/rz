"""ab_read.py ROOT: each repeat's gap, and how much of it a logged kernel-lock wait on any vCPU covers."""
import glob,re,sys
WHY={0:'other',1:'clock',2:'syscall',3:'tick',4:'ipi',5:'idle'}
def read(text):
    waits=[tuple(map(int,x)) for x in re.findall(r'LOCKWAIT cpu (\d+) why (\d+) from (\d+) to (\d+)',text)]
    reps=re.findall(r'ready beside a long call gap (\d+) us, (\d+) calls up to (\d+) us, vcpu (\d+) then (\d+).*?PROBE (\d+) rc \d+ munmap up to \d+ us gap from (\d+) to (\d+) per_us (\d+)',text,re.S)
    for r in reps:
        gap,calls,longest,home,end,i,a,b,per=map(int,r)
        hit=[(WHY[w],c,max(0,min(b,t)-max(a,f))//per,(t-f)//per) for c,w,f,t in waits if min(b,t)>max(a,f) and c==end]
        yield i,gap,calls,longest,(b-a)//per,hit
if __name__=='__main__':
    for arm in('base','clock'):
        n=over=lock=0
        for f in sorted(glob.glob(f'{sys.argv[1]}/ab-{arm}-*/logs/lx.threads.log')):
            for i,gap,calls,longest,tsc,hit in read(open(f,errors='replace').read()):
                n+=1
                if gap>=20000:
                    over+=1; lock+=bool(hit and max(h[2] for h in hit)*2>gap)
                    print(arm,f.split('/')[-3],'rep',i,'gap',gap,'tsc gap',tsc,'longest',longest,'calls',calls,'reader lock waits (why,cpu,inside gap us,whole us)',hit or 'NONE: stalled outside the lock')
        print(f'{arm}: {n} repeats, {over} over 20 ms, {lock} of them mostly a lock wait')
