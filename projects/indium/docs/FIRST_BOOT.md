# First boot: the account, the encrypted disk, the machine's name

An Indium image ships no account and no key. The first boot makes them, once:
`/bin/indium-setup`, which init runs before sshd and before any session.

| Machine | What it does | Who answers |
|---|---|---|
| a PC or QEMU, with a blank data disk | encrypts the disk, names the machine, makes the first account | a person, or an answer file |
| the same, with a plain data disk and no account | names the machine, makes the first account | the same |
| a serial console (`setup=account`, `indium-run --serial`) | formats a blank disk plain, names the machine, makes the first account | the same, on the serial console |
| EC2 (`setup=ec2`) | names the machine, makes `indium` with the launch key and the user data's keys | the instance's metadata |

A machine with an account is never asked again, and a machine with no data
disk is not set up at all: nothing it was told would outlive the power. EC2
is the exception, since its metadata is there at every start.

## When it runs

The release's command line has the kernel word `first-boot`. With it the
kernel does not format a blank data disk; it holds it, and
`/sys/storage/state` reads `setup`. On a plain data disk with no account,
`first-boot` or the init word `setup=account` asks for the account alone.
`setup=account` is for a machine with no screen, which can't show the unlock
prompt: `indium-run --serial` boots `-- mode=login sshd=on setup=account`, so
the kernel formats a blank disk as a plain pool and setup makes the account on
it. init runs the setup in the modes someone
logs in to (`shell`, `login`, `prism`, `prism-v2`, `services`, `unlock`),
never in a test run. `src/setup_plan.ritz` has the whole decision.

The steps, in order:

