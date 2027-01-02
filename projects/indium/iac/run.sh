#!/usr/bin/env bash
# run.sh: one guarded harland boot on a Nitro EC2 instance.
#
#   account          aws sts get-caller-identity must say 412381736149, or
#                    the account --account names, or stop
#   build            make -C projects/indium ec2-disk (rootless)
#   snapshot         tools/ebs_snapshot.py: the image -> an EBS snapshot, no builder
#   init / apply     terraform in iac/boot-run (LOCAL state): AMI, SG, one
#                    t3.micro, and one peer t3.micro in the same subnet
#                    that pings it
#   poll             aws ec2 get-console-output --latest until the console's login
#                    prompt, a KERNEL PANIC, or the timeout
#   save-log         projects/indium/boot-logs/<date>-<sha>.txt
#   terminate        aws ec2 terminate-instances (both instances), from the
#                    EXIT trap: billing stops at shutting-down, and a halted
#                    guest took 4m23s to finish terminating in the first live
#                    run
#   destroy          terraform destroy, from the EXIT trap: always
#   verify-state     terraform state list must be empty, else LEAK
#   delete-snapshot  every snapshot tagged with this run's RunId
#
# --ami ID boots an AMI made before the run (tools/ec2_ami.py, `make
# release-ami`) instead: no build and no snapshot; describe-images gives its
# Version tag, a throwaway ed25519 key pair and a port-22 rule for this
# host's address alone let `ssh indium@<public ip> uname -a` in once the
# serial console asks for a login, and that line must name the version. Then
# acceptance.sh walks the instance through the v1 steps, a reboot among them,
# in what is left of the instance time; its lines go into the log. The AMI is passed to terraform as a variable, never put in its state, and no
# snapshot is deleted: the AMI and its snapshot outlive the run, whatever
# happens. There is no ping peer.
#
# Cost guard (Aaron, 2026-11-08): t3.micro only (boot-run/variables.tf
# rejects anything else), auto-destroy, and at most 15 minutes of instance
# time per run: polling stops at most CEILING - TERMINATE_RESERVE seconds
# after apply began, and the clock stops when termination is requested. The
# ping peer is the same t3.micro; at most these two run, and --no-peer leaves
# it out.
# Never run from CI. The credentials are the aws CLI's own: the DEFAULT
# profile, or the AWS_* variables.
#
# Exit codes: 0 reached the login prompt (with --ami: and passed the walkthrough); 1 a step
# failed; 2 usage; 3 wrong account; 4 no login prompt (timeout or kernel
# panic); 5 resources left behind (LEAK); 6 no ssh answer naming the AMI's
# version; 7 the walkthrough failed; 130 interrupted.
#
# --dry-run touches no AWS: every aws/terraform call is printed as
# "DRY <command>" and answered from canned output. DRY_ACCOUNT, DRY_FAIL
# (snapshot|apply|poll), DRY_CONSOLE (prompt|none|panic) and DRY_STATE_LEFT steer
# it; projects/ritz/ritz0/test_indium_ec2_run.py drives them. With --ami,
# DRY_AMI_VERSION (the AMI's Version tag), DRY_SSH=fail and DRY_UNAME_VERSION
# (the release `uname -a` reports) too, and acceptance.sh's own: projects/ritz/tools/test_indium_ec2_ami.py.

set -euo pipefail

EXPECTED_ACCOUNT=412381736149  # --account
REGION=us-west-2               # --region
INSTANCE_TYPE=t3.micro
PRICE_PER_HOUR=0.0104          # t3.micro on-demand, us-west-2, Linux
CEILING=900                    # instance seconds per run (15 minutes)
TERMINATE_RESERVE=60           # seconds kept back to request termination
MAX_POLL=720
# The console's login prompt (projects/authd/src/console_login.ritz), at a
# line's start.
PROMPT_RE=$'(^|\n)login: '
DRY_PROMPT='login: '

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
INDIUM=$(dirname "$HERE")
TF_DIR=$HERE/boot-run

DRY=0
BUILD=1
PEER_PING=1
POLL_TIMEOUT=360
IMAGE=$INDIUM/build/ec2-boot.img
LOG_DIR=$INDIUM/boot-logs
POLL_INTERVAL=${POLL_INTERVAL:-15}
AMI_ID=
SSH_USER=indium
SSH_TIMEOUT=300

