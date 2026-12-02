#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# /// script
# requires-python = ">=3.14"
# dependencies = ["brotli>=1.2", "numpy", "pillow"]  # brotli output_buffer_limit bounds decoding
# ///
"""Tessera (SPEC.md draft v0.6) reference writer and module grid reader, written from the spec alone.

  tessera.py write [options] FILE|-   a file or stdin to a PNG or lossless WebP symbol (SPEC 9)
  tessera.py read [options] IMAGE     a symbol image as writers render it, back to the file
  tessera.py check VECTORS.json       the writer and reader conformance checks (SPEC 11)
  tessera.py --selftest               error correction, LDPC shifts and image round trips
  tessera.py bench W H pal level      encode and decode a random payload that fills the capacity

Tools import the LDPC code: ldpc_dims, ldpc_shifts, ldpc_layers, ldpc_parity, ldpc_codewords, ldpc_decode and SURE.
Pillow loads only where images are written or read, so the tools run without it.
"""
import argparse
import json
import mimetypes
import os
import random
import re
import sys
import time
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from itertools import combinations
from typing import TYPE_CHECKING, NamedTuple

import brotli
import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from PIL import Image

type Grid = NDArray[np.uint8]  # one palette symbol per module, H rows of W
type Mask = NDArray[np.bool_]
type Hole = tuple[int, int, int, int]  # 4.5: hx, hy, hw, hh
type Rect = tuple[int, int, int, int]  # 2: x0, y0, x1, y1, both ends included
type Group = tuple[int, int, int]  # 7.2: count of equal codewords, their n and k

PALETTES = ('P2', 'P3', 'P8')  # 6: by palette code
LEVELS = ('E6', 'E12', 'E25', 'E50')  # 6: by level code
CODECS = ('none', 'deflate-raw', 'brotli')  # 7.1: by codec code
KINDS = ('binary', 'UTF-8 text', 'typed')  # 7.1: by kind code
SIZE = (2, 3, 8)  # 5: symbols per palette
DARK = (1, 2, 7)  # 5: the darkest symbol, full ink
COLORS = (  # 5: the sRGB of each symbol as rendered: P2 black and white, P3 with a mid grey, P8 by 5.3
    ('ffffff', '000000'),
    ('ffffff', '808080', '000000'),
    ('ffffff', 'ffff00', 'ff00ff', 'ff0000', '00ffff', '00ff00', '0000ff', '000000'),
)
# 5.2: the 3 bit Gray code of a P3 module pair, code to (first, second) level
P3_PAIRS = {0b000: (0, 0), 0b001: (0, 1), 0b011: (0, 2), 0b010: (1, 2),
            0b110: (2, 2), 0b111: (2, 1), 0b101: (2, 0), 0b100: (1, 0)}
P3_ENC = np.array([P3_PAIRS[code] for code in range(8)], np.uint8)
P3_DEC = np.full(9, 8, np.uint8)  # 3 * first + second to code, 8 for the erasure (1, 1)
P3_DEC[3 * P3_ENC[:, 0] + P3_ENC[:, 1]] = np.arange(8)
DATA, HOLE = 255, 254  # layout markers, never palette symbols
SEED = 0x2545F491  # 7.5
LIMIT = 16 << 20  # 10, 11: this reader's bound on the decoded payload
BIDI = '\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069'  # 10: bidirectional control characters, as a regex class
CONTROLS = re.compile('[\x00-\x1f\x7f-\x9f' + BIDI + ']')  # 10: control and bidirectional control characters
READER = 'https://delange.dev/tessera/#reader'
PHOTOS = f'camera photos need the web reader at {READER}'


# 4: geometry


@dataclass(frozen=True)
class Symbol:
    """6: what the format header declares: the size, the palette and level codes, and the holes."""

    W: int
    H: int
    pal: int  # 0 P2, 1 P3, 2 P8
    level: int  # 0 E6, 1 E12, 2 E25, 3 E50
    holes: tuple[Hole, ...] = ()

    @property
    def wide(self) -> bool:
        """6: a side above 4095 modules moves the size to part B."""
        return self.W > 4095 or self.H > 4095

    @property
    def N(self) -> int:
        """6: the header length in bytes."""
        return (24 if self.wide else 8) + 8 * len(self.holes)

    @property
    def G(self) -> int:
        """4.3: the band length, with the palette block of P3 and P8."""
        return self.N + (4 if self.pal else 0)

    def __str__(self) -> str:
        holes = f', {len(self.holes)} hole{"s" if len(self.holes) > 1 else ""}' if self.holes else ''
        return f'{self.W} x {self.H} {PALETTES[self.pal]} {LEVELS[self.level]}{holes}'


def hole_grid(W: int, H: int) -> tuple[int, int]:
    """4.5: the hole grid ux, uy."""
    return W // 256 + 1, H // 256 + 1