1. The questions, or the answer file.
2. Write the disk's headers under the passphrase, and mount it. The kernel
   marks the disk first (harland `docs/FULL_DISK_ENCRYPTION.md`, "First-boot
   setup").
3. Write the name to `/var/etc/hostname`, which stands in for
   `/etc/hostname`: the image's `/etc` is read-only.
4. Make `/home/<user>`.
5. Save the account, an administrator who may also make virtual machines
   ("What the first account may do").
6. Show the recovery codes, and wait until the person types `saved`.
7. Take the mark off the disk.

The boot then goes on to its session. A login makes the home a dataset of its
own under the account's key.

**If the power goes** before step 7, the disk still has its mark. The next
boot holds it again, whatever its command line says, and the setup starts
over from a blank disk: a new key, new codes, no half-made account. An answer
file is not there a second time, so that boot asks.

**If a step fails** on a disk held for setup, the console names the step and
the machine powers off. On a disk that is already in use, the boot goes on
without an account, as it did before.

## What the first account may do

| Account | Grants |
|---|---|
| the first, with a password | POWER, CLOCK, packet capture, and HYPERVISOR, which `linux` and `lx` need |
| `indium` on EC2, with the launch key | the same without HYPERVISOR |
| any added later | what `adduser` is told; `--admin` does not include HYPERVISOR |

**HYPERVISOR reaches ssh too.** An account's grants are the same in every
session. Setup writes no ssh key for the first account, but once its user adds
one to `~/.ssh/authorized_keys`, whoever holds that key can make virtual
machines. `grant --hypervisor USER` gives it to another account
(harland [`USERS.md`](../../harland/docs/USERS.md)).

## The questions

They show on the screen and on the serial console. Whichever is typed on
first is where the person sits, and what they type, as well as the recovery
codes, appears only there.

| Question | Rule |
|---|---|
| Name this machine | a host name: letters, digits, `-` and `.` |
| Your user name | what authd takes for a name; not `root`, which sshd refuses |
| Your password, twice | not empty, characters a keyboard has |
| Disk passphrase, twice | at least 8 characters |

Two recovery codes follow, each shown this once: the disk's opens the disk
when the passphrase is lost, the account's resets its password.

## The answer file

`\harland\setup` on the boot volume, up to 4096 bytes, answers for a person.
CI uses it, and so can anyone who writes an image to a stick:

```
# one `key = value` a line
hostname   = lab1
user       = ada
password   = ...
passphrase = ...
recovery   = console
```

`recovery = console` prints the two recovery codes on the serial console.
Without it none are made for the disk, and the account's is dropped unseen:
nobody is there to save them. A file with a mistake is named on the console
(the line and the rule, never the value) and the questions are asked instead.

**The file holds both secrets in the clear.** The loader reads it, overwrites
it with zeros, flushes, and deletes it before the kernel starts, whether or
not the setup then succeeds. The kernel keeps one copy, at no path under
`/sys/boot`, gives it out once and wipes it. What that cannot promise:

- A read-only boot volume keeps the file. The kernel logs that it could not
  be erased. Change both secrets, or erase the file by hand.
- Flash remembers. A stick or SSD may keep the old blocks where only a lab
  reads them, and any copy made of the image before its first boot has the
  file. Use a passphrase you would hand to whoever holds those.

## EC2

The EC2 disk's line is `-- mode=login sshd=on setup=ec2`: a login prompt on
the serial console, sshd, and the setup below. With no account on the machine, setup asks the instance metadata service, IMDSv2 only:

1. `PUT /latest/api/token`, then with that token
2. `GET /latest/meta-data/public-keys/0/openssh-key`
3. `GET /latest/meta-data/local-hostname`
4. `GET /latest/user-data`

The account is `indium`, an administrator without HYPERVISOR, so `linux` and
`lx` refuse. Nobody has its password: it is random and forgotten.
So it cannot log in on the serial console until it is given a password ("A
password for the console"): ssh is the one way in.
The launch key goes into `/home/indium/.ssh/authorized_keys` and must be
`ssh-ed25519`, the one kind sshd takes; any other is refused by name, since a
key that can't log in is a machine nobody can reach. Its fingerprint goes on
`/var/lib/sshd/elevate_keys`, so it can also approve a `sudo` over ssh
([`ELEVATION.md`](../../prism/docs/ELEVATION.md), "Over ssh"): with no
password, only a key on that list can. The metadata service is asked for
about ten tries while the network comes up.

If it fails, for one because the instance has neither a key pair nor a key in
its user data, the console says why, the boot goes on without an account, and
the next boot tries again.

### More keys, in the user data

User data adds login keys at launch, and is enough by itself: an instance with
a key there needs no key pair. It is the answer file's form, one `key = value`
a line, with two keys of its own, each as often as needed:

```
# up to 16384 bytes, EC2's own limit
login-key   = ssh-ed25519 AAAA... ada@laptop
elevate-key = ssh-ed25519 AAAA... ada@yubikey
```

| Key | What its public key may do |
|---|---|
| `login-key` | log in as `indium` |
| `elevate-key` | log in as `indium`, and elevate |

The launch key may elevate without being named here, and naming it changes
nothing. No user data changes nothing either.

**Public keys only.** Every process on the instance that can reach the
metadata address can read user data for the instance's whole life, and so can
anyone whose AWS permissions let them describe the instance. A `password` or
`passphrase` line is refused.

**All of it or none.** One mistake (a secret, a key setup does not know, a
public key that is not `ssh-ed25519`, the same key twice) and none of the user
data is used. The console names the line and the rule, never the value, and
setup goes on with the launch key alone. Indium does not run cloud-init: user
data that starts `#cloud-config` or `#!` is refused the same way, by name.

**Read once**, by the setup that makes the account. User data can be replaced
while an instance is stopped, so a machine with an account never reads it
again: otherwise that AWS permission would be enough to add a key that
elevates. An instance with no data volume has no account to find at its next
start, so it is set up again, from whatever the user data says then. Give a
machine whose keys matter a data volume.

### A password for the console

If ssh stops working, the way back in is the EC2 serial console, and that
asks for a password. Set one while ssh works, with a key that may elevate in
your agent:

```
$ ssh -A -t indium@<address>
$ sudo --password -- first-password
waiting for approval…
the first password of indium
password:
once more
password:
password set
recovery code: ...
```

You type it, and it is stored only as a hash and as the key that seals the
account's own. Never put it in user data: a `password` line there is refused.
The recovery code is shown this once.

It can be done once, for the account you are logged in to. After that
`sudo --password` is refused `password-known`. On the console the password
logs in, and elevates (`sudo --service NAME`). `/home/indium` stays a plain
directory, so your keys still log in after a reboot with nobody on the
console.

**To recover an instance whose ssh keys are lost:** connect to its serial
console (EC2's "EC2 serial console", which the AWS account must allow), log in
as `indium` with the password, and add a new public key to
`~/.ssh/authorized_keys`. That key logs in; it does not elevate over ssh until
its fingerprint is on `/var/lib/sshd/elevate_keys`, but the console still does.

### The data volume

Indium does not encrypt the data volume itself: there is nobody to type a
passphrase. EBS does. Our AMI maps its data volume with encryption on
(`tools/ec2_ami.py`, `block_device_mappings`), so a launch that leaves the
mapping alone has it. **If you map a data volume of your own, turn EBS
encryption on for it**: the homes on it, `indium`'s among them, are plain
directories.

**When the kernel formats it.** A disk that reads as zeros where a pool's
headers go is blank and is formatted, on EC2 as anywhere. A new encrypted
volume may not read as zeros, so the AMI's command line alone has the word
`ebs-data-format`. With it the kernel also formats a disk when all of these
hold:

- it is an EBS volume, by the vendor and model its NVMe controller gives;
- the controller names it as attached at `sdb`, the AMI's data mapping;
- it holds none of: a GPT or MBR partition table, ext, XFS, btrfs, LUKS, swap,
  LVM, Linux RAID, or a volume this system encrypted.

A disk that holds one of those is left alone, and the console names it:
`kfs: block device 1 holds a LUKS volume; not using it`. So is a pool or an
image of ours that is damaged, and a disk that can't be read. A sound pool is
opened, never formatted.

**What it cannot tell.** A disk encrypted with no header (plain dm-crypt, or
LUKS with its header kept elsewhere) is noise, and so is an unwritten
encrypted volume. **If you attach such a disk at `sdb` of our AMI, it is
formatted and its data is lost.** So is a disk in a format not listed above.
Attach it under another name; no other name is ever formatted this way.

The marks of an MBR and of ext are two bytes each, so about one new volume of
noise in 32768 is taken for one of them and refused. The console says so, and
the instance runs without saved state: replace the volume.

What else the metadata service tells an instance, and the design for hearing
that EC2 is about to take it away: [`EC2_METADATA.md`](EC2_METADATA.md).

Reaching an instance through AWS Session Manager, with no inbound port, is
designed but not built: [SESSION_MANAGER.md](SESSION_MANAGER.md). Its section
2 has a route that needs no code of ours.

## Secrets

Passwords and passphrases live in buffers zeroed on drop. They are in no
argument, environment or file, and on no log: a refusal names the rule, never
the answer. The program holds DISPLAY, INPUT, BLOCK, NAMESPACE and NETWORK while it
runs, copies init revokes when it exits.

## Testing it

```bash
./rz test indium                             # answers, plan, form, metadata, user data
make -C projects/indium setup-boot-test      # the boots
```

`tools/test_setup_boot.sh` boots a blank disk from an answer file and again
with its passphrase and three wrong ones; a blank disk answered at the
keyboard, killed before the codes are saved, and answered again on the serial
console; and plain disks behind an IMDSv2 fixture, logged in to over ssh
with the launch key, with keys from user data, and with those alone, and a
`sudo` asked for with each key. On one of them the launch key gives the account
its console password, which logs in and elevates on the serial console, and
after a reboot the key still logs in to a plain home
(`tools/console_password_session.py`).

`tools/test_acceptance_boot.sh` starts with setup too: it walks a release disk
as its owner would, from the answer file to a second reboot, and is CI's
`indium-acceptance`.
