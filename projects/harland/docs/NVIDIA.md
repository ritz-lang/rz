# NVIDIA display on Harland

How `/home/aaron/dev/QuixiAI/nvdriver` (the `nvidia_rs` clean-room driver,
NVIDIA 580.178.04) brings a GPU up, and the slice Harland implements.
Prism keeps painting through the linear framebuffer it already has. This
driver only describes that framebuffer when firmware has already programmed
a linear scanout. It does not modeset, load GSP firmware, or touch a live
`nvidia` module.

## PCI bind

`nv_rs_probe` (`kernel-open/nvidia/pci_driver.c`) matches vendor `0x10de`
and PCI base class display (`0x03`). `pci_admitted`
(`src/nvidia/src/hardware.rs`) then keeps only subclass 0 (VGA) and
subclass 2 (3D): the test is `subclass & 0xfd == 0`. A device id of
`0x1f` or below is the legacy gate and is refused. The long legacy
blacklist behind that gate is not ported.

`nv_rs_pci_open` (`kernel-open/nvidia/pci_adapter.c`) refuses any other
vendor, any class other than display, and any subclass other than 0 or 2.
BAR0 must be memory, must have a non-zero start, and must be at least
`0xa04` bytes so `PMC_BOOT_42` is inside the window. BAR0 is the register
window. Linux resource 1 is the VRAM aperture: the CPU's linear window
onto framebuffer memory. On the cards below, BAR0 is a 32-bit 16 MiB
MMIO region and resource 1 is a 64-bit prefetchable BAR, so Harland's
decoded `bar[1]` is that aperture. A 64-bit BAR0 occupies slot 0 only
(`bar[1]` stays zero) and the aperture is the next memory BAR. Resizable
BAR is left as firmware programmed it.

The two GPUs already inventoried for this tree, and the audio functions
on the same devices:

| Machine | Function | Id | Class | Role |
|---|---|---|---|---|
| ASRock X99M Extreme4 | `02:00.0` | `10de:1b81` | `030000` VGA | GP104 GeForce GTX 1070 |
| ASRock X99M Extreme4 | `02:00.1` | `10de:10f0` | `040300` multimedia | HDA, not a display |
| ThinkPad P16 Gen 2 | `01:00.0` | `10de:27bb` | `030000` VGA | AD104GLM RTX 3500 Ada |
| ThinkPad P16 Gen 2 | `01:00.1` | `10de:22bc` | `040300` multimedia | HDA, not a display |

`10de:10f0` and `10de:22bc` stay unbound. So does any non-NVIDIA device,
including a display-class device with another vendor. The product matrix
(`abi/hardware/product-matrix.json`) names `10de:1b81` as GeForce GTX 1070
on the `proprietary_pre_turing` route and `10de:27bb` as RTX 3500 Ada
Generation Laptop GPU on the `open_and_proprietary_gsp` route. That table
does not assign the architecture. The family comes from `PMC_BOOT_42`.

## Chip identity

Probe reads BAR0 at `PMC_BOOT_0` (`0x0`) and `PMC_BOOT_42` (`0xa00`), plus
`PMC_BOOT_1` at `0x4`, which Harland does not need. If
`(boot0 & boot42) == 0xffffffff` the device has fallen off the bus and
there is no chip id (`nv_rs_probe`).

`BootId::decode` (`src/nvidia/src/gpu/chip_arch.rs`, matching
`_nv030823rm`) takes the family from `PMC_BOOT_42`:

| Field | Bits |
|---|---|
| architecture | `(boot42 >> 20) & 0x3f0` |
| implementation | `(boot42 >> 20) & 0xf` |
| chip id | `(boot42 >> 20) & 0x3ff` |
| family key `boot42_arch()` | `(boot42 >> 24) & 0x3f`, which is `architecture >> 4` |

`PMC_BOOT_0` repeats an older view of the same chip
(`boot0_arch = (((boot0 >> 3) & 0x20) | ((boot0 >> 24) & 0x1f)) << 4`,
implementation `(boot0 >> 20) & 0xf`). The family key is the `PMC_BOOT_42`
field. A product id that disagrees with it does not win.

