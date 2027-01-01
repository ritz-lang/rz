import glob,os,re
for f in sorted(glob.glob(os.environ['TMPDIR']+'/runs/*.log'),key=os.path.getmtime):
    t=open(f).read(); d=f[:-4]+'/logs/'
    v=re.findall(r'^  (?:ok |BAD) (lx/disk\d)\s+(.*?)\s+secs=(\S+)',t,re.M)
    print(os.path.basename(f)[:-4],v, 'INC' if 'INCONCLUSIVE' in t else '')
    for l in glob.glob(d+'lx.disk*.log'):
        s=open(l,errors='replace').read()
        for k in('fsync','read'):
            o=re.search(rf'beside {k} ops (\d+) beside the loop, (\d+)',s);c=re.search(rf'{k} computing late (\d+)% with I/O, (\d+)%',s);g=re.search(rf'{k} calling late (\d+)% with I/O, (\d+)%',s);h=re.search(rf'beside {k} steal (\d+)%',s)
            print('   ',os.path.basename(l),k,'ops',o and o.groups(),'comp',c and c.groups(),'call',g and g.groups(),'steal',h and h[1])