usage() {
    cat <<EOF
Usage: run.sh [options]

Boot harland once on a $INSTANCE_TYPE in $REGION, save the serial console
log under boot-logs/, and destroy everything the run created.

Options:
  --account ID         the only AWS account to run in (default: $EXPECTED_ACCOUNT)
  --region REGION      where to run; it needs a default VPC (default: $REGION)
  --dry-run            print every aws/terraform call instead of running it
  --no-build           use the existing image instead of make ec2-disk
  --no-peer            do not launch the #1851 ping peer (one instance only)
  --image PATH         the disk image (default: build/ec2-boot.img)
  --poll-timeout SECS  how long to wait for the login prompt (1-$MAX_POLL, default 360)
  --log-dir DIR        where the log goes (default: projects/indium/boot-logs)
  --ami ID             boot this existing AMI, log in over ssh and run
                       acceptance.sh on it; no build, no snapshot, no peer,
                       and the AMI is never removed
  --ssh-timeout SECS   with --ami: how long ssh is retried after the prompt
                       (1-$MAX_POLL, default 300)
  -h, --help           this text
EOF
}

die_usage() { echo "run.sh: $*" >&2; usage >&2; exit 2; }

while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1 ;;
        --no-build) BUILD=0 ;;
        --no-peer) PEER_PING=0 ;;
        --account)
            [ $# -ge 2 ] || die_usage "--account needs an account id"
            [[ $2 =~ ^[0-9]{12}$ ]] || die_usage "--account takes a 12-digit account id, not '$2'"
            EXPECTED_ACCOUNT=$2; shift ;;
        --region)
            [ $# -ge 2 ] || die_usage "--region needs a region"
            [[ $2 =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]] || die_usage "--region takes an AWS region, not '$2'"
            REGION=$2; shift ;;
        --image)
            [ $# -ge 2 ] || die_usage "--image needs a path"
            IMAGE=$2; shift ;;
        --poll-timeout)
            [ $# -ge 2 ] || die_usage "--poll-timeout needs seconds"
            [[ $2 =~ ^[0-9]+$ ]] && [ "$2" -ge 1 ] && [ "$2" -le $MAX_POLL ] \
                || die_usage "--poll-timeout must be 1-$MAX_POLL seconds, not '$2'"
            POLL_TIMEOUT=$2; shift ;;
        --log-dir)
            [ $# -ge 2 ] || die_usage "--log-dir needs a directory"
            LOG_DIR=$2; shift ;;
        --ami)
            [ $# -ge 2 ] || die_usage "--ami needs an AMI id"
            [[ $2 =~ ^ami-[0-9a-f]{8,17}$ ]] || die_usage "--ami takes an AMI id (ami-<hex>), not '$2'"
            AMI_ID=$2; shift ;;
        --ssh-timeout)
            [ $# -ge 2 ] || die_usage "--ssh-timeout needs seconds"
            [[ $2 =~ ^[0-9]+$ ]] && [ "$2" -ge 1 ] && [ "$2" -le $MAX_POLL ] \
                || die_usage "--ssh-timeout must be 1-$MAX_POLL seconds, not '$2'"
            SSH_TIMEOUT=$2; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die_usage "unknown argument '$1'" ;;
    esac
    shift
done

if [ -n "$AMI_ID" ]; then
    BUILD=0
    PEER_PING=0
elif [ $BUILD = 0 ] && [ ! -f "$IMAGE" ]; then
    echo "run.sh: no image at $IMAGE (drop --no-build to build it)" >&2
    exit 2
fi

# The Makefile's EC2_NET_RESPONDER takes 1/0; Terraform's bool takes true/false.
PEER_TF=false
[ $PEER_PING = 1 ] && PEER_TF=true

step() { echo "==> $1${2:+: $2}"; }

# --- aws / terraform, or their dry-run stand-ins ---------------------------------

aws_() {
    if [ $DRY = 1 ]; then
        echo "DRY aws $*" >&2
        case "$*" in
            "sts get-caller-identity"*) echo "${DRY_ACCOUNT:-$EXPECTED_ACCOUNT}" ;;
            "ec2 get-console-output"*)
                [ "${DRY_FAIL:-}" = poll ] && return 1
                printf 'Harland kernel starting...\n[init] svcd started (pid 7)\n'
                case ${DRY_CONSOLE:-prompt} in
                    prompt) printf '%s' "$DRY_PROMPT" ;;
                    panic) printf '*** KERNEL PANIC: dry ***\nSystem halted.\n' ;;
                esac
                ;;
            "ec2 describe-snapshots"*) echo "snap-dry" ;;
            "ec2 describe-images"*) printf 'available\t%s\n' "${DRY_AMI_VERSION:-1.0.0}" ;;
        esac
        return 0
    fi
    aws --region "$REGION" "$@"
}

