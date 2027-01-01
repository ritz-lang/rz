#!/bin/bash
cd ~/tmp/rz-room-7559/prof; L=$1
bash linux.sh $L-a 2 > linux_$L.txt; bash boot.sh $L; bash linux.sh $L-b 2 >> linux_$L.txt; echo "pair done"
