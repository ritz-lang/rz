# six.sh NAME COMMIT: OS build of COMMIT in the spare worktree, then the six-job load
T=/home/aaron/.cache/adele-tmp/ritz-task-7455; cd $T/basewt && git checkout -q --detach $2 && bash projects/indium/tools/build_os.sh ritz1 > $T/build_$1.log 2>&1 || { echo "build failed" > $T/$1.done; exit 1; }
TMPDIR=/dev/shm/r7455 LOAD=projects/harland/tools/load_jobs/six.txt SMP=16 GUEST_MEM=12G REQUIRE_KVM=1 SKIP_BUILD=1 timeout 500 bash projects/harland/tools/test_selfbuild_boot.sh > $T/six_$1.log 2>&1; echo "six $? load $(cut -d' ' -f1 /proc/loadavg)" > $T/$1.done
