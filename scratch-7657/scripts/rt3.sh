cd /home/aaron/dev/ritz-lang/rz-task-7657/projects/ritz
for c in ${C:-ritz0 ritz1_bootstrap ritz1}; do echo "== $c"; RITZ_PATH=$PWD nice -n 19 python3 -c "
import sys; sys.path.insert(0,'ritz0'); import test_runner as t
sys.exit(t.run_files(sys.argv[2:], compiler=sys.argv[1]))" $c "$@" 2>&1 | tail -${N:-14}; done
