# Indium IaC (Harland EC2)

Terraform configuration for the Harland EC2 deployment pipeline:

1. Launch builder instance (`aws_instance.builder`)
2. Attach burn volumes (`aws_ebs_volume.harland`, `aws_ebs_volume.initramfs`)
3. Burn images from local artifacts via SSH (`null_resource.burn_image`)
4. Snapshot burned volumes (`aws_ebs_snapshot.*`)
5. Register UEFI AMI (`aws_ami.harland`)
6. Launch Harland instance (`aws_instance.harland`)

The concrete entrypoint is `iac/deployment/` and uses the shared backend:

- Bucket: `ritz-harland-terraform-state`
- Key: `harland-ec2/terraform.tfstate`
- Region: `us-west-2`

## Who runs this

Running the pipeline belongs to AGAST #1849, which owns the AWS account
check (`aws sts get-caller-identity`), the cost guard (t3.micro,
auto-destroy, 15-minute ceiling) and the stored serial log. CI and task-room
agents never run `terraform apply` or `terraform plan` against an AWS account.
The repo's tests (`projects/ritz/ritz0/test_indium_iac.py`) check these files
offline only.

## One guarded boot: `run.sh` and `boot-run/` (AGAST #1849)

`run.sh` (or `make -C projects/indium ec2-boot`) is the way to boot harland
on Nitro and keep the evidence:

1. checks `aws sts get-caller-identity` is account 412381736149, or the
   one `--account ID` names, else exits 3;
2. `make ec2-disk`: rootless (`tools/mkec2disk.py`), with `-- mode=login
   sshd=on setup=ec2` on its command line, so the instance ends at a login prompt on
   the serial console;
3. uploads the image straight to an EBS snapshot with the EBS direct APIs
   (`tools/ebs_snapshot.py`): no builder instance;
4. `terraform apply` in `boot-run/`: an AMI, a no-ingress security group and
   one t3.micro (the only type `variables.tf` accepts; standard credits);
5. polls `aws ec2 get-console-output --latest` for the console's `login: ` (exit 0), and
   stops at once on `KERNEL PANIC` (exit 4);
6. saves the console to `projects/indium/boot-logs/<date>-<sha>.txt`
   (`--latest` returns the last 64 KiB of serial output);
7. from the EXIT trap, always: `aws ec2 terminate-instances`, then
   `terraform destroy`, checks `terraform state list` is empty (else exit 5,
   `LEAK`), deletes every snapshot tagged with the run's `RunId`, and prints
   the billed seconds and their cost.

Polling ends at most 840 s after apply began, so apply-to-termination stays
under the 15-minute ceiling. Billing stops at `shutting-down`, which is why
termination is requested before `terraform destroy`: a halted guest took
4m23s to finish terminating in the first live run.

`--region` runs it somewhere other than us-west-2; the region needs a default
VPC, which `boot-run/` looks up. The credentials are the `aws` CLI's own: the
default profile, or the `AWS_*` variables.

`run.sh --dry-run` touches no AWS and is what the tests drive
(`projects/ritz/ritz0/test_indium_ec2_run.py`).

## A release's AMI: `make release-ami` and `run.sh --ami`

`make -C projects/indium release-ami VERSION=<ver>` runs
`tools/ec2_ami.py release` on `dist/indium-<ver>-published/` (or else
`dist/indium-<ver>/`), by hand only, never from CI (decision R-D2):

1. checks the disk against `SHA256SUMS`: the `.img`, or for a downloaded
   release the `.img.zst` and the disk it decompresses to; and
   `SHA256SUMS.sig` against `--root` when the directory has one;
2. writes `CMDLINE_ami` (`ebs-data-format -- mode=login sshd=on setup=ec2`)
   into a copy of the disk as `harland/cmdline`. The release's own line asks
   for `first-boot`, which would hold the blank data volume for a passphrase
   nobody can type on EC2. `ebs-data-format` lets the kernel format the
   data volume of step 3 (`docs/FIRST_BOOT.md`, "The data volume");
3. checks the account, refuses a name already taken, uploads the copy
   (`tools/ebs_snapshot.py`) and runs `aws ec2 register-image`: UEFI, ENA,
   x86_64, IMDSv2 only, `/dev/xvda` from the snapshot, `/dev/sdb` a 16 GiB
   gp3 data volume with EBS encryption on (decision R-D3), named
   `indium-<ver>-x86_64` (a `+` becomes `-`), tagged with the version,
   commit, the release disk's sha256, the AMI disk's and the command line.
   A failed register deletes the snapshot. The AMI goes into the release
   directory's `ec2.json`;
4. `run.sh --ami <id>`: no build, no snapshot, no peer. It makes a throwaway
   ed25519 key pair and an SSH rule for this host's address alone, waits for
   `login: ` on the serial console, then retries `ssh indium@<public ip> uname
   -a` (`--ssh-timeout`, default 300 s) until it answers. The answer must name
   the AMI's `Version` tag, else exit 6. Then it runs the walkthrough below
   (exit 7 when a step fails) and puts its lines at the head of the boot log.
   Everything but the AMI and its snapshot is destroyed, and the 15-minute
   ceiling holds;
5. when that passes, makes the AMI public in its region: by default for a
   tagged version only (`EC2_AMI_ARGS=--visibility public|private` overrides).
   A failed launch check leaves the AMI private and prints `ec2_ami.py
   deregister <dir> --ami <id>`, which removes it and its snapshot.

To run it in another account or region, name them:
`EC2_AMI_ARGS='--account <id> --region <region>'`. Both reach every step,
`run.sh` and the walkthrough included, and credentials for any other account
than the named one are refused (exit 3). `--visibility private` keeps a tagged
version's AMI private there.

`EC2_AMI_ARGS=--dry-run` makes no AWS call; `projects/ritz/tools/test_indium_ec2_ami.py`
drives it.

`boot-run/` keeps **local** state on purpose. The S3 state below
(`harland-ec2/terraform.tfstate`) still tracks a February 2026 deployment: a
running `harland-dev` t3.micro, a stopped builder, their volumes, an AMI and
two snapshots. A destroy against that state would delete resources a boot
run never created.

## The walkthrough: `acceptance.sh`

`acceptance.sh IP KEY` logs in to a running instance as `indium` and prints a
PASS, FAIL or SKIP line for each step: `uname -a` names the release, the VPC
gateway answers a ping, ssh out to github.com works, `lx` runs a static Linux
binary, a file is written to the home, the instance is rebooted through the
AWS API, and the file and `/var` are still there. It exits 0 when no step
failed. Its header says how each step is judged.

`lx` is skipped, which counts as a pass, where the CPU offers no VMX or SVM,
as a t3.micro's does not. Where it does, `indium` must also hold the
`hypervisor` grant, which first boot does not give it
([`USERS.md`](../../harland/docs/USERS.md), "What an account's sessions may
do"); without it the step fails and says so.

`run.sh --ami` runs it on the instance it launched. Run it by hand on any
other: it reboots that instance and leaves `~/acceptance` behind.
`--dry-run` makes no call, and `projects/ritz/tools/test_indium_ec2_acceptance.py`
drives it.

## The original pipeline: `deployment/`

```bash
cd projects/indium/iac/deployment
terraform init
terraform plan
```

To enable burn/detach/stop steps during `apply`, set:

```bash
terraform apply -var='enable_burn_steps=true'
```

By default those lifecycle shell steps are disabled for safety and drift checks.
