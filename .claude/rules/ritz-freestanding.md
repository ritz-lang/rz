---
paths:
  - "projects/harland/**/*.ritz"
  - "projects/indium/**/*.ritz"
---

# Kernel and freestanding Ritz

Loads when you touch `harland` or `indium`. Spec §17.2-17.7, §18.4-18.6.
The core card (`.claude/rules/ritz.md`) applies here too: a kernel has more
places where a raw pointer is right, not a different language.

**Don't copy the old kernel code.** `harland/kernel/src` and `harland/boot`
predate the standard (`(*p).field`, `-> i32` status, `c"..."`). The code to
imitate is `harland/nic/src/` (`nic.ritz`, `e1000e.ritz`), `harland/usb_abi`,
`harland/driver_abi` (`spsc.ritz`, `link.ritz`) and `harland/netstack`.
`projects/harland/DESIGN.md` uses syntax that no longer exists; the current
contracts are `projects/harland/docs/KERNEL_CONTRACT.md` and the `RING*.md`
documents.

## What is different here

- **No syscalls, maybe no heap.** A freestanding module imports ritzlib's
  core only (`.claude/rules/ritzlib.md` lists it); a loader with no heap
  imports the bare part. `ritzlib.sys`, `fs`, `net` and `process` are hosted.
- **The same types at the boundary**: `StrView`, `[u8]`, `Option`, `Result`
  with a named error enum. A syscall handler converts the user's raw
  register values into those once, at the entry, and converts back once.
- **Nothing may stop the kernel on input from below.** Overflow, a bad shift,
  division by zero, `.unwrap()` and an unchecked index all end the program,
  which here is the machine. Every length, index, pointer and count that
  comes from userspace or a device is range-checked before use
  (`.claude/skills/ritz/safety.md`).

## Hardware access goes behind a type

Device registers are read and written with `volatile_load` /
`volatile_store`, never a plain `*p` (the optimiser may drop or repeat that).
Put the access behind a trait, so the driver's logic runs in a host test
against a fake:

```ritz
# The register window: one 32-bit read and write at a byte offset.
pub trait Regs
    fn rd(self: @Self, off: u32) -> u32
    fn wr(self: @&Self, off: u32, v: u32)

# The device: registers mapped at `base`.
pub struct MmioRegs
    base: u64

impl Regs for MmioRegs
    fn rd(self: @MmioRegs, off: u32) -> u32
        volatile_load((self.base + off as u64) as *u32)

    fn wr(self: @&MmioRegs, off: u32, v: u32)
        volatile_store((self.base + off as u64) as *u32, v)

const REG_CTRL: u32 = 0x0000
const CTRL_RESET: u32 = 0x0400_0000        # CTRL.RST: self-clearing

# Start a device reset. Works on any Regs, so a test passes a fake.
pub fn start_reset<R: Regs>(regs: @&R)
    let ctrl: u32 = regs.rd(REG_CTRL)
    regs.wr(REG_CTRL, ctrl | CTRL_RESET)

# A fake for host tests: one register, remembered.
pub struct FakeRegs
    ctrl: u32

impl Regs for FakeRegs
    fn rd(self: @FakeRegs, off: u32) -> u32
        self.ctrl

    fn wr(self: @&FakeRegs, off: u32, v: u32)
        self.ctrl = v

[[test]]
fn test_start_reset_sets_only_the_reset_bit() -> i32
    var regs = FakeRegs { ctrl: 1 }
    start_reset(@&regs)
    assert regs.ctrl == (CTRL_RESET | 1), "reset bit added, the rest kept"
    0
```

- Every offset, mask and bit is a named `const` with the datasheet's name in
  the comment. A bare `0x1F` in driver code is a finding.
- A decoder for a packed field is a small function (`cap_length(reg)`), not a
  shift-and-mask repeated at each use (`harland/usb_abi/src/regs.ritz`).

## Layout

- `[[packed]]` is for records whose layout hardware or firmware defines (a
  GDT pointer, an ACPI table, a wire header). Read and write its fields
  through the struct; a pointer to a misaligned field is only an address.
  When a shared struct is deliberately *not* packed, say why in its comment.
- A value with a wire or register encoding is an `enum E: u8` (or wider)
  read through `E.from`, not an integer compared with constants.
- A linker symbol is `extern var name: u8`, addressed with `@name`.
- A fn or `var` that `asm`, a linker script or an `extern` names carries
  `[[export]]`: its bare name is its link symbol (§17.9).
- A layout another component depends on has a test that checks `sizeof` and
  the field offsets.

## Atomics, fences, `asm`

- Shared between CPUs, or between the kernel and a driver: `atomic_load`,
  `atomic_store`, `atomic_xchg`, `atomic_cmpxchg`, `atomic_fetch_*`, and
  `fence()`. `volatile` orders nothing between CPUs. A lock-free protocol is
  commented step by step, writer and reader, as
  `harland/driver_abi/src/link.ritz` does for its seqlock.
- `asm` is for what Ritz has no builtin for: port I/O, control registers, a
  `syscall`, a `pause`. One small function per instruction or sequence, with
  a safe signature. Declare every operand's direction (`out`, `inout`,
  `in name: reg`) and every register the text doesn't name (`clobber r11`):

```ritz
# One byte from an I/O port.
pub fn inb(port: u16) -> u8
    var result: u8 = 0
    asm x86_64 (out result):
        movw {port}, %dx
        inb %dx, %al
        movb %al, {result}
    result
```

- Only numeric local labels (`1:`, `1b`, `1f`). A `[[naked]]` function holds
  `asm` and nothing else. A block that never returns is followed by a `loop`.
- A function that returns nothing declares no return type. An `-> i32` that
  always returns `0` is refused by `tools/test_harland_always_zero.py`.

## What the gates already hold the kernel to

`make -C projects/ritz tools-unit` fails on: AVX in the kernel build, a red
zone or a missing stack protector flag, a COM1 write outside `klog.ritz` and
`serial.ritz` (log through `klog`), an always-zero `-> i32`, an integer used
as a flag, a private copy of `StrView`, a second userland outside `indium`,
and C-style `main`s or printing in `indium`.

## Capabilities

No ambient authority: a component can do only what the handles it was given
allow. Mechanism lives in the kernel and policy in userspace. A capability is
move-only and is duplicated only by the explicit call. A driver starts with
none.
