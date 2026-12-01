#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# ///
"""Compute the SPEC.md symbol layout and payload capacity.

Usage:
  capacity.py W H [--hole x,y,w,h]...   one symbol, all palettes and levels
  capacity.py --table                    the capacity table in SPEC.md
"""

import argparse

S = 32  # alignment grid spacing
BITS = {"P2": lambda m: m, "P3": lambda m: m // 2 * 3, "P8": lambda m: 3 * m}
LEVELS = "LMQH"  # parity fraction (level + 1) / 8


def header_bytes(holes):
    return 11 + 16 * len(holes)


def free_modules(W, H, holes=()):
    """Count data modules: everything not finder, header band, alignment pattern or hole."""
    n = header_bytes(holes)
    if W < n + 18 or H < 18:
        raise ValueError(f"symbol too small: need W >= {n + 18}, H >= 18")
    fixed = [  # inclusive rects x0, y0, x1, y1
        (0, 0, 7, 7), (W - 8, 0, W - 1, 7), (0, H - 8, 7, H - 1),  # finders + separators
        (8, 0, 8 + n, 7), (8, H - 8, 8 + n, H - 1),  # header bands + palette column
    ]
    hole_rects = [(x, y, x + w - 1, y + h - 1) for x, y, w, h in holes]
    for r in hole_rects:
        if r[0] < 0 or r[1] < 0 or r[2] >= W or r[3] >= H or any(overlap(r, f) for f in fixed):
            raise ValueError(f"hole {r} out of bounds or over a finder or header band")
    grid = bytearray(W * H)
    for x0, y0, x1, y1 in fixed + hole_rects:
        for y in range(y0, y1 + 1):
            grid[y * W + x0 : y * W + x1 + 1] = b"\1" * (x1 - x0 + 1)
    for cx in centers(W):
        for cy in centers(H):
            r = (cx - 2, cy - 2, cx + 2, cy + 2)
            if not any(overlap(r, f) for f in fixed + hole_rects):
                for y in range(r[1], r[3] + 1):
                    grid[y * W + r[0] : y * W + r[2] + 1] = b"\1" * 5
    return grid.count(0)


def centers(length):
    span = length - 13
    nx = max(1, (span + S // 2) // S)
    return [6 + (2 * i * span + nx) // (2 * nx) for i in range(nx + 1)]


def overlap(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def payload_capacity(modules, palette, level):
    """Max encoded stream bytes, after RS parity and the content header (1 + varint + crc32)."""
    c = BITS[palette](modules) // 8
    blocks = -(-c // 255)
    k = 0
    for i in range(blocks):
        n = c // blocks + (i < c % blocks)
        k += n - -(-n * (LEVELS.index(level) + 1) // 8)
    for varint in (1, 2, 3, 4, 5):
        cap = k - 5 - varint
        if cap < 128**varint:
            return max(cap, 0)
    raise ValueError("too large")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dims", nargs="*", type=int)
    p.add_argument("--hole", action="append", default=[], type=lambda s: tuple(map(int, s.split(","))))
    p.add_argument("--table", action="store_true")
    a = p.parse_args()
    sizes = [(64, 64), (128, 96), (256, 192), (800, 600), (1600, 1200), (2400, 1800), (3200, 2400)] if a.table else [tuple(a.dims)]
    print("W x H".ljust(12) + "data mods".rjust(10) + "".join(f"{pal}-{lvl}".rjust(10) for pal in BITS for lvl in "LMH"))
    for W, H in sizes:
        m = free_modules(W, H, a.hole)
        print(f"{W}x{H}".ljust(12) + f"{m / (W * H):.1%}".rjust(10) + "".join(str(payload_capacity(m, pal, lvl)).rjust(10) for pal in BITS for lvl in "LMH"))


assert centers(21) == [6, 14] and centers(45) == [6, 38] and centers(77) == [6, 38, 70]
assert free_modules(29, 18) == 29 * 18 - 3 * 64 - 2 * 8 * 12 - 25  # only the corner alignment pattern fits
assert payload_capacity(8 * 255, "P2", "L") == 223 - 7  # 2 byte varint

if __name__ == "__main__":
    main()
