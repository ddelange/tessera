#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Compare byte to block interleavers under 2D burst damage on the SPEC.md layout, at E25.

Usage: burst_sim.py [W H]...      default sizes 800 600 987 600 1024 768

Schemes: cyclic (SPEC 7.4), a random permutation, and for P2 a 2D lattice over cells.
A block fails when its damaged bytes exceed t = p // 2: errors only, the worst case.
"""

import sys

import numpy as np

import capacity

BITS = {"P2": 1, "P8": 3}
LEVEL = "E25"


def module_order(W, H, pal):
    """x, y of each data module in SPEC 4.6 cell order."""
    free = np.frombuffer(capacity.reserved_grid(W, H, pal=pal), np.uint8).reshape(H, W) == 0
    ys, xs = np.nonzero(free)
    order = np.lexsort((xs % 4, ys % 2, xs // 4, ys // 2))  # last key is the primary one
    return xs[order], ys[order]


def cyclic(n):
    """Block of each placed byte for the SPEC 7.4 loop; longer blocks come first."""
    lo = n.min()
    return np.concatenate([np.tile(np.arange(len(n)), lo), np.nonzero(n > lo)[0]])


def best_lattice_a(B, sx=2.0):
    """a maximizing the shortest vector of {(u, v): u + a v = 0 mod B}, cells being 2x wider than high."""
    best, best_a = -1.0, 1
    for a in range(1, B):
        shortest = min(
            (sx * uu) ** 2 + v * v
            for v in range(int(np.sqrt(B)) * 3 + 2)
            for uu in ((-a * v) % B, (-a * v) % B - B)
            if uu or v
        )
        if shortest > best:
            best, best_a = shortest, a
    return best_a


def masks(W, H):
    def rect(y0, y1, x0, x1):
        m = np.zeros((H, W), bool)
        m[y0:y1, x0:x1] = True
        return m

    return {
        "blob 60x60": rect(200, 260, 300, 360),
        "100 row band": rect(100, 200, 0, W),
        "100 col band": rect(0, H, 100, 200),
        "1 row": rect(50, 51, 0, W),
        "1 col": rect(0, H, 50, 51),
        "1/9 corner": rect(0, H // 3, 0, W // 3),
    }


def run(W, H, pal, rng):
    xs, ys = module_order(W, H, pal)
    idx = -np.ones((H, W), np.int64)
    idx[ys, xs] = np.arange(len(xs))
    bits = BITS[pal]
    C = len(xs) * bits // 8
    n = np.array([n for n, _ in capacity.blocks(C, LEVEL)])
    schemes = {"cyclic": cyclic(n), "random": rng.permutation(np.repeat(np.arange(len(n)), n))}
    if pal == "P2":  # one byte per cell
        a = best_lattice_a(len(n))
        schemes[f"lattice a={a}"] = (xs[::8][:C] // 4 + a * (ys[::8][:C] // 2)) % len(n)
    print(f"{W}x{H} {pal} C={C} B={len(n)} t/n={min(capacity.parity(k, LEVEL) // 2 / k for k in n):.4f}")
    for name, scheme in schemes.items():
        sizes = np.bincount(scheme, minlength=len(n))
        if sizes.max() > 255:
            print(f"  {name}: block sizes {sizes.min()}..{sizes.max()}, over 255, not a valid RS layout")
        t = capacity.parity(sizes, LEVEL) // 2
        line = f"  {name:14s}"
        for label, mask in masks(W, H).items():
            mods = idx[mask & (idx >= 0)]
            hit = np.unique(np.concatenate([mods * bits + k for k in range(bits)]) // 8)
            hits = np.bincount(scheme[hit[hit < C]], minlength=len(n))
            line += f" | {label}: max {(hits / sizes).max():.3f} fail {(hits > t).sum()}"
        print(line)


def main():
    dims = [int(v) for v in sys.argv[1:]] or [800, 600, 987, 600, 1024, 768]
    rng = np.random.default_rng(1)
    for W, H in zip(dims[::2], dims[1::2]):
        for pal in BITS:
            run(W, H, pal, rng)


assert list(cyclic(np.array([3, 3, 2]))) == [0, 1, 2, 0, 1, 2, 0, 1]

if __name__ == "__main__":
    main()
