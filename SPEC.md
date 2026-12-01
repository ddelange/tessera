# Tessera symbology, draft v0.1

Status: brainstorm draft, not frozen.
"Tessera" is a working name (see [Open questions](#13-open-questions-and-decision-gates)).

## 1. Scope

Tessera is a 2D matrix symbology that carries an arbitrary byte payload.
The symbol size has no practical limit: the capturing camera sensor is the limit.

Goals:

- Rectangular symbols of any size from 29×18 up to 65535×65535 modules.
- Three palettes: 2 levels (1 bit per module), 3 levels (1.5 bits), 8 colors (3 bits).
- Configurable error correction from 12.5% to 50% parity, never more than 2× the raw area.
- Built in payload compression.
- Declared holes for logos or text, which cost no error correction.
- A spec small enough to implement from scratch in any language with its standard library plus a brotli decoder.

Non goals:

- Competing with QR Code for short URLs. QR wins there by being in every phone camera.
- Multi frame (animated) transfer. See [open questions](#13-open-questions-and-decision-gates).

## 2. Conventions

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are to be read as in RFC 2119.

- All arithmetic is on non negative integers. `a / b` is floor division. `ceil(a / b)` is `(a + b - 1) / b`.
- Multi byte integers are big endian.
- Bits are taken MSB first from each byte.
- Coordinates are `(x, y)` in modules, origin at the top left module, x to the right, y down.
- A rectangle `[x0, x1] × [y0, y1]` includes both ends.
- `W` and `H` are the symbol width and height in modules, excluding the quiet zone.

## 3. Symbol overview

```
x: 0     8          8+N  8+N+1                W-8    W-1
   +-----+------------+--+  . . . . . . . . . +-----+
   |  F  |   header   |P |   data             |  F  |   rows 0..7
   +-----+------------+--+         a          +-----+
   |                                                 |
   |   a           a            a            a       |
   |                +----------+                     |
   |   a           a|   hole   |a            a       |
   |                +----------+                     |
   +-----+------------+--+                           |
   |  F  |   header   |P |   data         a          |   rows H-8..H-1
   +-----+------------+--+---------------------------+

F  finder pattern with separator (8×8)
P  palette column (1×8)
a  alignment pattern (5×5), on a grid of about 32 modules
N  header length in bytes, 11 + 16 per hole
```

## 4. Geometry

### 4.1 Quiet zone

The symbol MUST be surrounded by a light quiet zone at least 2 modules wide.
Writers SHOULD use 4 modules.

### 4.2 Finder patterns

Three finder patterns sit at the top left, top right and bottom left corners.
Each is 7×7 modules: a dark 7×7 ring, a light 5×5 ring and a dark 3×3 center (ratio 1:1:3:1:1 along any center line).
Each finder has a 1 module light separator on its two inner sides, so each corner reserves 8×8 modules:

- top left `[0, 7] × [0, 7]`
- top right `[W-8, W-1] × [0, 7]`
- bottom left `[0, 7] × [H-8, H-1]`

### 4.3 Header bands and palette columns

Let `h` be the hole count and `N = 11 + 16h` the header length in bytes (section 6).
Two header bands, each 8 rows high and `N + 1` columns wide, sit to the right of the left finders:

- band A `[8, 8+N] × [0, 7]`
- band B `[8, 8+N] × [H-8, H-1]`

Column `8 + i` for `i < N` holds header byte `i`, MSB in the band's top row, bit 1 dark.
Column `8 + N` is the palette column: row `k` of the band (k = 0..7) shows palette symbol `k mod P`, where `P` is the palette size (section 5).

The symbol MUST satisfy `W >= N + 18` and `H >= 18`.

### 4.4 Holes

A hole is a rectangle `(x, y, w, h)` with `w >= 1` and `h >= 1`, covering `[x, x+w-1] × [y, y+h-1]`.
A symbol MAY declare up to 3 holes.
Holes MUST lie inside the symbol and MUST NOT intersect a finder corner or a header band.
Holes MAY overlap each other.
The content of a hole is not part of the symbol: it MAY hold any artwork, text or a logo.
Writers SHOULD keep a light margin of at least 1 module inside the hole edge, around the artwork.

### 4.5 Alignment patterns

An alignment pattern is 5×5 modules: a dark 5×5 ring, a light 3×3 ring and a dark center module.

Grid positions along an axis of length `L` (`L = W` for x, `L = H` for y):

```
S    = 32
span = L - 13
n    = max(1, (span + S/2) / S)
c_i  = 6 + (2*i*span + n) / (2*n)      for i = 0..n
```

This gives `c_0 = 6` and `c_n = L - 7`, the finder centers.
For every pair `(c_i, c_j)` an alignment pattern is centered at `(x, y) = (c_i, c_j)` unless its footprint `[x-2, x+2] × [y-2, y+2]` intersects a finder corner, a header band or a hole.
The pattern at `(W-7, H-7)` always fits and gives the fourth corner for perspective correction.

### 4.6 Data modules

Every module that is not in a finder corner, a header band, a hole or a placed alignment pattern is a data module.
Data modules are ordered in raster order: by row from top to bottom, within a row from left to right.
`M` is the number of data modules.

## 5. Palettes

The palette code is in the header (section 6).
In every palette, symbol 0 is light (no ink) and the highest symbol is dark (full ink).
Finders, separators, alignment patterns, header bands and the quiet zone use only symbol 0 and the highest symbol.

### 5.1 P2: two levels (code 0)

1 bit per module: 0 light, 1 dark.
Any two colors with enough luminance contrast MAY be used.
A P2 symbol MAY be rendered inverted (light on dark); readers SHOULD accept both.

### 5.2 P3: three levels (code 1)

Levels 0 light, 1 mid, 2 dark.
Two consecutive data modules carry 3 bits, by a 3 bit Gray code around the 3×3 grid of level pairs, center excluded:

| bits | 000 | 001 | 011 | 010 | 110 | 111 | 101 | 100 |
|---|---|---|---|---|---|---|---|---|
| (first, second) | (0,0) | (0,1) | (0,2) | (1,2) | (2,2) | (2,1) | (2,0) | (1,0) |

A one level error in one module flips one bit, or lands on (1,1), which readers MUST treat as an erasure.
If `M` is odd, the last data module is level 0.

The three levels are defined by luminance, so any single hue works: one ink at 100%, 50% and 0% coverage over a uniform light substrate.
The mid level SHOULD be near the middle of the light and dark levels in gamma encoded sRGB (a 50% tint composited in sRGB gives about 128).
0% coverage shows the substrate, so P3 MUST NOT be used over a textured or non uniform background.
In print a 50% tint is halftoned: a module SHOULD span at least 4 halftone cells (at 150 lpi, at least 0.7 mm).

### 5.3 P8: eight colors (code 2)

3 bits per module, one per ink: bit 2 cyan, bit 1 magenta, bit 0 yellow, 1 = ink.
The colors are the corners of the RGB cube, so each bit maps to one camera channel (cyan absorbs red, magenta green, yellow blue):

| index | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| color | white | yellow | magenta | red | cyan | green | blue | black |
| sRGB | FFFFFF | FFFF00 | FF00FF | FF0000 | 00FFFF | 00FF00 | 0000FF | 000000 |

Every P8 color prints as a solid overprint of C, M and Y without halftoning; writers SHOULD print index 7 with K.
Screens and projectors show P8 natively.
P8 needs near white illumination; readers calibrate from the palette columns (section 8).

## 6. Format header

The header carries everything a reader needs to locate the data modules.
It is always written in two levels (palette symbol 0 and the highest symbol), whatever the palette.

Part A, 5 bytes:

| byte | bits | field |
|---|---|---|
| 0 | 7..6 | version, `01` for this spec |
| 0 | 5..4 | palette: `00` P2, `01` P3, `10` P8, `11` reserved |
| 0 | 3..2 | ECC level: `00` L, `01` M, `10` Q, `11` H |
| 0 | 1..0 | hole count `h`, 0..3 |
| 1..2 | | W |
| 3..4 | | H |

Part A is followed by 6 Reed-Solomon parity bytes over part A (section 7.3), 11 bytes in total.

If `h > 0`, part B follows: `h` hole records of 8 bytes each (`x`, `y`, `w`, `h` as u16), then `8h` RS parity bytes over the hole records.

The `N = 11 + 16h` header bytes are XORed with the first `N` scrambler bytes (section 7.5, restarted from its seed), so a uniform band never decodes as a valid header.
Both bands carry the same `N` bytes.

Readers MUST reject a header with an unknown version, palette code 3, `W` or `H` below the minimum of section 4.3, or a hole that breaks section 4.4.

## 7. Data encoding

### 7.1 Content stream

The content stream is the byte sequence protected by error correction:

| field | size | meaning |
|---|---|---|
| content byte | 1 | bits 7..6 codec, bits 5..4 kind, bits 3..0 zero |
| length | 1..10 | encoded payload length `L`, unsigned LEB128, minimal encoding |
| payload | `L` | the payload, encoded with the codec |
| CRC | 4 | CRC-32 (as zlib `crc32`) of the decoded payload |
| padding | rest | `0x00` up to the data capacity `K` |

Codec: `00` none, `01` deflate-raw (RFC 1951), `10` brotli (RFC 7932), `11` reserved.
Kind: `00` binary, `01` UTF-8 text, `10` and `11` reserved.

Readers MUST reject reserved values and nonzero reserved bits.
Readers MUST implement all three codecs.
Brotli streams MUST NOT use the large window extension.
Readers MUST verify the CRC and MUST reject a mismatch.
If kind is UTF-8 text, readers MUST reject invalid UTF-8.

### 7.2 Capacity and blocks

```
T  = M          for P2
T  = (M/2) * 3  for P3
T  = 3 * M      for P8
C  = T / 8                     total codeword bytes
B  = ceil(C / 255)             number of RS blocks
n_i = C/B + (1 if i < C mod B else 0)     length of block i, i = 0..B-1
p_i = ceil(n_i * (level + 1) / 8)          parity bytes of block i, level L=0..H=3
k_i = n_i - p_i                            data bytes of block i
K  = sum of k_i                            data capacity
```

The ECC levels give these parity fractions and correction bounds per block:

| level | parity | errors corrected | erasures corrected |
|---|---|---|---|
| L | 1/8 | 6.25% | 12.5% |
| M | 1/4 | 12.5% | 25% |
| Q | 3/8 | 18.75% | 37.5% |
| H | 1/2 | 25% | 50% |

Errors `e` and erasures `s` combine as `2e + s <= p_i`.

The content stream is split into blocks in order: block 0 takes the first `k_0` bytes, block 1 the next `k_1`, and so on.

### 7.3 Reed-Solomon

The field is GF(2^8) with primitive polynomial `x^8 + x^4 + x^3 + x^2 + 1` (0x11D) and generator element α = 2.
For `p` parity bytes the generator polynomial is `g(x) = (x - α^0)(x - α^1)...(x - α^(p-1))`.
Codewords are systematic: the data bytes, then the remainder of `data(x) · x^p` divided by `g(x)`, highest degree first.
This is the same code as QR Code, so existing QR Reed-Solomon encoders and decoders can be reused.

### 7.4 Interleaving

The `B` codewords are concatenated in block order into a sequence `q` of `C` bytes.
They are placed with a golden ratio stride, so any local burst in the symbol spreads over many blocks:

```
P   = smallest integer >= max(1, (C * 40503) / 65536) with gcd(P, C) = 1
s_0 = 0
s_(r+1) = (s_r + P) mod C
placed byte r = q[s_r]          for r = 0..C-1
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

The data bit stream is the `C` placed bytes followed by `T - 8C` zero bits.
Byte `i` of the bit stream (the last one padded to 8 bits) is XORed with scrambler output byte `i`, counting from the seed.
There is no mask selection: the scrambler makes every symbol statistically uniform, which also gives readers every palette color in every neighborhood for local calibration.

### 7.6 Module mapping

The first `T` scrambled bits are mapped to data modules in raster order:

- P2: one bit per module.
- P3: three bits per module pair, by the table in section 5.2.
- P8: three bits per module, the first bit is bit 2 (cyan) of the palette index.

## 8. Reading (informative)

1. Find the three finders by their 1:1:3:1:1 ratio, in either polarity.
2. Estimate the module pitch from the finder size and read band A next to the top left finder; fall back to band B, then to combining both.
3. Try the mirrored interpretation when no header decodes.
4. With `W` and `H` known, predict all alignment pattern positions from the finders and the corner pattern, then refine locally from the nearest known patterns outward. This handles perspective, lens distortion and non flat surfaces.
5. Calibrate the palette from the palette columns, then track it locally with the data modules themselves (the scrambler makes every color appear everywhere), which handles uneven lighting across large symbols.
6. Mark modules whose color is ambiguous as erasures. Erasures cost one parity byte, errors cost two.
7. Unscramble, deinterleave, decode the RS blocks, parse the content stream, decompress with an output limit, verify the CRC.

## 9. Writing (informative)

- Encode the payload with every codec and keep the smallest, `none` included. Use zopfli for deflate-raw and quality 11 for brotli.
- Pick the smallest `W × H` with the requested aspect ratio, palette, level and holes whose capacity `K` fits the content stream. `tools/capacity.py` implements the layout and capacity rules.
- A symbol whose aspect ratio matches the camera sensor (4:3) uses the most sensor pixels.
- Level M is a sensible default. L suits screens and clean print, Q and H suit rough surfaces and outdoor use.
- Holes cost only their area and 16 header bytes each, no parity.

## 10. Content and security

The symbology carries bytes and a text flag, nothing else: there are no URI shortcuts.
The brotli dictionary already compresses common URI parts (`tools/compression_bench.py`).
App deep links SHOULD use https universal links (or app links), which open the app when installed and a web page otherwise.

Readers:

- MUST bound the decompressed size and MUST reject payloads that exceed it.
- MUST show a URI in full and MUST get explicit user confirmation before opening it.
- MUST NOT open `javascript:`, `data:`, `file:` or `intent:` URIs.
- SHOULD warn about bidirectional control characters and mixed script hostnames in text.
- MUST NOT execute binary payloads; they MAY offer to save them.

## 11. Conformance

Writer conformance: for the same content stream bytes, `W`, `H`, palette, level and holes, every writer MUST produce the identical module grid.
Codec output is not required to be identical across writers.

Reader conformance: a reader MUST decode every test vector module grid, including the variants with injected errors and erasures within the bounds of section 7.2.
It MUST support all palettes, codecs, holes and mirrored grids.
Image capture quality is not a conformance matter.

Test vectors live in `vectors/` (to be written with the reference implementations).

## 12. Capacity

Payload bytes (after compression) by symbol size, from `tools/capacity.py --table`:

| W × H | data modules | P2 L | P2 M | P2 H | P3 M | P8 L | P8 M | P8 H |
|---|---|---|---|---|---|---|---|---|
| 64 × 64 | 87.0% | 382 | 326 | 215 | 492 | 1160 | 992 | 659 |
| 177 × 177 | 96.1% | 3278 | 2813 | 1868 | 4214 | 9848 | 8453 | 5618 |
| 256 × 192 | 96.2% | 5157 | 4413 | 2945 | 6615 | 15478 | 13238 | 8828 |
| 800 × 600 | 97.4% | 51049 | 43689 | 29199 | 65602 | 153228 | 131212 | 87368 |
| 1600 × 1200 | 97.5% | 204521 | 175145 | 116578 | 262785 | 613643 | 525579 | 349496 |
| 3200 × 2400 | 97.5% | 818493 | 701021 | 466209 | 1051568 | 2455528 | 2103144 | 1398516 |

For comparison, QR version 40 (177 × 177) holds 2953 bytes at L and 2331 at M.

What one capture can hold, assuming the symbol fills 90% of a 4:3 frame, 3 pixels per module for P2 and 4.5 for P8 (Bayer demosaicing halves color resolution):

| sensor | P2 symbol | P2 M | P8 symbol | P8 M |
|---|---|---|---|---|
| 12 MP | 1200 × 900 | 98 KB | 800 × 600 | 131 KB |
| 48 MP | 2400 × 1800 | 394 KB | 1600 × 1200 | 525 KB |
| 200 MP | 4800 × 3600 | 1.5 MB | 3200 × 2400 | 2.1 MB |

These are optimistic: phone lenses rarely resolve their full sensor resolution, and motion blur costs more.
Brotli compresses typical text and JSON by 4× to 15×, so 1 MB of text fits a 48 MP capture.

## 13. Open questions and decision gates

1. **ECC family.** This draft uses Reed-Solomon because it is optimal for erasures (holes, glare, ambiguous colors), cheap to implement and patent free. LDPC with soft decision decoding can need about 10 to 20% less parity on noise like errors near the resolution limit, but only with soft decoding, and short LDPC codes lose to RS on small symbols. Gate: before 1.0, measure the real channel (error statistics of phone captures at 3 to 5 pixels per module) and compare area at equal failure rate. Switch only if LDPC saves more than about 15%. Candidate codes: CCSDS AR4JA (free specification) or our own QC LDPC tables published under CC0. Avoid 5G NR LDPC (licensed patents).
2. **Name.** `Data Matrix`, `Grid Matrix` and `Ultracode` are existing symbologies. `QR Code` is a DENSO WAVE trademark, so names with QR (QR2, QRZ, dataQR, byteQR) invite trouble; QRZ is also a well known ham radio site. `ByteMatrix` is a ZXing class.
3. **P27 palette** (3 levels per CMY channel, 4.75 bits per module) for palette code 3, once P8 reading is proven.
4. **Alignment spacing.** Fixed `S = 32` costs about 2.5% of the area. Decide by reader tests on curved and handheld captures.
5. **Timing patterns** are omitted on purpose: the alignment grid and header give the geometry. Validate on large symbols.
6. **Header placement.** Both bands are on the left edge. Consider moving band B next to the top right finder.
7. **Multi frame stream mode** for screen to camera transfer, with a fountain code. Out of scope for v1.

## Appendix A. Rationale

- **Why not QR Code:** capped at 177 × 177 modules, no color, a logo eats error correction, URL era encoding modes, and selectable masks that every writer must evaluate.
- **Why not JAB Code (ISO/IEC 23634):** the closest prior art (color, LDPC, rectangles), but capped at 145 modules per side with docked secondary symbols beyond that, a paywalled ISO text, and almost no reader support. A better format does not get adopted by itself: the reader story in the README matters more.
- **Why a scrambler and no masks:** one deterministic step instead of mask evaluation in every writer; compressed payloads are already random.
- **Why no base64:** the symbol carries bytes natively; base64 adds 33%.
- **Why brotli and not zstd:** brotli 11 was smaller than zstd 22 on every sample up to 1 MB, and its built in dictionary helps short text. zstd needs a frame header of about 9 bytes.
- **Why deflate-raw at all:** every browser and standard library decodes and encodes it natively, so a writer without a brotli encoder still compresses.
- **Why raster order:** the simplest order to implement; the stride interleaver does the spreading.
