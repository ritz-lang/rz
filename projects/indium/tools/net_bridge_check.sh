#!/usr/bin/env bash
# net_bridge_check.sh BRIDGE: refuse, before QEMU starts, a host that
# `make indium-desktop NET=bridge` cannot run on, and say what to do.
#
#   * BRIDGE exists, is a bridge, and is up;
#   * /etc/qemu/bridge.conf allows it (`allow BRIDGE` or `allow all`);
#   * qemu-bridge-helper is setuid root or holds cap_net_admin.
#
# SYS_CLASS_NET, BRIDGE_CONF and BRIDGE_HELPER override the three paths
# (test/test_desktop_bridge.py runs it on a fake host).
set -uo pipefail
br=${1:?usage: net_bridge_check.sh BRIDGE}
net=${SYS_CLASS_NET:-/sys/class/net}
conf=${BRIDGE_CONF:-/etc/qemu/bridge.conf}
helper=${BRIDGE_HELPER:-/usr/lib/qemu/qemu-bridge-helper}
doc=projects/indium/docs/DESKTOP_BRIDGE.md
fail=0

say() { echo "net_bridge_check: $*" >&2; fail=1; }

if [[ ! -d $net/$br/bridge ]]; then
    say "no bridge $br on this host. Bridge the wired NIC (Wi-Fi cannot be"
    say "  bridged) as $doc says, or name yours with BRIDGE=<name>."
elif [[ $(cat "$net/$br/operstate" 2>/dev/null) == down ]]; then
    say "$br is down: \`sudo ip link set $br up\`, and check its NIC's cable."
fi

if ! grep -qsE "^[[:space:]]*allow[[:space:]]+($br|all)[[:space:]]*$" "$conf"; then
    say "$conf does not allow $br, so qemu-bridge-helper will refuse it:"
    say "  echo 'allow $br' | sudo tee -a $conf"
fi

has_cap() {
    command -v getcap >/dev/null && getcap "$helper" 2>/dev/null | grep -q cap_net_admin
}
if [[ ! -u $helper ]] && ! has_cap; then
    say "$helper is not setuid root and lacks cap_net_admin, so it cannot add"
    say "  QEMU's tap to $br: \`sudo chmod u+s $helper\`."
fi

if ((fail)); then
    echo "net_bridge_check: see $doc; or boot on slirp without NET=bridge." >&2
fi
exit $fail
