"""gen2.py REPORT... : 7312.toml's entries for the tests that end worse."""
import json,sys
sys.path.insert(0,'projects/harland/tools')
import lx_ltp_bench as b
lin=b.reference_tests(); got={}
for p in sys.argv[1:]:
    for x in json.load(open(p))['results']:
        assert x['test_fqn'] not in got; got[x['test_fqn']]=x
assert set(got)==set(lin),(set(lin)-set(got),set(got)-set(lin))
TAG={'fail':'TFAIL','brok':'TBROK','conf':'TCONF','warn':'TWARN'}
def why(x):
    ls=[l.strip() for l in x['test']['log'].splitlines() if l.strip()]
    for tags in ((TAG[x['status']],),tuple(TAG.values())):
        for l in ls:
            if any(t in l for t in tags): return l
    ls=[l for l in ls if 'TINFO' not in l]
    return ls[-1] if ls else 'no message; exit '+' '.join(map(str,x['test']['retval']))
import collections
c=collections.Counter(x['status'] for x in got.values()); print(dict(c),file=sys.stderr)
out=[]
for t in sorted(lin):
    s=got[t]['status']
    if s=='pass' or s==lin[t] or (s=='conf' and lin[t]!='pass'): continue
    w=' '.join(why(got[t]).split())[:200]; w=''.join(ch if 32<=ord(ch)<127 else '?' for ch in w)
    out.append(f'[[entry]]\ngate     = "boot"\ncompiler = "ritz1"\nunit     = "{b.unit(t,s)}"\nreason   = {json.dumps(f"{t}: Linux {lin[t]}; {w}")}\nagast    = 7312\n')
print(len(out),'entries',file=sys.stderr)
print('''# AGAST #7312: LTP tests that end worse under lx than on Linux.
# Gate "boot" (harland/tools/lx_gate.py): the syscalls suite ltpbench runs in
# `linux --root`, set beside the recorded Linux run (lx/bench/ltp_linux.tsv).
# Each reason is how the test ended on Linux and the first thing it says under
# lx. Strict: drop an entry when its test is no worse; the file goes with the fix.
''')
print('\n'.join(out),end='')
