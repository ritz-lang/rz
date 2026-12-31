T=/home/aaron/.cache/adele-tmp/ritz-task-7455; R=/home/aaron/dev/ritz-lang/rz-task-7455
(cd $T/basewt && git checkout -q --detach 5b51c7598 && bash projects/indium/tools/build_os.sh ritz1 > $T/build_base.log 2>&1) || { echo "base build failed"; exit 1; }
(cd $R && bash projects/indium/tools/build_os.sh ritz1 > $T/build.log 2>&1) || { echo "build failed"; exit 1; }
one() { (cd $2; TMPDIR=/dev/shm/r7455 LOAD=projects/harland/tools/load_jobs/six.txt SMP=16 GUEST_MEM=12G REQUIRE_KVM=1 SKIP_BUILD=1 timeout 500 bash projects/harland/tools/test_selfbuild_boot.sh > $T/six_$1.log 2>&1; echo "$1 rc=$? load $(cut -d' ' -f1 /proc/loadavg)"); }
one b1 $T/basewt; one g1 $R; one g2 $R; one b2 $T/basewt; one b3 $T/basewt; one g3 $R
echo pairs done
