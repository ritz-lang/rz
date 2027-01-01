"""drive.py LOG HALF PATTERN -- QEMU_ARGV: boot, run step.sh in linux."""
import os,sys,socket,subprocess,tempfile,time
T='/home/aaron/dev/ritz-lang/rz-task-7565/projects/harland/tools'; sys.path.insert(0,T)
from shell_session import Console, NETD_CONFIGURED, PROMPT
sep=sys.argv.index('--'); log,half,pat=sys.argv[1:sep]; q=sys.argv[sep+1:]
d=tempfile.mkdtemp(prefix='r7565-',dir='/tmp'); p=d+'/c.sock'
s=socket.socket(socket.AF_UNIX); s.bind(p); s.listen(1); s.settimeout(30)
q+=['-chardev',f'socket,id=con,path={p}','-serial','none','-device','isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600','-monitor','none']
pr=subprocess.Popen(q,stdout=subprocess.DEVNULL); print('qemu pid',pr.pid,flush=True)
try:
    c,_=s.accept()
    with open(log,'wb',buffering=0) as f:
        con=Console(c,f)
        assert con.expect(PROMPT,600) is not None,'no prompt'
        if NETD_CONFIGURED not in con.seen: assert con.expect(NETD_CONFIGURED,600) is not None,'no lease'
        time.sleep(1)
        for l in ['export LX_CPUS=4','export LX_MEMORY_MIB=2048','cp /share/lx/step.sh $HOME/step.sh']:
            con.type_line(l); con.expect(PROMPT,120)
        con.type_line(f"linux --root sh $HOME/step.sh {half} '{pat}'")
        r=con.expect(PROMPT,5400); print('finished',r is not None,flush=True)
        con.type_line('exit'); con.drain(10)
finally:
    if pr.poll() is None: pr.kill()
    pr.wait(); os.unlink(p); os.rmdir(d)
