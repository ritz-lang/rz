#!/bin/sh
# step.sh HALF PATTERN : run inside linux
set -u
W=$HOME/ltpbench; H=http://10.0.2.2:17565
mkdir -p $W/tmp; chmod 1777 $W/tmp; cd $W
t0=$(date +%s)
apk add --no-progress acl-dev autoconf automake curl e2fsprogs-extra gcc keyutils-dev libaio-dev libcap-dev libtirpc-dev linux-headers make musl-dev numactl-dev openssl-dev pkgconfig python3 xz | tail -3
echo "STEP apk $(($(date +%s)-t0)) s"
curl -fsS $H/opt.tar.gz | tar xz || { echo "STEP unpack failed"; exit 1; }
curl -fsS -o ltpbench.sh $H/ltpbench.sh
echo "STEP unpack $(($(date +%s)-t0)) s, $(find opt | wc -l) files"
sh ltpbench.sh run $W 4 "$2" </dev/null 2>&1 | cat
curl -fsS -T results.json $H/results-$1.json && echo "STEP uploaded"
echo "STEP done $(($(date +%s)-t0)) s"
