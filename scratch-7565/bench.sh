RITZ_PATH= RZ_GATE_JOBS=16 MAKEFLAGS=-j16 PROFILE=release bash projects/indium/tools/build_os.sh ritz1 > $TMPDIR/build_os2.log 2>&1; echo "build exited $?"
SKIP_BUILD=1 OS_PROFILE=release KEEP_WORK=$TMPDIR/bench BOOT_TIMEOUT=9000 bash projects/indium/tools/ltpbench_boot.sh bench --quick; echo "bench exited $?"
