#!/usr/bin/env bash
# acceptance.sh: the v1 walkthrough on a running EC2 instance, over ssh.
#
#   acceptance.sh [--version VER] [--region REGION] [--timeout SECS] [--dry-run] IP KEY
#
# Logs in as `indium` with KEY, the private half of the key pair the instance
# was launched with, and prints one PASS, FAIL or SKIP line a step:
#
#   uname    `uname -a` names the release: VER, else the image's os-release
#   ping     the VPC gateway of the instance's own default route answers
#   ssh-out  the instance's ssh reaches github.com, whose host key is pinned,
#            and is refused there for having no key to offer: name lookup,
#            TCP, key exchange and the host's signature all worked
#   lx       a static Linux binary runs. SKIP where the CPU offers no VMX or
#            SVM, which counts as a pass; where it does, the account needs
#            the `hypervisor` grant, which first boot does not give it
#   home     a file is written to the home
#   reboot   `aws ec2 reboot-instances`, then a login on a later boot
#   home-kept  the file is there after the reboot
#   var-kept   so is /var: sshd answers with the host key it had before. A
#            login may not write /var (authd/lib/view.ritz); sshd wrote the
#            key to /var/lib/sshd at the first boot, and makes another if it
#            is gone
#
# Exit codes: 0 every step passed or was skipped; 1 a step failed; 2 usage.
#
# The instance is looked up by its public IP in us-west-2, or in --region,
# with the aws CLI's own credentials. It is rebooted, never stopped or
# terminated. EC2 waits some minutes for the guest to shut itself down before
# it resets the machine, and Indium does not hear that request, so the reboot
# takes most of the run.
# iac/run.sh --ami runs this on the instance it launched.
#
# --dry-run touches neither AWS nor the instance: each ssh and aws call is
# printed as "DRY <command>" and answered from canned output. DRY_FAIL (login,
# version, ping, ssh-out, lx, home, api, no-reboot, home-lost or var-lost)
# and DRY_BACKEND (none, svm or vmx) steer it;
# projects/ritz/tools/test_indium_ec2_acceptance.py drives them.

set -uo pipefail

REGION=us-west-2               # --region
SSH_USER=indium
DEFAULT_TIMEOUT=600
MAX_TIMEOUT=3600
LOGIN_TIMEOUT=60               # seconds the first login is retried
COMMAND_TIMEOUT=60             # seconds one command may take, within the run's
SETTLE=${SETTLE:-10}           # the storage pool commits every 5 s
POLL_INTERVAL=${POLL_INTERVAL:-10}

GITHUB_HOST_KEY='github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'
# x86-64, statically linked: write(1, LINUX_SAYS), exit(0).
LINUX_ELF=f0VMRgIBAQAAAAAAAAAAAAIAPgABAAAAeABAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAEAAOAABAEAAAAAAAAEAAAAFAAAAAAAAAAAAAAAAAEAAAAAAAAAAQAAAAAAArwAAAAAAAACvAAAAAAAAAAAQAAAAAAAAuAEAAAC/AQAAAL6XAEAAuhgAAAAPBbg8AAAAMf8PBXN0YXRpYyBMaW51eCBiaW5hcnk6IG9rCg==
LINUX_SAYS='static Linux binary: ok'

