cd "$TMPDIR"; rc=0
for a in base clock; do (cd wt-$a && nice -n 19 taskset -c 88-95 bash projects/indium/tools/build_os.sh ritz1) > build-probe-$a.log 2>&1 || { rc=1; grep -E ": error" build-probe-$a.log; }; tail -1 build-probe-$a.log; done
exit $rc
