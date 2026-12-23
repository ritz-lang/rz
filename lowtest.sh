# lowtest.sh <rllvm tag> <x.ll> <module> <file>: link ritz1 with <module> lowered at -O0 by that rllvm
cd $TMPDIR; W=$(mktemp -d m/low-XXXX); cp m/s2e/*.o $W/
./rllvm-$1 --target=x86_64-unknown-linux-gnu -c -O0 $2 -o $W/$3_sh.o || exit 1
ld -dynamic-linker /lib64/ld-linux-x86-64.so.2 -lc -o $W/ritz1 ir/ritz_start.x86_64.o $W/ritzlib_*.o $(ls $W/*.o | grep -v /ritzlib_)
R=/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz; cd $R/ritz1; RITZ_PATH=$R RITZ_CACHE_DIR=$TMPDIR/$W/c HOME=$TMPDIR/$W $TMPDIR/$W/ritz1 $4 -o $TMPDIR/$W/o.ll 2>&1 | tail -1 | cut -c1-120; echo "$1 rc ${PIPESTATUS[0]}"
