import sys, os, traceback
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
R=Path('/home/aaron/dev/ritz-lang/rz-task-7657'); sys.path.insert(0,str(R/'projects/ritz/ritz0'))
OUT=Path(os.environ['TMPDIR'])/'fz/bin'
def one(src):
    import fuzz_runner as f, shutil, tempfile
    pkg=src.parent.parent; name=str(pkg.relative_to(R/'projects')).replace('/','.')+'__'+src.stem
    try:
        with tempfile.TemporaryDirectory(prefix='r7657b-') as t:
            exe,err=f.build_fuzz_binary(str(src),t,'ritz1')
            if err: return name,err[-1500:]
            shutil.copy(exe,OUT/name)
        return name,None
    except Exception: return name,traceback.format_exc()[-1500:]
if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True)
    only=sys.argv[1:]; srcs=[s for s in sorted(R.glob('projects/**/fuzz/*.ritz')) if 'ritzlib/tests' not in str(s) and (not only or s.stem in only)]
    with ProcessPoolExecutor(8) as ex:
        for n,e in ex.map(one,srcs): print(n, 'OK' if not e else 'FAIL '+e, flush=True)
