<!-- SPDX-FileCopyrightText: 2026 ddelange -->
<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Tessera symbology, draft v0.6

Status: brainstorm draft, not frozen. License: BSD 3-Clause (`LICENSE`).
The data is protected by LDPC, the header and symbols under 4096 data bits by Reed-Solomon (section 7.3, Appendix A).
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

The symbol MUST satisfy `W >= G + 17` and `H >= G + 17`: without holes, at least 25×25 in P2 and 29×29 in P3 and P8, and 8 more per side for each hole.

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
Holes lie on the hole grid of `ux = floor(W / 256) + 1` by `uy = floor(H / 256) + 1` modules, so each field of a hole record is below 256 and fits one byte (section 6).
In symbols below 256 modules per side the grid is the module grid.

- A symbol MAY declare up to 3 holes.
- `hx` and `hw` MUST be multiples of `ux`, `hy` and `hh` multiples of `uy`.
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
- `nh` hole records of 4 bytes: `hx / ux`, `hy / uy`, `hw / ux`, `hh / uy` (section 4.5).

Part B data is followed by as many RS parity bytes as it has data bytes.
So `N = 8 + 8*nh`, or `N = 24 + 8*nh` for a wide symbol.

Header parity is computed first, then the `N` header bytes are XORed with scrambler output bytes 0 to `N-1` (section 7.5, starting from the seed), so a uniform band never decodes as a valid header.
Both bands carry the same `N` bytes.

Readers MUST reject a header with an unknown version, palette code 3, only one 12 bit size field at 0, a wide size with both `W` and `H` at most 4095, `W` or `H` that do not match the sampled grid or are below the minimum of section 4.3, `W × H` of 2^53 or more, `K < 7` (section 7.2), or holes that break section 4.5.

## 7. Data encoding

Encoding runs in this order: content stream (7.1), codewords (7.2), error correction per codeword (7.3), interleave (7.4), scramble (7.5), map to modules (7.6).
Symbols with `T >= 4096` data bits protect the data with LDPC, on bits (7.3.1).
Smaller symbols use Reed-Solomon, on bytes (7.3.2), the code of the header.

### 7.1 Content stream

| field | size | meaning |
|---|---|---|
| content byte | 1 | bits 7..6 codec, bits 5..4 kind, bit 3 named, bits 2..0 zero |
| encoded length | 1..8 | payload length as encoded, unsigned LEB128, minimal |
| decoded length | 1..8 | payload length after decoding, unsigned LEB128, minimal |
| payload | encoded length | the payload, encoded with the codec |
| CRC | 4 | CRC-32 (as zlib `crc32`) of the decoded payload |
| padding | rest | `0x00` up to the data capacity `K` |

Codec: `00` none, `01` deflate-raw (RFC 1951), `10` brotli (RFC 7932), `11` reserved.
Kind: `00` binary, `01` UTF-8 text, `10` typed, `11` reserved.
A typed payload is one length byte `L`, then `L` bytes of RFC 6838 media type in ASCII (for example `image/avif`), then the content.
A named payload, with bit 3 set, starts with one length byte `F` from 1 to 255, then `F` bytes of UTF-8 file name, the base name without a directory, before the media type of a typed payload or the text of a text payload.
Without bit 3 there is no name and no length byte.
The decoded length and the CRC cover all of it.

Readers:

- MUST reject reserved values, nonzero reserved bits, and length fields that run past `K` together with the CRC.
- MUST reject a typed media type that runs past the end of the payload or is not ASCII.
- MUST reject a name of length 0, a name that runs past the end of the payload, and a name that is not UTF-8.
- MUST implement all three codecs.
- MUST stop decoding when the output exceeds the decoded length, and MUST reject output whose length differs from it. For codec none both lengths MUST be equal.
- MUST reject a compressed payload that is not exactly one complete stream: truncated, or followed by trailing bytes.
- MUST verify the CRC and MUST reject a mismatch.
- MUST reject invalid UTF-8 for kind text, and MUST NOT strip a BOM. Writers SHOULD NOT write one.
- MUST ignore the padding content.

