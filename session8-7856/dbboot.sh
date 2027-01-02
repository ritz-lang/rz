#!/bin/bash
# dbboot.sh TREE NAME CORES SECS [nogdb]: the lx machine with the kernel word vm-test alone; stops once vm-contain has a verdict.
tree=$1 out=$TMPDIR/runs/$2 cores=$3 secs=$4 mode=${5:-gdb}
K=$tree/projects/harland; O=$tree/out/ritz1/debug
[ -f $O/harland.elf ] && [ -f $O/BOOTX64.EFI ] || { echo "no image in $O"; exit 9; }
[ -f $O/../dbrd.qcow2 ] || python3 $K/tools/mkinitramfs.py --bin-dir $O/initramfs --output $O/../dbrd.qcow2 >/dev/null || exit 9
mkdir -p $out/esp/EFI/BOOT $out/esp/harland
. $K/tools/accel.sh; accel_lx svm +rdrand >/dev/null
cp $O/BOOTX64.EFI $out/esp/EFI/BOOT/ || exit 9
cp ${KELF:-$O/harland.elf} $out/esp/harland/kernel.elf || exit 9
echo "vm-test --" > $out/esp/harland/cmdline
cp /usr/share/OVMF/OVMF_VARS_4M.fd $out/vars.fd
qemu-img create -q -f qcow2 -F qcow2 -b $(realpath $O/../dbrd.qcow2) $out/s.qcow2
Q=(-name harland,debug-threads=on -audio none "${ACCEL_ARGS[@]}" -smp 6 -m 2G -display none -no-reboot -monitor none -serial file:$out/serial.log
 -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd -drive if=pflash,format=raw,file=$out/vars.fd
 -drive format=raw,file=fat:rw:$out/esp -device virtio-blk-pci,drive=i -drive file=$out/s.qcow2,format=qcow2,if=none,id=i)
if [ $mode = gdb ]; then
 taskset -c $cores gdb -nx -batch -ex 'set debuginfod enabled off' -ex 'set pagination off' -ex 'handle SIGUSR1 SIGUSR2 SIGPIPE nostop noprint pass' -ex run \
  -ex 'echo \n== ABORTING THREAD\n' -ex bt -ex 'info registers' -ex 'echo \n== ALL THREADS\n' -ex 'thread apply all bt 12' -ex "generate-core-file $out/core" -ex kill --args /usr/bin/qemu-system-x86_64 "${Q[@]}" > $out/gdb.log 2>&1 &
else taskset -c $cores qemu-system-x86_64 "${Q[@]}" > $out/gdb.log 2>&1 & fi
pid=$!
for ((i=0;i<secs*2;i++)); do kill -0 $pid 2>/dev/null || break
 grep -aqE 'boot-test\] (PASS|FAIL) vm-contain|KERNEL PANIC' $out/serial.log 2>/dev/null && break; sleep .5; done
if kill -0 $pid 2>/dev/null; then q=$(pgrep -P $pid -f qemu-system | head -1); [ $mode = gdb ] && [ -n "$q" ] && kill -9 $q; [ $mode = gdb ] || kill $pid; fi
wait $pid 2>/dev/null
v=OTHER; grep -aq 'PASS vm-contain' $out/serial.log && v=PASS; grep -aq 'bql_lock_impl: assertion' $out/gdb.log && v=ABORT
echo "$v $2 $((i/2))s | $(tail -n1 $out/serial.log | tr -d '\r' | cut -c1-120)"
rm -f $out/vars.fd $out/s.qcow2
