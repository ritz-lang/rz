"""The UEFI loader finds its kernel wherever it is and reports the boot's
stages.

The rainbow gradient on the Acer is init_graphics' test pattern; everything
after it was logged to COM1 only, and the Acer has no COM1. Two loader defects
put the boot there for good:

* load_kernel_from_fs took the *first* volume firmware listed with a
  SimpleFileSystem protocol. A laptop's internal ESP sits beside the boot
  stick, so the kernel was looked up on the wrong volume, and a missing kernel
  fell through to a jump to an unloaded higher-half address (a triple fault
  with the gradient still on screen).
* the kernel file was read with one EFI_FILE_PROTOCOL.Read and the status was
  the only check; a firmware FAT driver that returns a short read leaves the
  ELF's symbol table unread, so `kernel_main` is not found.

The checks below pin the structure the fixes depend on: the volume loop, the
per-volume "no kernel, try the next" result, the boot device's LoadedImage
handle, the looped read, and the visible stage ladder (ConOut before
ExitBootServices, the framebuffer marker after it and before the CR3 switch).
"""

import re

from test_harland_syscall_dispatch import HARLAND

BOOT_MAIN = HARLAND / "boot" / "src" / "main.ritz"


def _fn(src: str, name: str) -> str:
    """The body of fn `name`, without comments (comments say what it should do)."""
    m = re.search(rf"^(?:pub )?fn {name}\(.*?\n((?:[ \t]+.*\n|[ \t]*\n)+)", src, re.S | re.M)
    assert m, f"boot/src/main.ritz has no fn {name}"
    return "\n".join(line.split("#", 1)[0].rstrip() for line in m.group(1).splitlines())


def _efi_main() -> str:
    return _fn(BOOT_MAIN.read_text(), "efi_main")


def test_kernel_is_sought_on_the_boot_volume_and_then_every_volume():
    """A volume without the kernel is skipped, not taken as absent."""
    src = BOOT_MAIN.read_text()
    find = _fn(src, "load_kernel_from_fs")
    # The device the loader came from is tried first...
    assert "boot_volume()" in find, "load_kernel_from_fs does not ask for the boot device"
    assert find.index("boot_volume()") < find.index("efi_locate_handle_buffer("), (
        "the boot volume is tried before, not after, the other volumes")
    # ...then every SimpleFileSystem handle, and only then Absent.
    loop = find.index("for i in 0..num_handles")
    assert loop != -1, "load_kernel_from_fs no longer walks the filesystem handles"
    absent = find.rfind("return KernelLoad.Absent")
    assert loop < absent, "Absent is returned before the other volumes are tried"
    assert "KernelOnVolume.NoKernel => pass" in find, (
        "a volume without the kernel must fall through to the next volume")


def test_a_volume_without_the_kernel_is_distinguishable_from_a_refusal():
    src = BOOT_MAIN.read_text()
    volume = _fn(src, "load_kernel_from_volume")
    assert "return KernelOnVolume.NoKernel" in volume, (
        "opening the kernel is how 'this is not the volume' is reported")
    assert "return KernelOnVolume.Refused" in volume, (
        "a kernel that is here but unusable must stop the boot")
    # The boot device's volume comes from the LoadedImage protocol.
    own = _fn(src, "boot_volume")
    assert "loaded_image_guid" in own, "boot_volume does not read the LoadedImage protocol"
    assert "device_handle" in own, "boot_volume does not use the boot device's handle"


def test_the_kernel_file_is_read_the_whole_way():
    src = BOOT_MAIN.read_text()
    volume = _fn(src, "load_kernel_from_volume")
    assert "read_exactly(file_read_one, kernel_file" in volume, (
        "the kernel file is still read with one firmware call")
    assert "bytes_to_read" not in volume, (
        "a single Read of file_size bytes has no promise of reading them all")


def test_stages_are_mirrored_and_the_marker_precedes_the_crk_switch():
    """ConOut is the only visible channel before the kernel's console; after
    ExitBootServices it is gone, so the marker must be painted while firmware's
    page tables (which map the framebuffer) are still loaded."""
    main = _efi_main()
    assert "stage(" in main, "efi_main reports no stages on the visible console"
    marker = main.index("paint_kernel_jump_marker()")
    assert marker != -1, "efi_main paints no kernel-jump marker"
    assert main.index("g_console_ok = false") < marker, (
        "ConOut must be off before the marker is the only channel")
    assert marker < main.index("load_page_tables()"), (
        "the marker is painted after the CR3 switch, when the framebuffer is unmapped")
    # The last stage names ExitBootServices; the failure paths name themselves.
    assert "stage(\"exiting boot services\")" in main