tf() {
    if [ $DRY = 1 ]; then
        echo "DRY terraform $*" >&2
        case "$1" in
            apply) [ "${DRY_FAIL:-}" = apply ] && return 1 ;;
            output)
                # `terraform output -raw NAME`: the name is $3.
                case "${3:-}" in
                    peer_instance_id) echo "i-peer-dry" ;;
                    peer_ip) echo "172.31.32.10" ;;
                    public_ip) echo "198.51.100.20" ;;
                    *) echo "i-dry" ;;
                esac
                ;;
            state) [ -n "${DRY_STATE_LEFT:-}" ] && echo "aws_instance.harland" ;;
        esac
        return 0
    fi
    # Ten minutes per call: a hung apply or destroy must not outlive the
    # instance-time ceiling unnoticed.
    timeout 600 terraform -chdir="$TF_DIR" "$@"
}

# This host's public address, the one the SSH rule admits.
my_address() {
    if [ $DRY = 1 ]; then
        echo "DRY curl https://checkip.amazonaws.com" >&2
        echo "203.0.113.7"
        return 0
    fi
    curl -fsS --max-time 10 https://checkip.amazonaws.com
}

# One `ssh indium@PUBLIC_IP CMD`, with the run's key and its own known_hosts.
ssh_() {
    if [ $DRY = 1 ]; then
        echo "DRY ssh $SSH_USER@$PUBLIC_IP $*" >&2
        [ "${DRY_SSH:-}" = fail ] && return 255
        echo "Harland ip-172-31-0-5 ${DRY_UNAME_VERSION:-$AMI_VERSION} 3ceb9cc744e1 x86_64"
        return 0
    fi
    timeout 30 ssh -F /dev/null -i "$KEY_DIR/id" -o IdentitiesOnly=yes -o BatchMode=yes \
        -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new \
        -o UserKnownHostsFile="$KEY_DIR/known_hosts" "$SSH_USER@$PUBLIC_IP" "$@"
}

snapshot_upload() {
    if [ $DRY = 1 ]; then
        echo "DRY ebs_snapshot.py upload $IMAGE"
        python3 "$INDIUM/tools/ebs_snapshot.py" plan "$IMAGE"
        [ "${DRY_FAIL:-}" = snapshot ] && return 1
        SNAPSHOT_ID=snap-dry
        return 0
    fi
    SNAPSHOT_ID=$(python3 "$INDIUM/tools/ebs_snapshot.py" upload "$IMAGE" --region "$REGION" \
        --tag "Project=harland-boot-run" --tag "RunId=$RUN_ID" --tag "Task=AGAST-1849")
}

# --- state for the trap ---------------------------------------------------------------

RUN_ID=$(date -u +%Y%m%d-%H%M%S)-$$
SHA=$(git -C "$INDIUM" rev-parse --short=12 HEAD 2>/dev/null || echo nogit)
SNAPSHOT_ID=
TF_TOUCHED=0           # past the account check: destroy + verify are owed
APPLY_START=0
TERMINATED_AT=0        # when termination was requested: the billing clock stops
INSTANCE_ID=
PEER_INSTANCE_ID=      # the one ping peer, empty with --no-peer
PEER_IP=
CONSOLE=
AMI_VERSION=
KEY_DIR=
PUBLIC_IP=
SSH_OUT=
WALKED=                # what acceptance.sh printed
RESULT="did not boot"
RC=0
TF_VARS=()

# Seconds since apply began, up to the termination request: an upper bound
# on what EC2 bills (the instance launched a few seconds after apply began).
instance_seconds() {
    local end=$TERMINATED_AT
    [ "$end" = 0 ] && end=$(date +%s)
    if [ "$APPLY_START" = 0 ]; then echo 0; else echo $(( end - APPLY_START )); fi
}

