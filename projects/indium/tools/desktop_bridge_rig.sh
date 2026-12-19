#!/bin/bash
# The inside of test_desktop_bridge_boot.sh, run as root of a rootless runc
# container's user and network namespaces: a LAN the size of a home one. A
# bridge br0 holds the host's end at 192.168.77.1/24 and a tap for the guest;
# dnsmasq on it plays the home router, leasing from 192.168.77.50-99 with
# itself as router and DNS server. The guest boots twice on one storage disk:
# the first is cut off as soon as sshd listens, and on the second this side
# ssh-es in by the leased address.
#
#   desktop_bridge_rig.sh WORK TIMEOUT
#
# WORK holds qemu.argv (the machine, one word per line, its NIC on net0 with
# no netdev), mac (the NIC's address), id_ed25519 (the authorized key) and
# wrong_ed25519 (a key nobody authorized). Each boot N writes serial-N.log and
# qemu-N.log, the ssh checks their output; rig.out gets one `ok:` or `FAIL:`
# line per check. Exit: 0 when every check passed.

set -u
WORK="$1"
TIMEOUT="$2"
BRIDGE=br0
TAP=rzlan0
HOST_IP=192.168.77.1
ACCOUNT=harland
OUT="$WORK/rig.out"
: >"$OUT"
ok() { echo "ok: $*" >>"$OUT"; }
fail() { echo "FAIL: $*" >>"$OUT"; RC=1; }
RC=0

ip link set lo up
ip link add "$BRIDGE" type bridge || { fail "no bridge"; exit 1; }
ip tuntap add dev "$TAP" mode tap || { fail "no tap"; exit 1; }
ip link set "$TAP" master "$BRIDGE"
ip addr add "$HOST_IP/24" dev "$BRIDGE"
ip link set "$TAP" up
ip link set "$BRIDGE" up

LEASES="$WORK/dnsmasq.leases"
: >"$LEASES"
dnsmasq --no-daemon --conf-file=/dev/null --port=0 --user=root \
    --interface="$BRIDGE" --bind-interfaces \
    --dhcp-range=192.168.77.50,192.168.77.99,1h \
    --dhcp-option=3,"$HOST_IP" --dhcp-option=6,"$HOST_IP" \
    --dhcp-leasefile="$LEASES" --pid-file= --log-dhcp \
    >"$WORK/dnsmasq.log" 2>&1 &
DNSMASQ=$!

mapfile -t MACHINE <"$WORK/qemu.argv"
MAC=$(cat "$WORK/mac")
SSH=(ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=30
     -o LogLevel=ERROR -o UserKnownHostsFile="$WORK/known_hosts")

QEMU=""
stop_qemu() {
    [ -n "$QEMU" ] || return
    kill "$QEMU" 2>/dev/null
    wait "$QEMU" 2>/dev/null
    QEMU=""
}
trap 'stop_qemu; kill "$DNSMASQ" 2>/dev/null' EXIT

# The address dnsmasq leased MAC, or nothing yet.
leased_ip() { awk -v mac="$MAC" '$2 == mac { print $3 }' "$LEASES"; }

# boot N: start the guest, wait for its lease and for sshd. Sets BOOT_IP to
# the leased address; returns 1 when either does not come within TIMEOUT.
# Not run in a subshell: QEMU's pid must reach stop_qemu.
BOOT_IP=""
boot() {
    local n=$1 log="$WORK/serial-$1.log" ip=""
    : >"$log"
    "${MACHINE[@]}" -netdev "tap,id=net0,ifname=$TAP,script=no,downscript=no" \
        -global "virtio-net-pci.mac=$MAC" \
        -display none -monitor none -no-reboot -serial "file:$log" \
        </dev/null >"$WORK/qemu-$n.log" 2>&1 &
    QEMU=$!
    for _ in $(seq 1 "$TIMEOUT"); do
        ip=$(leased_ip)
        if [ -n "$ip" ] && grep -aqF "sshd: listening on port 22" "$log"; then
            BOOT_IP=$ip
            return 0
        fi
        kill -0 "$QEMU" 2>/dev/null || break
        sleep 1
    done
    return 1
}

# The host key fingerprint sshd logged on boot N's console (after the shell's
# prompt, when they share a line).
fingerprint() { sed -n 's/^.*sshd: host key \([0-9]* SHA256:[^ ]*\).*/\1/p' "$WORK/serial-$1.log" | head -n 1; }

