echo "MARK $1"
S=$HOME/ltpbench/src
t0=$(date +%s.%N)
case $1 in
spawn) i=0; while [ $i -lt 1000 ]; do /bin/true; i=$((i+1)); done ;;
cc) cd $S/testcases/kernel/syscalls/read; for i in 1 2 3 4 5 6 7 8 9 10; do make clean; make read01; done >/dev/null 2>&1 ;;
clean) cd $S/testcases/kernel/syscalls; make clean >/dev/null 2>&1 ;;
make) cd $S/testcases/kernel/syscalls; timeout 240 make -j4 >/tmp/mk.log 2>&1; grep -c ^CC /tmp/mk.log ;;
esac
echo "STEP $1 $t0 $(date +%s.%N)"
