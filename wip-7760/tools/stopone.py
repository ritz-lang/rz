import os,signal,sys,time
root=int(sys.argv[1])
def par():
    m={}
    for p in filter(str.isdigit,os.listdir('/proc')):
        try: m[int(p)]=int(open(f'/proc/{p}/stat').read().rsplit(')',1)[1].split()[1])
        except OSError: pass
    return m
seen={root}
for sig in (15,15,9):
    m=par()
    while True:
        new={p for p,q in m.items() if q in seen}-seen
        if not new: break
        seen|=new
    live=[p for p in seen if p in m]; print(sig,len(live))
    for p in live:
        try: os.kill(p,sig)
        except OSError: pass
    time.sleep(2)
