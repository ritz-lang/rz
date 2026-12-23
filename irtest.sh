# irtest.sh <module> <file>: ritz1 with <module>'s optimized IR compiled by clang -O0, run on <file>
cd $TMPDIR; W=$(mktemp -d m/irt-XXXX); cp m/s2e/*.o $W/
dev/projects/rllvm/build/debug/rllvm-ir -O2 ir/$1_sh.ll | sed 's/^declare internal /declare /' > $W/x.ll
# a declared internal's body must come from somewhere: list them
clang --target=x86_64-unknown-linux-gnu -c -O0 $W/x.ll -o $W/$1_sh.o || exit 1
ld -dynamic-linker /lib64/ld-linux-x86-64.so.2 -lc -o $W/ritz1 ir/ritz_start.x86_64.o $W/ritzlib_*.o $(ls $W/*.o | grep -v /ritzlib_) 2>&1 | head -5
R=/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz; cd $R/ritz1; RITZ_PATH=$R RITZ_CACHE_DIR=$TMPDIR/$W/c HOME=$TMPDIR/$W $TMPDIR/$W/ritz1 $2 -o $TMPDIR/$W/o.ll 2>&1 | tail -2; echo "rc ${PIPESTATUS[0]}"
