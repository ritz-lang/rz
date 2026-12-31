#!/bin/bash
rm -rf $2; mkdir -p $2; cd $1
SKIP_BUILD=1 OS_PROFILE=release STAGES="install,net" KEEP_WORK=$2 bash projects/harland/tools/test_lx_linux_boot.sh vmx > $2/run.log 2>&1; echo "net rc $?" >> $2/run.log
