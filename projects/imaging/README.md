# imaging

Image codecs for the Ritz stack: PNG decode and encode, baseline and
progressive JPEG, MJPEG and BMP decode, GIF decode with animation, and VP8
video decode. Every decoder returns the same thing, an `Image` of 8-bit RGBA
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

# `file` is a PNG, JPEG, BMP or GIF read by the caller.
fn show_splash(file: [u8])
    match decode_image(file)
        Ok(img) => blit(img.width, img.height, img.bytes())
        Err(e) => eprint("splash: {e.describe()}\n")
```

| Module | API |
|---|---|
| `imaging.image` | `Image` (`width`, `height`, `bytes()`, `pixel(x, y)`, `set_pixel`, `is_opaque`, `Image.blank(w, h)`, `Image.empty()`, `resize(w, h)`), `Rgba`, `ImageError` (`describe()`), `check_dimensions`, `MAX_DIMENSION`, `MAX_PIXELS` |
| `imaging.decode` | `decode_image(bytes)` picks the decoder by signature; `decode_frames(bytes, limits) -> Result<ImageFrames, ImageError>` keeps an animated GIF's frames, `ImageFrames` (`frames`, `looping`, `ImageFrames.still(image)`), `ImageFrame` (`image`, `delay_ms`), `FrameLimits` (`max_bytes`, `max_frames`); `sniff_format(bytes) -> Option<ImageFormat>`; `format_for_extension(ext) -> Option<ImageFormat>` for a file name |
| `imaging.png_decode` | `png_decode(bytes) -> Result<Image, ImageError>` |
| `imaging.png_encode` | `png_encode(@image) -> Result<Vec<u8>, ImageError>` |
| `imaging.golden` | `matches_golden(@image, path)`, for a test: fails unless `image` is the PNG at `path`; `GOLDEN_BLESS=1` writes it instead |
| `imaging.jpeg_decode` | `jpeg_decode(bytes) -> Result<Image, ImageError>`; `JpegDecoder` (`new()`, `decode_into(bytes, @&image) -> Result<i64, ImageError>`, the bytes used) |
| `imaging.jpeg_markers` | `is_jpeg(bytes)`, `MarkerReader` |
| `imaging.mjpeg` | `MjpegDecoder` (`new()`, `decode_into(packet, @&frame)`); `field_order(bytes) -> FieldOrder` |
| `imaging.bmp_decode` | `bmp_decode(bytes) -> Result<Image, ImageError>` |
| `imaging.bmp_header` | `is_bmp(bytes)`, `parse_bmp_header(bytes) -> Result<BmpHeader, ImageError>` |
| `imaging.gif_decode` | `gif_decode(bytes) -> Result<Image, ImageError>` (the first frame), `is_gif(bytes)`, `Animation.new(bytes)` (`width`, `height`, `looping`, `next() -> Result<Option<GifFrame>, ImageError>`, `next_within(max_pixels)`), `GifFrame` (`image`, `delay_ms`), `Looping` |
| `imaging.vp8_decode` | `Vp8Decoder` (`new()`, `decode(frame) -> Result<bool, ImageError>`, true when the frame is shown; `write_i420(@&out)`, `picture_into(@&image)`, `width()`, `height()`) |
| `imaging.vp8_header` | `parse_frame_tag(frame) -> Result<FrameTag, ImageError>` |
| `imaging.vp8_bool` | `BoolDecoder` (`new(bytes)`, `read(prob)`, `literal(bits)`, `tree(tree, probs)`, `ran_out()`) |
| `imaging.vp8_tables` | `MbMode`, `SubMode` (the prediction modes), the RFC's probability, quantizer and filter tables |
| `imaging.vp8_modes`, `vp8_tokens`, `vp8_recon`, `vp8_plane`, `vp8_inter`, `vp8_loopfilter` | the decoder's stages: modes and motion vectors, residual tokens, macroblock reconstruction, transforms and intra prediction, motion prediction, the loop filter |
| `imaging.gif_lzw` | `lzw_decode(data, min_code_size, pixels) -> Result<Vec<u8>, ImageError>` |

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
point), so the pixels match libjpeg-turbo's byte for byte. A scan that
names table slot 0 or 1 with no DHT for it gets the standard tables of T.81
Annex K, as libjpeg gives it. A progressive file the data cuts short is
drawn from what it holds, once its first scan is whole: the scan in
progress refines the blocks before the cut (an earlier cut is `Truncated`).
Where a file's scans leave AC coefficients unsent (a cut or DC-only file),
libjpeg smooths across blocks and this decoder draws the coefficients as
sent. Lossless, hierarchical, arithmetic-coded, 12-bit and CMYK files are
`Unsupported`, and so is a file with more than 64 scans of one component.

**MJPEG**: each packet is a JPEG, usually without DHT. A packet whose AVI1
APP0 gives polarity 1 or 2 holds an interlaced frame as two JPEGs, one per
field, top field (rows 0, 2, ...) or bottom field first; the fields are
woven into one frame. A player keeps one `MjpegDecoder` and one `Image` and
decodes every packet into it:

```ritz
import imaging.image { Image }
import imaging.mjpeg { MjpegDecoder }

