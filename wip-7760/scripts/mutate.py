import subprocess
T='projects/harland/tools/'
M=[('suite_checks.py','elif gap - steal >= limit:','elif gap - steal > limit:'),
 ('suite_checks.py','        elif gap - steal >= limit:\n','        elif False:\n'),
 ('suite_checks.py','        if steal is None:\n            found','        if False:\n            found'),
 ('suite_checks.py','r"l4: done"])(log) + ready_gap(log)','r"l4: done"])(log)'),
 ('suite_checks.py','        if gap < limit:\n','        if gap <= limit:\n'),
 ('vcpu_steal.py','if start <= at <= end]','if True]'),
 ('vcpu_steal.py','return max(waited.items()','return min(waited.items()'),
 ('suite_drivers.py','came[0] + end - gap_us / 1e6 - READY_SLACK_S','came[0] + end - READY_SLACK_S'),
 ('suite_drivers.py','end = (gap_end_us - clock_us) / 1e6','end = 0.0'),
 ('suite_drivers.py','    "lx/threads": Driver(_ready_steal),\n','')]
for f,a,b in M:
    s=open(T+f).read(); assert s.count(a)==1,(f,a,s.count(a))
    try:
        open(T+f,'w').write(s.replace(a,b))
        r=subprocess.run('python3 -m pytest -q -x projects/ritz/tools/test_harland_suite_drivers.py projects/ritz/tools/test_harland_boot_suite.py'.split(),capture_output=True,text=True,timeout=100)
        print('CAUGHT' if r.returncode==1 else 'SURVIVED',f,repr(b[:50]),[l.split('::')[-1] for l in r.stdout.splitlines() if l.startswith('FAILED')])
    except subprocess.TimeoutExpired: print('HUNG',f,b)
    finally: open(T+f,'w').write(s)
