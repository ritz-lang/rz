# Boot suites, and the tests that boot alone

A QEMU boot costs 9 to 20 s before a test starts, so tests that need the
same machine share a boot. `boot_suite.sh SUITE[,SUITE]` boots once and
gives each test of the suites a verdict, a time and a log of its own
(`boot_suite.py`). Tests typed at rzsh share boots the same way
(`session_suite.sh`, below). A new boot test joins a suite. It gets a boot of its own
only for a reason in the second table's kind, and a row there:
`projects/ritz/tools/test_harland_suite_drivers.py` fails on a boot script
this page does not name.

## Suites

| Suite | Machine (`suite_machine.sh`) | Tests (`projects/indium/suites/`) |
|---|---|---|
| `smoke`, `core`, `crash` | default: KVM, 2 CPUs, a COM2 with nobody on it | the runner's own, the core tools, a panic and the resume after it |
| `lx` | TCG on a CPU with SVM, 6 CPUs, a storage disk of 50 requests a second, kernel word `vm-test` | the kernel's vm self-tests (`lx/boot`), then a static ELF, BusyBox, a job-controlled shell, threads, file I/O and page faults on the slow disk beside other work, the native file calls under it, container calls, the caps, an island, four vCPUs at once, hosted Ritz tests against Linux's results |
| `lx-alpine` | the same | Alpine's python, apk and tcc, and Ubuntu's Rust ls and cat and GNU cp. In no gate: its packages and image are fetched |
| `prismd` | q35, a 1600x900 display, virtio keyboard and tablet, HD Audio to a wav | jamz (an MP3, a WAV + FLAC playlist), jamz-window, imgview, richtext and vidz, each prismd's one client |

`suite_checks.py` judges a test's log on the host, `suite_drivers.py` types
at one, looks at its screen and compares its sound. Both can fail a test the
guest passed. A driver also measures what the guest cannot see: for
`lx/disk1`, `disk4`, `faults1` and `faults4`, the host's steal of each vCPU thread over each
loop beside a disk call (`vcpu_steal.py`, from QEMU's threads, which
`boot_suite.sh` names). A loop late with I/O alone beside `STEAL_MAX` or
more of it is INCONCLUSIVE, not a failure: under TCG a loaded host's turns
on a vCPU's CPU are too short for the guest's control to see them, but
long enough to stretch each disk call's trip to the BSP. For `lx/threads` it
measures the longest wait of one vCPU thread at the gap of `ready beside a
long call` and of `alone after the sibling left`: a gap over its limit that
is under it without that wait is INCONCLUSIVE, and any other fails. So does
one of `alone`'s that ends as another thread's call does: a wait for it.

## Session suites

`session_suite.sh SUITE[/TEST]...` boots the standard image once and plays
each test at rzsh over the serial console, with the host servers it needs
beside it. `SUITES` in `session_suite.py` has each suite's machine, tests and
their order. Results, reruns and logs are `boot_suite.py`'s. The services
write to their own logs, not to the console the host types at: a test reads
one with `Guest.service_log`, and a failed test prints svcd's, netd's,
resolvd's and sshd's. A guest that hangs can't, so a repeat boot, of a failed
test alone or of a boot that never came up, has `services-log=console`. So
have the `shutdown` suites, whose tests check what svcd says while the machine
ends and no command is answered. sshd alone has the console in every boot, and
has said it listens before the first test.

| Suite | Machine | Tests |
|---|---|---|
| `console` | no network, `sshd=off` | the shell session, sshd left stopped, ritz1 and ritz-lsp, the toolchain, the compiler sources, `reboot` |
| `net` | virtio-net on QEMU's user network, `sshd=on` | dig, resolvd, the image's services under svcd, resolve, tempest, grab, rperf, sshd, `sudo` and two logins over ssh, tcpdump, deckard over HTTP(S) and over ssh, `exit` |
| `net-e1000e` | an e1000e, a COM2 with nobody on it | the link coming up, dig, resolvd, a traced program with no debugger |
| `lan` | virtio-net on fakelan | dig against the lease's server, DNS end to end |
| `lan-e1000e` | an e1000e on fakelan | DNS end to end |
| `shutdown` | virtio-net on QEMU's user network, a blank storage disk | `poweroff` with services that stop in order and one that won't, whose logs the next boot has, then `reboot` with the same services |
| `shutdown-busy` | an e1000e on the same network, a blank disk for `goliathd`, `sshd=on` | `poweroff` under an ssh login, a check for updates and a write to the pool `goliathd` serves, which the next boot has |

These scripts each run their own test of a suite and nothing else, for
debugging; no gate step calls them: `test_ritz1_boot.sh`, `test_toolchain_boot.sh`, `test_selfhost_boot.sh`,
`test_dig_boot.sh`, `test_resolvd_boot.sh`, `test_resolve_boot.sh`,
`test_grab_boot.sh`, `test_deckard_boot.sh`, `test_deckard_ssh_boot.sh`,
`test_dns_acceptance_boot.sh`, `ssh/tools/test_sshd_boot.sh`,
`rperf/tools/test_indium_boot.sh` and `tempest/tools/test_indium_boot.sh`.

