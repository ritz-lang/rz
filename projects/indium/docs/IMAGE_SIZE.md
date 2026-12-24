# Why the Indium image is ~60 MB

A measured breakdown of the built Indium image: where every byte goes, what is
duplicated, and what each reduction would save. Every number below comes from
the real artifact on this host, not an estimate; the commands are in
[Reproduce](#reproduce).

## Verdict

For a small OS the image is big for three separate reasons, in order:

1. **The code is compiled at -O0.** Harland freestanding objects are handed to
   clang with no `-O` flag (`projects/rz/src/build_free.ritz:272-275`), and
   `rllvm`'s own lowering is -O0 (`projects/rz/src/build_step.ritz:313`).
   Recompiling the same IR at `-Os` cuts `.text` by **75%**. This is the
   single biggest lever.
2. **~9.5 MiB of `.text` is the same ritzlib functions linked into many
   static binaries**, and 2.3 MiB is the same ELF staged under a second name.
   `-Os` shrinks the absolute cost but does not remove the duplication.
3. **The payload is stored uncompressed in a fixed 64 MiB FAT image.** The
   same 64 MiB compresses to **5.1 MiB** with zstd.

Debug symbols are *not* a cause: none of the 84 ELFs has a `.debug_*` section.

## The developer image today

The sections below measured a 48 MB initramfs. The tree `make shell` boots,
from the tree at `bbafff7a5`, in MiB of tar:

| Compiler | Total | `bin` | `src` | `test` | `devbox` | `base` | Loader headroom |
|---|---:|---:|---:|---:|---:|---:|---:|
| ritz0 | 550.6 | 315.7 | 159.1 | 61.5 | 13.9 | 0.4 | 473.4 |
| ritz1 | 520.2 | 288.4 | 159.1 | 58.4 | 13.9 | 0.4 | 503.8 |

- **What dominates** is static programs: `/bin` and `/test` hold 395 MB of
  ELF under ritz0, of which `.text` is 185 MB, `.rodata` 98 MB, the symbol
  tables 54 MB and `.debug_line` 37 MB (both shipped then; see below).
  Byte-identical files, `bf` and `buddhafinger` the largest, repeat 16 MB.
- **Why ritz0's is larger**: 32 MB more ELF from the same sources, 15 MB of
  it symbol names and entries, 6 MB code, 4 MB relocations and 4 MB `.data`.
- **What bounds it** depends on how it boots. `make shell` and `make prism`
  read it from the root pool, a disk, so it takes neither RAM nor loader
  headroom (`projects/harland/docs/ROOT_POOL.md`). As an initramfs, which the
  release, EC2 and laptop disks still boot, it is bounded by the UEFI loader,
  which reads no boot file over `BOOT_FILE_MAX` (1 GiB), and by the guest's
  RAM, where it is unpacked.

Every image build prints the per-layer line and the headroom, and fails past
the loader's limit; `tools/indium_build.py size TAR` prints them for any tar
([What the image may hold](#what-the-image-may-hold)).

### Without the code a program never reaches

A Harland program is compiled with a section a function and a data object
(`-ffunction-sections -fdata-sections`) and linked with `--gc-sections`, so
it holds what `_start` reaches and no more of the modules it imports; and a
`/bin` program is staged without its `.symtab`, `.strtab` and `.debug_line`
(`tools/elf_strip.py`: nothing on Harland reads them, and rdb and rprof are
given the build's own file). The `make prism-image` initramfs under ritz1,
in MiB of tar, before and after at `f2bc6c3a7`:

| | Total | `bin` | `src` | `test` | `devbox` | `base` |
|---|---:|---:|---:|---:|---:|---:|
| every module whole, tables shipped | 498.4 | 270.7 | 160.0 | 53.3 | 13.9 | 0.4 |
| reached code only, `/bin` stripped | 276.7 | 80.7 | 160.1 | 21.6 | 13.9 | 0.4 |

`/test` is collected and not stripped: the profile and debugger boots give a
staged fixture's path to a host tool that reads its tables. Four programs,
in bytes, beside the same IR compiled by `clang -O2` with the same section
flags and linked by `ld.lld --gc-sections`:

| Program | Before | Built | Staged | clang + lld | stripped |
|---|---:|---:|---:|---:|---:|
| `cat` | 265,744 | 75,152 | 34,752 | 129,248 | 22,472 |
| `ls` | 407,624 | 152,320 | 85,992 | 217,368 | 65,032 |
| `calc` | 6,408,176 | 1,364,504 | 1,011,200 | 1,341,032 | 717,816 |
| `netd` | 3,158,120 | 2,647,272 | 2,039,808 | 2,351,168 | 1,664,712 |

What is left between a staged program and clang's is code density, not dead
code: `cat`'s `.text` is 25,962 bytes from rllvm at `-O2` and 13,550 from
clang, over the same functions.

## Artifact measured

The `make shell` dev-box image from the `rz-task-5110` build (the only complete
Indium build on this host at analysis time; this worktree had no `build/`).

| Item | Size | SHA-256 |
|---|---:|---|
| `projects/indium/build/uefi-shell.img` | 67,108,864 | `4cf6732b6ef9…f541247` |
| `projects/indium/build/shell-initramfs.tar` | 48,670,720 | `f03a33f24505…a6c3435` |
| `projects/harland/build/debug/harland.elf` | 3,573,976 | `9bf392ab4bc2…e01526b` |
| `projects/harland/build/debug/BOOTX64.EFI` | 97,280 | `450ec25bb277…29af42` |

`uefi-shell.img` is **exactly 64 MiB** (`mkuefi.py` calls
`create_zero_image(image, 64)`), i.e. 67,108,864 bytes ≈ 67 MB decimal — the
"nearly 60 MB" in the report. It holds the bootloader, the kernel, and one
**uncompressed** initramfs TAR.

This is the dev-box variant: it also carries `/src` and `/share` so a user can
build on the guest. The shipping/CI initramfs (same `/bin` and `/test`, no
`/src` or `/share`) was observed at **37,038,080 bytes** in the gate temp dir
before it was reaped; it ships in the same fixed 64 MiB container.

## Ranked breakdown — sums to the image size

| # | Component | Bytes | % of image | Evidence |
|---:|---|---:|---:|---|
| 1 | `/bin` binaries (39 files) | 31,477,502 | 46.91% | `du -sb build/initramfs-bin` / tar listing |
| 2 | FAT32 free space (container not sized to content) | 14,766,851 | 22.00% | 67,108,864 − payload 52,342,013 |
| 3 | `/src` source tree (dev-box) | 7,657,844 | 11.41% | `tar tvf … \| awk` |
| 4 | `/test` fixtures (46 files) | 4,665,279 | 6.95% | same |
| 5 | `/share/ritzlib` (duplicate of `/src` ritzlib) | 4,245,390 | 6.33% | same |
| 6 | Harland kernel + UEFI bootloader | 3,671,256 | 5.47% | `harland.elf` 3,573,976 + `BOOTX64.EFI` 97,280 |
| 7 | TAR headers / block padding | 615,157 | 0.92% | 48,670,720 − 48,055,563 file data |
| 8 | `/share/zoneinfo` + `/etc` | 9,548 | 0.01% | `tar tvf …` |
| 9 | `startup.nsh` | 37 | 0.00% | `stat` |
| | **Total** | **67,108,864** | **100.00%** | `stat -c %s uefi-shell.img` |

Payload inside the container (everything except FAT free space) is
**52,342,013 bytes = 78.0%** of the image; 22.0% is empty FAT. TAR file data is
48,055,563 bytes; TAR headers add 615,157.

### Pie chart numbers

Image size (sums to 100.0%):

- **`/bin` binaries — 46.9%**
- **FAT32 free space — 22.0%**
- **`/src` source tree — 11.4%**
- **`/test` fixtures — 7.0%**
- **`/share/ritzlib` duplicate — 6.3%**
- **Kernel + bootloader — 5.5%**
- **TAR headers + `/usr` + `/etc` + `startup.nsh` — ~0.9%**

Payload only, excluding FAT free space (sums to 100.0%): `/bin` 60.1%,
`/src` 14.6%, `/test` 8.9%, `/share` 8.1%, kernel+bootloader 7.0%,
TAR overhead 1.2%, `/usr`+`/etc` 0.02%.

## Where the `/bin` bytes go

`/bin` is dominated by the toolchain and the editor; the coreutils are small.

| Binary | Bytes | % of image | Note |
|---|---:|---:|---|
| `ritz1_bootstrap` | 8,843,800 | 13.18% | 8.21 MB of `.text` |
| `rllvm` | 3,711,264 | 5.53% | LLVM-IR assembler |
| `netd` | 2,242,488 | 3.34% | NIC driver + IPv6/NDP/DHCP |
| `buddhafinger` | 2,114,136 | 3.15% | editor |
| `bf` | 2,114,136 | 3.15% | **byte-identical to `buddhafinger`** |
| `razm` | 1,453,240 | 2.17% | assembler |
| `rz` | 1,203,856 | 1.79% | workspace CLI |
| `rld` | 854,520 | 1.27% | linker |
| `date` | 667,176 | 0.99% | coreutils |
| `ping` | 649,848 | 0.97% | net |
| `prism_session` | 648,976 | 0.97% | UI |
| `ritz-lsp` | 585,952 | 0.87% | LSP |
| `bf-save-contract` | 538,856 | 0.80% | editor test |
| `rzsh` | 520,664 | 0.78% | shell |
| 25 more files | 5,328,590 | 7.94% | `ls`, `rg`, `head`, `tail`, `wc`, `find`, … |

Grouped: **toolchain** (ritz1 + rllvm + razm + rld + rz + ritz-lsp)
**16,652,632 B = 24.8% of the image**; **editor** (buddhafinger + bf +
bf-save-contract) **4,767,128 B = 7.1%**; **net stack** (netd + ping + ifconfig
+ ip + udp-*) **4,946,160 B = 7.4%**.

### ELF sections (84 ELFs in `/bin` + `/test`)

| Section class | Bytes | % of ELF bytes |
|---|---:|---:|
| `.text` | 31,777,201 | 87.92% |
| `.rodata` | 1,894,507 | 5.24% |
| `.symtab` + `.strtab` | 1,333,042 | 3.69% |
| relocations + dynamic/hash | 413,965 | 1.15% |
| headers, program/section tables, alignment | 412,297 | 1.14% |
| `.data` | 301,512 | 0.83% |
| `.shstrtab` | 8,004 | 0.02% |
| `.bss` (memory, not on disk) | 6,710,956 | — |
| **files on disk** | **36,140,528** | 100% |

The image is overwhelmingly **machine code**, and that code is unoptimized.
There are **zero `.debug_*` sections** in all 84 ELFs.

## Duplicate data

### Same ELF, two names (2,353,080 B = 2.24 MiB)

Verified by `sha256sum` over the extracted `/bin`:

| Pair | Bytes |
|---|---:|
| `bf` = `buddhafinger` | 2,114,136 |
| `rg` = `ritzgrep` | 223,312 |
| `init` = `init_interactive` | 15,632 |

These are intentional path aliases staged as separate full files.

### `/share/ritzlib` repeats `/src` (2,966,362 B = 2.83 MiB)

`/share/ritzlib` has 392 files (4,245,390 B); `/src/rz/projects/ritz/ritzlib`
has 113 (2,966,362 B). All **113 common files are byte-identical**; `/share`
adds 1,279,028 B of tests and README. The common 2.97 MB is a pure duplicate.

### Same ritzlib functions in many static binaries (≈9.55 MiB)

Each binary is static-PIE and links its own copy of ritzlib. Matching defined
text symbols by name and size across the 84 ELFs, the repeated bytes are
`Σ (occurrences − 1) × symbol_size = 10,018,716 B (9.55 MiB)`, about **31.5% of
all `.text`**. Largest offenders:

| Symbol | Copies | Size | Repeated bytes |
|---|---:|---:|---:|
| `fs_stat_impl` | 34 | 5,050 | 166,650 |
| `remove_dir_all` | 34 | 4,242 | 139,986 |
| `NetExchange_tcp_accept` | 7 | 22,116 | 132,696 |
| `NetExchange_tcp_connect` | 7 | 20,678 | 124,068 |
| `StrView_parse_i64` | 56 | 2,032 | 111,760 |
| `path_normalize_into` | 39 | 2,491 | 94,658 |
| `Errno_name` | 44 | 1,897 | 81,571 |
| `siphash` | 49 | 1,562 | 74,976 |

(Caveat: symbol-name/size matching estimates repeated bodies; it is not a
byte-exact section diff.)

## Experiments

### `strip` — small, because there is no DWARF

```
cp -a bin test /tmp/stripped/; strip --strip-all /tmp/stripped/{bin,test}/*
```

| Build | `/bin` + `/test` bytes | Saving |
|---|---:|---:|
| baseline | 36,142,781 | — |
| `--strip-debug` | 36,132,909 | 9,872 (0.03%) |
| `--strip-all` | 34,797,013 | 1,345,768 (1.28 MiB) |

Only `.symtab`/`.strtab` are removable; there is no debug info to drop.

### Optimization — the dominant lever

The same 126 Ritz IR modules that build `ritz1_bootstrap`, compiled with the
**exact same clang flags** but different `-O` levels:

| Level | `.text` bytes | vs -O0 | object bytes |
|---|---:|---:|---:|
| `-O0` (today) | 8,390,387 | — | 12,171,360 |
| `-O2` | 2,412,103 | **−71.3%** | 5,049,488 |
| `-Os` | 2,082,546 | **−75.2%** | 4,499,440 |
| LTO `-O2` (llvm-link + opt + llc) | 2,963,399 | −64.7% | — |
| LTO `-Os` | 2,545,145 | −69.7% | — |

The linked `ritz1_bootstrap` `.text` is 8,214,618 B, consistent with the -O0
sum. **LTO adds nothing over per-module `-Os`**; on this whole-program static
binary cross-module inlining even grows the result, so `-Os` is the right
setting.

Why it is -O0 today: `build_free.ritz:272-275` builds `obj_flags` from `-c`
plus `target.clang_flags`, which contain no `-O`; `opt_level` is parsed and
recorded (`build_manifest.ritz:66`) but never reaches clang. Passing `-O1`/
`-O2`/`-O3`/`-Os`/`-Oz` makes `is_optimized()` true
(`build_step.ritz:315`), which routes objects to clang instead of `rllvm`.

### Compression — the payload is uncompressed

| Input | Raw | gzip -9 | zstd -19 | xz -9 |
|---|---:|---:|---:|---:|
| `shell-initramfs.tar` | 48,670,720 | 11,013,970 | 4,772,329 | 3,894,852 |
| `/bin` only | 31,477,502 | 7,290,059 | 2,825,730 | — |
| whole `uefi-shell.img` | 67,108,864 | — | 5,370,828 | — |

The kernel's initramfs parser reads a plain TAR, so this needs a decompressor
in `BOOTX64.EFI`/the kernel path (the `squeeze` gzip implementation already
exists).

## Concrete reductions

| # | Change | Expected saving | Risk / work |
|---:|---|---:|---|
| 1 | Compile freestanding objects at `-Os` on the host (make `opt-level` actually reach clang). | `.text` −75%: **~22.8 MiB** off the 30.3 MiB of code (≥15.1 MiB even at a conservative −50%). Payload 52.3 MB → **~29.5–37 MB**; size the FAT container to content to drop the file from 64 MiB to ~40–48 MiB. | One-line flag in `build_free.ritz`; objects move from `rllvm` to clang. Guest-side `rllvm` stays -O0 until it grows an optimizer. |
| 2 | Stop staging duplicate bytes: alias `bf`→`buddhafinger`, `rg`→`ritzgrep`, `init`→`init_interactive`; make `/share/ritzlib` a symlink/path alias of `/src/.../ritzlib`; drop `/test` from shipping images. | Aliases **2.24 MiB** + `/share` duplicate **2.83 MiB** = **5.07 MiB**; shipping-only `/test` removal adds **4.45 MiB**. | Staging/manifest change; FAT has no symlinks, so use hardlinks or one file plus path aliases. |
| 3 | Ship a compressed initramfs/container. | gzip **−37.7 MiB**, zstd **−43.9 MiB**, xz **−44.8 MiB** on the TAR; the whole image drops to **5.1 MiB** with zstd (−92%). | Needs loader/kernel decompression (squeeze gzip). |
| 4 | `strip --strip-all` staged ELFs. | **1.28 MiB**. | Trivial; loses symbol names in the image. |

Order: **(1) first** — it is the biggest win and makes (2)'s absolute saving
proportional, then (2), then (3). (4) is free.

## What the image may hold

Nothing limits the image to a number of bytes chosen in advance: a release's
size is a report, and what must not grow it is refused by name. Every image
build runs two commands of `tools/indium_build.py` on the tar it packed, and
`make release` packs its image the same way:

- `contents` compares the tar with its recipe, the arguments
  `mkinitramfs.py` packed it with, and fails naming each path the recipe did
  not ask for:
  - `/src/rz` and `/share/ritzlib` hold the files `tools/src_layer.py` ships,
    which git tracks, and nothing else;
  - elsewhere, build output is refused (`*.o`, `*.ll`, `*.bc`, `*.a`, a
    `build`, cache, `.git` or `worktrees` directory), except a file a `--file`
    names, as `/lib/ritz_start.o` is;
  - a path outside the directories the recipe fills is refused, so a second
    source tree anywhere is.
- `size` prints the size of each layer and the ten largest directories and
  files. It fails only for an image over `BOOT_FILE_MAX` (1 GiB), the most
  the UEFI loader reads.

That limit is the only ceiling, and it comes from the loader. The supported
media add none: a 40 GB card holds far more than the loader reads.

A release's `manifest.json` records each layer's size. A layer is chosen by
image path: `/src` and `/share/ritzlib` are `src`, `/bin` is `bin`, `/etc`,
`/tmp` and `/share/zoneinfo` are `base`, and the rest is `devbox`. The release
has no `test` layer.

## Reproduce

```bash
# Artifact and container split
stat -c '%s  %n' uefi-shell.img shell-initramfs.tar
# 67108864 UEFI image = BOOTX64.EFI + harland.elf + startup.nsh + uncompressed TAR
# FAT free = 67108864 - (97280 + 3573976 + 37 + 48670720) = 14766851

# In-image TAR breakdown
tar tvf shell-initramfs.tar | awk '{sz=$3; p=$6; n=split(p,a,"/");
  k=(n>=2?a[2]:p); s[k]+=sz; t+=sz}
  END{for(k in s) printf "%12d %s\n",s[k],k; printf "%12d TOTAL\n",t}' | sort -rn

# ELF sections across /bin + /test
for f in bin/* test/*; do readelf -SW "$f"; done | \
  awk '$2 ~ /PROGBITS|SYMTAB|STRTAB|DYNAMIC|RELA|HASH/ {print $2, strtonum("0x"$6)}'

# Optimization experiment (same IR, same flags)
clang --target=x86_64-unknown-none -ffreestanding -fno-builtin \
  -march=x86-64-v2 -msha -mno-avx -fPIC -c -O0 module.ll -o o0.o
clang --target=x86_64-unknown-none -ffreestanding -fno-builtin \
  -march=x86-64-v2 -msha -mno-avx -fPIC -c -Os module.ll -o os.o
```

## Follow-up

`opt-level`/`--release` being a no-op for freestanding targets is a build bug,
not only a size issue: users asking for a release build silently get -O0. It is
tracked separately from this analysis.
