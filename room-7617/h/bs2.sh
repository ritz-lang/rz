#!/bin/bash
# bs.sh TREE OUT PROFILE BACKEND: my suites dir on TREE's image, with my c6test.
T=$1; mkdir -p $2
sed -e "s|^SCRIPT_DIR=.*|SCRIPT_DIR=$T/projects/harland/tools|" -e 's|--shard "$SHARD" |--shard "$SHARD" --manifests '$TMPDIR/suites2' |' \
 $T/projects/harland/tools/boot_suite.sh | sed -e 's|^os_out_build$|:|' -e "s|^suite_machine_args|LX_GUEST_DIR=/home/aaron/dev/ritz-lang/rz-task-7617/projects/lx/guest; suite_machine_args|" > $2/bs.sh
cd $T; OS_PROFILE=$3 LX_BACKEND=$4 KEEP_WORK=$2 bash $2/bs.sh lx > $2/run.log 2>&1; echo "rc $?" >> $2/run.log
