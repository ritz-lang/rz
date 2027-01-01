#!/bin/bash
# guest tree for the bench, and the instrumented release image. Needs the go for bangerang.
set -eu
T=$HOME/tmp/rz-room-7559; cd $T/prof; export TMPDIR=$T
D=$T/tf/proj/.terraform/providers/registry.terraform.io/hashicorp/aws/6.75.0/linux_amd64
mkdir -p bench; split -b 64M -d $D/terraform-provider-aws_v6.75.0_x5 bench/provider.; split -b 64M -d $T/tf/bin/terraform bench/terraform.
cp $D/LICENSE.txt bench/license; cp $T/tf/proj/.terraform.lock.hcl bench/lock; cp $T/tf/proj/main.tf bench/main.tf; cp run bench/run
printf 'provider_installation {\n  filesystem_mirror { path = "/home/harland/bench/mirror" }\n}\n' > bench/tfrc
ls bench | tr '\n' ' '; cat bench/main.tf
cd src; PROFILE=release nice -n 19 bash projects/indium/tools/build_os.sh ritz1 > ../build.log 2>&1; echo "os rc=$?"
nice -n 19 ./rz build authd > ../authd.log 2>&1; echo "authd rc=$?"