# --- First boot: a blank pool. init seeds the key, sshd makes its host
# key, and the power goes as soon as sshd listens: nothing but their own
# syncs puts either on the disk. ---
if ! boot 1; then
    fail "boot 1: no lease from dnsmasq and sshd listening within ${TIMEOUT}s (lease: '$(leased_ip)')"
    exit 1
fi
IP1=$BOOT_IP
ok "boot 1: dnsmasq leased $IP1 to $MAC"
case "$IP1" in
    192.168.77.*) ok "the lease is on the LAN, not slirp's 10.0.2.0/24" ;;
    *) fail "the lease $IP1 is not on 192.168.77.0/24" ;;
esac
if grep -aqF "[init] seeded authorized_keys for 1 account(s)" "$WORK/serial-1.log"; then
    ok "boot 1: init seeded harland's authorized_keys"
else
    fail "boot 1: init did not seed authorized_keys"
fi
KEY1=$(fingerprint 1)
if grep -aqF "sshd: made a host key" "$WORK/serial-1.log" && [ -n "$KEY1" ]; then
    ok "boot 1: sshd made its host key ($KEY1)"
else
    fail "boot 1: sshd made no host key"
fi
stop_qemu

# --- Second boot: the same disk and MAC. ---
if ! boot 2; then
    fail "boot 2: no lease and sshd within ${TIMEOUT}s"
    exit 1
fi
IP=$BOOT_IP
if [ "$IP" = "$IP1" ]; then
    ok "boot 2 leased the same address, $IP"
else
    fail "boot 2 leased $IP, not $IP1"
fi
if grep -aqF "[init] seeded authorized_keys" "$WORK/serial-2.log"; then
    fail "boot 2 seeded again: the first boot's keys did not reach the disk"
else
    ok "boot 2 found the seeded authorized_keys on the disk"
fi
KEY2=$(fingerprint 2)
if [ -n "$KEY2" ] && [ "$KEY2" = "$KEY1" ] && ! grep -aqF "sshd: made a host key" "$WORK/serial-2.log"; then
    ok "boot 2 presents the first boot's host key"
else
    fail "boot 2's host key is '$KEY2', not boot 1's '$KEY1'"
fi

timeout 120 "${SSH[@]}" -o StrictHostKeyChecking=accept-new -i "$WORK/id_ed25519" \
    "$ACCOUNT@$IP" uname >"$WORK/uname.out" 2>"$WORK/uname.err"
got=$?
if [ "$got" -eq 0 ] && [ -s "$WORK/uname.out" ]; then
    ok "ssh -i key $ACCOUNT@$IP uname: $(tr -d '\r' <"$WORK/uname.out" | head -n 1)"
else
    fail "ssh -i key $ACCOUNT@$IP uname exited $got: $(tail -n 1 "$WORK/uname.err")"
fi

timeout 120 "${SSH[@]}" -o StrictHostKeyChecking=yes -i "$WORK/id_ed25519" "$ACCOUNT@$IP" ip addr \
    >"$WORK/ipaddr.out" 2>"$WORK/ipaddr.err"
if grep -qF "$IP" "$WORK/ipaddr.out"; then
    ok "ip addr on the guest shows $IP"
else
    fail "ip addr on the guest does not show $IP"
fi

# A password is never asked for: sshd offers publickey alone. No key and
# password methods preferred, so a server that offered `password` would be
# named in the refusal.
timeout 60 ssh -F /dev/null -o BatchMode=no -o PubkeyAuthentication=no \
    -o PreferredAuthentications=password,keyboard-interactive \
    -o NumberOfPasswordPrompts=1 -o ConnectTimeout=30 \
    -o UserKnownHostsFile="$WORK/known_hosts" -o StrictHostKeyChecking=yes \
    "$ACCOUNT@$IP" true </dev/null >"$WORK/password.out" 2>"$WORK/password.err"
got=$?
if [ "$got" -eq 255 ] && grep -qF "Permission denied (publickey)" "$WORK/password.err"; then
    ok "a password login is refused: only publickey is offered"
else
    fail "a password login exited $got: $(tr -d '\r' <"$WORK/password.err" | tail -n 1)"
fi

timeout 60 "${SSH[@]}" -o StrictHostKeyChecking=yes -i "$WORK/wrong_ed25519" \
    "$ACCOUNT@$IP" true >"$WORK/wrong.out" 2>"$WORK/wrong.err"
got=$?
if [ "$got" -eq 255 ]; then
    ok "a key not in authorized_keys is refused"
else
    fail "a wrong key exited $got, not 255"
fi

stop_qemu
exit "$RC"