var decoder: MjpegDecoder = MjpegDecoder.new()
var frame: Image = Image.empty()
for packet in packets
    decoder.decode_into(packet, @&frame)?
    present(frame.width, frame.height, frame.bytes())
```

The decoder keeps its tables, sample planes and field images, and the frame
keeps its pixels, so once the first packet has decoded, packets of the same
size and layout allocate nothing (`JpegDecoder.decode_into` does the same for
plain JPEGs).

**BMP decode**: the OS/2 1.x core header (12 bytes) and the Windows INFO,
V2, V3, V4 and V5 headers; 1, 4 and 8-bit palettes, 16-bit (5-5-5 by
default, any masks under BI_BITFIELDS), 24-bit and 32-bit pixels; RLE8 and
RLE4 with end-of-line, end-of-bitmap and delta escapes; rows bottom-up or
top-down (a negative height), each padded to four bytes. A palette colour
is opaque. A bit-field channel of n bits is scaled to 0..255 rounding to
nearest. Alpha comes only from a V4 or V5 header's alpha mask under
BI_BITFIELDS; the spare byte of a 32-bit BI_RGB pixel is ignored. A pixel
an RLE stream skips is transparent black. The OS/2 2.x header (16 or 64
bytes) and JPEG, PNG or alpha-bit-field compression are `Unsupported`; an
RLE run or delta that leaves the image is `BadImageData`, and a stream
without its end-of-bitmap is `Truncated`.

**GIF decode**: GIF87a and GIF89a, global and local colour tables,
interlaced images, LZW with code-size growth, clear codes and the deferred
clear (a full table kept until the encoder clears it). The Graphic Control
Extension gives each frame its transparent index, delay and disposal; the
NETSCAPE2.0 extension gives the loop count (`Looping.Once` without it).
`decode_image` and `gif_decode` return the first frame; `Animation` yields
every frame as the whole canvas, composited the way browsers do it: the
canvas starts transparent, a frame is clipped to it, "restore to
background" clears to transparent and "restore to previous" puts back what
was under the frame. Comments, plain text and other application extensions
are skipped; a file that ends after a whole frame without its trailer ends
the animation there. `decode_frames` is for a viewer: a still is one
frame, an animated GIF its frames up to `limits.max_frames` and
`limits.max_bytes` of pixels (the first always), and a frame that fails to
decode after the first ends the animation there instead of failing the file.
A frame may be larger than its canvas, so `max_bytes` bounds the frames' own
pixels too, and `Animation.next_within` refuses, before decoding it, a frame
that takes them past a total.

```ritz
import imaging.gif_decode { Animation, GifFrame }
import imaging.image { ImageError }

# `file` is a GIF; it must outlive `anim`, which borrows it.
fn play(file: [u8]) -> Result<(), ImageError>
    var anim: Animation = Animation.new(file)?
    loop
        match anim.next()?
            Some(frame) => show(frame.image.bytes(), frame.delay_ms)
            None => return Ok(())