save_log() {
    step save-log
    mkdir -p "$LOG_DIR"
    LOG_FILE=$LOG_DIR/$(date -u +%Y-%m-%d)-$SHA.txt
    {
        echo "# harland boot on EC2 Nitro (AGAST #1849)"
        if [ -n "$AMI_ID" ]; then
            echo "# commit: $(git -C "$INDIUM" rev-parse HEAD 2>/dev/null || echo nogit) (run.sh; the AMI's is its Commit tag)"
        else
            echo "# commit: $(git -C "$INDIUM" rev-parse HEAD 2>/dev/null || echo nogit) (ritz0 build)"
        fi
        if [ -z "$AMI_ID" ] && [ -f "$IMAGE" ]; then
            echo "# image: sha256:$(sha256sum "$IMAGE" | cut -d' ' -f1) $IMAGE"
        fi
        echo "# instance: ${INSTANCE_ID:-none} $INSTANCE_TYPE $REGION, run $RUN_ID"
        if [ -n "$AMI_ID" ]; then
            echo "# ami: $AMI_ID version $AMI_VERSION"
            echo "# ssh: ${SSH_OUT:-(no answer)}"
            [ -z "$WALKED" ] || printf '%s\n' "$WALKED" | sed 's/^/# walkthrough: /'
        fi
        if [ -n "$PEER_INSTANCE_ID" ]; then
            echo "# peer: $PEER_INSTANCE_ID $PEER_IP"
        else
            echo "# peer: none"
        fi
        echo "# captured: $(date -u +%Y-%m-%dT%H:%M:%SZ) via aws ec2 get-console-output --latest"
        echo "#   (the last 64 KiB of serial output at that moment, not the whole boot)"
        echo "# result: $RESULT"
        echo
        printf '%s\n' "$CONSOLE"
    } > "$LOG_FILE"
    # The peer's console is diagnostic, not the acceptance artefact: it tells
    # "the user-data never ran" from "it ran and got no reply". Only a boot
    # that reached its prompt has it (the panic path must not make a second call).
    if [ "${1:-}" = peer ] && [ -n "$PEER_INSTANCE_ID" ]; then
        local pcon
        pcon=$(aws_ ec2 get-console-output --instance-id "$PEER_INSTANCE_ID" --latest \
            --output text --query Output) || pcon="(unavailable)"
        {
            echo
            echo "# --- peer console (${PEER_INSTANCE_ID}, ${PEER_IP}) ---"
            echo "# captured: $(date -u +%Y-%m-%dT%H:%M:%SZ) via aws ec2 get-console-output --latest"
            printf '%s\n' "$pcon"
        } >> "$LOG_FILE"
    fi
    echo "log: $LOG_FILE"
}

cleanup() {
    RC=$?
    trap - EXIT INT TERM
    set +e
    if [ $TF_TOUCHED = 1 ]; then
        [ -n "$CONSOLE" ] && [ -z "${LOG_FILE:-}" ] && save_log
        if [ -n "$INSTANCE_ID" ]; then
            step terminate
            local -a ids=("$INSTANCE_ID")
            [ -n "$PEER_INSTANCE_ID" ] && [ "$PEER_INSTANCE_ID" != "$INSTANCE_ID" ] \
                && ids+=("$PEER_INSTANCE_ID")
            aws_ ec2 terminate-instances --instance-ids "${ids[@]}" \
                --query 'TerminatingInstances[].CurrentState.Name' --output text \
                || echo "run.sh: terminate-instances failed; terraform destroy will retry" >&2
            TERMINATED_AT=$(date +%s)
        fi
        step destroy
        local ok=0
        for _ in 1 2 3; do
            if tf destroy -auto-approve -input=false "${TF_VARS[@]}"; then ok=1; break; fi
            sleep 10
        done
        [ $ok = 1 ] || echo "run.sh: terraform destroy failed three times" >&2
        step verify-state
        # stdout only; a failing `state list` cannot prove the state empty.
        local left
        left=$(tf state list) || left="(terraform state list failed: state unverified)"
        if [ -n "$left" ]; then
            echo "run.sh: LEAK: terraform state still lists:" >&2
            echo "$left" >&2
            RC=5
        else
            echo "state empty"
        fi
    fi
    # --ami: the AMI's snapshot is not this run's, and none was made.
    if [ -z "$AMI_ID" ] && { [ -n "$SNAPSHOT_ID" ] || [ $TF_TOUCHED = 1 ]; }; then
        step delete-snapshot
        # By tag as well as by id: an upload that died after start-snapshot
        # never printed its id.
        local snaps
        snaps=$(aws_ ec2 describe-snapshots --owner-ids self \
            --filters "Name=tag:RunId,Values=$RUN_ID" \
            --query 'Snapshots[].SnapshotId' --output text)
        # tr maps each character in SET1 to the one at the same position in
        # SET2 (a short SET2 repeats its last character), so one '\n' turns
        # both the space and the tab into newlines.
        for s in $(echo "$SNAPSHOT_ID $snaps" | tr ' \t' '\n' | sort -u); do
            [ "$s" = None ] && continue
            if aws_ ec2 delete-snapshot --snapshot-id "$s"; then
                echo "deleted $s"
            else
                echo "run.sh: LEAK: snapshot $s not deleted" >&2
                RC=5
            fi
        done
    fi
    [ -n "$KEY_DIR" ] && rm -rf "$KEY_DIR"
    step summary
    local secs; secs=$(instance_seconds)
    local instances=1
    [ $PEER_PING = 1 ] && instances=2
    echo "result: $RESULT"
    echo "billed seconds: $secs x $instances instances (ceiling $CEILING; apply to termination request)"
    # EC2 bills Linux per second with a 60 s minimum, per instance.
    awk -v s="$secs" -v p="$PRICE_PER_HOUR" -v t="$INSTANCE_TYPE" -v n="$instances" \
        'BEGIN { b = (s > 0 && s < 60) ? 60 : s; printf "cost: $%.4f (%s x %s at $%s/h)\n", b * p * n / 3600, t, n, p }'
    exit $RC
}
trap cleanup EXIT
trap 'RESULT="interrupted, last result: $RESULT"; exit 130' INT TERM