`ArchFamily::from_boot42_arch`:

| Arch | Family | Display owner |
|---|---|---|
| `0x11` | Maxwell (first gen) | pre-GSP, EVO |
| `0x12` | Maxwell (second gen) | pre-GSP, EVO |
| `0x13` | Pascal | pre-GSP, EVO |
| `0x14` | Volta | pre-GSP, NVDisplay |
| `0x15` | none | absent |
| `0x16` | Turing | GSP-RM, NVDisplay |
| `0x17` | Ampere | GSP-RM, NVDisplay |
| `0x18` | Hopper | GSP-RM, NVDisplay |
| `0x19` | Ada | GSP-RM, NVDisplay |
| `0x1a` | Blackwell (first) | GSP-RM, NVDisplay |
| `0x1b` | Blackwell (second) | GSP-RM, NVDisplay |
| `0x1c` | Rubin | GSP-RM, NVDisplay |

`is_pre_gsp` is Maxwell, Pascal, and Volta. `uses_gsp_rm` is everything
else that has a family. GP104 is Pascal implementation `0x04` (chip id
`0x134`); GP100 is Pascal implementation `0`. AD104 has no implementation
row in nvdriver. Ada is arch `0x19`, and that is what selects GSP-RM.

## Where a programmed framebuffer lives

nvdriver does not read a firmware-programmed scanout. Its display path
modesets, and the Ada / Hopper / Turing / Ampere / Blackwell / Rubin
heads are NVDisplay channels owned by GSP-RM (`display.rs`: Pascal core
class `0x987d`, `is_nvdisplay` false, 4 heads, no windows; Ada core class
`0xc77d`, `is_nvdisplay` true, windows owned by GSP). Volta is pre-GSP
but already NVDisplay. Without a GSP-RM boot there is no programmed
linear framebuffer on those families. `NV_PDISP_VGA_WORKSPACE_BASE`
(`0x625f04`) is the VGA workspace used to size a GSP framebuffer, not
the scanout surface. `NV_PDISP_RG_RASTER_ACTIVE` (`0x616340 + head * 0x800`)
is the active raster size, not the surface.