```

**VP8 decode** (RFC 6386): key and inter frames, every version (six-tap or
bilinear motion filters, full-sample motion in version 3), B_PRED and the
whole-macroblock intra modes, split motion vectors, the golden and altref
references with their sign bias, segmentation, the normal and simple loop
filters at any sharpness with the reference and mode deltas, up to eight
token partitions, probabilities kept for one frame or for good, and key
frames that change the size. `decode` takes one frame as a container packet
holds it (an IVF frame, a WebM block); a frame marked not to be shown
updates the references only and returns false. The picture is I420
(`write_i420`, the visible width x height, chroma rounded up), or RGBA8 by
BT.601 studio range (`picture_into`). Every shown picture of the RFC's test
vectors decodes bit-exact. Prediction inside a frame reads unfiltered
samples, motion reads past a reference's edge as its edge samples repeated,
and the near motion vectors are clamped as libvpx clamps them. A partition
whose booleans need more bytes than it has is `Truncated`; after any
refused frame the stream must restart at a key frame (an inter frame until
then is `BadHeader`).

```ritz
import imaging.image { Image, ImageError }
import imaging.vp8_decode { Vp8Decoder }

var decoder: Vp8Decoder = Vp8Decoder.new()
var frame: Image = Image.empty()
for packet in packets
    if decoder.decode(packet)?
        decoder.picture_into(@&frame)?
        present(frame.width, frame.height, frame.bytes())
```

## Limits and hostile input

Decoders treat their input as hostile. A width or height over
`MAX_DIMENSION` (32768) or more than `MAX_PIXELS` (64 Mi) pixels is refused
before anything is allocated; inflated PNG data is capped at exactly the size
the header implies; LZW data is refused before its indices are allocated
when it is too short to hold the frame, and a GIF's canvas is allocated only
once its first frame has decoded, so a caller can refuse `Animation.width` x
`height` first; a JPEG's planes are allocated only when the data after its
first scan header could hold that scan; a progressive JPEG's coefficients take two bytes per sample
of its padded planes; at most 64 scans may code a component, as a scan of a
few bytes can visit every block; every length, code and index is checked
against what is left.
A malformed file returns an `ImageError`, never a crash. `fuzz/decode.ritz`
drives every decoder, the MJPEG decoder and a PNG round trip, `fuzz/gif.ritz` plays
GIFs to the end and holds `decode_frames` to its budget; `./rz test imaging` replays their corpora and findings, and
`./rz fuzz imaging <target>` runs a campaign.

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
checked against libjpeg-turbo's own decode; the MJPEG ones are Pillow
files with their DHT taken out and an AVI1 APP0 put in, and a field pair's
expected frame weaves libjpeg-turbo's decode of each field. The progressive
ones are `jpegtran` transcodes of them with scan scripts, and one `cjpeg
-progressive` file, each checked against the decode of its baseline twin. The BMP
fixtures come from a reference encoder in `tools/make_bmp_fixtures.py`
(standard library only), from known pixels, so their expected RGBA follows
from the format; they cover every depth and header, bit fields, RLE
escapes, top-down rows and each way a file can be malformed. The GIF
fixtures come from a reference LZW encoder and compositor in
`make_fixtures.py`, Pillow decoding each as a cross-check; they cover both
versions, local tables, transparency, interlacing, a frame overhanging the
canvas, a 256-colour image that fills the code table under each clear
regime, a four-frame animation with each disposal, and each way a file can
be malformed. `make_fixtures.py gif` rewrites only those.

`test/fixtures/vp8` holds fourteen of the RFC 6386 test vectors
(`tools/make_vp8_fixtures.py`, which needs a clone of the vectors and an
ffmpeg): each IVF file with the CRC-32 of every shown frame's I420, taken
from ffmpeg's decode once that matches every frame's MD5 in the vector's
own `.md5`. Between them they reach every path of the decoder but two no
vector takes: the golden frame copied from the altref, and a key frame
that keeps segmentation without sending a segment map;
`test/support/ivf.ritz` reads the IVF frames. `./rz fuzz imaging vp8`
fuzzes a key frame and the frame after it.