## Scripts with several tests in a boot

Three more scripts are one boot for several tests, driven from the host:

- `test_pointer_boot.sh`: a USB mouse, then a virtio tablet and mouse. All
  their input is injected before init's one read of it.
- `test_usb_boot.sh keyboard`: the keyboard on a root port, replugged, then
  behind a hub.
- `test_prism_boot.sh`'s `apps` stage: the GPU grant, prism-open, Music, a note
  written and saved in richtext, tile borders, the launcher, every app
  started from the shell and logging out in one login (`PRISM_APPS`). The
  launcher comes late, because its window chords leave the terminals tiled;
  the apps started from the shell get a desktop of their own, and logging
  out ends the login.

On an idle KVM host (TCG for `lx`), one boot each: `lx` about 120 s (30 of
them `threads` waiting for a netd the machine does not have) and some 130 s
more for `faults1` and `faults4` (measured on a busy host), `prismd` 29 s,
`test_pointer_boot.sh` 10 s, `test_usb_boot.sh keyboard` 66 s, the `apps`
stage 192 s (measured on a busy host).

## Tests that boot alone

In the gate:

| Script | Why it has its own boot |
|---|---|
| `test_tier1_boot.sh` | the boot is the test: firmware, loader, GRUB, a reboot |
| `test_esp_initramfs_boot.sh` | the loader, with no disk but the ESP |
| `test_splash_boot.sh` | the loader's splash, and a deliberate panic |
| `test_fbcon_boot.sh` | no serial port, and a deliberate panic |
| `test_laptop_klog_boot.sh` | the laptop's stick, with no keyboard and no serial port, read back after a power cut |
| `inventory/test.sh` | boots HWINV.EFI, not the kernel |
| `test_nvme_boot.sh`, `test_ahci_boot.sh` | boots from the disk under test, and reboots on it |
| `test_nvme_ap_boot.sh` | counts one disk's interrupts from the first command |
| `test_service_sched_boot.sh` | 4 CPUs with nothing else on them: it compares latencies |
| `test_msix_boot.sh`, `test_irq_dest_boot.sh` | the interrupt routing the kernel sets up as it boots, on several machines (e1000e, APIC ID 256, VT-d, AMD-Vi) |
| `test_vm_boot.sh` (VMX, then SVM) | both need KVM, and the SVM suite needs TCG, which raises no exception loop |
| `test_wx_boot.sh` | VMX needs KVM, and its `/lib/wx/ntdll.dll` is a fixture |
| `test_usb_boot.sh` (enumerate, `keyboard-msi`, `keyboard-poll`) | kernel options: `fault-usb`, `usb-no-msix`, `usb-poll` |
| `test_lx_linux_boot.sh` | installs Alpine on a disk, then reboots on it |
| `test_linux_boot.sh` | an image that carries Alpine |
| `test_shell_lx_boot.sh` | `make shell`'s own machine, one with no SVM or VMX, and console, ssh and desktop logins of an account with every grant and of one with none |
| `test_desktop_storage_boot.sh` | a blank disk's first boot, then the disk grown |
| `test_fde_boot.sh` | an encrypted disk, reopened across four boots |
| `test_tpm_boot.sh` | an emulated TPM, and a disk reopened on machines that differ in one thing |
| `test_root_pool_boot.sh` | the root pool's own disk, and a boot without it |
| `test_setup_boot.sh` | a blank disk's first boot, killed and restarted, then booted again |
| `indium/tools/test_indium_run_boot.sh` | the release disk a user boots, through the launcher a user runs (`dist/indium-run`, its own machine and boot line), on a blank data disk, rebooted and run again |
| `indium/tools/test_acceptance_boot.sh` | the disk `make release` builds, not the gate's image: set up, used for a day and rebooted through one encrypted data disk; the `indium-acceptance` job runs it, no gate |
| `test_g2_powercut_boot.sh` | QEMU is killed at random instants, and its disk checked between boots |
| `test_scrub_boot.sh` | the host damages its disk between boots and under the running guest, and one boot has 256 MiB of memory |
| `test_desktop_bridge_boot.sh` | a bridged LAN and its DHCP server |
| `test_dev_services_boot.sh` | the developer image, once in each mode |
| `test_netd_crash_boot.sh` | netd killed over and over under rperf and a host sshd |
| `test_netd_edit_swap_boot.sh` | the developer image, its netd replaced under a host ssh session |
| `test_prism_boot.sh`'s other stages | a display, a keyboard or a disk of their own (`vga`, `ps2`, `resize`, `home`, `home-move`, `panda`), or a session from login to logout (`session`, `serial`, `split`); `elevate` has an app registry of its own and ends by powering the machine off; `develop` reboots a root pool it installs into, with a clone of the monorepo on its storage disk |
| `test_prism_ping_boot.sh` | the desktop on fakelan's LAN: the display's machine and the network fixture's at once |
| `test_netd_svcd_boot.sh` with `NIC=igb` | an igb PF with SR-IOV VFs behind an IOMMU |
| `rperf/tools/test_vf_boot.sh` | the same PF in `mode=services`, a VF granted to each of two servers |
| `test_job_limits_boot.sh` | `mode=services` on one CPU, so its CPU-bound services share one |
| `test_svcd_boot.sh` | `mode=services`, with svcd running only its own test manifests: `order_probe` stops and restarts services and asserts every move svcd makes, which a shared svcd that also runs netd would add to |
| `test_svcd_critical_boot.sh` | `mode=services` with a blank storage disk: a root-critical service, which changes when svcd starts every other one |
| `test_netd_svcd_boot.sh`, `test_nic_handover_boot.sh`, `test_blk_assign_boot.sh` and `test_blockdrv_boot.sh` (each also with `DISK=nvme` and `DISK=ahci`), `test_goliathd_boot.sh`, `test_storage_crash_boot.sh`, `test_exchange_handover_boot.sh`, `test_netd_swap_live_boot.sh`, `test_netd_restart_boot.sh`, `test_netd_capture_boot.sh`, `test_service_names_boot.sh`, `test_service_demand_boot.sh` | `mode=services`: svcd is started once, from each test's own manifests |
| `test_tcp_boot.sh`, a step for each NIC | the test is `/bin/init`, against a TCP peer of its own behind a lossy link |
| `test_wifi_boot.sh` | the boot word `wifi-sim`, and an access point on the other end of the NIC |
| `test_queue_boot.sh` | a multi-queue NIC, with a queue pair given away |
| `test_login_boot.sh` | five boots of one storage disk, each with boot words of its own: the console login, `run=`, `mode=shell`; a sixth stalls its disk under a login, over QMP |
| `test_user_services_boot.sh` | two boots of one storage disk, `mode=login`: an account's services run past its logout, and start again after the reboot |
| `test_adele_boot.sh` | typed at rzsh against a host network fixture of its own |
| `ssh/tools/test_ssh_shell_boot.sh` | typed at rzsh against an sshd of its own on the host, with no key and no `known_hosts` |
| `indium/tools/test_builder_boot.sh` | the builder image, its own image (`make builder-image`): a console login, then `rz build` and `rz test` of a new package |
| `indium/tools/test_gold_boot.sh` | the disk `make builder-release` builds, fetched and booted by the script a fleet host runs (`dist/indium-builder`), on two blank storage disks and one kept; the `indium-builder-release` job runs it, no gate |
| `test_harland_console.sh` | saves on a disk, and reboots to read it back |
| `test_selfbuild_boot.sh` | the dev box's image, with the sources on it |
| `test_scaling_boot.sh` | the same image and build on 16, 8, 4, 2 and 1 CPUs, no other work in the guest: its counters are the figures `scaling_ratchet.toml` holds |
| `test_package_bytes_boot.sh` | the dev box with the monorepo on its storage disk, kept after the power-off so the host can compare the guest's packages with its own |
| `test_rz_test_boot.sh --set` | the dev box with the monorepo on its storage disk, a fresh copy for each package's `rz test` |