# --- the run --------------------------------------------------------------------------------

step account
ACCOUNT=$(aws_ sts get-caller-identity --query Account --output text)
if [ "$ACCOUNT" != "$EXPECTED_ACCOUNT" ]; then
    echo "run.sh: AWS account is '$ACCOUNT', not $EXPECTED_ACCOUNT: stopping before anything is created" >&2
    RESULT="wrong account"
    exit 3
fi
echo "account $ACCOUNT"

if [ -n "$AMI_ID" ]; then
    step ami "$AMI_ID"
    read -r AMI_STATE AMI_VERSION < <(aws_ ec2 describe-images --image-ids "$AMI_ID" \
        --query "Images[0].[State,Tags[?Key=='Version']|[0].Value]" --output text) || true
    if [ "${AMI_STATE:-}" != available ] || [ -z "$AMI_VERSION" ] || [ "$AMI_VERSION" = None ]; then
        echo "run.sh: $AMI_ID is not an available AMI with a Version tag (state '${AMI_STATE:-none}')" >&2
        RESULT="no such AMI"
        exit 1
    fi
    echo "ami $AMI_ID version $AMI_VERSION"
    step key
    KEY_DIR=$(mktemp -d)
    ssh-keygen -q -t ed25519 -N '' -C "harland-boot-run-$RUN_ID" -f "$KEY_DIR/id"
    SSH_CIDR=$(my_address)/32
    [[ $SSH_CIDR =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/32$ ]] || {
        echo "run.sh: this host's public address is not an IPv4 address: '$SSH_CIDR'" >&2
        exit 1
    }
    echo "ssh from $SSH_CIDR"
fi

if [ -z "$AMI_ID" ]; then
    step build
    if [ $BUILD = 1 ]; then
        if [ $DRY = 1 ]; then
            echo "DRY make -C $INDIUM ec2-disk EC2_NET_RESPONDER=$PEER_PING"
        else
            make -C "$INDIUM" ec2-disk EC2_NET_RESPONDER=$PEER_PING
        fi
    else
        echo "skipped (--no-build): $IMAGE"
    fi
fi

# From here on the trap owes a destroy and an empty-state check. init comes
# first so that destroy can run whichever later step fails.
TF_TOUCHED=1
tf_vars() {
    TF_VARS=(-var "run_id=$RUN_ID" -var "snapshot_id=$1" -var "instance_type=$INSTANCE_TYPE"
        -var "peer_ping=$PEER_TF" -var "aws_region=$REGION")
    if [ -n "$AMI_ID" ]; then
        TF_VARS+=(-var "ami_id=$AMI_ID" -var "ssh_cidr=$SSH_CIDR"
            -var "ssh_public_key=$(cat "$KEY_DIR/id.pub")")
    fi
}
tf_vars none
step init
tf init -input=false

