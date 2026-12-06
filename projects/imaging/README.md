# imaging

Image codecs for the Ritz stack: PNG decode and encode, and baseline and
progressive JPEG decode. Every decoder returns the same thing, an `Image` of 8-bit RGBA
pixels, so Indium's splash and wallpaper, Prism's compositor and Tempest's
renderer handle one pixel format. It is a package of its own, not part of
ritzlib, and depends on ritzlib and on `squeeze` for zlib.

## Using it

```toml
# ritz.toml
[dependencies]
imaging = { path = "../imaging" }
```

```ritz
import imaging.decode { decode_image }
import imaging.image { Image }

# `file` is a PNG or JPEG read by the caller.
fn show_splash(file: [u8])
    match decode_image(file)
        Ok(img) => blit(img.width, img.height, img.bytes())
        Err(e) => eprint("splash: {e.describe()}\n")
```

| Module | API |
|---|---|
| `imaging.image` | `Image` (`width`, `height`, `bytes()`, `pixel(x, y)`, `set_pixel`, `is_opaque`, `Image.blank(w, h)`), `Rgba`, `ImageError` (`describe()`), `check_dimensions`, `MAX_DIMENSION`, `MAX_PIXELS` |
| `imaging.decode` | `decode_image(bytes)` picks the decoder by signature; `sniff_format(bytes) -> Option<ImageFormat>` |
| `imaging.png_decode` | `png_decode(bytes) -> Result<Image, ImageError>` |
| `imaging.png_encode` | `png_encode(@image) -> Result<Vec<u8>, ImageError>` |
| `imaging.jpeg_decode` | `jpeg_decode(bytes) -> Result<Image, ImageError>`, `is_jpeg(bytes)` |

`Image.bytes()` is `width * height * 4` bytes, rows top to bottom, no
padding: pixel (x, y) starts at `(y * width + x) * 4`, in R, G, B, A order,
straight (not premultiplied) alpha. The image owns its pixels; the input
bytes are only borrowed.

## What each codec reads and writes

**PNG decode**: every colour type (grey, RGB, palette, grey+alpha, RGBA) at
every bit depth the spec allows (1, 2, 4, 8, 16), sequential or Adam7,
tRNS transparency, IDAT split over any number of chunks. Ancillary chunks
other than tRNS are skipped; an unknown critical chunk is refused. A 16-bit
sample keeps its high byte; a 1, 2 or 4-bit grey is scaled to 0..255. Every
chunk CRC is checked.

**PNG encode**: 8-bit RGB when every pixel is opaque, otherwise 8-bit RGBA;
sequential rows, each with the filter that minimises the sum of absolute
differences; one IDAT, deflated by squeeze.

**JPEG decode**: baseline and extended sequential Huffman (SOF0, SOF1) and
progressive Huffman (SOF2: spectral selection and successive approximation,
DC scans interleaved or not), 8-bit, greyscale or YCbCr, any integral
sampling factors (4:4:4, 4:2:2, 4:2:0, ...), interleaved or not, with
restart intervals in any scan. The IDCT, the chroma upsampling and the
colour conversion are libjpeg's (islow, fancy upsampling, jdcolor.c's fixed
point), so the pixels match libjpeg-turbo's byte for byte. A progressive
file the data cuts short is drawn from what it holds, once its first scan
is whole: the scan in progress refines the blocks before the cut (an
earlier cut is `Truncated`). Where a file's scans leave AC coefficients
unsent (a cut or DC-only file), libjpeg smooths across blocks and this
decoder draws the coefficients as sent. Lossless, hierarchical, arithmetic-coded, 12-bit and
CMYK files are `Unsupported`.

## Limits and hostile input

Decoders treat their input as hostile. A width or height over
`MAX_DIMENSION` (32768) or more than `MAX_PIXELS` (64 Mi) pixels is refused
before anything is allocated; inflated PNG data is capped at exactly the size
the header implies; a progressive JPEG's coefficients take two bytes per
sample of its padded planes; every length and index is checked against what is left.
A malformed file returns an `ImageError`, never a crash. `fuzz/decode.ritz`
drives both decoders and a PNG round trip; `./rz test imaging` replays its
corpus and findings, and `./rz fuzz imaging decode` runs a campaign.

## Tests and fixtures

```bash
./rz test imaging
```

`test/fixtures` is written by `tools/make_fixtures.py` (needs Pillow; see
its header). The PNG fixtures come from a small reference encoder in that
script, from known sample values, so their expected RGBA follows from the
spec rather than from another decoder; they cover every colour type and
depth, tRNS, Adam7, each filter, and each way a file can be malformed.
`indium_splash.png` is a 1920x1080 Pillow-written splash, checked by the
SHA-256 of its RGBA. The JPEG fixtures are Pillow (libjpeg-turbo) files,
checked against libjpeg-turbo's own decode. The progressive ones are
`jpegtran` transcodes of them with scan scripts, and one `cjpeg -progressive`
file, each checked against the decode of its baseline twin.
