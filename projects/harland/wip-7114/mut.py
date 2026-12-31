import subprocess,sys
V='projects/harland/svc/src/'
M=[('svc_user_check.ritz',"    if copy.checked.manifest.start != from","    if false","test_svc_user_check")]
for f,a,b,t in M:
    s=open(V+f).read()
    if a not in s: print("NOMATCH",f,a[:50]); continue
    open(V+f,'w').write(s.replace(a,b,1))
    try:
        r=subprocess.run(['./rz','test','projects/harland/svc']+([t] if t else ['test_svc_user_caps']),capture_output=True,text=True)
        o=r.stdout+r.stderr
        k='SURVIVED' if r.returncode==0 else ('killed' if 'assertion failed' in o else 'NOCOMPILE')
        print(k,f,repr(a[:55]))
    finally: open(V+f,'w').write(s)