In no gate, run by hand:

| Script | Why it has its own boot |
|---|---|
| `test_shell_boot.sh` | init's shell mode, to its exit and the power-off: the `console` and `net` suites' sessions, alone |
| `test_crash_export_boot.sh`, `test_crash_usb_boot.sh` | a deliberate panic, and what it exports |
| `test_ps2_boot.sh`, `test_virtio_keyboard_boot.sh`, `test_hda_boot.sh` | one input or sound device alone; HD Audio with and without MSI |
| `test_laptop_boot.sh`, `test_laptop_prism_boot.sh`, `test_release_boot.sh` | the disk image a user boots |
| `test_dataset_boot.sh` | six boots of one root pool, updated, rolled back and fallen back from |
| `test_intent_log_boot.sh`, `test_pool_scale_boot.sh`, `test_oom_build_boot.sh` | hard kills, a disk or a memory size of their own |
| `test_abi_note_boot.sh`, `test_bridge_boot.sh`, `test_net_capacity_boot.sh`, `test_ntp_boot.sh`, `test_valet_boot.sh`, `test_prof_boot.sh` | the test is `/bin/init` |
| `test_netd_rehearse_boot.sh` | services of its own |
| `test_lx_net_boot.sh`, `test_lx_net2g_boot.sh`, `test_lx_oci_boot.sh`, `test_lx_docker_boot.sh`, `test_lx_l9_boot.sh` | lx with a NIC, a registry, or an image the caller names (`lx_posix.py`, `lx_hosted.py`) |
| `test_lx_vf_boot.sh` | an igb PF whose VF lx hands to a container, and QEMU's monitor forwarding a host port to the VF's own address |
| `test_deckard_monorepo_boot.sh`, `ssh/tools/test_ssh_boot.sh` | typed at rzsh against a host fixture |
| `test_rz_package_boot.sh` | the dev box with the monorepo on its storage disk, kept after the power-off so the host can copy off the `.rzpkg` its `rz package` wrote |