Brotli streams MUST NOT use the large window extension.
The CRC covers the decoded payload on purpose: it also catches a faulty decompressor, which matters for a standard with independent implementations in many languages.

### 7.2 Capacity and codewords

The data bit count `T` follows from the data module count `M`. Any symbol with data capacity `K < 7` is invalid.

```
T   = M          for P2
T   = (M/2) * 3  for P3
T   = 3 * M      for P8
```

LDPC symbols (`T >= 4096`), with the level code `0..3` for E6 to E50:

```
nb  = 48, 48, 24, 24 by level                    base matrix columns
mb  = 3, 6, 6, 12 by level                       base matrix rows, code rate (nb - mb) / nb
B   = ceil(T / 8192)                             number of codewords
n_i = T/B + (1 if i < T mod B else 0)            transmitted bits of codeword i, i = 0..B-1
Z_i = ceil(n_i / nb)                             lifting size
s_i = nb * Z_i - n_i                             shortened information bits
k_i = (nb - mb) * Z_i - s_i                      transmitted information bits
K   = (sum of k_i) / 8                           data capacity in bytes
```

`4096 <= n_i <= 8192`, and `Z_i` ranges from `ceil(4096/nb)` to `ceil(8192/nb)`.

The content stream, padded to `K` bytes and then with `sum(k_i) - 8K` zero bits, is split in order, MSB first: codeword 0 takes the first `k_0` bits, codeword 1 the next `k_1`, and so on.

Reed-Solomon symbols (`T < 4096`):

```
C   = T / 8                                total codeword bytes
B   = ceil(C / 255)                        number of RS blocks
n_i = C/B + (1 if i < C mod B else 0)      length of block i, i = 0..B-1
p_i = ceil(n_i * 2^level / 16)            parity bytes of block i
k_i = n_i - p_i                            data bytes of block i
K   = sum of k_i                           data capacity in bytes
```

The content stream, padded to `K`, is split in order: block 0 takes the first `k_0` bytes, block 1 the next `k_1`, and so on.

Reed-Solomon corrects `e` errors and `s` erasures per block when `2e + s <= p_i`.
LDPC has no exact bound: what it corrects depends on the decoder and on the confidence of each bit.
With soft values, LDPC tolerates several times the module error rate of Reed-Solomon at the same parity (Appendix A, `tools/ecc_sim.py`).

### 7.3 Error correction

#### 7.3.1 LDPC

The frame of codeword `i` is `nb * Z` bits, with `Z = Z_i`: the `(nb - mb) * Z` information bits `u`, then the parity blocks `P0` to `P(mb-1)` of `Z` bits each.
Its parity check matrix has `mb` block rows and `nb` block columns of `Z × Z` blocks, and indexes frame bits.
Block columns `0` to `nb - mb - 1` are information columns; column `nb - mb + i` is the parity column `Pi`, for `i = 0..mb-1`.
A nonempty block is a circulant with shift `t`: check `r*Z + j` covers frame bit `c*Z + ((j + t) mod Z)`, for `j = 0..Z-1`.
`shift(r, c)` below is the shift of the block in row `r` and column `c`; every other block is empty.

With `x = mb / 2`, the parity columns form a dual diagonal, as in IEEE 802.11n:

| block column | nonempty blocks |
|---|---|
| `P0` | shift 1 in rows `0` and `mb - 1`, shift 0 in row `x` |
| `Pi`, `i = 1..mb-1` | shift 0 in rows `i - 1` and `i` |

Information column `c` has a block in each distinct row among `c`, `c + 1`, `c + 2` and `c + 4`, all mod `mb`: every row when `mb = 3`, 4 rows otherwise.

