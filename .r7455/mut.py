import subprocess,re
K='projects/harland/kernel/src/';G='projects/goliath/src/'
M=[
('scan point',G+'file_records.ritz','        if (data.len - len) % SCAN_BYTES == 0\n            switch_point()\n','','projects/goliath','test_switch_point'),
('level point',G+'tree.ritz(child_at)',None,None,'projects/goliath','test_switch_point'),
('hash point',G+'switch_point.ritz','        self.vectors.leave()\n        switch_point()','        self.vectors.leave()','projects/goliath','test_switch_point'),
('release point',K+'mm/vmm.ritz','        at += count * PAGE_SIZE\n        kernel_switch_point()\n','        at += count * PAGE_SIZE\n','projects/harland','test_vmm_resident'),
('reserve point',K+'mm/vmm.ritz','        done = done + count\n        kernel_switch_point()\n    done\n','        done = done + count\n    done\n','projects/harland','test_vmm_resident'),
('free point',K+'mm/vmm.ritz','            pmm_free_page(pt_phys)\n            kernel_switch_point()\n','            pmm_free_page(pt_phys)\n','projects/harland','test_vmm_resident'),
('steal',K+'proc/stretch.ritz','if stolen >= cycles then 0 else cycles - stolen','cycles','projects/harland','test_stretch'),
('cause',K+'proc/stretch.ritz','if self.irq_in_open > cycles / 2 then self.irq_worst.site else self.site','self.site','projects/harland','test_stretch'),
('share',K+'proc/stretch.ritz','const POINT_SHARE: u64 = 4','const POINT_SHARE: u64 = 2','projects/harland','test_stretch'),
('last row',K+'proc/stretch.ritz','            row = OVER_SITES - 1\n','            return\n','projects/harland','test_stretch'),
]
for name,f,a,b,pkg,test in M:
    if a is None:
        f=G+'tree.ritz'; a=') -> Result<NodeId, TreeError>\n    switch_point()\n'; b=') -> Result<NodeId, TreeError>\n'
    o=open(f).read(); assert o.count(a)==1,(name,o.count(a))
    open(f,'w').write(o.replace(a,b))
    try:
        r=subprocess.run(['./rz','test',pkg,test],capture_output=True,text=True); out=r.stdout+r.stderr
        fails=re.findall(r'✗ (test_\w+)',out)
        print(name,'KILLED' if r.returncode and 'rror:' not in out else ('SURVIVED' if not r.returncode else 'CHECK'),fails[:4] or out[-300:],flush=True)
    finally: open(f,'w').write(o)
