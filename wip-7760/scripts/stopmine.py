import os,signal,time
T=os.environ['TMPDIR']
def ps():
    d={}
    for p in filter(str.isdigit,os.listdir('/proc')):
        try:
            c=open(f'/proc/{p}/cmdline','rb').read().replace(b'\0',b' ').decode(errors='replace'); pp=int(open(f'/proc/{p}/stat').read().rsplit(')',1)[1].split()[1]); d[int(p)]=(pp,c)
        except OSError: pass
    return d
d=ps(); roots=[p for p,(pp,c) in d.items() if any(f'{T}/{s}' in c for s in('thr.sh','lane.sh','load.sh','ab.sh','ab2.sh')) and c.startswith('bash ')]
mine=set(roots); grew=True
while grew:
    n={p for p,(pp,c) in d.items() if pp in mine}-mine; grew=bool(n); mine|=n
mine.discard(os.getpid())
for p in sorted(mine): print(p,d[p][1][:90])
for s in(signal.SIGTERM,signal.SIGKILL):
    for p in sorted(mine):
        try: os.kill(p,s)
        except OSError: pass
    time.sleep(3)