Maxwell and Pascal (not GP100's class, but the same EVO method map)
publish the armed core channel. nouveau's gf119 core method table stores
the assembly image at `0x660000 + method` and the armed image `0x20000`
bytes below that, at `0x640000 + method`. nvdriver's Pascal supervisor
user area is the same base (`disp_sf_user_area(Pascal).offset == 0x640000`,
`display_channels.rs`). Read the armed image, not the assembly image.

The method numbers are the EVO core class `NV907D`, which Pascal's
`0x987d` core inherits (`cl907d.h`, programmed by nouveau
`head907d_core_set`). Head `h` is `0x300` bytes on from head 0. Four
heads. The highest armed word Harland reads is head 3's ISO handle at
`0x640d74`. A read is not issued unless the word fits in BAR0.

| Method | Head 0 | Field |
|---|---|---|
| `HEAD_SET_OFFSET` | `0x640460` | origin, bits 31:0. Byte offset in VRAM is `origin << 8`. CPU base is BAR1 plus that byte offset. |
| `HEAD_SET_SIZE` | `0x640468` | width bits 15:0, height bits 31:16. Both must be non-zero. These are the surface dimensions, not the raster. |
| `HEAD_SET_STORAGE` | `0x64046c` | pitch bits 20:8 are bytes-per-row `>> 8` (`mask 0x1fff`). Stride is that field `<< 8`. Memory layout is bit 24: 0 blocklinear, 1 pitch. Only pitch is a linear framebuffer. Pitch units must be non-zero. |
| `HEAD_SET_PARAMS` | `0x640470` | format bits 15:8. |
| `HEAD_SET_CONTEXT_DMAS_ISO` | `0x640474` | zero means `head907d_core_clr` ran and the head has no surface. |

Formats Harland can draw, both 32 bpp, matching `PIXEL_FORMAT_*` in
`kernel/src/drivers/display/boot_fb.ritz` and `FB_FORMAT_*` in
`boot_abi` (`0` RGBX, red in the low byte; `1` BGRX, blue in the low byte):

| Format | Value | Bytes, low to high | Harland |
|---|---|---|---|
| `A8R8G8B8` | `0xcf` | B, G, R, X | `PIXEL_FORMAT_BGRX` (1) |
| `A8B8G8R8` | `0xd5` | R, G, B, X | `PIXEL_FORMAT_RGBX` (0) |

Any other format is not a framebuffer Harland draws. The first head in
`0..4` that satisfies every condition above wins. A base of zero, a
byte offset that walks off the VRAM aperture, or a surface whose
`height * stride` does not fit in that aperture is not published.
Origin 0 is a real surface at the start of the aperture; the tests use
a non-zero origin so a missing `<< 8` cannot pass.

A GTX 1070-class window that decodes to a 1920×1080 BGRX surface with
stride 8192 is: BAR1 `0xc0000000`, length `0x10000000`, origin `0x1000`
at `0x640460` (base `0xc0100000`), size `0x04380780` at `0x640468`,
storage `0x01002000` at `0x64046c` (pitch units `0x20`, layout pitch),
params `0x0000cf00` at `0x640470`, ISO non-zero at `0x640474`. Stride
8192 is not `1920 * 4`, so a width-times-four shortcut fails. Boot
registers for that Pascal chip are `PMC_BOOT_0 = 0x130000a1` and
`PMC_BOOT_42 = 0x134000a1` (arch `0x13`, implementation `0x4`). The same
EVO words with `PMC_BOOT_42` arch `0x19` (`0x194000a1`, the Ada fixture,
device `10de:27bb`) are still not a framebuffer.

## What Harland implements

`projects/harland/nvdisp` is a leaf library with no kernel imports. One
entry, `nvidia_scanout`, takes the PCI identity, the BAR lengths and the
VRAM aperture base, and a register window. It returns a `Claim`:

| Claim | When |
|---|---|
| `NotNvidia` | vendor is not `10de` |
| `NotDisplay` | NVIDIA, but not VGA or 3D, or device id is `0x1f` or below |
| `ShortBar` | BAR0 is shorter than `0xa04`, or a Maxwell/Pascal BAR0 cannot hold head 0's armed words |
| `FallenOffBus` | `(PMC_BOOT_0 & PMC_BOOT_42) == 0xffffffff` |
| `NeedsGsp(Ada)` or `NeedsGsp(OtherGsp)` | Turing and later. No EVO read. The Ada card is this, even if EVO words are filled in |
| `NoScanout(family)` | Volta, an unknown arch, Maxwell/Pascal with no pitched linear head, a zero aperture, or a surface that does not fit |
| `Framebuffer(family, fb)` | Maxwell or Pascal armed head, as decoded above |

The kernel claim (`kernel/src/drivers/nvdisp.ritz`, called from
`init_devices` after `pci_init`) walks PCI. It maps BAR0 and calls
`nvidia_scanout` only after `nvidia_is_display` says the function is a
VGA or 3D NVIDIA device. Audio functions and other vendors are not
mapped. Memory decode is turned on. Bus master is not. No register is
written. No reset.

When the entry returns a framebuffer and the boot framebuffer is absent,
the claim passes it to the existing `display_init` /
`display_console_start` path. When a GOP framebuffer is already up, the
claim logs the scanout and leaves it. The first published framebuffer
wins, so an Ada function does not hide a later Pascal function.

## What stays deferred

GSP-RM boot and its firmware, modeset, DP AUX, atomic page-flip,
NVDisplay window channels, CUDA, RM ioctls, UVM, clocks, NVENC/NVDEC,
ReBAR, interrupts, and a Prism Vulkan backend. Volta's NVDisplay head
is in the deferred set even though Volta is pre-GSP: there is no EVO
armed image to read. A live pass on the GTX 1070 or the RTX 3500 Ada
is later, on those machines, and must not rebind a card the stock
`nvidia` driver still owns.
