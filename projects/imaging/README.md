# imaging

Image codecs for the Ritz stack: PNG decode and encode, baseline JPEG
decode, and GIF decode with animation. Every decoder returns the same thing, an `Image` of 8-bit RGBA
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

# `file` is a PNG, JPEG or GIF read by the caller.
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
| `imaging.gif_decode` | `gif_decode(bytes) -> Result<Image, ImageError>` (the first frame), `is_gif(bytes)`, `Animation.new(bytes)` (`width`, `height`, `looping`, `next() -> Result<Option<GifFrame>, ImageError>`), `GifFrame` (`image`, `delay_ms`), `Looping` |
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

**JPEG decode**: baseline and extended sequential Huffman (SOF0, SOF1),
8-bit, greyscale or YCbCr, any integral sampling factors (4:4:4, 4:2:2,
4:2:0, ...), interleaved or not, with restart intervals. The IDCT, the
chroma upsampling and the colour conversion are libjpeg's (islow, fancy
upsampling, jdcolor.c's fixed point), so the pixels match libjpeg-turbo's
byte for byte. Progressive, lossless, hierarchical, arithmetic-coded,
12-bit and CMYK files are `Unsupported`.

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
the animation there.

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

## Limits and hostile input

Decoders treat their input as hostile. A width or height over
`MAX_DIMENSION` (32768) or more than `MAX_PIXELS` (64 Mi) pixels is refused
before anything is allocated; inflated PNG data is capped at exactly the size
the header implies; LZW data is refused before its indices are allocated
when it is too short to hold the frame, and a GIF's canvas is allocated only
once its first frame has decoded, so a caller can refuse `Animation.width` x
`height` first; every length, code and index is checked against what is left.
A malformed file returns an `ImageError`, never a crash. `fuzz/decode.ritz`
drives the PNG and JPEG decoders and a PNG round trip, `fuzz/gif.ritz` plays
GIFs to the end; `./rz test imaging` replays their corpora and findings, and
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
checked against libjpeg-turbo's own decode. The GIF fixtures come from a
reference LZW encoder and compositor in the same script, Pillow decoding
each as a cross-check; they cover both versions, local tables,
transparency, interlacing, a frame overhanging the canvas, a 256-colour
image that fills the code table under each clear regime, a four-frame
animation with each disposal, and each way a file can be malformed.
`make_fixtures.py gif` rewrites only those.