if [ -z "$AMI_ID" ]; then
    step snapshot
    snapshot_upload
    echo "snapshot $SNAPSHOT_ID"
    tf_vars "$SNAPSHOT_ID"
fi

step apply
APPLY_START=$(date +%s)
tf apply -auto-approve -input=false "${TF_VARS[@]}"
INSTANCE_ID=$(tf output -raw instance_id)
echo "instance $INSTANCE_ID"
if [ $PEER_PING = 1 ]; then
    PEER_INSTANCE_ID=$(tf output -raw peer_instance_id)
    PEER_IP=$(tf output -raw peer_ip)
    echo "peer $PEER_INSTANCE_ID ($PEER_IP)"
fi

step poll "up to ${POLL_TIMEOUT}s for the login prompt"
deadline=$(( $(date +%s) + POLL_TIMEOUT ))
hard=$(( APPLY_START + CEILING - TERMINATE_RESERVE ))
[ $deadline -gt $hard ] && deadline=$hard
while :; do
    out=$(aws_ ec2 get-console-output --instance-id "$INSTANCE_ID" --latest --output text \
        --query Output)
    [ -n "$out" ] && [ "$out" != None ] && CONSOLE=$out
    if [[ $CONSOLE =~ $PROMPT_RE ]]; then
        RESULT="reached the login prompt"
        echo "reached the login prompt after $(instance_seconds)s"
        break
    fi
    if [[ $CONSOLE == *"KERNEL PANIC"* ]]; then
        RESULT="kernel panic"
        echo "kernel panic after $(instance_seconds)s"
        save_log
        exit 4
    fi
    if [ "$(date +%s)" -ge $deadline ]; then
        RESULT="no login prompt within ${POLL_TIMEOUT}s"
        echo "no login prompt after $(instance_seconds)s"
        save_log
        exit 4
    fi
    sleep "$POLL_INTERVAL"
done

if [ -n "$AMI_ID" ]; then
    step ssh "up to ${SSH_TIMEOUT}s for $SSH_USER@ uname -a"
    PUBLIC_IP=$(tf output -raw public_ip)
    ssh_deadline=$(( $(date +%s) + SSH_TIMEOUT ))
    [ $ssh_deadline -gt $hard ] && ssh_deadline=$hard
    while :; do
        if SSH_OUT=$(ssh_ uname -a); then break; fi
        SSH_OUT=
        if [ "$(date +%s)" -ge $ssh_deadline ]; then
            RESULT="reached the login prompt, no ssh answer from $SSH_USER@$PUBLIC_IP"
            echo "run.sh: no ssh answer from $SSH_USER@$PUBLIC_IP after $(instance_seconds)s" >&2
            save_log
            exit 6
        fi
        sleep "$POLL_INTERVAL"
    done
    echo "ssh: $SSH_OUT"
    if [[ " $SSH_OUT " != *" $AMI_VERSION "* ]]; then
        RESULT="answered ssh, but not version $AMI_VERSION: $SSH_OUT"
        echo "run.sh: uname -a is not version $AMI_VERSION: $SSH_OUT" >&2
        save_log
        exit 6
    fi
    left=$(( hard - $(date +%s) ))
    [ $left -ge 1 ] || left=1
    step walkthrough "up to ${left}s"
    walk=("$HERE/acceptance.sh" --region "$REGION" --version "$AMI_VERSION" --timeout "$left")
    [ $DRY = 0 ] || walk+=(--dry-run)
    walk_rc=0
    bash "${walk[@]}" "$PUBLIC_IP" "$KEY_DIR/id" | tee "$KEY_DIR/walked" || walk_rc=7
    WALKED=$(cat "$KEY_DIR/walked")
    if [ $walk_rc = 0 ]; then
        RESULT="passed the walkthrough"
    else
        RESULT="answered ssh, but failed the walkthrough"
        # The console above is the first boot's; what failed may be later.
        out=$(aws_ ec2 get-console-output --instance-id "$INSTANCE_ID" --latest --output text \
            --query Output) || out="(unavailable)"
        CONSOLE+=$'\n\n# --- console after the walkthrough ---\n'$out
    fi
    save_log
    exit $walk_rc
fi
save_log peer
