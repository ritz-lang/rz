import sys; from pathlib import Path
sys.path.insert(0,'projects/rllvm/tests'); import opt_bench as o
for t in sys.argv[1:]:
    print(t); print(o.bench(Path(t),o.N_BENCH,5))
