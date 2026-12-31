cd $TMPDIR/st3; op=$1; tag=$3; M=/tmp/r7452-mon.$tag; rm -f $M
export SKIP_BUILD=1 SMP=16 MEM=6G DISK_MIB=3072 BENCH="load $2 $op" WORK_DIR=/dev/shm/r7452/w BOOT_TIMEOUT=60 MON=unix:$M,server=on,wait=off
KEEP_WORK=$TMPDIR/load/$tag bash projects/harland/tools/test_goliathd_boot.sh > $TMPDIR/load.$tag.out 2>&1 &
until L=$(ls -t /dev/shm/r7452/w/*/goliathd-serial.log 2>/dev/null | head -1); [ -n "$L" ] && grep -aq 'LOAD,create' $L; do sleep 0.2; done
python3 $TMPDIR/sample.py $M 25 $TMPDIR/load/$tag.samples; wait
