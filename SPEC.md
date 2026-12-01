# Tessera symbology, draft v0.2

Status: brainstorm draft, not frozen. License: BSD 3-Clause (`LICENSE`).
v1 protects the data with LDPC and keeps Reed-Solomon for the header (Appendix A). Until the LDPC family is specified (open question 1), sections 7.2 to 7.4 describe the Reed-Solomon draft, and symbols written by the draft will not decode with v1 readers.
"Tessera" is a working name (see [open questions](#13-open-questions-and-decision-gates)).

## 1. Scope

Tessera is a 2D matrix symbology that carries an arbitrary byte payload.
The symbol size has no practical limit: the capturing camera sensor is the limit.

Goals:

- Rectangular symbols from 25×25 modules (29×29 in P3 and P8) up to 2^32 − 1 modules per side and fewer than 2^53 modules in total.
- Three palettes: 2 levels (1 bit per module), 3 levels (1.5 bits), 8 colors (3 bits).
- Error correction from 6.25% to 50% parity, never more than 2× the raw area.
- Built in payload compression.
- Declared holes for logos or text, which cost no error correction.
- A spec small enough to implement from scratch in any language with a deflate and a brotli library.

Non goals:

- Competing with QR Code for short URLs. QR wins there by being in every phone camera.
- Multi frame and multi capture transfer in v1. See [open questions](#13-open-questions-and-decision-gates).

## 2. Conventions

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are to be read as in RFC 2119.

- All arithmetic is on non negative integers. `a / b` is floor division. `ceil(a / b)` is `(a + b - 1) / b`.
- `W × H` MUST be less than 2^53, so every value in this spec is exact in 64 bit integers and in double precision floats (JS numbers). Implementations MUST compute products and sums such as `x + w` in 64 bits.
- Multi byte integers are big endian, the CRC included.
- Bits are taken MSB first from each byte.
- Coordinates are `(x, y)` in modules, origin at the top left module, x to the right, y down.
- A rectangle `[x0, x1] × [y0, y1]` includes both ends.
- `W` and `H` are the symbol width and height in modules, excluding the quiet zone.
- `N` is the header length in bytes and `nh` the hole count (section 6).

## 3. Symbol overview

```
x: 0     8           8+N  +4                     W-9 W-8   W-1
   +-----+------------+----+  . . . . . . . . . . . +-------+
   |  F  |  header A  |pal |   data                 |   F   |   rows 0..7
   +-----+------------+----+                      +-+-------+
         | timing row 8    |      a               |t| hdr B |   rows 8..8+N-1
   |                                              |t|  pal  |   rows 8+N..8+N+3
   |   a          a  +----------+  a              +-+-------+
   |                 |   hole   |                         |
   |   a          a  +----------+  a          a           |
   +-----+                                                |
   |  F  |   data               a                 [c]     |   rows H-8..H-1
   +-----+------------------------------------------------+

F    finder pattern with separator (8×8)
pal  palette block of 2×2 swatches, P3 and P8 only
t    timing track
c    corner alignment pattern at (W-7, H-7)
a    alignment pattern (5×5), on a grid of about 32 modules
N    header length in bytes: 8, more with holes or 32 bit dimensions (section 6)
```

## 4. Geometry

### 4.1 Quiet zone

The symbol MUST be surrounded by a quiet zone at least 1 module wide, in palette symbol 0.
Writers SHOULD use 4 modules for print and camera capture, where the surroundings are unknown.
An inverted P2 symbol (section 5.1) inverts the quiet zone too.

### 4.2 Finder patterns

Three finder patterns sit at the top left, top right and bottom left corners.
Each is 7×7 modules: a dark 7×7 ring, a light 5×5 ring and a dark 3×3 center (ratio 1:1:3:1:1 along any center line).
Each corner reserves 8×8 modules, the finder plus a light separator on its two sides that face the symbol:

| corner | reserved | finder |
|---|---|---|
| top left | `[0, 7] × [0, 7]` | `[0, 6] × [0, 6]` |
| top right | `[W-8, W-1] × [0, 7]` | `[W-7, W-1] × [0, 6]` |
| bottom left | `[0, 7] × [H-8, H-1]` | `[0, 6] × [H-7, H-1]` |

### 4.3 Header bands

The two header copies are orthogonal, so no straight line defect (a dead print nozzle, a crease, a rolling shutter band) can destroy both, and they sit at opposite top corners.

The band length `G` is `N` for P2, and `N + 4` for P3 and P8, which add a palette block.
P2 needs none: the finders and timing tracks already show both levels.

Band A, horizontal, reserves `[8, G+7] × [0, 8]`:

- Column `8 + i` (`i < N`), rows 0 to 7, holds header byte `i`, MSB at row 0.
- P3 and P8: columns `8+N` to `8+N+3`, rows 0 to 7, hold the palette block: swatch `k` (`k = 0..7`) is the 2×2 square at column `8 + N + 2*(k mod 2)`, row `2*(k/2)`.
- Row 8 is the timing track: module `(x, 8)` is dark when `x` is even.

Band B, vertical, reserves `[W-9, W-1] × [8, G+7]`:

- Row `8 + i` (`i < N`), columns `W-8` to `W-1`, holds header byte `i`, MSB at column `W-8`.
- P3 and P8: rows `8+N` to `8+N+3`, columns `W-8` to `W-1`, hold the palette block: swatch `k` is the 2×2 square at row `8 + N + 2*(k mod 2)`, column `W - 8 + 2*(k/2)`.
- Column `W-9` is the timing track: module `(W-9, y)` is dark when `y` is even.

Header bits use palette symbol 0 for 0 and the darkest symbol for 1.
A reader of a module grid reads any nonzero symbol in a header module as 1.
Swatch `k` shows palette symbol `k mod size`, where size is 2, 3 or 8.

The symbol MUST satisfy `W >= G + 17` and `H >= G + 17`: without holes, at least 25×25 in P2 and 29×29 in P3 and P8.

### 4.4 Alignment patterns

An alignment pattern is 5×5 modules centered at `(x, y)`: a dark 5×5 ring, a light 3×3 ring and a dark center.
The four corner modules of the light ring carry the pattern's grid index `(i, j)`, dark for 1:

| module | `(x-1, y-1)` | `(x+1, y-1)` | `(x-1, y+1)` | `(x+1, y+1)` |
|---|---|---|---|---|
| bit | bit 1 of `i mod 4` | bit 0 of `i mod 4` | bit 1 of `j mod 4` | bit 0 of `j mod 4` |

The light modules on the center lines stay light, so the 1:1:1:1:1 cross section is unchanged.
The index lets a reader detect a slip by one grid period after an occlusion or a blur gap.

Grid positions along an axis of length `A` (`A = W` for x, `A = H` for y):

```
S    = 32
span = A - 13
n    = max(1, (span + S/2) / S)
c_i  = 6 + (2*i*span + n) / (2*n)      for i = 0..n
```

This gives `c_0 = 6` and `c_n = A - 7`.

Let `x_i` (`i = 0..n_W`) be the positions for `A = W`, and `y_j` (`j = 0..n_H`) those for `A = H`.
The pattern with index `(i, j)` is centered at `(x_i, y_j)`.
The corner pattern, index `(n_W, n_H)` at `(W-7, H-7)`, is never omitted and gives the fourth corner for perspective correction.
Every other pattern is omitted when its footprint `[x-2, x+2] × [y-2, y+2]` intersects a finder corner, a band, the corner pattern or a hole.

### 4.5 Holes

A hole is a rectangle `(hx, hy, hw, hh)` with `hw >= 1` and `hh >= 1`, covering `[hx, hx+hw-1] × [hy, hy+hh-1]`.

- A symbol MAY declare up to 3 holes.
- Holes MUST lie inside the symbol.
- Holes MUST NOT intersect a finder corner, a band, the corner pattern or each other.
- The holes together MUST NOT cover more than a quarter of `W × H`.
- Hole records MUST be sorted by `hy`, then `hx`.

The content of a hole is not part of the symbol: it MAY hold any artwork, text or a logo.
Writers SHOULD keep a light margin of at least 1 module inside the hole edge, around the artwork.

### 4.6 Data modules

Every module that is not in a finder corner, a band, a hole or an alignment pattern (the corner pattern included) is a data module.
Data modules are ordered by cells of 4×2 modules, so each byte covers a compact patch:
sort by `(y / 2, x / 4, y mod 2, x mod 4)`.
`M` is the number of data modules.

## 5. Palettes

In every palette, symbol 0 is light (no ink) and the highest symbol is dark (full ink).
Finders, separators, timing tracks, alignment patterns, header bytes and the quiet zone use only these two.
A data module symbol outside the palette, such as 2 in a P2 symbol, is an erasure.

### 5.1 P2: two levels (code 0)

1 bit per module: 0 light, 1 dark.
Any two colors MAY be used whose luminance differs enough; provisional minimum: 40 in CIE L*.
A P2 symbol MAY be rendered inverted (light on dark); readers SHOULD accept both.

### 5.2 P3: three levels (code 1)

Levels 0 light, 1 mid, 2 dark.
Pair `q` is data modules `2q` and `2q+1` in the order of section 4.6.
It carries 3 bits, by a 3 bit Gray code around the 3×3 grid of level pairs, center excluded; the leftmost digit is the first bit in the stream:

| bits | 000 | 001 | 011 | 010 | 110 | 111 | 101 | 100 |
|---|---|---|---|---|---|---|---|---|
| (first, second) | (0,0) | (0,1) | (0,2) | (1,2) | (2,2) | (2,1) | (2,0) | (1,0) |

A one level error in one module flips one bit, or lands on (1,1), which readers MUST treat as an erasure.
If `M` is odd, the last data module is level 0.

The levels are defined by measured luminance, not by ink coverage: the mid level SHOULD lie within 8 L* of the middle of the light and dark levels, and light and dark SHOULD differ by at least 60 L* (provisional values, to be set by measurement).
Any hue with that contrast works; yellow on white does not.
On screens, a 50% alpha composited in sRGB gives about the right mid level.
In print a mid tint is halftoned, which costs more area than P3 gains, so printed P3 SHOULD use a solid grey spot ink.
0% coverage shows the substrate, so P3 MUST NOT be used over a textured or non uniform background.

### 5.3 P8: eight colors (code 2)

3 bits per module, one per ink: bit 2 cyan, bit 1 magenta, bit 0 yellow, 1 = ink.
The colors are the corners of the RGB cube, so each bit maps to one camera channel (cyan absorbs red, magenta green, yellow blue):

| index | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| color | white | yellow | magenta | red | cyan | green | blue | black |
| sRGB | FFFFFF | FFFF00 | FF00FF | FF0000 | 00FFFF | 00FF00 | 0000FF | 000000 |

Every P8 color prints as a solid overprint without halftoning.
Writers SHOULD print index 7 as a CMY overprint, not K, so each channel stays a binary plane on one plate, and SHOULD turn trapping off.
Each index also has a distinct luminance, so readers recover part of the information from luminance at full resolution when chroma is subsampled.
P8 needs near white illumination.

## 6. Format header

The header carries everything a reader needs to locate the data modules.
Symbols up to 4095 modules per side without holes need only part A.

Part A, 4 bytes:

| byte | bits | field |
|---|---|---|
| 0 | 7..6 | version: `01` for this spec, `00` reserved, `10` and `11` for future revisions, which may redefine everything after these 2 bits |
| 0 | 5..4 | palette: `00` P2, `01` P3, `10` P8, `11` reserved |
| 0 | 3..2 | ECC level: `00` E6, `01` E12, `10` E25, `11` E50 |
| 0 | 1..0 | hole count `nh`, 0..3 |
| 1..3 | | `W` in the high 12 bits, `H` in the low 12 bits |

Part A is followed by 4 Reed-Solomon parity bytes over part A (section 7.3), 8 bytes in total.

A symbol is wide when `W` or `H` exceeds 4095.
A wide symbol writes 0 in both 12 bit fields and carries its size in part B.

Part B is present when the symbol is wide or `nh > 0`. Its data is, in order:

- for a wide symbol, `W` and `H` as u32;
- `nh` hole records (`hx`, `hy`, `hw`, `hh`), as u16, or as u32 in a wide symbol.

Part B data is followed by as many RS parity bytes as it has data bytes.
So `N = 8 + 16*nh`, or `N = 24 + 32*nh` for a wide symbol.

Header parity is computed first, then the `N` header bytes are XORed with scrambler output bytes 0 to `N-1` (section 7.5, starting from the seed), so a uniform band never decodes as a valid header.
Both bands carry the same `N` bytes.

Readers MUST reject a header with an unknown version, palette code 3, only one 12 bit size field at 0, a wide size with both `W` and `H` at most 4095, `W` or `H` that do not match the sampled grid or are below the minimum of section 4.3, `W × H` of 2^53 or more, `K < 7` (section 7.2), or holes that break section 4.5.

## 7. Data encoding

Encoding runs in this order: content stream (7.1), split into blocks (7.2), Reed-Solomon parity per block (7.3), interleave (7.4), scramble (7.5), map to modules (7.6).

### 7.1 Content stream

| field | size | meaning |
|---|---|---|
| content byte | 1 | bits 7..6 codec, bits 5..4 kind, bits 3..0 zero |
| encoded length | 1..8 | payload length as encoded, unsigned LEB128, minimal |
| decoded length | 1..8 | payload length after decoding, unsigned LEB128, minimal |
| payload | encoded length | the payload, encoded with the codec |
| CRC | 4 | CRC-32 (as zlib `crc32`) of the decoded payload |
| padding | rest | `0x00` up to the data capacity `K` |

Codec: `00` none, `01` deflate-raw (RFC 1951), `10` brotli (RFC 7932), `11` reserved.
Kind: `00` binary, `01` UTF-8 text, `10` typed, `11` reserved.
A typed payload is one length byte `L`, then `L` bytes of RFC 6838 media type in ASCII (for example `image/avif`), then the content.
The decoded length and the CRC cover all of it.

Readers:

- MUST reject reserved values, nonzero reserved bits, and length fields that run past `K` together with the CRC.
- MUST reject a typed media type that runs past the end of the payload or is not ASCII.
- MUST implement all three codecs.
- MUST stop decoding when the output exceeds the decoded length, and MUST reject output whose length differs from it. For codec none both lengths MUST be equal.
- MUST reject a compressed payload that is not exactly one complete stream: truncated, or followed by trailing bytes.
- MUST verify the CRC and MUST reject a mismatch.
- MUST reject invalid UTF-8 for kind text, and MUST NOT strip a BOM. Writers SHOULD NOT write one.
- MUST ignore the padding content.

Brotli streams MUST NOT use the large window extension.
The CRC covers the decoded payload on purpose: it also catches a faulty decompressor, which matters for a standard with independent implementations in many languages.

### 7.2 Capacity and blocks

```
T   = M          for P2
T   = (M/2) * 3  for P3
T   = 3 * M      for P8
C   = T / 8                                total codeword bytes
B   = ceil(C / 255)                        number of RS blocks
n_i = C/B + (1 if i < C mod B else 0)      length of block i, i = 0..B-1
p_i = ceil(n_i * 2^level / 16)            parity bytes of block i, level code 0..3
k_i = n_i - p_i                            data bytes of block i
K   = sum of k_i                           data capacity
```

A symbol with `K < 7` is invalid.
The content stream, padded to `K`, is split in order: block 0 takes the first `k_0` bytes, block 1 the next `k_1`, and so on.

Per block, errors `e` and erasures `s` are corrected when `2e + s <= p_i`.
A symbol fails when any block fails, so large symbols tolerate less random damage than one block:

| level | parity | max per block, errors | max per block, erasures | iid byte errors at 1% symbol failure, 1 block / 100 / 11000 blocks |
|---|---|---|---|---|
| E6 | 1/16 | 3.125% | 6.25% | 1.4% / 0.7% / 0.4% |
| E12 | 1/8 | 6.25% | 12.5% | 3.5% / 2.3% / 1.6% |
| E25 | 1/4 | 12.5% | 25% | 8.5% / 6.4% / 5.1% |
| E50 | 1/2 | 25% | 50% | 19.4% / 16.2% / 14.0% |

`tools/capacity.py` computes the random error tolerance for any symbol.

### 7.3 Reed-Solomon

The header uses this code in v1. For the data, v1 replaces it with LDPC (open question 1).

The field is GF(2^8) with primitive polynomial `x^8 + x^4 + x^3 + x^2 + 1` (0x11D) and generator element α = 2.
For `p` parity bytes the generator polynomial is `g(x) = (x - α^0)(x - α^1)...(x - α^(p-1))`.
Codewords are systematic: the data bytes, then the remainder of `data(x) · x^p` divided by `g(x)`, highest degree first.
This is the same code as QR Code, so QR Reed-Solomon encoders can be reused.
Readers need an errors and erasures decoder, which most QR decoders (ZXing, jsQR) do not have.

### 7.4 Interleaving

Codewords are interleaved by byte, block cyclic, as in QR Code:

```
for j in 0 .. max(n_i) - 1:
    for i in 0 .. B - 1:
        if j < n_i: emit byte j of codeword i
```

### 7.5 Scrambler

The scrambler is xorshift32 with seed `0x2545F491`.
Each output byte is produced by one step:

```
s ^= s << 13   (mod 2^32)
s ^= s >> 17
s ^= s << 5    (mod 2^32)
output s & 0xFF
```

The first 8 output bytes are `3A AB AC 26 AF 23 1A 71`.

The data bit stream is the `C` interleaved bytes followed by `T - 8C` zero bits.
Byte `i` of the bit stream (the last one padded to 8 bits) is XORed with scrambler output byte `i`, counting from the seed: the header and the data each start their own sequence at the seed.
All parity, the header's included, is computed before scrambling.
There is no mask selection: the scrambler makes every symbol statistically uniform, which also gives readers every palette color in every neighborhood for local calibration.

### 7.6 Module mapping

The first `T` scrambled bits are mapped to data modules in the order of section 4.6:

- P2: one bit per module.
- P3: three bits per module pair, by the table in section 5.2.
- P8: three bits per module, the first bit is bit 2 (cyan) of the palette index.

## 8. Reading (informative)

1. Find the three finders by their 1:1:3:1:1 ratio, in either polarity.
2. Read the timing track of band A to get the module pitch. Decode part A, then part B, each from band A, then from band B, then from both combined: bytes where the copies disagree become erasures, or soft values when reading an image.
3. Try the mirrored interpretation when no header decodes.
4. Read part B, when present, along the timing track. With `W` and `H` known, refine the pitch from the finder distances.
5. Predict all alignment pattern positions from the finders and the corner pattern, then refine from the nearest known patterns outward, checking each grid index. This handles perspective, lens distortion and non flat surfaces.
6. Calibrate the palette from the swatches, then track it locally with the data modules themselves (the scrambler makes every color appear everywhere), which handles uneven lighting. For P8, estimate a position offset per color channel, which covers plate misregistration and lateral chromatic aberration.
7. Mark modules whose color is ambiguous as erasures. Erasures cost one parity byte, errors cost two.
8. Unscramble, deinterleave, decode the RS blocks, parse the content stream, decompress within the decoded length, verify the CRC.

If band A and band B decode to different valid headers, a reader MAY try both; the CRC decides.

## 9. Writing and rendering (informative)

- Encode the payload with every codec and keep the smallest, `none` included. Use zopfli for deflate-raw and quality 11 for brotli.
- Pick the smallest `W × H` with the requested aspect ratio, palette, level and holes whose capacity `K` fits the content stream. `tools/capacity.py` implements the layout and capacity rules.
- Writers SHOULD raise the ECC level when the content stream still fits the same `W × H`.
- Creator tools SHOULD take holes as fractions of the symbol size, so they scale with it.
- A symbol for photos SHOULD match the sensor aspect ratio (4:3); screens and projectors suit 16:9.
- E25 is a sensible default. E6 suits screen captures, scans and lossless images, E12 clean print, E50 rough surfaces and outdoor use.
- Holes cost only their area and 16 header bytes each (32 in a wide symbol), no parity.
- Symbols for machines at 1 pixel per module need a lossless image format: PNG allows 2^31 − 1 pixels per side, JPEG and lossy WebP destroy single pixel modules.
- Screens and projectors SHOULD show the symbol at an integer number of device pixels per module, without resampling.
- Single chip DLP projectors and PWM dimmed screens produce color bands on rolling shutter cameras; prefer 3 chip or laser projectors, and readers SHOULD expose for at least one frame period.

## 10. Content and security

The symbology carries bytes, a kind and an optional media type, nothing else: there are no URI shortcuts.
The brotli dictionary already compresses common URI parts (Appendix B).
App deep links SHOULD use https universal links (or app links), which open the app when installed and a web page otherwise.

Readers:

- MUST bound the decoded size by the declared decoded length and by their own limit.
- MUST show a URI in full and MUST get explicit user confirmation before opening it.
- MUST NOT open `javascript:`, `data:`, `file:` or `intent:` URIs.
- SHOULD warn about bidirectional control characters and mixed script hostnames in text.
- MUST NOT execute binary payloads; they MAY offer to save them.

## 11. Conformance

Writer conformance: for the same content stream bytes, `W`, `H`, palette, level and holes, every writer MUST produce the identical module grid, with 0 in every hole module.
Codec output is not required to be identical across writers.

Reader conformance:

- A reader MUST decode every test vector module grid, including the variants with injected errors and erasures within the bounds of section 7.2.
- It MUST support all palettes, codecs, holes and mirrored grids. A mirror image read with the finders in their normal orientation gives the transposed grid.
- It MUST accept symbols up to 4096×4096 modules and decoded payloads up to 16 MiB. It MAY accept larger ones.
- Image capture quality is not a conformance matter; a grading method is an open question.

Test vectors live in `vectors/vectors.json`, described in `vectors/README.md`.

## 12. Capacity

Payload bytes with codec none, by symbol size, from `tools/capacity.py --table`:

| W × H | P2 data | P2 E6 | P2 E25 | P2 E50 | P3 E25 | P8 E6 | P8 E25 | P8 E50 | E25 iid byte / P2 module errors |
|---|---|---|---|---|---|---|---|---|---|
| 25 × 25 | 42.2% | 23 | 17 | 9 | - | - | - | - | 4.05% / 0.52% |
| 29 × 29 | 57.1% | 49 | 38 | 23 | 50 | 134 | 107 | 69 | 5.02% / 0.64% |
| 64 × 64 | 88.1% | 412 | 328 | 216 | 486 | 1233 | 981 | 651 | 7.74% / 1.00% |
| 177 × 177 | 96.3% | 3522 | 2817 | 1872 | 4208 | 10557 | 8442 | 5616 | 6.91% / 0.89% |
| 256 × 192 | 96.3% | 5521 | 4417 | 2943 | 6609 | 16585 | 13227 | 8817 | 6.87% / 0.89% |
| 800 × 600 | 97.4% | 54732 | 43692 | 29199 | 65594 | 164224 | 131200 | 87365 | 6.14% / 0.79% |
| 1600 × 1200 | 97.5% | 219212 | 175148 | 116575 | 262778 | 657663 | 525567 | 349493 | 5.71% / 0.73% |
| 3200 × 2400 | 97.5% | 877232 | 701024 | 466206 | 1051561 | 2631707 | 2103131 | 1398513 | 5.33% / 0.68% |
| 8000 × 6000 | 97.5% | 5485239 | 4383591 | 2914764 | 6575348 | 16455718 | 13150774 | 8744318 | 4.90% / 0.63% |

QR version 40 (177 × 177) holds 2953 bytes at L and 2331 at M.
At equal parity the Tessera layout holds about 2% more than QR: the gains come from color, compression and size, not from the layout.

What one capture can hold, with a 4:3 symbol at 90% of the frame height, 3 pixels per module for P2 and 4.5 for P8:

| capture | P2 symbol | P2 E25 | P8 symbol | P8 E25 |
|---|---|---|---|---|
| 1080p video frame | 432 × 324 | 12.7 KB | 288 × 216 | 16.8 KB |
| 4K video frame | 864 × 648 | 51.0 KB | 576 × 432 | 67.9 KB |
| 12 MP still | 1200 × 900 | 98 KB | 800 × 600 | 131 KB |

These are best cases on a tripod.
Handheld captures need 4 to 5 pixels per module for P2 and 6 to 8 for P8.
48 MP and 200 MP phone sensors bin to about 12 MP, and phone lenses rarely resolve more.
JPEG and HEIC store chroma at half resolution, so P8 beats P2 per sensor pixel only below about 5.2 pixels per module.
Brotli compresses text and JSON by 4× to 15× (Appendix B).

A 4K projector at 2 pixels per module shows a 1920 × 1080 symbol: 189 KB in P2 E25, 568 KB in P8 E25.
Capturing it in one shot takes about 42 MP of effective resolution.
Beyond one capture, the size limit becomes the number of captures (open question 6).

## 13. Open questions and decision gates

1. **LDPC code family.** Decided: v1 protects the data with LDPC and keeps Reed-Solomon for the header (Appendix A). Open: a specifiable quasi cyclic family with a dual diagonal (IRA) or protograph structure, fixed shift tables per level, a deterministic lifting and shortening rule, a linear time encoder, and a check of every lifting size with `tools/ecc_sim.py`. Candidates: our own tables, or CCSDS AR4JA and C2 (the NASA/Caltech ARA patent US 7,343,539 is listed as expired; verify freedom to operate). Avoid 5G NR LDPC (licensed patents). Readers must output per module confidence and flag glare and smudges as erasures. The capture bench must confirm that real errors are mostly soft and flaggable rather than confident bursts such as grid slips or JPEG blocks; if not, revisit.
2. **Name.** `Data Matrix`, `Grid Matrix` and `Ultracode` are existing symbologies. `QR Code` is a DENSO WAVE trademark, so names with QR (QR2, QRZ, dataQR, byteQR) invite trouble; QRZ is also a well known ham radio site. `ByteMatrix` is a ZXing class. `Tessera` collides with Tessera Technologies (now Adeia), Google's transparency log library and Tessera Labs, but stays for now. Screened alternatives, free on npm and PyPI: intarsia (no collision found), chromatrix (two games), cosmati.
3. **Interleaver.** Block cyclic beats a golden ratio stride and a random permutation under 2D burst damage, but it degrades when the bytes per cell row share a large factor with `B`. A 2D lattice assignment over cells is slightly better on column bands, but its blocks come out unequal and above 255 bytes, so it would need a balancing step. Decide with `tools/burst_sim.py` on the final layout.
4. **Finder ratio.** The finders match QR Code, so phone QR scanners will lock on and silently fail. That is harmless alone, but it may disturb a bootstrap QR code placed in a hole (README). Test, and change the ratio if needed.
5. **P27 palette** (3 levels per CMY channel, 4.75 bits per module) for palette code 3, once P8 reading is proven.
6. **Multi capture, after v1.** v1 covers single captures. Stitching several photos of one huge symbol (a building wall) or a fountain coded multi frame stream for screens can follow as an extension. The alignment grid indices are the first step for stitching.
7. **Alignment spacing.** Fixed `S = 32` costs about 2.5% of the area. Decide by reader tests on curved and handheld captures.
8. **Conformance suite.** Negative vectors (reserved values, bad lengths, CRC mismatch, decompression bombs, invalid headers), damage at the exact bound and mixed errors and erasures, header damage in both bands and in part B, blocks with unequal parity, wide P3 and P8, 3 holes, and a 4096×4096 vector.
9. **Grading and corpus.** A print and display grading method (like ISO/IEC 15415) and a synthetic capture corpus: blur, noise, JPEG with 4:2:0 chroma, perspective, color cast.

## Appendix A. Rationale and prior art

- **QR Code (ISO/IEC 18004):** capped at 177 × 177 modules, no color, a logo eats error correction, URL era encoding modes, selectable masks that every writer must evaluate.
- **rMQR (ISO/IEC 23941) and DMRE (ISO/IEC 21471):** rectangular QR and Data Matrix variants, small sizes only.
- **Han Xin (ISO/IEC 20830):** up to 189 × 189 modules, mono.
- **JAB Code (ISO/IEC 23634, free as BSI TR-03137, LGPL reference implementation):** the closest prior art: 4 or 8 colors (up to 256 in the BSI profile), LDPC, rectangles. Capped at 145 modules per side, with docked secondary symbols beyond that, and almost no reader support. A better format does not get adopted by itself: the reader story in the README matters more.
- **Microsoft HCCB:** color, discontinued.
- **libcimbar:** color icon cells, Reed-Solomon, zstd and a fountain code for animated screen to phone transfer, about 100 KB/s. Not a print format and not a standard.
- **PaperBack:** about 500 KB per A4 page at 600 dpi with Reed-Solomon, for flatbed scanners, not cameras.
- **Why a scrambler and no masks:** one deterministic step instead of mask evaluation in every writer; compressed payloads are already random.
- **Why block cyclic interleaving and 4×2 cells:** compact bytes limit how many bytes a blob of damage touches, and block cyclic spreads them evenly over the blocks.
- **Why orthogonal header bands with timing:** a single straight defect must not kill both copies, and the header is read before the geometry is known.
- **Why LDPC for the data and Reed-Solomon for the header:** `tools/ecc_sim.py` models a camera channel on the real layout: Gaussian noise on the sampled levels plus glare blobs. At equal parity, soft min sum LDPC decodes at 5 to 10 times the module error rate that Reed-Solomon with erasures survives, from 64×64 to 1000×800 symbols, and at equal robustness it needs about a quarter of the parity. Reed-Solomon only wins where blobs read as confident wrong bits, which is why readers flag them as erasures. The header stays Reed-Solomon: it is tiny, read before any calibration, and its exact bound `2e + s <= p` keeps it simple.
- **Why 7×7 finders:** finding the symbol comes first, at the resolution limit of about 3 pixels per module, where a 7 module finder spans about 21 pixels. The 3 module center keeps the 1:1:3:1:1 runs rare in scrambled data and distinct from the 5×5 alignment patterns. Their fixed cost only matters on the smallest symbols.
- **Why the header is black and white in every palette:** it is read before the palette is known and before any color calibration, it is the single point of failure, and photo formats store color at half resolution. A color header would save area only on the smallest color symbols.
- **Why one layout and no micro symbols:** a single finder layout like Micro QR would shrink the smallest symbols, but short payloads are better served by QR Code, which every phone camera reads.
- **Why 12 bit dimensions with a 32 bit escape:** small symbols carry an 8 byte header, while line scan rolls of any length and lossless images at 1 pixel per module can still exceed 4095 modules per side.
- **Why no zero parity level:** a lossless channel can carry the file itself, and every optical channel has isolated defects. E6 repairs them for 1/16 of the area.
- **Why no base64:** the symbol carries bytes natively; base64 adds 33%.
- **Why brotli and not zstd:** see Appendix B. zstd also needs a frame header of about 9 bytes.
- **Why deflate-raw at all:** browsers (`CompressionStream`), Python, Java, Swift (zlib) and Go encode and decode it natively, so a browser writer without a brotli encoder still compresses. Browsers decode brotli natively only in Safari and Firefox, so web readers bundle a brotli decoder with its 122 KB dictionary.

## Appendix B. Codec measurements

Encoded bytes from `tools/compression_bench.py` (zlib level 9, zopfli with 50 iterations, brotli quality 11, zstd level 22):

| input | raw | deflate9 | zopfli | brotli11 | zstd22 |
|---|---|---|---|---|---|
| short URL | 27 | 29 | 29 | 31 | 36 |
| long URL with query | 124 | 106 | 104 | 76 | 113 |
| vCard | 163 | 140 | 136 | 128 | 144 |
| GitHub API JSON | 32569 | 2800 | 2500 | 2094 | 2468 |
| RFC 8259 text | 28360 | 8868 | 8555 | 7124 | 8514 |
| 1 MB English word list | 1000000 | 306273 | 269066 | 264747 | 269708 |

Brotli 11 was the smallest on every input above about 60 bytes, and zstd 22 was never the smallest.
zopfli is 3 to 12% smaller than zlib level 9, with the same decoder.
