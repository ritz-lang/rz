"""mvrace.py TREE OUT: build TREE's coreutils test_mv with ritz1 at OUT. mvrace.py --run OUT: 8 at once, 40 rounds."""
import sys,os,runpy,tempfile,shutil,subprocess
from pathlib import Path
if sys.argv[1]!="--run":
    t=Path(sys.argv[1]); sys.path.insert(0,str(t/"projects/ritz/ritz0")); os.chdir(t)
    rz=runpy.run_path(str(t/"rz0")); import test_runner
    os.environ["RITZ_PATH"]=rz["child_env"]("coreutils")["RITZ_PATH"]; os.chdir(t/"projects/coreutils")
    with tempfile.TemporaryDirectory() as w:
        exe,err=test_runner.build_test_binary(str(t/"projects/coreutils/test/test_mv.ritz"),w,"ritz1")
        if err: sys.exit(err)
        shutil.copy2(exe,sys.argv[2]); print("built",sys.argv[2])
else:
    bad=0; why=set()
    for _ in range(40):
        ps=[subprocess.Popen([sys.argv[2],"--no-color"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for _ in range(8)]
        for p in ps:
            o=p.communicate()[0]
            if p.returncode: bad+=1; why|={l.strip()[:140] for l in o.splitlines() if "FAIL" in l or "assert" in l}
    print(sys.argv[2],"failed",bad,"of 320",sorted(why)[:6])
