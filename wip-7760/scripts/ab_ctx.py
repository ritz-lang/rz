"""ab_ctx.py ROOT: for each repeat over 20 ms, every vCPU's logged lock wait in the gap's widened window, in ms from the gap's end."""
import glob,re,sys
import ab_read as R
for f in sorted(glob.glob(f'{sys.argv[1]}/ab-*/logs/lx.threads.log')):
    t=open(f,errors='replace').read()
    waits=[tuple(map(int,x)) for x in re.findall(r'LOCKWAIT cpu (\d+) why (\d+) from (\d+) to (\d+)',t)]
    for m in re.finditer(r'ready beside a long call gap (\d+) us, (\d+) calls up to (\d+) us, vcpu (\d+) then (\d+).*?PROBE (\d+) rc \d+ munmap up to (\d+) us gap from (\d+) to (\d+) per_us (\d+)',t,re.S):
        gap,calls,longest,home,end,i,unmap,a,b,per=map(int,m.groups())
        if gap<20000: continue
        lo=min(a,b-gap*per)-5000*per; hi=b+5000*per
        ms=lambda x: round((x-b)/per/1000,1)
        print(f.split('/')[-3],'rep',i,'gap ms',gap/1000,'tsc',round((b-a)/per/1000,1),'longest',longest/1000,'munmap',unmap/1000,'home',home,'end',end)
        for c,w,x,y in waits:
            if y>lo and x<hi: print('    cpu',c,R.WHY[w],ms(x),'to',ms(y))
