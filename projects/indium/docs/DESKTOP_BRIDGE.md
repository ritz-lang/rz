# The desktop on the LAN: `make indium-desktop NET=bridge`

By default `make indium-desktop` (and `make prism`) puts the guest's NIC on
QEMU's user network (slirp): NAT, a 10.0.2.15 address, and nothing can
connect in. `NET=bridge` instead puts the NIC on a Linux bridge on the
host, so the desktop is one more machine on the home network. It takes
its own address from the home router's DHCP and runs sshd, which accepts
key logins from any machine on the LAN.

```
make -C projects/indium indium-desktop NET=bridge            # bridge br0
make -C projects/indium indium-desktop NET=bridge BRIDGE=lan0
ssh harland@<the desktop's address>                          # from another machine
```

## What `NET=bridge` changes

- **The NIC**: `-netdev bridge,id=net0,br=$(BRIDGE)`. QEMU's
  `qemu-bridge-helper` makes a tap and adds it to the bridge.
- **A fixed MAC.** Each storage disk gets its own MAC, stored next to the
  disk in `DESKTOP_STORAGE.mac` (`build/desktop-home.qcow2.mac`). It is a
  random, locally administered address (`02:…`), made once. The router
  sees the same machine on every boot, so it hands out the same lease. You
  can also pin a DHCP reservation to it. `make indium-desktop-reset-home`
  deletes the disk but leaves the MAC file.
- **sshd at boot.** The boot line gains `sshd=on`, which has svcd start it. sshd listens on port 22
  and accepts **ssh-ed25519 public keys only**. It has no password or
  keyboard-interactive login to turn off, and it refuses root.
- **An account to log in as.** The image carries an authd store at
  `/etc/authd` with the account `harland`, home `/home/harland`. The
  account's password is `harland`, the same as Prism's own login. sshd
  never uses it, and the classic Prism session runs no authd.
- **Your key.** `SSH_PUBKEY` (default `~/.ssh/id_ed25519.pub`) ships at
  `/etc/sshd/authorized_keys/harland`. On a boot where
  `/home/harland/.ssh/authorized_keys` is missing on the persistent disk,
  init copies the key there (mode 0600, in a 0700 `.ssh`). After that
  first boot the file belongs to the desktop: add or remove keys in it
  from a Prism terminal. A later boot never overwrites it.
- **The host key** is made on sshd's first start at
  `/var/lib/sshd/ssh_host_ed25519_key`. `/var` is on the storage disk, so
  the key stays the same across reboots and image rebuilds, and the other
  machine's `known_hosts` stays valid. Wiping the disk makes a new key.

The leased address is in the guest's log as `[netd] configured <address>`,
and `ip addr` in a Prism terminal prints it. DNS servers, the gateway and
the time server all come from the lease. When the lease names no NTP
server, netd asks the router.

## Before the first run: preflight

Before QEMU starts, `tools/net_bridge_check.sh` checks three things. If one
fails, it stops and says what to do:

1. The bridge exists and is up.
2. `/etc/qemu/bridge.conf` allows it (`allow br0` or `allow all`).
3. `/usr/lib/qemu/qemu-bridge-helper` is setuid root, or holds
   `cap_net_admin`.

## Setting up the host (once)

**Only a wired NIC can be bridged.** A Wi-Fi client can't put a second MAC
on the air: the access point drops frames from any MAC that did not
associate with it. So a bridge over `wlp*` does not reach the LAN. On a
Wi-Fi-only host, use the default slirp network. Or plug in Ethernet,
including a USB adapter.

Ubuntu with netplan, where the wired NIC is `enp3s0`. Doing this moves the
host's own address onto the bridge, so the host drops off the network for
a few seconds:

```yaml
# /etc/netplan/60-br0.yaml (mode 600)
network:
  version: 2
  ethernets:
    enp3s0:
      dhcp4: false
      dhcp6: false
  bridges:
    br0:
      interfaces: [enp3s0]
      dhcp4: true
      dhcp6: true
      parameters:
        stp: false
        forward-delay: 0
```

```
sudo netplan try                  # reverts by itself unless confirmed
echo 'allow br0' | sudo tee -a /etc/qemu/bridge.conf
sudo chmod u+s /usr/lib/qemu/qemu-bridge-helper
```

If NetworkManager manages the NIC instead (desktop Ubuntu's `90-NM-*`
netplan files), the equivalent is:

```
nmcli con add type bridge ifname br0 con-name br0 stp no
nmcli con add type bridge-slave ifname enp3s0 master br0
nmcli con up br0
```

## Which hosts it works on

| Host | Works? | Why |
|---|---|---|
| bangerang (Linux) | With a wired NIC on a bridge, as above | Today its only uplink is Wi-Fi (`wlp0s20f3`), which can't be bridged. It needs Ethernet (a USB adapter will do) before `NET=bridge` reaches the LAN. |
| omegalisk (WSL2) | Not as a host; works as the ssh client | WSL2's VM sits behind its own NAT. Bridging the desktop needs WSL's mirrored or bridged networking (`networkingMode=mirrored` or `bridged` in `.wslconfig`), and even then the bridge is a Hyper-V switch, not a Linux bridge QEMU can join. Run the desktop on bangerang and ssh in from omegalisk. |
| Any Linux with a wired NIC | Yes | Set it up as above. |

## How it is tested

- `test/test_desktop_bridge.py` covers the Makefile without booting
  anything: the netdev and the MAC `NET=bridge` composes, that the default
  is unchanged, the seed staging and `sshd=on`. It also runs the preflight
  against a fake host.
- `tools/test_desktop_bridge_boot.sh` boots a guest on a bridge in a
  rootless network namespace, with dnsmasq standing in for the home router.
  It checks that the guest gets a LAN lease, that
  `ssh -i key harland@<lease> uname` works, and that a password login is
  refused. A second boot on the same disk must get the same lease and the
  same host key.