The shifts of the information columns come from xorshift32 (the steps of section 7.5) seeded with `(0x2545F491 + 65536*nb + Z) mod 2^32`, or 1 if that is 0; each step outputs the full 32 bit state.
For each pair of rows `q < r`, a set `D(q, r)` of used differences starts as `{0}`: a path through the dual diagonal joins any two rows at a total shift of 0.
`P0` adds 1 to `D(0, x)` and `Z - 1` to `D(x, mb - 1)`.
For `c = 0..nb-mb-1`, make attempts: an attempt draws one shift per row of column `c`, in increasing row order (one step each, `mod Z`).
Repeat until, for every two of its rows `q < r`, `(shift(q, c) - shift(r, c)) mod Z` is not in `D(q, r)`; then keep these shifts and add their differences to the sets.
This makes the matrix free of 4-cycles.
At the lifting sizes of section 7.2 no column needs more than 37 attempts; the reference self tests check every size.

The `(nb - mb) * Z` information bits `u` are the `k_i` transmitted information bits followed by the `s_i` shortened bits, which are 0 and never transmitted.
With `u_c[j]` bit `j` of block `c`, `Pi[j]` bit `j` of parity block `Pi`, and all indices mod `Z`, the parity follows in linear time:

```
L_r[j]    = XOR over information columns c with a block in row r of u_c[j + shift(r, c)]     for r = 0..mb-1
P0[j]     = L_0[j] XOR L_1[j] XOR ... XOR L_(mb-1)[j]
P1[j]     = L_0[j] XOR P0[j + 1]
P(r+1)[j] = Pr[j] XOR L_r[j]                     for r = 1..mb-2, r != x
P(x+1)[j] = Px[j] XOR L_x[j] XOR P0[j]
```

The XOR of all block rows leaves only `P0[j]` from row `x`, since every other parity block appears twice with equal shifts; each further line solves one block row.
The transmitted codeword is the `k_i` information bits followed by `P0` to `P(mb-1)`, `n_i` bits in all.
Decoders are not specified. The references use layered normalized min sum (factor 0.8, up to 50 iterations) on per bit confidences, with confidence 0 for erasures and certainty for the shortened bits.

#### 7.3.2 Reed-Solomon

The header and symbols with `T < 4096` use this code.
The field is GF(2^8) with primitive polynomial `x^8 + x^4 + x^3 + x^2 + 1` (0x11D) and generator element α = 2.
For `p` parity bytes the generator polynomial is `g(x) = (x - α^0)(x - α^1)...(x - α^(p-1))`.
Codewords are systematic: the data bytes, then the remainder of `data(x) · x^p` divided by `g(x)`, highest degree first.
This is the same code as QR Code, so QR Reed-Solomon encoders can be reused.
Readers need an errors and erasures decoder, which most QR decoders (ZXing, jsQR) do not have.

### 7.4 Interleaving

Codewords are interleaved block cyclic, as in QR Code: by bit for LDPC, by byte for Reed-Solomon.

