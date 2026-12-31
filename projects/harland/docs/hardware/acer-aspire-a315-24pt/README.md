# Acer Aspire 3 A315-24PT: hardware inventory

An AMD laptop that runs Ubuntu, inventoried with the stick (#3406, #4300). It
ran Windows when inventoried; the MSDM key in the dump is factory data from
that install.

| | |
|---|---|
| Model | Acer Aspire A315-24PT ("Aspire 3 15"), board MDC Herbag_MDU V1.18 |
| Firmware | Insyde V1.18 (2024-06-18), UEFI 2.80. Secure Boot was off for the capture |
| CPU | AMD Ryzen 5 7520U (Mendocino, Zen 2): 4 cores, 8 threads |
| Memory | 16 GiB LPDDR5-5500, soldered (two 8 GiB channels) |
| Display | 1920x1080 internal panel, Innolux (CMN) N156HCN-EAA |
| Captured | 2026-11-26, by booting the inventory stick |

## Files

| File | Contents |
|---|---|
| `hwinv/` | The stick's dump, scrubbed: raw ACPI, raw SMBIOS, the UEFI memory map, PCI config space, GOP modes, EDID. Layout: `projects/harland/inventory/README.md` |
| `hwinv-summary.txt` | CPU, RAM, PCI names and display, generated from `hwinv/` by `inventory/dump_summary.py` |

## What matters for harland's first boot

- **Framebuffer: UEFI GOP.** Firmware boots in mode 0, 1920x1080. The
  framebuffer is at 0x7ee0000000, size 0x7e9000 (`hwinv/gop.txt`). The GPU is
  the integrated Radeon (Mendocino) [1002:1506] at 03:00.0.
- **NVMe:** Kingston OM8PGP4 (DRAM-less) [2646:501b] at 01:00.0.
- **USB:** three AMD xHCI functions, at 03:00.3, 03:00.4 and 04:00.0.
- **WiFi:** MediaTek MT7921 [14c3:7961] at 02:00.0. There is no wired
  Ethernet controller.
- **MCFG (PCIe ECAM):** base 0xe0000000, segment 0, buses 0-255.
- **MADT:** 16 Local APIC entries (8 enabled) and 2 IOAPICs: id 33 at
  0xfec00000 (GSI 0) and id 34 at 0xfec01000 (GSI 24).
- **FADT:** revision 5, not hardware-reduced, `LOW_POWER_S0_IDLE_CAPABLE`
  set. `IAPC_BOOT_ARCH` = 0x3 (legacy devices, 8042).
- **IOMMU:** AMD-Vi, `IVRS` present. `CRAT` and `CDIT` describe the APU
  topology for HSA.

## Harland driver map

chungus is the **first real-hardware boot** (#4870). The bar: harland boots
from the USB stick to rzsh on the GOP framebuffer, typed on a USB keyboard,
with the kernel log and panic screen on screen. The initramfs comes from the
stick's ESP (the UEFI loader reads it), so no storage driver is needed.
Before a test boot, drain chungus or PAUSE its rooms: it is an rz room host
and someone's desktop.

Each device class maps to a harland driver (path under `kernel/src/`) or to
the AGAST ticket that fills the gap. Mapped on main as of 2026-11-27.

| Class | Device | Harland | First boot |
|---|---|---|---|
| Boot, initramfs | UEFI loader, `\EFI\BOOT\BOOTX64.EFI` on the stick | `boot/` | needed: have |
| Display | GOP framebuffer, 1920x1080 at 0x7ee0000000 | `drivers/display` maps it write-combining; `fbcon.ritz` draws text on it (#4868) | needed: have |
| Kernel log, panic screen, tty output | framebuffer (there is no serial port) | `drivers/display/fbcon.ritz`: klog's and the tty's sink, and the panic screen (#4868) | needed: have |
| Keyboard (USB) | AMD xHCI [1022:1503] 03:00.3, [1022:1504] 03:00.4, [1022:1505] 04:00.0 | gap: USB epic #4860 | **needed** |
| Keyboard (internal) | i8042 PS/2, ACPI `MSFT0001` (in the DSDT); FADT `IAPC_BOOT_ARCH` has the 8042 flag | gap: PS/2 #4869 | not needed |
| ACPI | XSDT, MADT, MCFG, FADT, `\_S5` | `drivers/acpi/tables.ritz` | needed: have |
| PCIe config | ECAM 0xe0000000, buses 0-255 | `drivers/pci.ritz`, `drivers/pci_ecam.ritz` | needed: have |
| Interrupts | x2APIC, 2 IOAPICs (33, 34), MSI-X | `arch/x86_64/apic.ritz`, `drivers/msix.ritz` | needed: have |
| IOMMU | AMD-Vi [1022:14b6] 00:00.2, `IVRS` | `drivers/iommu/amdvi.ritz`, `ivrs.ritz` (interrupt remapping; DMA pass-through except for a NIC netd holds) | on by default |
| NVMe | Kingston OM8PGP4 [2646:501b] 01:00.0 | `drivers/nvme` | not needed |
| WiFi | MediaTek MT7921 [14c3:7961] 02:00.0 | none yet; designed in [`WIFI.md`](../../WIFI.md) (epic #6996) | no |
| GPU | Radeon Mendocino [1002:1506] 03:00.0 | none: GOP only | no |
| Audio | HDA [1002:1640], [1022:15e3]; ACP [1022:15e2] | none | no |
| PSP/CCP, SMBus, LPC | [1022:1649], [1022:790b], [1022:790e] | none, not needed | no |

### Real-hardware risks

- **No UART.** With nothing at COM1, port reads return 0xFF, so
  `serial_data_available()` (LSR bit 0) is always true and
  `tty_console_pull`'s `while serial_data_available()` loop never ends: the
  first console read hangs, feeding 0xFF bytes into the line discipline.
  Output does not hang (THRE also reads set). Fixed by #4868: `serial_start`
  probes COM1 (scratch register, LSR != 0xFF) and, with none, serial reads
  find nothing and writes are dropped; the screen is the console
  (`tools/test_fbcon_boot.sh` boots QEMU with `-serial none`).
- **Timer calibration.** `tsc_calibrate` tries CPUID 0x15, then the PIT,
  then CPUID 0x16. Zen 2 has neither leaf, so the PIT is the only real
  source. If the FCH's 8254 doesn't tick, the TSC and LAPIC timer run on an
  "uncalibrated guess". The `HPET` table is present: HPET is the fallback to
  add if the boot log shows `(uncalibrated guess)`.
- **SMP bring-up:** 8 threads. The MADT lists 16 Local APICs, IDs 0-7
  enabled and 8 more with flags 0; `cpu_map` skips those (it needs Enabled
  or Online Capable). First boot on real INIT-SIPI-SIPI timing.
- **AMD-Vi.** Interrupt remapping turns on whenever `IVRS` exists, so every
  IOAPIC and MSI interrupt goes through it. The IVRS special entries look
  standard: IOAPIC 33 at 00:14.0, IOAPIC 34 at 00:00.1, HPET 0 at 00:14.0.
  A wrong special entry is a known firmware bug that silences legacy IRQs;
  suspect it first if the keyboard or timer IRQ never arrives. The IDs don't
  fit in 4 bits: the kernel takes them from the MADT, and
  `tools/test_irq_dest_boot.sh` boots QEMU with its I/O APIC renumbered to 33.
- **Second I/O APIC.** The kernel drives the MADT's first I/O APIC only (ID
  33, GSI 0-23). ID 34 (GSI 24-55) is left alone, so a PCI device limited to
  INTx on GSI 24 or higher gets no interrupt. The keyboard is on GSI 1, and
  the devices the first boot needs use MSI or MSI-X.
- **Framebuffer speed.** The framebuffer is device memory. A text console
  that scrolls by reading it back is slow unless it is mapped
  write-combining and drawn from a shadow buffer.

## First boot run sheet (AGAST #4870)

The stick and a dry run of the same image are the agent half (#5294); this
is Aaron's hands-on step. Build and rehearse it before touching chungus:

```bash
make -C projects/harland laptop-img     # build/laptop.img (sized to fit: about 300 MiB)
make -C projects/harland test-laptop    # boots that exact image as below
```

`test-laptop` boots the file `laptop-img` writes, not a QEMU directory:
q35 + OVMF, 8 vCPUs, `amd-iommu` (interrupt remapping, x2APIC GA mode), an
EPYC-Rome CPU (Zen 2: the Mendocino core), a `qemu-xhci` + `usb-kbd` with the
i8042 off, the stick on a second `qemu-xhci` as USB mass storage,
`-serial none`, no NIC and no storage disk. It types `ls /src/rz`,
`svc logs svcd` and `echo hi` into rzsh and checks the framebuffer. It
must pass before the real boot.

The stick boots the system tree `make -C projects/indium shell` boots, the
image's tar (`INDIUM_TAR`): every program in `/bin`, the monorepo at
`/src/rz`, the toolchain's link inputs in `/lib` and the desktop's art in
`/share`. It is the initramfs, read into memory by the loader, not a root
pool on a second disk (`docs/ROOT_POOL.md`, D3): the stick is the only disk
Harland reads. The command line is `make shell`'s, `-- mode=shell`, which
starts rzsh straight from init, with no login, so it sees all of them.

**The desktop instead.** Mount the stick on any machine and change
`harland/cmdline` to `make prism`'s line:

```
quiet -- mode=prism
```

or build the Prism stick below, which also shows the loader's splash.

**What chungus lacks.** Harland has no driver for its Wi-Fi, so there is no
network: `svc logs netd` says `[netd] no NIC on this machine: nothing to
drive`, and svcd leaves netd stopped (`[svcd] netd exited 0; not
restarted`, in `svc logs svcd`). With no NIC the kernel starts no netd of its own, so init does
not wait for a lease: the prompt comes up as fast as with one. Nothing is saved either: the NVMe holds
Ubuntu, which Harland leaves alone, so `/home`, `/var` and `/tmp` are memory
and go at power-off.

The stick also records the kernel's log in `\harland\kernel.log`, with nothing
typed (`docs/CRASH_EXPORT.md`, "The log of a boot that did not panic").
`make -C projects/harland test-laptop-klog` rehearses that with no keyboard.

### The Prism desktop stick

`laptop-prism-img` writes the same stick booting `make prism`'s line,
`quiet -- mode=prism`, the v1 Prism desktop (splash, login, wallpaper, tiled terminals), instead of
rzsh on the console. The image is the same; the ESP adds the loader's boot
splash at `\harland\splash-*.xrgb`.

```bash
make -C projects/harland laptop-prism-img    # build/laptop-prism.img (sized to fit)
make -C projects/harland test-laptop-prism   # boots that exact image as below
```

`test-laptop-prism` boots it on `test-laptop`'s machine shown on the std VGA
at 1920x1080 (the GOP alone: Harland has no Radeon driver), logs in as
harland with the USB keyboard, opens a terminal with Alt+Enter and runs
`echo hi` there. On the Acer itself, keep a USB keyboard plugged in until a
boot there has shown the built-in i8042 keyboard typing (run sheet, step 4).
Write it as in step 1, with `laptop-prism.img` for `laptop.img`.

### 0. Drain chungus first

chungus is an rz room host (2 slots) and someone's desktop. Before rebooting
it, have `rz` PAUSE or finish its rooms and stop its room units, and note it
in `rz`; do not lose work to a test boot.

### 1. Write the stick

```bash
make -C projects/harland laptop-img
ls -l projects/harland/build/laptop.img
lsblk                                   # the stick's WHOLE device, e.g. /dev/sdX
sudo dd if=projects/harland/build/laptop.img of=/dev/sdX bs=4M conv=fsync status=progress
```

Check `/dev/sdX` twice: `dd` overwrites the whole device. Etcher writes the
same file. The image is a protective MBR + GPT + one FAT32 ESP with
`\EFI\BOOT\BOOTX64.EFI`, `\harland\kernel.elf` and `\harland\initramfs.tar`,
so firmware boots it from the removable-media default path with no NVRAM
entry. The initramfs is read by the loader into boot memory, so the kernel
needs no storage driver.

### 2. Firmware and boot menu

1. **Secure Boot off** (the loader is unsigned): Insyde setup (F2 at power
   on), Security → Secure Boot → Disabled.
2. Firmware boot menu (**F12**; if nothing happens, enable "F12 Boot Menu"
   in setup) → the USB stick.
3. Plug a **USB keyboard** into any port. The three xHCI functions are
   03:00.3, 03:00.4 and 04:00.0; note which port worked.

### 3. Pass criteria

- The kernel log scrolls on the framebuffer (the machine has no serial port).
- `No COM1 (serial probe)` and `Console: framebuffer text console on`.
- rzsh's prompt (`/>`, the working directory then `>`) appears.
- `ls /src/rz` lists the monorepo (`projects`, `rz.toml`, ...).
- `echo hi` prints `hi`.
- No `KERNEL PANIC` and no `!!! EXCEPTION !!!`.

### 4. Photograph and record

Photograph the screen at the prompt with `ls /src/rz` and `echo hi` visible, and
any panic screen. Record these lines from the log:

| Line | Want | If not |
|---|---|---|
| `[tsc] … MHz (PIT)` | a real calibration | `(uncalibrated guess)` means the FCH's 8254 did not tick: waits still run, but time out long; HPET calibration is the fix, tracked in #5306 |
| `[OK] Boot APs (7 APs started)` | all 8 threads | fewer means SMP bring-up failed; note the APIC IDs |
| `Interrupt remapping: AMD-Vi on …` / `[amdvi]` | the IVRS was read | a wrong IVRS special entry silences legacy IRQs (timer, keyboard); suspect it first if no IRQ arrives |
| `I/O APIC at: FEC00000, ID 33` | the MADT's ID, which the IVRS entry is found by | any other ID: no pin gets an interrupt |
| `I/O APIC: IRQ 1 -> APIC ID 0, IRQ 4 -> APIC ID 0 (remapped: IRTE 1, 4)` | the BSP's APIC ID (`BSP APIC ID: …`) | `4294967295`, with `IRTE not set; left masked` for each pin: no IVRS entry matched the I/O APIC's ID |
| `[i8042] keyboard on IRQ 1 GSI 1 remapped` | the built-in keyboard has its interrupt: type on it at rzsh's prompt | `no keyboard: IRQ 1 not routed (entry rejected)`: the pin was left masked, see the line above |
| `[usb] hc… slot …: keyboard ready` | the keyboard enumerated | note the controller and port, and any `controller error` |
| `[fb] Framebuffer initialized: 1920x1080 …` | the GOP mode mapped | a `[fb] Failed to map framebuffer` is the high framebuffer |

**What each failure looks like on screen**

- Blank/black after the boot menu: the loader did not run, or the framebuffer
  was not handed over; try the other USB port and re-check Secure Boot.
- `[fb] Failed to map framebuffer at 0x7EE0000000`: the high GOP framebuffer.
- rzsh's prompt but no typing: the keyboard did not enumerate (`[usb]`),
  most likely AMD-Vi special entries or the port.
- `(uncalibrated guess)` in `[tsc]`: expected on some firmware; the boot
  still passes, card #5306.
- A panic screen: photograph it whole (vector, RIP, recent log) and file it
  named after what the screen says.

**The loader's stage ladder.** With no serial port, the UEFI loader draws its
gradient and then mirrors each stage to firmware's text console, as a line
beginning `harland loader:` (the same lines go to COM1 on a machine that has
one). After ExitBootServices the firmware console is gone, so the loader paints
a white 48x48 square at the top left of the framebuffer before it jumps: the
one rung that says the loader reached the kernel. The last visible line or the
square names where a boot stopped:

| Last visible | Meaning |
|---|---|
| the gradient only | the loader stopped between drawing the gradient and its next stage: the kernel file read, the ELF load or the range claim (the loader's earlier start line is painted over by the gradient) |
| `harland loader: GOP ready` | the kernel file was not found or read; the next line says why (`no volume holds \harland\kernel.elf`, `cannot read the whole kernel.elf`, …) |
| `… kernel ELF loaded` | the loader stopped in the memory map, the page tables or the final map |
| `… page tables ready` / `… boot info ready` | the loader stopped in the remaining setup or in ExitBootServices |
| the white square, no kernel banner | the loader jumped; the kernel's early init (PMM, VMM, the framebuffer map) stopped before `init_display` |
| the kernel banner | the kernel's framebuffer console took over |

**With no working keyboard**, wait 40 s after rzsh's prompt appears, hold
the power button, and read the log on another machine: mount the stick and
open `harland/kernel.log`. It holds the `[i8042]`, `[amdvi]` and `[ioapic]`
lines that scrolled off the screen. Plugging a USB device in saves the log
again 2 s later, with that device's lines.

### 5. Restore

Power off (hold the button if needed), remove the stick, boot Ubuntu, and
un-PAUSE chungus's rooms. Report pass or fail with the photo.

## Scrubbing

`hwinv/` was scrubbed by `projects/harland/inventory/scrub_dump.py`. Its
report:

- SMBIOS: the system and baseboard serial numbers (overwritten with `X`s)
  and the system UUID (zeroed). The chassis serial and asset tags are vendor
  placeholders ("Chassis Serial Number", "Type2 - Board Asset Tag"), and the
  DIMM serials are `00000000`, so they were kept.
- `acpi/MSDM`: the embedded Windows product key (factory data from the Windows
  install the machine shipped with) is overwritten with `X`s and the table's
  checksum is fixed.
- No PCI function has a Device Serial Number, and the EDID has no serial
  number.

After the scrub, the script searched every file for each removed value, as
text, as UTF-16 and as bytes in both byte orders, and for the machine's
hostname and the owner's username. Nothing matched, and `check_dump.py`
passes on the result.