usage() {
    cat <<EOF
Usage: acceptance.sh [options] IP KEY

Walk a running Indium instance through the v1 acceptance steps over ssh, as
$SSH_USER@IP with the private key KEY. The instance is rebooted once.

Options:
  --version VER    the release \`uname -a\` must name (default: the one the
                   image's /etc/os-release names)
  --region REGION  the instance's AWS region (default $REGION)
  --timeout SECS   how long the whole run may take (1-$MAX_TIMEOUT, default $DEFAULT_TIMEOUT)
  --dry-run        print every ssh and aws call instead of making it
  -h, --help       this text
EOF
}

die_usage() { echo "acceptance.sh: $*" >&2; usage >&2; exit 2; }

DRY=0
VERSION=
TIMEOUT=$DEFAULT_TIMEOUT
ARGS=()
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1 ;;
        --version)
            [ $# -ge 2 ] && [ -n "$2" ] || die_usage "--version needs a version"
            VERSION=$2; shift ;;
        --region)
            [ $# -ge 2 ] || die_usage "--region needs a region"
            [[ $2 =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]] || die_usage "--region takes an AWS region, not '$2'"
            REGION=$2; shift ;;
        --timeout)
            [ $# -ge 2 ] || die_usage "--timeout needs seconds"
            [[ $2 =~ ^[0-9]{1,4}$ ]] && [ "$((10#$2))" -ge 1 ] && [ "$((10#$2))" -le $MAX_TIMEOUT ] \
                || die_usage "--timeout must be 1-$MAX_TIMEOUT seconds, not '$2'"
            TIMEOUT=$((10#$2)); shift ;;
        -h|--help) usage; exit 0 ;;
        -*) die_usage "unknown option '$1'" ;;
        *) ARGS+=("$1") ;;
    esac
    shift
done
[ ${#ARGS[@]} = 2 ] || die_usage "needs the instance's public IP and its private key"
IP=${ARGS[0]}
KEY=${ARGS[1]}
[[ $IP =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || die_usage "'$IP' is not an IPv4 address"
[ -f "$KEY" ] || die_usage "no private key at $KEY"

DEADLINE=$(( $(date +%s) + TIMEOUT ))
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
KNOWN_HOSTS=$WORK/known_hosts
TOKEN=indium-acceptance-$(date -u +%Y%m%dT%H%M%SZ)-$$
REBOOTED=0
OUT=
exec 3>&2                      # the DRY lines, past guest()'s capture

# --- the instance and AWS, or their dry-run stand-ins ------------------------

dry_guest() {
    echo "DRY ssh $SSH_USER@$IP $1" >&3
    local fail=${DRY_FAIL:-}
    [ "$fail" = login ] && { echo "ssh: connect to host $IP port 22: Connection refused"; return 255; }
    if [ $REBOOTED = 1 ] && [ "$fail" = var-lost ] && [ "$(cat "$KNOWN_HOSTS")" = before ]; then
        echo "Host key verification failed."
        return 255
    fi
    case $1 in
        "cat /sys/boot/entry_ns")
            if [ $REBOOTED = 1 ] && [ "$fail" != no-reboot ]; then echo 2222; else echo 1111; fi ;;
        "uname -a")
            local release=${DRY_UNAME_VERSION:-${VERSION:-1.0.0}}
            [ "$fail" = version ] && release=0.9.0
            echo "Harland ip-172-31-0-5 $release 3ceb9cc744e1 x86_64" ;;
        "cat /etc/os-release") printf 'NAME="Indium"\nVERSION="1.0.0"\nVERSION_ID="1.0.0"\n' ;;
        "ip route") echo "default via 172.31.0.1 dev eth0" ;;
        "ping -c 1 "*)
            [ "$fail" = ping ] && { echo "no reply for icmp_seq=1"; return 1; }
            echo "9 bytes from ${1##* }: icmp_seq=1 time=0.1 ms" ;;
        "ssh "*)
            [ "$fail" = ssh-out ] && { echo "ssh: connect to host github.com port 22: Connection refused"; return 255; }
            echo "git@github.com: Permission denied (publickey)."
            return 255 ;;
        "cat /sys/vm/backend") echo "${DRY_BACKEND:-none}" ;;
        "lx "*)
            [ "$fail" = lx ] && { echo "lx: this login may not make virtual machines"; return 125; }
            echo "$LINUX_SAYS" ;;
        *"echo $TOKEN > "*) [ "$fail" != home ] ;;
        "cat acceptance/kept")
            [ "$fail" = home-lost ] && { echo "cat: acceptance/kept: No such file or directory"; return 1; }
            echo "$TOKEN" ;;
    esac
}

# within COMMAND...: run it for at most COMMAND_TIMEOUT, or what is left of
# the run when that is less.
within() {
    local left=$(( DEADLINE - $(date +%s) ))
    [ $left -ge 1 ] || left=1
    [ $left -le $COMMAND_TIMEOUT ] || left=$COMMAND_TIMEOUT
    timeout "$left" "$@"
}

# guest LINE: run LINE in rzsh on the instance, its stdin this function's.
# OUT is what it and ssh printed; returns its status, 255 for no login.
guest() {
    if [ $DRY = 1 ]; then
        OUT=$(dry_guest "$1" 2>&1)
        return
    fi
    OUT=$(within ssh -F /dev/null -i "$KEY" -o IdentitiesOnly=yes \
        -o BatchMode=yes -o ConnectTimeout=10 -o LogLevel=ERROR \
        -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN_HOSTS" \
        "$SSH_USER@$IP" "$1" 2>&1)
}

aws_() {
    if [ $DRY = 1 ]; then
        echo "DRY aws --region $REGION $*" >&3
        [ "${DRY_FAIL:-}" = api ] && { echo "An error occurred (UnauthorizedOperation)"; return 254; }
        case "$*" in "ec2 describe-instances"*) echo i-0123456789abcdef0 ;; esac
        return 0
    fi
    within aws --region "$REGION" "$@"
}

# --- the steps ---------------------------------------------------------------

PASSED=0
FAILED=0
SKIPPED=0
pass() { echo "PASS $1: $2"; PASSED=$((PASSED + 1)); }
fail() { echo "FAIL $1: $2"; FAILED=$((FAILED + 1)); }
skip() { echo "SKIP $1: $2"; SKIPPED=$((SKIPPED + 1)); }

# What the last command printed, on one line.
said() { printf '%s' "${OUT:-(nothing)}" | tr -s '\r\n' ' ' | tail -c 300; }

finish() {
    local verdict=PASS
    [ $FAILED = 0 ] || verdict=FAIL
    echo "acceptance: $verdict ($PASSED passed, $SKIPPED skipped, $FAILED failed)"
    [ $FAILED = 0 ]
    exit
}

# Whether END or the run's deadline has passed.
expired() {
    local now
    now=$(date +%s)
    [ "$now" -ge "$1" ] || [ "$now" -ge "$DEADLINE" ]
}

BOOT=                          # this boot's /sys/boot/entry_ns
log_in() {
    local end=$(( $(date +%s) + LOGIN_TIMEOUT ))
    until guest "cat /sys/boot/entry_ns" </dev/null && [[ $OUT =~ ^[0-9]+$ ]]; do
        if expired "$end"; then
            fail login "no answer from $SSH_USER@$IP: $(said)"
            finish
        fi
        sleep "$POLL_INTERVAL"
    done
    BOOT=$OUT
    [ $DRY = 0 ] || echo before > "$KNOWN_HOSTS"
}

check_uname() {
    local want=$VERSION
    if [ -z "$want" ]; then
        guest "cat /etc/os-release" </dev/null || { fail uname "/etc/os-release: $(said)"; return; }
        want=$(sed -n 's/^VERSION="\{0,1\}\([^" ]*\).*/\1/p' <<<"$OUT")
        [ -n "$want" ] || { fail uname "/etc/os-release names no VERSION: $(said)"; return; }
    fi
    if guest "uname -a" </dev/null && [[ " $OUT " == *" $want "* ]]; then
        pass uname "$OUT"
    else
        fail uname "not version $want: $(said)"
    fi
}

check_ping() {
    local gateway
    guest "ip route" </dev/null || { fail ping "ip route: $(said)"; return; }
    gateway=$(sed -n 's/^default via \([0-9]\{1,3\}\(\.[0-9]\{1,3\}\)\{3\}\) .*/\1/p' <<<"$OUT" | head -n 1)
    [ -n "$gateway" ] || { fail ping "no IPv4 default route: $(said)"; return; }
    if guest "ping -c 1 $gateway" </dev/null; then
        pass ping "the gateway $gateway answers"
    else
        fail ping "the gateway $gateway: $(said)"
    fi
}

check_ssh_out() {
    guest "mkdir -p acceptance && echo '$GITHUB_HOST_KEY' > acceptance/known_hosts" </dev/null \
        || { fail ssh-out "writing known_hosts: $(said)"; return; }
    # Only a server whose host key matched is asked to log us in.
    guest "ssh -n -T -F none -o StrictHostKeyChecking=yes -o UserKnownHostsFile=acceptance/known_hosts git@github.com" </dev/null
    if [[ $OUT == *"Permission denied (publickey"* ]]; then
        pass ssh-out "github.com proved its host key and asked for ours"
    else
        fail ssh-out "$(said)"
    fi
}

check_lx() {
    guest "cat /sys/vm/backend" </dev/null || { fail lx "/sys/vm/backend: $(said)"; return; }
    case $OUT in
        none) skip lx "no VMX/SVM"; return ;;
        svm|vmx) ;;
        *) fail lx "/sys/vm/backend says neither svm, vmx nor none: $(said)"; return ;;
    esac
    local backend=$OUT
    base64 -d <<<"$LINUX_ELF" > "$WORK/linux-hello"
    guest "mkdir -p acceptance && cat > acceptance/linux-hello" < "$WORK/linux-hello" \
        || { fail lx "sending the binary: $(said)"; return; }
    if guest "lx ./acceptance/linux-hello" </dev/null && [[ $OUT == *"$LINUX_SAYS"* ]]; then
        pass lx "a static Linux binary runs on $backend"
    else
        fail lx "$(said)"
    fi
}

write_home() {
    if guest "mkdir -p acceptance && echo $TOKEN > acceptance/kept" </dev/null; then
        pass home "wrote $TOKEN to acceptance/kept"
    else
        fail home "$(said)"
    fi
}

# Reboot the instance and log in on its next boot. Until EC2 resets it the
# old boot still answers, so only a new entry_ns counts.
VAR_KEPT=1
reboot() {
    local id start
    id=$(aws_ ec2 describe-instances \
        --filters "Name=ip-address,Values=$IP" "Name=instance-state-name,Values=running" \
        --query 'Reservations[].Instances[].InstanceId' --output text 2>&1)
    [[ $id =~ ^i-[0-9a-f]+$ ]] || { fail reboot "no one running instance at $IP: $id"; return 1; }
    [ $DRY = 1 ] || sleep "$SETTLE"
    OUT=$(aws_ ec2 reboot-instances --instance-ids "$id" 2>&1) \
        || { fail reboot "reboot-instances $id: $(said)"; return 1; }
    REBOOTED=1
    start=$(date +%s)
    while :; do
        if guest "cat /sys/boot/entry_ns" </dev/null; then
            [[ $OUT =~ ^[0-9]+$ ]] && [ "$OUT" != "$BOOT" ] && break
        elif [[ $OUT == *"Host key verification failed"* ]]; then
            VAR_KEPT=0
            : > "$KNOWN_HOSTS"
            continue
        fi
        if expired "$DEADLINE"; then
            fail reboot "$id: no login on a new boot after $(( $(date +%s) - start ))s: $(said)"
            return 1
        fi
        sleep "$POLL_INTERVAL"
    done
    pass reboot "$id answers on a new boot after $(( $(date +%s) - start ))s"
}

check_kept() {
    if guest "cat acceptance/kept" </dev/null && [ "$OUT" = "$TOKEN" ]; then
        pass home-kept "acceptance/kept still says $TOKEN"
    else
        fail home-kept "$(said)"
    fi
    if [ $VAR_KEPT = 1 ]; then
        pass var-kept "sshd has the host key it kept in /var/lib/sshd"
    else
        fail var-kept "sshd made a new host key: /var/lib/sshd was lost"
    fi
}

log_in
check_uname
check_ping
check_ssh_out
check_lx
write_home
if reboot; then
    check_kept
else
    fail home-kept "no new boot to look on"
    fail var-kept "no new boot to look on"
fi
finish