```
for j in 0 .. max(n_i) - 1:
    for i in 0 .. B - 1:
        if j < n_i: emit unit j of codeword i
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

The data bit stream is the `T` interleaved bits for LDPC, or the `C` interleaved bytes followed by `T - 8C` zero bits for Reed-Solomon.
Byte `i` of the bit stream (bits `8i` to `8i+7`, MSB first, the last one padded to 8 bits) is XORed with scrambler output byte `i`, counting from the seed: the header and the data each start their own sequence at the seed.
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
6. Calibrate the palette from the swatches, then track it locally with the data modules themselves (the scrambler makes every color appear everywhere), which handles uneven lighting. For P8, give each module the nearest of the 8 calibrated colors in RGB, not a threshold per channel: cameras, and screens filmed by them, mix the channels, so one channel alone does not tell ink from no ink. Also estimate a position offset per color channel, which covers plate misregistration and lateral chromatic aberration.
7. Give every data bit a confidence from its sampled color. Ambiguous modules and flagged glare or smudges get confidence 0: erasures, which LDPC needs to beat Reed-Solomon on blobs. For Reed-Solomon, a byte with an erased bit is an erased byte.
8. Unscramble, deinterleave, decode the codewords, parse the content stream, decompress within the decoded length, verify the CRC.

If band A and band B decode to different valid headers, a reader MAY try both; the CRC decides.

## 9. Writing and rendering (informative)

- Encode the payload with every codec and keep the smallest, `none` included. Use zopfli for deflate-raw and quality 11 for brotli.
- Pick the smallest `W × H` with the requested aspect ratio, palette, level and holes whose capacity `K` fits the content stream. `tools/capacity.py` implements the layout and capacity rules.
- Writers SHOULD raise the ECC level when the content stream still fits the same `W × H`.
- Creator tools SHOULD take holes as fractions of the symbol size, so they scale with it, and round them to the hole grid (section 4.5).
- A symbol for photos SHOULD match the sensor aspect ratio (4:3); screens and projectors suit 16:9.
- E25 is a sensible default. E6 suits screenshots, scans and lossless images, E12 clean print, E50 rough surfaces, outdoor use and poor cameras.
- Symbols under 4096 data bits gain the most from a higher level: they decode Reed-Solomon on hard decisions, where one wrong module costs one or two whole bytes.
- Holes cost only their area and 8 header bytes each, no data parity.
- Symbols for machines at 1 pixel per module need a lossless image format: PNG allows 2^31 − 1 pixels per side, JPEG and lossy WebP destroy single pixel modules.
- Screens and projectors SHOULD show the symbol at an integer number of device pixels per module, without resampling.
- Single chip DLP projectors and PWM dimmed screens produce color bands on rolling shutter cameras; prefer 3 chip or laser projectors, and readers SHOULD expose for at least one frame period.

## 10. Content and security

The symbology carries bytes, a kind, an optional file name and an optional media type, nothing else: there are no URI shortcuts.
The brotli dictionary already compresses common URI parts (Appendix B).
App deep links SHOULD use https universal links (or app links), which open the app when installed and a web page otherwise.

Readers:

- MUST bound the decoded size by the declared decoded length and by their own limit.
- MUST show a URI in full and MUST get explicit user confirmation before opening it.
- MUST NOT open `javascript:`, `data:`, `file:` or `intent:` URIs.
- SHOULD warn about bidirectional control characters and mixed script hostnames in text.
- MUST NOT execute binary payloads; they MAY offer to save them.
- MUST NOT use a payload name as a path: before saving under it, they MUST replace `/`, `\`, control characters (U+0000 to U+001F and U+007F to U+009F) and bidirectional control characters (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069), so a name like `invoice\u202Efdp.exe` cannot pose as a PDF, and MUST NOT save under `.` or `..`.

## 11. Conformance

Writer conformance: for the same content stream bytes, `W`, `H`, palette, level and holes, every writer MUST produce the identical module grid, with 0 in every hole module.
Codec output is not required to be identical across writers.

Reader conformance:

- A reader MUST decode every test vector module grid, including the damaged variants. Damage in Reed-Solomon vectors stays within the bounds of section 7.2. Damaged LDPC vectors decode with layered normalized min sum (factor 0.8, block rows in order) on confidences ±1, and 0 for erasures, within 10 iterations.
- It MUST support all palettes, codecs, holes and mirrored grids. A mirror image read with the finders in their normal orientation gives the transposed grid.
- It MUST accept symbols up to 4096×4096 modules and decoded payloads up to 16 MiB. It MAY accept larger ones.
- Image capture quality is not a conformance matter; a grading method is an open question.

Test vectors live in `vectors/vectors.json`, described in `vectors/README.md`.

## 12. Capacity

Payload bytes with codec none, by symbol size, from `tools/capacity.py --table`. Symbols up to 64 × 64 use Reed-Solomon for the data, larger ones LDPC:

| W × H | P2 data | P2 E6 | P2 E25 | P2 E50 | P3 E25 | P8 E6 | P8 E25 | P8 E50 |
|---|---|---|---|---|---|---|---|---|
| 25 × 25 | 42.2% | 23 | 17 | 9 | - | - | - | - |
| 29 × 29 | 57.1% | 49 | 38 | 23 | 50 | 134 | 107 | 69 |
| 64 × 64 | 88.1% | 412 | 328 | 216 | 487 | 1234 | 984 | 651 |
| 177 × 177 | 96.3% | 3525 | 2817 | 1872 | 4221 | 10570 | 8451 | 5625 |
| 256 × 192 | 96.3% | 5534 | 4425 | 2944 | 6628 | 16591 | 13266 | 8824 |
| 800 × 600 | 97.4% | 54758 | 43796 | 29180 | 65680 | 164267 | 131372 | 87512 |
| 1600 × 1200 | 97.5% | 219215 | 175333 | 116766 | 263119 | 657705 | 526250 | 350806 |
| 3200 × 2400 | 97.5% | 877294 | 701957 | 467946 | 1052027 | 2632004 | 2104320 | 1400742 |
| 8000 × 6000 | 97.5% | 5485917 | 4386301 | 2920147 | 6579702 | 16457879 | 13159417 | 8761468 |

QR version 40 (177 × 177) holds 2953 bytes at L and 2331 at M.
The gains come from color, compression, size and LDPC, which needs about a quarter of the parity for the same robustness (Appendix A), not from the layout.

What one capture can hold, with a 4:3 symbol at 90% of the frame height, 3 pixels per module for P2 and 4.5 for P8:

| capture | P2 symbol | P2 E25 | P8 symbol | P8 E25 |
|---|---|---|---|---|
| 1080p video frame | 432 × 324 | 12.7 KB | 288 × 216 | 16.9 KB |
| 4K video frame | 864 × 648 | 51.1 KB | 576 × 432 | 68.0 KB |
| 12 MP still | 1200 × 900 | 98.6 KB | 800 × 600 | 131 KB |

These are best cases on a tripod, at E25. LDPC symbols on a clean capture can run at E6 for about 25% more.
Handheld captures need 4 to 5 pixels per module for P2 and 6 to 8 for P8.
48 MP and 200 MP phone sensors bin to about 12 MP, and phone lenses rarely resolve more.
JPEG and HEIC store chroma at half resolution, so P8 beats P2 per sensor pixel only below about 5.2 pixels per module.
Brotli compresses text and JSON by 4× to 15× (Appendix B).

A 4K projector at 2 pixels per module shows a 1920 × 1080 symbol: 189 KB in P2 E25, 568 KB in P8 E25.
Capturing it in one shot takes about 42 MP of effective resolution.
Beyond one capture, the size limit becomes the number of captures (open question 6).

## 13. Open questions and decision gates

1. **LDPC on real photos.** Section 7.3.1 specifies the code. Open: the capture bench must confirm that real errors are mostly soft and flaggable rather than confident bursts such as grid slips or JPEG blocks. At E50 a shallow floor remains near a codeword failure rate of 1e-5, from runs of wrong dual diagonal bits; symbols with thousands of E50 codewords reach it, as they would with a random regular code.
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
- **Data Matrix (ISO/IEC 16022, ECC 200):** up to 144 × 144 modules and 1556 bytes, mono, Reed-Solomon, square or a few small rectangles; the code of parts marking and of GS1 labels on medicines.
- **rMQR (ISO/IEC 23941) and DMRE (ISO/IEC 21471):** rectangular QR and Data Matrix variants, small sizes only.
- **PDF417 (ISO/IEC 15438):** a stacked code of 3 to 90 rows of 1 to 30 codewords, up to 1850 text characters or 2710 digits, mono, Reed-Solomon; on driver's licenses and boarding passes.
- **Aztec Code (ISO/IEC 24778):** square, 15 × 15 to 151 × 151 modules and up to 1914 bytes, mono, Reed-Solomon at a selectable level, a central bullseye finder that needs no quiet zone; on rail and airline tickets.
- **MaxiCode (ISO/IEC 16023):** a fixed 1 inch square of hexagonal modules around a bullseye, about 93 characters, mono, Reed-Solomon; made for UPS to sort moving parcels.
- **DotCode (AIM ISS DotCode specification):** a rectangle of sparse dots without a finder pattern, with no maximum size but a recommended limit of 100 × 99 dots, mono, Reed-Solomon; for fast industrial printers, mainly on tobacco packs for traceability.
- **Han Xin (ISO/IEC 20830):** up to 189 × 189 modules and 3261 bytes, mono, Reed-Solomon; made for Chinese characters.
- **JAB Code (ISO/IEC 23634, free as BSI TR-03137, LGPL reference implementation):** the closest prior art: 4 or 8 colors (up to 256 in the BSI profile), LDPC, rectangles. Capped at 145 modules per side, with docked secondary symbols beyond that, and almost no reader support. A better format does not get adopted by itself: the reader story in the README matters more.
- **Microsoft HCCB:** colored triangles in 2, 4 or 8 colors, discontinued.
- **libcimbar:** color icon cells, Reed-Solomon, zstd and a fountain code for animated screen to phone transfer: 1024 × 1024 pixel frames of 7500 bytes, about 100 KB/s. Not a print format and not a standard.
- **PaperBack:** a paper backup of files, mono, about 500 KB per A4 page at 600 dpi with Reed-Solomon, for flatbed scanners, not cameras.
- **Why a scrambler and no masks:** one deterministic step instead of mask evaluation in every writer; compressed payloads are already random.
- **Why block cyclic interleaving and 4×2 cells:** compact bytes limit how many bytes a blob of damage touches, and block cyclic spreads them evenly over the blocks.
- **Why orthogonal header bands with timing:** a single straight defect must not kill both copies, and the header is read before the geometry is known.
- **Why LDPC for the data and Reed-Solomon for the header:** `tools/ecc_sim.py` models a camera channel on the real layout: Gaussian noise on the sampled levels plus glare blobs. At equal parity, the code of section 7.3.1 with soft min sum decodes at 5 to 10 times the module error rate that Reed-Solomon with erasures survives, at every level, on 128×128 and 1000×800 symbols, and at equal robustness it needs about a quarter of the parity. It matches a random regular LDPC code of the same rates within simulation noise. Reed-Solomon only wins where blobs read as confident wrong bits, which is why readers flag them as erasures. The header stays Reed-Solomon: it is tiny, read before any calibration, and its exact bound `2e + s <= p` keeps it simple. Symbols under 4096 data bits keep Reed-Solomon too: a rate 15/16 code free of 4-cycles needs codewords of about 2400 bits or more, and such small payloads are QR Code territory anyway.
- **Why more block rows at higher parity:** with 3 block rows the dual diagonal closes a 6-cycle through `P0`, `P1` and `P2`, and those parity bits form a trapping set with a single unsatisfied check, an error floor that cost E25 and E50 a third to a half of their tolerance. 6 and 12 block rows, with weight 4 information columns, make that cycle long; E6 keeps 3 rows, where the floor did not show.
- **Why generated LDPC shifts:** a seeded generator with a 4-cycle check defines every lifting size in a few lines, where tables would need one entry per size, and the dual diagonal parity columns give a linear time encoder, as in IEEE 802.11n.
- **Why 7×7 finders:** finding the symbol comes first, at the resolution limit of about 3 pixels per module, where a 7 module finder spans about 21 pixels. The 3 module center keeps the 1:1:3:1:1 runs rare in scrambled data and distinct from the 5×5 alignment patterns. Their fixed cost only matters on the smallest symbols.
- **Why the header is black and white in every palette:** it is read before the palette is known and before any color calibration, it is the single point of failure, and photo formats store color at half resolution. A color header would save area only on the smallest color symbols.
- **Why one layout and no micro symbols:** a single finder layout like Micro QR would shrink the smallest symbols, but short payloads are better served by QR Code, which every phone camera reads.
- **Why hole records on a grid of 1/256 of each side:** a reader needs the holes before it can order the data modules, so they stay in the header, where every byte lengthens both bands and with them the smallest symbol in both directions. A byte per field halves the cost of 16 bit records and quarters that of 32 bit ones, one record format serves narrow and wide symbols, and holes stay exact to the module below 256 modules per side. 6 bit fields would shorten the bands by 2 more modules per hole, but put hole edges 4 times further apart. A record is as long as part A and has the same parity.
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
