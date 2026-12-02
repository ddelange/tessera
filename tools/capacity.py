#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# /// script
# requires-python = ">=3.14"
# ///
"""Compute the SPEC.md symbol layout, payload capacity and random error tolerance.

Usage:
  capacity.py W H [--hole x,y,w,h]...   one symbol
  capacity.py --table                    the capacity table in SPEC.md
"""

import argparse
from math import comb

S = 32  # alignment grid spacing
BITS = {"P2": lambda m: m, "P3": lambda m: m // 2 * 3, "P8": lambda m: 3 * m}
LEVELS = ["E6", "E12", "E25", "E50"]  # parity fraction 2**code / 16


def header_bytes(W, H, holes):
    """Part A is 4 data + 4 parity bytes; part B (32 bit dimensions, 4 byte hole records) adds its own 1:1 parity."""
    wide = max(W, H) > 4095
    part_b = (8 if wide else 0) + 4 * len(holes)
    return 8 + 2 * part_b


def band_length(W, H, holes, pal):
    """Header bytes plus 4 palette block columns for P3 and P8."""
    return header_bytes(W, H, holes) + (0 if pal == "P2" else 4)


def fixed_rects(W, H, b):
    """Inclusive rects x0, y0, x1, y1 that are never data."""
    return [
        (0, 0, 7, 7), (W - 8, 0, W - 1, 7), (0, H - 8, 7, H - 1),  # finders + separators
        (8, 0, b + 7, 8),  # band A: header columns, palette block, timing row 8
        (W - 9, 8, W - 1, b + 7),  # band B: header rows, palette block, timing column W-9
        (W - 9, H - 9, W - 5, H - 5),  # corner alignment pattern
    ]


def free_modules(W, H, holes=(), pal="P2"):
    """Count data modules: everything not finder, band, alignment pattern or hole."""
    return reserved_grid(W, H, holes, pal).count(0)


def reserved_grid(W, H, holes=(), pal="P2"):
    """Row major W*H bytearray, 1 where a module is not data."""
    b = band_length(W, H, holes, pal)
    if W < b + 17 or H < b + 17:
        raise ValueError(f"symbol too small: need W, H >= {b + 17}")
    fixed = fixed_rects(W, H, b)
    hole_rects = [(x, y, x + w - 1, y + h - 1) for x, y, w, h in holes]
    if sum(w * h for _, _, w, h in holes) * 4 > W * H:
        raise ValueError("holes cover more than 1/4 of the symbol")
    ux, uy = W // 256 + 1, H // 256 + 1  # hole grid
    for i, (r, (x, y, w, h)) in enumerate(zip(hole_rects, holes)):
        if r[0] < 0 or r[1] < 0 or r[2] >= W or r[3] >= H or any(overlap(r, f) for f in fixed + hole_rects[:i]) \
                or x % ux or w % ux or y % uy or h % uy:
            raise ValueError(f"hole {r} out of bounds, overlapping, over a reserved area or off the {ux} x {uy} hole grid")
    grid = bytearray(W * H)
    for x0, y0, x1, y1 in fixed + hole_rects:
        for y in range(y0, y1 + 1):
            grid[y * W + x0 : y * W + x1 + 1] = b"\1" * (x1 - x0 + 1)
    for cx in centers(W):  # the corner pattern is in fixed, so it is skipped here
        for cy in centers(H):
            r = (cx - 2, cy - 2, cx + 2, cy + 2)
            if not any(overlap(r, f) for f in fixed + hole_rects):
                for y in range(r[1], r[3] + 1):
                    grid[y * W + r[0] : y * W + r[2] + 1] = b"\1" * 5
    return grid


def centers(length):
    span = length - 13
    nx = max(1, (span + S // 2) // S)
    return [6 + (2 * i * span + nx) // (2 * nx) for i in range(nx + 1)]


def overlap(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def blocks(c, level):
    """(n, p) per RS block."""
    b = -(-c // 255)
    return [(n, parity(n, level)) for n in (c // b + (i < c % b) for i in range(b))]


def parity(n, level):
    """Parity bytes for a block of n bytes; works on numpy arrays too."""
    return -(-n * 2 ** LEVELS.index(level) // 16)


def varint_len(v):
    return max(1, -(-v.bit_length() // 7))


LDPC_MIN_BITS = 4096
NB = {"E6": 48, "E12": 48, "E25": 24, "E50": 24}  # LDPC base matrix columns
MB = {"E6": 3, "E12": 6, "E25": 6, "E50": 12}  # LDPC base matrix rows, code rate (nb - mb) / nb


def ldpc_codewords(T, level):
    """SPEC 7.2: (n, Z, s, k) per LDPC codeword."""
    nb, mb, B = NB[level], MB[level], -(-T // 8192)
    out = []
    for i in range(B):
        n = T // B + (i < T % B)
        Z = -(-n // nb)
        s = nb * Z - n
        out.append((n, Z, s, (nb - mb) * Z - s))
    return out


def data_capacity(modules, palette, level):
    """SPEC 7.2: data capacity K in bytes, LDPC from 4096 data bits, Reed-Solomon below."""
    T = BITS[palette](modules)
    if T >= LDPC_MIN_BITS:
        return sum(k for *_, k in ldpc_codewords(T, level)) // 8
    return sum(n - p for n, p in blocks(T // 8, level))


def payload_capacity(modules, palette, level):
    """Max payload bytes with codec none: K minus content byte, two LEB128 lengths and CRC-32."""
    k = data_capacity(modules, palette, level)
    cap = k - 5
    while cap > 0 and cap + 2 * varint_len(cap) > k - 5:
        cap -= 1
    return max(cap, 0)


def iid_tolerance(c, level, fail=0.01):
    """Reed-Solomon only: highest iid byte error rate at which the whole symbol fails with probability <= fail."""
    sizes = {}
    for n, p in blocks(c, level):
        sizes[(n, p // 2)] = sizes.get((n, p // 2), 0) + 1

    def symbol_fail(eps):
        ok = 1.0
        for (n, t), count in sizes.items():
            tail = sum(comb(n, k) * eps**k * (1 - eps) ** (n - k) for k in range(t + 1, n + 1))
            ok *= (1 - tail) ** count
        return 1 - ok

    lo, hi = 0.0, 0.5
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if symbol_fail(mid) <= fail else (lo, mid)
    return lo


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dims", nargs="*", type=int)
    p.add_argument("--hole", action="append", default=[], type=lambda s: tuple(map(int, s.split(","))))
    p.add_argument("--table", action="store_true")
    a = p.parse_args()
    sizes = [(25, 25), (29, 29), (64, 64), (177, 177), (256, 192), (800, 600), (1600, 1200), (3200, 2400), (8000, 6000)] if a.table else [tuple(a.dims)]
    cols = [(pal, lvl) for pal in BITS for lvl in ("E6", "E25", "E50")]
    print("W x H".ljust(12) + "P2 data".rjust(8) + "".join(f"{pal}-{lvl}".rjust(11) for pal, lvl in cols))
    for W, H in sizes:
        m = {}
        for pal in BITS:
            try:
                m[pal] = free_modules(W, H, a.hole, pal)
            except ValueError:  # P3 and P8 need room for the palette blocks
                pass
        print(
            f"{W}x{H}".ljust(12) + f"{m['P2'] / (W * H):.1%}".rjust(8)
            + "".join(str(payload_capacity(m[pal], pal, lvl) if pal in m else "-").rjust(11) for pal, lvl in cols)
        )


assert centers(21) == [6, 14] and centers(45) == [6, 38] and centers(77) == [6, 38, 70]
assert free_modules(25, 25) == 25 * 25 - 3 * 64 - 2 * 8 * 9 - 25  # only the corner alignment pattern fits
assert free_modules(29, 29, pal="P8") == 29 * 29 - 3 * 64 - 2 * 12 * 9 - 25
assert header_bytes(4095, 25, []) == 8 and header_bytes(4096, 25, []) == 24 and header_bytes(100, 100, [(40, 40, 9, 9)]) == 16
assert payload_capacity(8 * 255, "P2", "E12") == 223 - 9  # two 2 byte varints

if __name__ == "__main__":
    main()