def grid_positions(A: int) -> list[int]:
    """4.4: the alignment pattern centers along an axis of length A."""
    span = A - 13
    n = max(1, (span + 16) // 32)
    return [6 + (2 * i * span + n) // (2 * n) for i in range(n + 1)]


def overlaps(a: Rect, b: Rect) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def layout(sym: Symbol) -> Grid:
    """4: the symbol of every fixed module, DATA for data modules, HOLE for hole modules.

    Raises ValueError when the size or the holes break 2, 4.3 or 4.5.
    """
    W, H, N, G, holes = sym.W, sym.H, sym.N, sym.G, sym.holes
    dark, size = DARK[sym.pal], SIZE[sym.pal]
    if W < G + 17 or H < G + 17 or W * H >= 1 << 53:
        raise ValueError(f'{W} x {H} is below {G + 17} modules per side (4.3) or has 2^53 modules or more (2)')
    corners = [(0, 0, 7, 7), (W - 8, 0, W - 1, 7), (0, H - 8, 7, H - 1)]  # 4.2
    bands = [(8, 0, G + 7, 8), (W - 9, 8, W - 1, G + 7)]  # 4.3
    corner_pattern = (W - 9, H - 9, W - 5, H - 5)  # 4.4
    reserved = corners + bands + [corner_pattern]
    hole_rects = [(hx, hy, hx + hw - 1, hy + hh - 1) for hx, hy, hw, hh in holes]

    if len(holes) > 3 or list(holes) != sorted(holes, key=lambda h: (h[1], h[0])):
        raise ValueError('more than 3 holes, or holes not sorted by hy, then hx (4.5)')
    ux, uy = hole_grid(W, H)
    for k, (hx, hy, hw, hh) in enumerate(holes):
        off_grid = hx % ux or hw % ux or hy % uy or hh % uy
        outside = hw < 1 or hh < 1 or hx + hw > W or hy + hh > H
        if off_grid or outside or any(overlaps(hole_rects[k], r) for r in reserved + hole_rects[:k]):
            raise ValueError(f'hole {holes[k]} breaks 4.5')
    if 4 * sum(hw * hh for _, _, hw, hh in holes) > W * H:
        raise ValueError('holes cover more than a quarter of the symbol (4.5)')

    m = np.full((H, W), DATA, np.uint8)
    for x0, y0, x1, y1 in corners:  # 4.2: finders with their light separators
        m[y0:y1 + 1, x0:x1 + 1] = 0
    ring = np.maximum(*np.abs(np.mgrid[-3:4, -3:4]))  # ring number around the center
    for fx, fy in ((0, 0), (W - 7, 0), (0, H - 7)):
        m[fy:fy + 7, fx:fx + 7] = dark * (ring != 2)
    # 4.3: bands, header bytes 0 until encode writes them, timing tracks, palette blocks
    m[0:9, 8:G + 8] = 0
    m[8, 8:G + 8:2] = dark  # (x, 8) is dark for even x
    m[8:G + 8, W - 9:W] = 0
    m[8:G + 8:2, W - 9] = dark  # (W-9, y) is dark for even y
    for k in range(8 if sym.pal else 0):  # swatch k shows symbol k mod size
        a, b = 2 * (k % 2), 2 * (k // 2)
        m[b:b + 2, 8 + N + a:10 + N + a] = k % size  # band A: column 8+N+a, row b
        m[8 + N + a:10 + N + a, W - 8 + b:W - 6 + b] = k % size  # band B: row 8+N+a, column W-8+b
    # 4.4: alignment patterns, the corner pattern always, with their grid index bits
    ring = np.maximum(*np.abs(np.mgrid[-2:3, -2:3]))
    for i, x in enumerate(grid_positions(W)):
        for j, y in enumerate(grid_positions(H)):
            footprint = (x - 2, y - 2, x + 2, y + 2)
            if (x, y) != (W - 7, H - 7) and any(overlaps(footprint, r) for r in reserved + hole_rects):
                continue
            pattern = dark * (ring != 1)
            pattern[1, 1], pattern[1, 3] = dark * (i >> 1 & 1), dark * (i & 1)
            pattern[3, 1], pattern[3, 3] = dark * (j >> 1 & 1), dark * (j & 1)
            m[y - 2:y + 3, x - 2:x + 3] = pattern
    for hx, hy, hw, hh in holes:  # 4.5
        m[hy:hy + hh, hx:hx + hw] = HOLE
    return m


def data_modules(sym: Symbol) -> int:
    """4.6: M, the number of data modules."""
    return int((layout(sym) == DATA).sum())


def cell_order(a: Grid, fill: int) -> Grid:
    """4.6: every module of a, padded with fill to whole 4 x 2 cells, sorted by (y / 2, x / 4, y mod 2, x mod 4)."""
    H, W = a.shape
    p = np.full((-(-H // 2) * 2, -(-W // 4) * 4), fill, np.uint8)
    p[:H, :W] = a
    return p.reshape(len(p) // 2, 2, -1, 4).transpose(0, 2, 1, 3).ravel()


def from_cell_order(v: Grid, H: int, W: int) -> Grid:
    """4.6: the inverse of cell_order."""
    H2, W4 = -(-H // 2) * 2, -(-W // 4) * 4
    return v.reshape(H2 // 2, W4 // 4, 2, 4).transpose(0, 2, 1, 3).reshape(H2, W4)[:H, :W]


# 6: format header


def header_bytes(sym: Symbol) -> list[int]:
    """6: part A and its parity, then part B and its parity when present, before scrambling."""
    W, H = sym.W, sym.H
    a = [0x40 | sym.pal << 4 | sym.level << 2 | len(sym.holes), *(0 if sym.wide else W << 12 | H).to_bytes(3, 'big')]
    b = [*W.to_bytes(4, 'big'), *H.to_bytes(4, 'big')] if sym.wide else []
    ux, uy = hole_grid(W, H)
    for hx, hy, hw, hh in sym.holes:  # 4.5: one byte per field, in hole grid units
        b += [hx // ux, hy // uy, hw // ux, hh // uy]
    return a + rs_parity(a, 4).tolist() + (b + rs_parity(b, len(b)).tolist() if b else [])


def write_header(g: Grid, sym: Symbol, scr: NDArray[np.uint8]) -> None:
    """4.3, 6: the scrambled header bytes into both bands, the darkest symbol for 1."""
    bits = np.unpackbits(np.array(header_bytes(sym), np.uint8) ^ scr[:sym.N]).reshape(sym.N, 8) * DARK[sym.pal]
    g[0:8, 8:8 + sym.N] = bits.T  # band A: column 8 + i holds byte i, MSB at row 0
    g[8:8 + sym.N, sym.W - 8:] = bits  # band B: row 8 + i holds byte i, MSB at column W - 8


def rs_candidates(a: list[int], b: list[int], p: int) -> Iterator[list[int]]:
    """8.2: decode the band A copy, then band B, then both combined with the bytes where they differ as erasures."""
    differ = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    for cw, erasures in ((a, []), (b, []), (a, differ)):
        r = rs_decode(cw, p, erasures)
        if r is not None:
            yield r


def part_b_holes(d: list[int], wide: bool, W: int, H: int) -> tuple[Hole, ...] | None:
    """6: the holes in part B data, or None when its wide size does not match the grid."""
    if wide:
        size = int.from_bytes(bytes(d[:4]), 'big'), int.from_bytes(bytes(d[4:8]), 'big')
        if max(size) <= 4095 or size != (W, H):
            return None
        d = d[8:]
    ux, uy = hole_grid(W, H)
    return tuple((d[k] * ux, d[k + 1] * uy, d[k + 2] * ux, d[k + 3] * uy) for k in range(0, len(d), 4))


def read_header(g: Grid) -> Symbol | None:
    """6, 8.2: the header of a module grid as it lies, or None when no valid header decodes."""
    H, W = g.shape
    if W < 25 or H < 25:
        return None
    n = min(48, W - 8, H - 8)  # 6: the longest header is wide with 3 holes, as far as the bands fit
    scr = scrambler(n)
    band_a = (np.packbits(g[0:8, 8:8 + n].T != 0, axis=1).ravel() ^ scr).tolist()  # 4.3: nonzero is 1
    band_b = (np.packbits(g[8:8 + n, W - 8:] != 0, axis=1).ravel() ^ scr).tolist()
    for a in rs_candidates(band_a[:8], band_b[:8], 4):
        version, pal, level, nh = a[0] >> 6, a[0] >> 4 & 3, a[0] >> 2 & 3, a[0] & 3
        size = int.from_bytes(bytes(a[1:4]), 'big')
        w12, h12 = size >> 12, size & 0xFFF
        if version != 1 or pal == 3 or (w12 == 0) != (h12 == 0):
            continue
        wide = w12 == 0
        if not wide and (w12, h12) != (W, H):
            continue
        N = (24 if wide else 8) + 8 * nh
        holes: tuple[Hole, ...] | None = ()
        if N > 8:
            holes = None
            if N <= n:
                for b in rs_candidates(band_a[8:N], band_b[8:N], (N - 8) // 2):
                    holes = part_b_holes(b[:(N - 8) // 2], wide, W, H)
                    if holes is not None:
                        break
        if holes is None:
            continue
        sym = Symbol(W, H, pal, level, holes)
        try:
            layout(sym)  # 4.3, 4.5
        except ValueError:
            continue
        return sym
    return None


# 7.1: content stream


@dataclass(frozen=True)
class Content:
    """7.1: a payload: its kind, its optional file name and media type, and the body after them."""

    kind: int  # 0 binary, 1 UTF-8 text, 2 typed
    body: bytes
    name: str | None = None
    media_type: str | None = None  # typed payloads only

    def payload(self) -> bytes:
        """7.1: the decoded payload: the name, the media type, then the body."""
        out = b''
        if self.name is not None:
            name = self.name.encode()
            if not 1 <= len(name) <= 255 or '/' in self.name:
                raise ValueError(f'a file name is a base name of 1 to 255 UTF-8 bytes (7.1), not {self.name!r}')
            out += bytes([len(name)]) + name
        if self.kind == 2:
            media_type = (self.media_type or '').encode('ascii')
            out += bytes([len(media_type)]) + media_type
        return out + self.body


def leb128(n: int) -> bytes:
    """7.1: unsigned LEB128, minimal."""
    out = bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    return bytes(out + bytes([n]))


def read_leb128(s: bytes, at: int) -> tuple[int, int]:
    """7.1: the unsigned minimal LEB128 of 1 to 8 bytes at s[at], and the index after it."""
    v = 0
    for k in range(8):
        if at >= len(s):
            raise ValueError('length runs past K (7.1)')
        c = s[at]
        at += 1
        v |= (c & 0x7F) << 7 * k
        if not c & 0x80:
            if k and not c:
                raise ValueError('non minimal LEB128 (7.1)')
            return v, at
    raise ValueError('LEB128 longer than 8 bytes (7.1)')


def compress(codec: int, data: bytes) -> bytes:
    """7.1, 9: none, deflate-raw at zlib level 9, or brotli at quality 11."""
    if codec == 1:
        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        return z.compress(data) + z.flush()
    if codec == 2:
        return brotli.compress(data, quality=11)
    return data


def decompress(codec: int, payload: bytes, n: int) -> bytes:
    """7.1, 10: decode, stopping as soon as the output exceeds the declared decoded length n."""
    if codec == 0:
        out, done = payload, True
    elif codec == 1:
        d = zlib.decompressobj(wbits=-15)
        out = d.decompress(payload, n + 1)
        done = d.eof and not d.unused_data and not d.unconsumed_tail
    else:
        b = brotli.Decompressor()  # rejects the large window extension by default
        out = b.process(payload, output_buffer_limit=n + 1)
        while len(out) <= n and not b.is_finished() and not b.can_accept_more_data():
            out += b.process(b'', output_buffer_limit=n + 1 - len(out))
        done = b.is_finished()
    if len(out) != n or not done:
        raise ValueError(f'decoded {len(out)}{"" if done else "+"} bytes, declared {n} (7.1)')
    return out


def content_stream(content: Content, codec: int) -> bytes:
    """7.1: content byte, encoded and decoded length, the encoded payload and its CRC; encode pads it to K."""
    payload = content.payload()
    encoded = compress(codec, payload)
    first = codec << 6 | content.kind << 4 | (content.name is not None) << 3
    crc = zlib.crc32(payload).to_bytes(4, 'big')
    return bytes([first]) + leb128(len(encoded)) + leb128(len(payload)) + encoded + crc


def parse_stream(s: bytes) -> tuple[Content, int]:
    """7.1: the content and the codec of a content stream padded to K."""
    c = s[0]
    codec, kind = c >> 6, c >> 4 & 3
    if codec == 3 or kind == 3 or c & 7:
        raise ValueError(f'content byte {c:02x} uses reserved values (7.1)')
    enc, at = read_leb128(s, 1)
    dec, at = read_leb128(s, at)
    if at + enc + 4 > len(s):
        raise ValueError('content stream longer than K (7.1)')
    if dec > LIMIT:
        raise ValueError(f'decoded length {dec} above the reader limit (10)')
    out = decompress(codec, s[at:at + enc], dec)
    if zlib.crc32(out) != int.from_bytes(s[at + enc:at + enc + 4], 'big'):
        raise ValueError('CRC mismatch (7.1)')
    at, name, media_type = 0, None, None
    if c & 8:  # named: F, then F bytes of UTF-8 file name
        if not out or not out[0] or 1 + out[0] > len(out):
            raise ValueError('name empty or past the end of the payload (7.1)')
        name, at = out[1:1 + out[0]].decode(), 1 + out[0]
    if kind == 2:  # typed: L, then L bytes of ASCII media type
        if at >= len(out) or at + 1 + out[at] > len(out) or not out[at + 1:at + 1 + out[at]].isascii():
            raise ValueError('typed payload without an ASCII media type (7.1)')
        media_type, at = out[at + 1:at + 1 + out[at]].decode('ascii'), at + 1 + out[at]
    if kind == 1:
        out[at:].decode()  # strict UTF-8, a BOM kept
    return Content(kind, out[at:], name, media_type), codec


# 7.2: capacity and codewords


@dataclass(frozen=True)
class Capacity:
    """7.2: the data bit count T, the codewords as runs of equal ones in codeword order, and the capacity K in bytes."""

    T: int
    ldpc: bool  # T >= 4096: LDPC on bits, else Reed-Solomon on bytes
    groups: tuple[Group, ...]  # (count, n, k): bits for LDPC, bytes for Reed-Solomon
    K: int

    @property
    def B(self) -> int:
        """7.2: the number of codewords."""
        return sum(c for c, _, _ in self.groups)


def capacity(pal: int, level: int, M: int) -> Capacity:
    """7.2: the codewords of M data modules."""
    T = (M, M // 2 * 3, 3 * M)[pal]
    ldpc = T >= 4096
    total = T if ldpc else T // 8
    B = -(-total // (8192 if ldpc else 255))
    if not B:
        return Capacity(T, ldpc, (), 0)
    # n_i = total / B, plus 1 for i < total mod B, so the longer codewords come first
    sizes = [(c, n) for c, n in ((total % B, total // B + 1), (B - total % B, total // B)) if c]
    if ldpc:
        groups = tuple((c, n, ldpc_dims(n, LDPC_NB[level], LDPC_MB[level])[2]) for c, n in sizes)
        return Capacity(T, ldpc, groups, sum(c * k for c, _, k in groups) // 8)
    groups = tuple((c, n, n - ((n << level) + 15) // 16) for c, n in sizes)  # k = n - ceil(n * 2^level / 16)
    return Capacity(T, ldpc, groups, sum(c * k for c, _, k in groups))


def chunks(groups: Iterable[Group], size: int = 512) -> Iterator[tuple[slice, int, int]]:
    """Runs of at most size equal codewords as (rows, n, k), in codeword order, to bound the temporaries."""
    row = 0
    for c, n, k in groups:
        for a in range(row, row + c, size):
            yield slice(a, min(a + size, row + c)), n, k
        row += c


# 7.3.1: LDPC

LDPC_NB, LDPC_MB = (48, 48, 24, 24), (3, 6, 6, 12)  # 7.2: base matrix columns and rows, by level
SURE = 1e30  # the confidence of a shortened bit


def ldpc_dims(n: int, nb: int, mb: int) -> tuple[int, int, int]:
    """7.2: the lifting size Z, the shortened bits s and the transmitted information bits k of an n bit codeword."""
    Z = -(-n // nb)
    s = nb * Z - n
    return Z, s, (nb - mb) * Z - s


@lru_cache(None)
def ldpc_shifts(nb: int, mb: int, Z: int) -> tuple[tuple[int | None, ...], ...]:
    """7.3.1: shift(r, c) for block rows 0 to mb-1 and block columns 0 to nb-1, None for an empty block."""
    state = (SEED + 65536 * nb + Z) % (1 << 32) or 1

    def step() -> int:  # 7.5, outputting the full 32 bit state
        nonlocal state
        state ^= state << 13 & 0xFFFFFFFF
        state ^= state >> 17
        state ^= state << 5 & 0xFFFFFFFF
        return state

    x = mb // 2
    t: list[list[int | None]] = [[None] * nb for _ in range(mb)]
    t[0][nb - mb] = t[mb - 1][nb - mb] = 1  # P0
    t[x][nb - mb] = 0
    for i in range(1, mb):  # Pi: the dual diagonal
        t[i - 1][nb - mb + i] = t[i][nb - mb + i] = 0
    used = {(q, r): {0} for q in range(mb) for r in range(q + 1, mb)}  # D(q, r)
    used[0, x].add(1)  # P0
    used[x, mb - 1].add(Z - 1)
    for c in range(nb - mb):
        rows = sorted({(c + o) % mb for o in (0, 1, 2, 4)})
        for _ in range(65536):
            draw = [step() % Z for _ in rows]  # one per row, in increasing row order
            diffs = {(q, r): (a - b) % Z for (q, a), (r, b) in combinations(zip(rows, draw), 2)}
            if all(d not in used[qr] for qr, d in diffs.items()):
                break
        else:
            raise ValueError(f'no 4-cycle free shifts for nb {nb}, mb {mb}, Z {Z}, column {c} in 65536 draws')
        for qr, d in diffs.items():
            used[qr].add(d)
        for r, a in zip(rows, draw):
            t[r][c] = a
    return tuple(map(tuple, t))


@lru_cache(None)
def ldpc_layers(nb: int, mb: int, Z: int) -> list[NDArray[np.int64]]:
    """7.3.1: per block row, the frame bit of each nonempty block and check j: bit c*Z + (j + t) mod Z."""
    j = np.arange(Z)
    return [np.array([c * Z + (j + t) % Z for c, t in enumerate(row) if t is not None]) for row in ldpc_shifts(nb, mb, Z)]


def ldpc_parity(u: NDArray[np.uint8], nb: int, mb: int, Z: int) -> NDArray[np.uint8]:
    """7.3.1, the encoder: the mb*Z parity bits P0 to P(mb-1) that follow the (nb-mb)*Z information bits u.

    u holds the shortened zeros too, one codeword per column when it is 2D.
    """
    t = ldpc_shifts(nb, mb, Z)
    u = np.asarray(u, np.uint8)
    blocks = u.reshape(nb - mb, Z, *u.shape[1:])
    L = [np.zeros_like(blocks[0]) for _ in range(mb)]
    for r in range(mb):
        for c in range(nb - mb):
            shift = t[r][c]
            if shift is not None:
                L[r] ^= np.roll(blocks[c], -shift, axis=0)  # u_c[j + shift(r, c)]
    x = mb // 2
    P = [np.bitwise_xor.reduce(L)]  # P0: the XOR of all block rows
    P.append(L[0] ^ np.roll(P[0], -1, axis=0))  # P1 from row 0, with P0[j + 1]
    for r in range(1, mb - 1):  # P(r+1) from row r
        P.append(P[r] ^ L[r] ^ P[0] if r == x else P[r] ^ L[r])
    return np.concatenate(P)


def ldpc_decode(llr: np.ndarray, nb: int, mb: int, Z: int, iters: int = 50,
                alpha: float = 0.8) -> tuple[NDArray[np.uint8], Mask]:
    """7.3.1 (informative): layered normalized min sum, block rows in order.

    llr holds frame confidences (nb*Z, codewords), positive for 0 and 0 when erased.
    Returns the hard decisions and, per codeword, whether every check holds.
    """
    layers = ldpc_layers(nb, mb, Z)
    L = np.array(llr, np.float32).reshape(nb * Z, -1)
    msg = [np.zeros(idx.shape + L.shape[1:], np.float32) for idx in layers]
    for _ in range(iters):
        for idx, m in zip(layers, msg):
            x = L[idx] - m  # (blocks, Z, codewords): bit to check, one bit per block in each check
            a = np.abs(x)
            m1 = a.min(0)
            eq = a == m1
            m2 = np.where(eq.sum(0) > 1, m1, np.where(eq, np.inf, a).min(0))  # the smallest of the others at the minimum
            m[...] = alpha * np.where(eq, m2, m1)  # check to bit: the smallest other magnitude,
            neg = x < 0
            np.negative(m, out=m, where=neg ^ np.logical_xor.reduce(neg, 0))  # with the sign of the others
            L[idx] = x + m
        hard = L < 0
        ok = ~np.any([np.logical_xor.reduce(hard[idx], 0).any(0) for idx in layers], 0)
        if ok.all():
            break
    return hard.astype(np.uint8), ok


def ldpc_codewords(info: NDArray[np.uint8], n: int, nb: int, mb: int) -> NDArray[np.uint8]:
    """7.2, 7.3.1: rows of k information bits to rows of the n transmitted bits: the information bits, then P0 to P(mb-1)."""
    Z, s, k = ldpc_dims(n, nb, mb)
    u = np.zeros(((nb - mb) * Z, len(info)), np.uint8)
    u[:k] = info.T  # the shortened bits stay 0 and are not transmitted
    return np.hstack([info, ldpc_parity(u, nb, mb, Z).T])


def ldpc_correct(x: NDArray[np.uint8], e: Mask, nb: int, mb: int, first: int, iters: int = 50) -> NDArray[np.uint8]:
    """7.3.1: received codewords (rows of n bits) with their erasures to the k information bits of each."""
    Z, s, k = ldpc_dims(x.shape[1], nb, mb)
    f = np.zeros((nb * Z, len(x)), np.uint8)  # frames, the shortened bits 0
    f[:k], f[k + s:] = x[:, :k].T, x[:, k:].T
    i = (nb - mb) * Z
    # a frame is a codeword when its parity is the encoder's: only the others need the decoder
    bad = np.flatnonzero(e.any(1) | (ldpc_parity(f[:i], nb, mb, Z) != f[i:]).any(0))
    if len(bad):
        llr = 1 - 2 * f[:, bad].astype(np.float32)  # hard reads at confidence 1
        llr[:k][e[bad, :k].T] = 0
        llr[k + s:][e[bad, k:].T] = 0
        llr[k:k + s] = SURE
        f[:, bad], ok = ldpc_decode(llr, nb, mb, Z, iters)
        if not ok.all():
            raise ValueError(f'LDPC codeword {first + bad[~ok][0]} not decoded in {iters} iterations')
    return f[:k].T


# 7.3.2: Reed-Solomon


def gf_tables() -> tuple[list[int], list[int]]:
    """7.3.2: exp and log tables of GF(2^8) with 0x11D and alpha = 2; exp is doubled, so a sum of logs needs no mod."""
    exp, log = [0] * 510, [0] * 256
    v = 1
    for i in range(255):
        exp[i] = exp[i + 255] = v
        log[v] = i
        v = (v << 1) ^ (0x11D if v & 0x80 else 0)
    return exp, log


EXP, LOG = gf_tables()


def mul(a: int, b: int) -> int:
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def div(a: int, b: int) -> int:
    return EXP[(LOG[a] - LOG[b]) % 255] if a else 0


MUL = np.array([[mul(a, b) for b in range(256)] for a in range(256)], np.uint8)  # the product table, for rs_parity


def peval(poly: list[int], x: int) -> int:
    """A polynomial, lowest degree first, at x."""
    y = 0
    for c in reversed(poly):
        y = mul(y, x) ^ c
    return y


def pmul(a: list[int], b: list[int]) -> list[int]:
    r = [0] * (len(a) + len(b) - 1)
    for i, u in enumerate(a):
        for j, w in enumerate(b):
            r[i + j] ^= mul(u, w)
    return r


def rs_parity(data: NDArray[np.uint8] | list[int], p: int) -> NDArray[np.uint8]:
    """7.3.2: the remainder of data(x) * x^p by g(x) = (x - alpha^0) ... (x - alpha^(p-1)), highest degree first.

    data is one codeword, or one per row.
    """
    g = [1]
    for i in range(p):
        g = pmul(g, [EXP[i], 1])  # lowest degree first: alpha^i + x
    tg = MUL[:, g[-2::-1]]  # row f: f * g_(p-1), ..., f * g_0
    d = np.asarray(data, np.uint8)
    rows = np.atleast_2d(d)
    rem = np.zeros((len(rows), p + 1), np.uint8)  # the last column stays 0
    for col in rows.T:  # long division, one data byte per step, all rows at once
        rem[:, :p] = rem[:, 1:] ^ tg[col ^ rem[:, 0]]
    return rem[:, :p] if d.ndim == 2 else rem[0, :p]


def rs_decode(cw: list[int], p: int, erasures: Iterable[int] = ()) -> list[int] | None:
    """7.2, 7.3.2: errors and erasures decoding within 2e + s <= p: the corrected codeword, or None."""
    n = len(cw)
    syn = [peval(cw[::-1], EXP[j]) for j in range(p)]
    if not any(syn):
        return list(cw)
    erased = sorted(set(erasures))
    s = len(erased)
    if s > p:
        return None
    gamma = [1]  # the erasure locator, X = alpha^(n-1-index)
    for i in erased:
        gamma = pmul(gamma, [1, EXP[n - 1 - i]])
    u = pmul(syn, gamma)[s:p]  # Forney syndromes
    sigma, b, L = [1], [1], 0  # Berlekamp-Massey for the error locator
    for r in range(len(u)):
        d = 0
        for i, c in enumerate(sigma[:r + 1]):
            d ^= mul(c, u[r - i])
        b = [0] + b
        if d:
            t = sigma + [0] * (len(b) - len(sigma))
            for i, c in enumerate(b):
                t[i] ^= mul(d, c)
            if 2 * L <= r:
                b, L = [div(c, d) for c in sigma], r + 1 - L
            sigma = t
    if 2 * L + s > p:
        return None
    lam = pmul(sigma, gamma)
    while lam[-1] == 0:
        lam.pop()
    pos = [i for i in range(n) if peval(lam, EXP[(n - 1 - i) * 254 % 255]) == 0]  # Chien search
    if len(pos) != len(lam) - 1:
        return None
    omega = pmul(syn, lam)[:p]
    dlam = [c if i % 2 else 0 for i, c in enumerate(lam)][1:]  # formal derivative
    out = list(cw)
    for i in pos:  # Forney, first root alpha^0: Y = X * omega(1/X) / lam'(1/X)
        xinv = EXP[(n - 1 - i) * 254 % 255]
        den = peval(dlam, xinv)
        if not den:
            return None
        out[i] ^= mul(EXP[n - 1 - i], div(peval(omega, xinv), den))
    return out if not any(peval(out[::-1], EXP[j]) for j in range(p)) else None


def rs_correct(x: NDArray[np.uint8], e: Mask, k: int, first: int) -> NDArray[np.uint8]:
    """7.3.2: received blocks (rows of n bytes) with their erasures to the k data bytes of each."""
    x = x.copy()
    p = x.shape[1] - k
    bad = e.any(1) | (rs_parity(x[:, :k], p) != x[:, k:]).any(1)  # a zero remainder means zero syndromes
    for i in np.flatnonzero(bad):
        r = rs_decode(x[i].tolist(), p, np.flatnonzero(e[i]).tolist())
        if r is None:
            raise ValueError(f'RS block {first + i} uncorrectable ({e[i].sum()} erasures, p = {p})')
        x[i] = r
    return x[:, :k]


# 7.4 to 7.6: interleaving, scrambling, module mapping


def interleave(X: NDArray[np.uint8], total: int) -> NDArray[np.uint8]:
    """7.4: unit j of every codeword in turn, j outer; X holds one codeword per row, the longer ones first."""
    return X.T.ravel()[:total]  # only the last unit row is cut short


def deinterleave[D: np.generic](units: NDArray[D], groups: tuple[Group, ...]) -> NDArray[D]:
    """7.4 in reverse: one codeword per row, zero padded."""
    Xt = np.zeros((groups[0][1], sum(c for c, _, _ in groups)), units.dtype)
    Xt.reshape(-1)[:len(units)] = units
    return Xt.T


def scrambler(count: int) -> NDArray[np.uint8]:
    """7.5: scrambler output bytes 0 to count - 1, counting from the seed."""
    s, out = SEED, bytearray(count)
    for i in range(count):  # the xorshift32 steps, inline for speed
        s ^= s << 13 & 0xFFFFFFFF
        s ^= s >> 17
        s ^= s << 5 & 0xFFFFFFFF
        out[i] = s & 0xFF
    return np.frombuffer(out, np.uint8)


def to_modules(pal: int, bits: NDArray[np.uint8], M: int) -> Grid:
    """7.6: the first T scrambled bits to M data module symbols."""
    if pal == 0:
        return bits
    codes = bits.reshape(-1, 3) @ np.array([4, 2, 1], np.uint8)  # the first bit is the MSB
    if pal == 2:
        return codes
    vals = np.zeros(M, np.uint8)  # 5.2: an odd last module is level 0
    vals[:M // 2 * 2] = P3_ENC[codes].ravel()
    return vals


def from_modules(pal: int, vals: Grid) -> tuple[NDArray[np.uint8], Mask]:
    """7.6 in reverse: data module symbols to the T scrambled bits, and which of them are erased.

    5: symbols outside the palette and the P3 pair (1, 1) are erasures.
    """
    if pal == 0:
        return vals & np.uint8(1), vals > 1
    if pal == 1:
        q = len(vals) // 2
        a, b = vals[0:2 * q:2], vals[1:2 * q:2]
        codes = P3_DEC[np.where((a < 3) & (b < 3), 3 * a + b, 4)]
    else:
        codes = np.where(vals < 8, vals, 8)
    bits = codes[:, None] >> np.array([2, 1, 0], np.uint8)  # the first bit is the MSB
    bits &= 1
    return bits.ravel(), np.repeat(codes > 7, 3)


# 7, 8: encoding and decoding module grids


def encode(stream: bytes, sym: Symbol) -> Grid:
    """4, 6, 7: a content stream to the module grid of the symbol, with 0 in every hole module (11)."""
    cells = cell_order(layout(sym), HOLE)
    is_data = cells == DATA
    M = int(is_data.sum())
    cap = capacity(sym.pal, sym.level, M)
    if cap.K < 7 or len(stream) > cap.K:
        raise ValueError(f'stream of {len(stream)} bytes, capacity K = {cap.K} (7.2)')
    s = np.frombuffer(bytes(stream) + bytes(cap.K - len(stream)), np.uint8)  # 7.1: zero padding up to K
    if cap.ldpc:  # 7.2: bits, MSB first, then zero bits up to sum(k_i)
        s = np.unpackbits(s, count=sum(c * k for c, _, k in cap.groups))
    nb, mb = LDPC_NB[sym.level], LDPC_MB[sym.level]
    X = np.zeros((cap.B, cap.groups[0][1]), np.uint8)
    at = 0
    for rows, n, k in chunks(cap.groups):  # 7.2, 7.3: one codeword per row
        info = s[at:at + (rows.stop - rows.start) * k].reshape(-1, k)
        at += info.size
        X[rows, :n] = ldpc_codewords(info, n, nb, mb) if cap.ldpc else np.hstack([info, rs_parity(info, n - k)])
    units = interleave(X, sum(c * n for c, n, _ in cap.groups))  # 7.4
    nbytes = (cap.T + 7) // 8
    scr = scrambler(max(sym.N, nbytes))
    b = np.packbits(units) if cap.ldpc else np.concatenate([units, np.zeros(nbytes - len(units), np.uint8)])
    bits = np.unpackbits(b ^ scr[:nbytes])[:cap.T]  # 7.5
    cells[is_data] = to_modules(sym.pal, bits, M)  # 7.6
    g = from_cell_order(cells, sym.H, sym.W)
    g[g == HOLE] = 0
    write_header(g, sym, scr)
    return g


def read_data(g: Grid, sym: Symbol) -> tuple[Content, int]:
    """7 in reverse: data modules to bits and erasures, unscramble, deinterleave, correct, then the content and codec."""
    vals = cell_order(g, 0)[cell_order(layout(sym), HOLE) == DATA]  # 4.6
    cap = capacity(sym.pal, sym.level, len(vals))
    if cap.K < 7:
        raise ValueError('K < 7 (7.2)')
    units, er = from_modules(sym.pal, vals)
    scr = scrambler((cap.T + 7) // 8)
    if cap.ldpc:  # 7.5
        units ^= np.unpackbits(scr, count=cap.T)
    else:  # 7.5; 8.7: a byte with an erased bit is an erased byte
        C = cap.T // 8
        units, er = np.packbits(units[:8 * C]) ^ scr[:C], er[:8 * C].reshape(C, 8).any(1)
    X = deinterleave(units, cap.groups)  # 7.4
    del units
    E = deinterleave(er, cap.groups)
    del er
    nb, mb = LDPC_NB[sym.level], LDPC_MB[sym.level]
    data, at = np.empty(sum(c * k for c, _, k in cap.groups), np.uint8), 0
    for rows, n, k in chunks(cap.groups):  # 7.3
        x, e = X[rows, :n], E[rows, :n]
        d = (ldpc_correct(x, e, nb, mb, rows.start) if cap.ldpc else rs_correct(x, e, k, rows.start)).ravel()
        data[at:at + d.size] = d
        at += d.size
    return parse_stream((np.packbits(data[:8 * cap.K]) if cap.ldpc else data).tobytes())  # 7.2: the first K bytes


class Decoded(NamedTuple):
    """8: what a reader gets from a symbol."""

    content: Content
    codec: int
    symbol: Symbol
    mirrored: bool


def decode(g: Grid) -> Decoded:
    """8, 11: a module grid to its content; a transposed grid is a mirror image."""
    g = np.asarray(g, np.uint8)
    for mirrored, grid in ((False, g), (True, g.T)):
        sym = read_header(grid)
        if sym:
            return Decoded(*read_data(grid, sym), sym, mirrored)
    raise ValueError('no header decodes, also not mirrored (8.3)')


# 9: writing and rendering


def is_utf8(data: bytes) -> bool:
    """UTF-8 without NUL bytes, which the writer takes as text."""
    try:
        data.decode()
    except UnicodeDecodeError:
        return False
    return b'\0' not in data


def file_content(data: bytes, name: str | None, media_type: str | None) -> Content:
    """7.1: the kind of a file as the writer picks it.

    Without a media type, or with only application/octet-stream, UTF-8 without NUL bytes is text.
    Otherwise it is typed when the media type is printable ASCII and not application/octet-stream, which binary says already.
    """
    if media_type in (None, '', 'application/octet-stream') and is_utf8(data):
        return Content(1, data, name)
    if media_type and media_type != 'application/octet-stream' and len(media_type) < 256 and re.fullmatch('[!-~]+', media_type):
        return Content(2, data, name, media_type)
    return Content(0, data, name)


def smallest_stream(content: Content) -> tuple[bytes, int]:
    """9: the content stream with every codec, the smallest kept, none on a tie; and its codec."""
    if len(content.payload()) > LIMIT:
        raise ValueError(f'payload above {LIMIT >> 20} MiB, the most that every reader accepts (11)')
    streams = [content_stream(content, codec) for codec in range(3)]
    codec = min(range(3), key=lambda c: len(streams[c]))
    return streams[codec], codec


def fit(stream_len: int, pal: int, level: int, aspect: float) -> Symbol:
    """9: the smallest W x H with W = round(H * aspect) whose capacity K holds the content stream.

    Then the level rises while the stream still fits the same W x H.
    """

    def fits(H: int, level: int) -> bool:
        try:
            return capacity(pal, level, data_modules(Symbol(round(H * aspect), H, pal, level))).K >= stream_len
        except ValueError:  # 4.3: below the minimum size
            return False

    hi = 1
    while not fits(hi, level):  # exponential search, then binary search: lo never fits, hi always does
        hi *= 2
    lo = hi // 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if fits(mid, level):
            hi = mid
        else:
            lo = mid
    while level < 3 and fits(hi, level + 1):
        level += 1
    return Symbol(round(hi * aspect), hi, pal, level)


def render(grid: Grid, pal: int, px: int, quiet: int, fmt: str) -> bytes:
    """9: a PNG or lossless WebP of the grid at px pixels per module, in a quiet zone of quiet modules (4.1)."""
    from PIL import Image

    width, height = (grid.shape[1] + 2 * quiet) * px, (grid.shape[0] + 2 * quiet) * px
    if fmt == 'webp' and max(width, height) > 16383:
        raise ValueError(f'{width} x {height} px is above the WebP limit of 16383 px per side: use png or a lower --px')
    img = Image.fromarray(np.pad(grid, quiet).repeat(px, 0).repeat(px, 1))  # the quiet zone is symbol 0
    img.putpalette(bytes.fromhex(''.join(COLORS[pal])))
    out = BytesIO()
    if fmt == 'webp':
        img.save(out, 'WEBP', lossless=True)
    else:
        img.save(out, 'PNG')
    return out.getvalue()


# 8: reading images


def orientations(a: np.ndarray) -> Iterator[tuple[bool, np.ndarray]]:
    """The 8 orientations of a sampled image: 4 quarter turns, then 4 of the transposed one, the mirror images."""
    for mirrored in (False, True):
        for turns in range(4):
            yield mirrored, np.rot90(a.swapaxes(0, 1) if mirrored else a, turns)


def nearest_swatch(colors: NDArray[np.uint8], sym: Symbol) -> Grid:
    """4.3, 8.6: each module takes the symbol of the nearest of the 8 palette swatches of band A in RGB.

    Swatch k is the 2 x 2 square at column 8 + N + 2 (k mod 2), row 2 (k / 2), and shows symbol k mod size.
    """
    c = colors.astype(np.float32)
    best = np.full(c.shape[:2], np.inf, np.float32)
    g = np.zeros(c.shape[:2], np.uint8)
    for k in range(8):
        x, y = 8 + sym.N + 2 * (k % 2), 2 * (k // 2)
        distance = ((c - c[y:y + 2, x:x + 2].reshape(-1, 3).mean(0)) ** 2).sum(2)
        closer = distance < best
        best[closer] = distance[closer]
        g[closer] = k % SIZE[sym.pal]
    return g


def read_image(img: Image.Image) -> Decoded:
    """8: a lossless image as writers render it, upright or mirrored, to its content.

    It needs a whole number of pixels per module and equal quiet zones on opposite sides.
    """
    # ponytail: samples the module centers of a clean rendering, no finder search, perspective or local
    # calibration (8.1 to 8.7), so it reads no camera photos; those take the web reader
    lum = np.asarray(img.convert('L'))
    dark = lum < (int(lum.min()) + int(lum.max())) / 2
    rows = np.flatnonzero(dark.any(1))
    if not len(rows):
        raise ValueError(f'no dark pixels: {PHOTOS}')
    y0 = int(rows[0])  # the topmost dark row is symbol row 0, as the quiet zone is light
    x0 = int(dark[y0].argmax())  # its leftmost dark pixel is the top left finder corner
    light = np.flatnonzero(~dark[y0, x0:])
    run = int(light[0]) if len(light) else dark.shape[1] - x0  # 4.2: the 7 dark modules of the finder edge
    px = run // 7
    width, height = dark.shape[1] - 2 * x0, dark.shape[0] - 2 * y0
    if not px or run % 7 or width % px or height % px:
        raise ValueError(f'not a whole number of pixels per module with equal quiet zones: {PHOTOS}')
    ys = np.arange(y0 + px // 2, y0 + height, px)  # the module centers
    xs = np.arange(x0 + px // 2, x0 + width, px)
    bw = dark[np.ix_(ys, xs)].astype(np.uint8)
    rgb = np.asarray(img.convert('RGB'))[np.ix_(ys, xs)]
    for (mirrored, g), (_, colors) in zip(orientations(bw), orientations(rgb)):
        sym = read_header(g)  # 6, 8.3: the header is black and white in every palette
        if sym is not None:
            break
    else:
        raise ValueError(f'no header decodes in any orientation: {PHOTOS}')
    if sym.pal:
        g = nearest_swatch(colors, sym)
    return Decoded(*read_data(g, sym), sym, mirrored)


# 10: content and security


def safe_name(name: str) -> str:
    """10: a stored file name to save under in the current directory.

    /, \\, control and bidirectional control characters become _, and . or .. becomes tessera.
    """
    name = CONTROLS.sub('_', name).replace('/', '_').replace('\\', '_')
    return 'tessera' if name in ('.', '..') else name


# 11: conformance, self test and bench


def check(path: str) -> int:
    """11: the writer reproduces every vector grid that has a stream, and the reader decodes every vector."""
    fails = 0
    with open(path) as f:
        vectors = json.load(f)
    for v in vectors:
        grid = np.frombuffer(''.join(v['grid']).encode(), np.uint8).reshape(v['H'], v['W']) - ord('0')
        if v['stream'] is None:
            print(f"{v['name']}: writer skip, no stream")
        else:
            sym = Symbol(v['W'], v['H'], v['pal'], v['level'], tuple(map(tuple, v['holes'])))
            try:
                diff = np.argwhere(encode(bytes.fromhex(v['stream']), sym) != grid)
                why = f'{len(diff)} modules differ, first at (x, y) = {tuple(diff[0][::-1].tolist())}' if len(diff) else ''
            except ValueError as e:
                why = str(e)
            fails += bool(why)
            print(f"{v['name']}: writer {'FAIL ' + why if why else 'pass'}")
        note = ''
        try:
            d = decode(grid)
            c, payload = d.content, d.content.payload()
            got = (payload.hex(), c.kind, d.codec, c.name)
            want = (v['decoded'], v['kind'], v['codec'], v['filename'])
            why = '' if got == want else f'got {got[1:]} {len(payload)} bytes, want {want[1:]} {len(want[0]) // 2} bytes'
            note = ' (mirrored)' if d.mirrored else ''
        except ValueError as e:
            why = str(e)
        fails += bool(why)
        print(f"{v['name']}: reader {'FAIL ' + why if why else 'pass' + note}")
    return 1 if fails else 0


def selftest() -> int:
    """The scrambler, both error correction codes at every LDPC lifting size, and image round trips."""
    assert scrambler(8).tobytes().hex() == '3aabac26af231a71'  # 7.5
    rnd = random.Random(1)
    for _ in range(300):  # 7.3.2: errors and erasures within 2e + s <= p
        n = rnd.randint(2, 255)
        p = rnd.randint(1, n - 1)
        data = [rnd.randrange(256) for _ in range(n - p)]
        cw = data + rs_parity(data, p).tolist()
        assert rs_decode(cw, p) == cw
        s = rnd.randint(0, p)
        e = rnd.randint(0, (p - s) // 2)
        idx = rnd.sample(range(n), s + e)
        bad = list(cw)
        for i in idx:
            bad[i] ^= rnd.randrange(1, 256) if i in idx[s:] else rnd.randrange(256)
        assert rs_decode(bad, p, idx[:s]) == cw, (n, p, s, e)
    rng = np.random.default_rng(1)
    for nb, mb in zip(LDPC_NB, LDPC_MB):  # 7.3.1 at every lifting size of 7.2: shifts within 65536 draws,
        for Z in range(-(-4096 // nb), -(-8192 // nb) + 1):  # no 4-cycles, and encoder frames meet every check
            t = ldpc_shifts(nb, mb, Z)
            for q, r in combinations(range(mb), 2):
                diff = [(a - b) % Z for a, b in zip(t[q], t[r]) if a is not None and b is not None]
                assert len(set(diff)) == len(diff), (nb, mb, Z, q, r)
            u = rng.integers(0, 2, (nb - mb) * Z, np.uint8)
            f = np.concatenate([u, ldpc_parity(u, nb, mb, Z)])
            assert not any(np.logical_xor.reduce(f[idx], 0).any() for idx in ldpc_layers(nb, mb, Z)), (nb, mb, Z)
    # the decoder repairs bit errors and erasures well inside its threshold
    for level, (errors, erasures) in enumerate(((0.001, 0.005), (0.003, 0.015), (0.006, 0.03), (0.015, 0.06))):
        nb, mb, n = LDPC_NB[level], LDPC_MB[level], int(rng.integers(4096, 8193))
        info = rng.integers(0, 2, (8, ldpc_dims(n, nb, mb)[2]), np.uint8)
        x = ldpc_codewords(info, n, nb, mb)
        assert (ldpc_correct(x ^ (rng.random(x.shape) < errors), rng.random(x.shape) < erasures, nb, mb, 0) == info).all()
    selftest_images()
    print('selftest pass')
    return 0


def selftest_images() -> None:
    """9, 8: write and read in memory, through PNG and lossless WebP, in every palette, and a mirror image."""
    from PIL import Image

    rnd = random.Random(2)
    cases = [  # data, name, media type, palette, format, px, quiet, mirrored, the kind it gets
        (rnd.randbytes(1000), 'report.pdf', 'application/pdf', 2, 'png', 1, 1, False, 2),  # LDPC
        (b'<script>\n  let count = 0\n</script>\n', 'Counter.svelte', None, 1, 'webp', 3, 2, False, 1),
        ('text from stdin, \u00fcnnamed\n'.encode(), None, None, 0, 'png', 2, 4, False, 1),
        (b'\0' + rnd.randbytes(200), None, None, 2, 'webp', 4, 1, True, 0),
    ]
    for data, name, media_type, pal, fmt, px, quiet, mirrored, kind in cases:
        content = file_content(data, name, media_type)
        assert content.kind == kind, (name, content.kind)
        stream, codec = smallest_stream(content)
        sym = fit(len(stream), pal, 2, 4 / 3)
        img: Image.Image = Image.open(BytesIO(render(encode(stream, sym), pal, px, quiet, fmt)))
        if mirrored:
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        assert read_image(img) == (content, codec, sym, mirrored), (name, fmt)
    assert safe_name('a/b\\c\x1b\u202efdp.exe') == 'a_b_c__fdp.exe' and safe_name('..') == 'tessera'


def bench(W: int, H: int, pal: int, level: int) -> int:
    """Encode and decode a random codec none payload that fills the capacity; print the times and the peak RSS."""
    import resource

    sym = Symbol(W, H, pal, level)
    K = capacity(pal, level, data_modules(sym)).K
    P = next(P for P in range(K - 7, -1, -1) if 5 + 2 * len(leb128(P)) + P <= K)  # 7.1: two lengths and the CRC
    payload = random.randbytes(P)
    stream = content_stream(Content(0, payload), 0)
    t0 = time.perf_counter()
    g = encode(stream, sym)
    t1 = time.perf_counter()
    assert decode(g).content.body == payload
    t2 = time.perf_counter()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss << (0 if sys.platform == 'darwin' else 10)
    print(f'{W}x{H} {PALETTES[pal]} {LEVELS[level]}: {P} payload bytes, '
          f'encode {t1 - t0:.1f} s, decode {t2 - t1:.1f} s, peak RSS {rss >> 20} MiB')
    return 0


# command line


def aspect_ratio(s: str) -> float:
    """argparse type: width to height, as 4:3, 4/3 or a decimal such as 1.85."""
    m = re.fullmatch(r'(\d*\.?\d+)(?:[:/](\d*\.?\d+))?', s.strip())
    w, h = (float(m[1]), float(m[2] or 1)) if m else (0.0, 1.0)
    if not h or not 0.01 <= w / h <= 100:
        raise argparse.ArgumentTypeError(f'{s!r} is no aspect ratio such as 4:3, 16:9 or 1.85 between 1:100 and 100:1')
    return w / h


def positive(s: str) -> int:
    """argparse type: an integer of at least 1."""
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError(f'{s} is below 1')
    return n


def cmd_write(args: argparse.Namespace) -> int:
    """9: tessera.py write, a file or stdin to a symbol image."""
    if args.output is None and sys.stdout.isatty():
        raise ValueError('refusing to write image bytes to a terminal: redirect stdout or use -o')
    if args.file == '-':
        data, name, media_type = sys.stdin.buffer.read(), None, None
    else:
        with open(args.file, 'rb') as f:
            data = f.read()
        name = os.path.basename(args.file)
        media_type, encoding = mimetypes.guess_type(args.file)
        if encoding:  # such as .tar.gz: the guess is the type before the compression
            media_type = None
    if args.name is not None:
        name = args.name
    if args.no_name:
        name = None
    content = file_content(data, name, args.type or media_type)
    stream, codec = smallest_stream(content)
    sym = fit(len(stream), PALETTES.index(args.palette), LEVELS.index(args.level), args.aspect)
    fmt = args.format or ('webp' if os.path.splitext(args.output or '')[1].lower() == '.webp' else 'png')
    image = render(encode(stream, sym), sym.pal, args.px, args.quiet, fmt)
    if args.output:
        with open(args.output, 'wb') as f:
            f.write(image)
    else:
        sys.stdout.buffer.write(image)
    width, height = (sym.W + 2 * args.quiet) * args.px, (sym.H + 2 * args.quiet) * args.px
    what = content.media_type if content.kind == 2 else KINDS[content.kind]
    print(f'{args.output or "stdout"}: {width} x {height} px {fmt} of {sym}, {name or "unnamed"}, {len(data)} bytes '
          f'of {what}, a {len(stream)} byte stream with codec {CODECS[codec]}', file=sys.stderr)
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    """8, 10: tessera.py read, a symbol image back to its file."""
    from PIL import Image

    with Image.open(args.image) as img:
        d = read_image(img)
    c = d.content
    out = args.output
    if out is None:
        if c.name is not None:
            out = safe_name(c.name)
        elif c.kind == 1 or not sys.stdout.isatty():
            out = '-'
        else:
            raise ValueError('binary content without a name: redirect stdout or use -o')
    if out == '-':
        sys.stdout.buffer.write(c.body)
        sys.stdout.flush()
    else:
        try:
            with open(out, 'wb' if args.force else 'xb') as f:
                f.write(c.body)
        except FileExistsError:
            raise ValueError(f'{out} exists: use --force to overwrite it, or -o') from None
    what = CONTROLS.sub('_', c.media_type) if c.media_type is not None else KINDS[c.kind]
    if c.kind == 1 and re.search(f'[{BIDI}]', c.body.decode()):  # 10: SHOULD warn
        what += ' with bidirectional control characters, which can make it read differently than it is'
    print(f'{safe_name(c.name) if c.name else "unnamed"}: {len(c.body)} bytes of {what}, from {d.symbol}'
          f'{", a mirror image" if d.mirrored else ""}, to {"stdout" if out == "-" else out}', file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog='tessera.py', description=__doc__.split('\n')[0],
                                epilog='Each command has its own --help.')
    p.add_argument('--selftest', action='store_true', help='check error correction, LDPC shifts and image round trips')
    sub = p.add_subparsers(dest='command', metavar='{write,read,check,bench}')

    w = sub.add_parser('write', help='encode a file into a PNG or lossless WebP symbol',
                       description='Encode a file, or stdin as -, into a symbol image (SPEC 9): '
                                   'with the smallest codec, at the smallest size of the aspect ratio, '
                                   'and at the highest level from --level that still fits that size.')
    w.add_argument('file', metavar='FILE|-')
    w.add_argument('-o', '--output', metavar='OUT', help='the image file, else stdout when it is not a terminal')
    w.add_argument('--format', choices=('png', 'webp'), help='the image format, else from the OUT extension, else png')
    w.add_argument('--palette', choices=PALETTES, default='P8', help='default %(default)s')
    w.add_argument('--level', choices=LEVELS, default='E25', help='the lowest ECC level, default %(default)s')
    w.add_argument('--aspect', type=aspect_ratio, default='4:3',
                   help='width to height, such as 16:9 or 1.85, default %(default)s')
    w.add_argument('--px', type=positive, default=4, help='pixels per module, default %(default)s')
    w.add_argument('--quiet', type=positive, default=4, help='the quiet zone in modules, default %(default)s')
    name = w.add_mutually_exclusive_group()
    name.add_argument('--name', help='the file name to store, default the base name of FILE, none for stdin')
    name.add_argument('--no-name', action='store_true', help='store no file name')
    w.add_argument('--type', metavar='MEDIA', help='the media type, default a guess from the file name')
    w.set_defaults(run=cmd_write)

    r = sub.add_parser('read', help='decode a symbol image back to its file',
                       description='Decode a lossless symbol image as writers render it, this tool and the web writer: '
                                   'a whole number of pixels per module and equal quiet zones, upright or mirrored. '
                                   f'Camera photos are out of scope: use the web reader at {READER}.',
                       epilog='Writes the body without its name and media type: to OUT; '
                              'else a named payload to its name in the current directory, '
                              'with /, \\, control and bidirectional control characters as _ (SPEC 10); '
                              'else text to stdout; else binary to stdout when it is not a terminal. '
                              'Never overwrites a file without --force.')
    r.add_argument('image', metavar='IMAGE')
    r.add_argument('-o', '--output', metavar='OUT|-', help='the output file, or - for stdout')
    r.add_argument('--force', action='store_true', help='overwrite an existing file')
    r.set_defaults(run=cmd_read)

    c = sub.add_parser('check', help='run the writer and reader conformance checks on test vectors (SPEC 11)')
    c.add_argument('vectors', metavar='VECTORS.json')
    c.set_defaults(run=lambda a: check(a.vectors))

    b = sub.add_parser('bench', help='encode and decode a random payload that fills the capacity')
    b.add_argument('W', type=int, help='width in modules')
    b.add_argument('H', type=int, help='height in modules')
    b.add_argument('pal', type=int, choices=range(3), help='palette code: 0 P2, 1 P3, 2 P8')
    b.add_argument('level', type=int, choices=range(4), help='level code: 0 E6, 1 E12, 2 E25, 3 E50')
    b.set_defaults(run=lambda a: bench(a.W, a.H, a.pal, a.level))

    args = p.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.command is None:
        p.print_help(sys.stderr)
        return 2
    try:
        return args.run(args)
    except (ValueError, OSError) as e:
        print(f'tessera.py {args.command}: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
