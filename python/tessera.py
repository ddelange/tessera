#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 ddelange
# SPDX-License-Identifier: BSD-3-Clause
# /// script
# requires-python = ">=3.10"
# dependencies = ["brotli>=1.2", "numpy"]  # brotli output_buffer_limit bounds decoding
# ///
"""Independent Tessera (SPEC.md draft v0.6) reference writer and reader, on module grids.

Usage:
  tessera.py check vectors/vectors.json   run the writer and reader conformance checks (SPEC 11)
  tessera.py --selftest                   check the LDPC shifts and both error correction decoders
  tessera.py bench W H pal level          encode and decode a random payload that fills the capacity

For tools: ldpc_dims, ldpc_shifts, ldpc_layers, ldpc_parity, ldpc_decode (SPEC 7.2, 7.3.1).
"""
import json
import random
import sys
import time
import zlib
from functools import lru_cache
from itertools import combinations

import brotli
import numpy as np

DARK = (1, 2, 7)  # 5: darkest symbol of P2, P3, P8
SIZE = (2, 3, 8)
DATA, HOLE = 255, 254  # layout markers, never palette symbols
LIMIT = 16 << 20  # 10, 11: own bound on the decoded payload
# 5.2: 3 bit Gray code -> (first, second) level pair
P3_PAIR = {0b000: (0, 0), 0b001: (0, 1), 0b011: (0, 2), 0b010: (1, 2),
           0b110: (2, 2), 0b111: (2, 1), 0b101: (2, 0), 0b100: (1, 0)}
P3_ENC = np.array([P3_PAIR[c] for c in range(8)], np.uint8)  # code -> pair
P3_DEC = np.full(9, 8, np.uint8)  # 3 * first + second -> code, 8 marks the erasure (1,1)
for _c, (_a, _b) in P3_PAIR.items():
    P3_DEC[3 * _a + _b] = _c

# 7.3: GF(2^8) with 0x11D, alpha = 2
EXP, LOG = [0] * 510, [0] * 256
_v = 1
for _i in range(255):
    EXP[_i] = EXP[_i + 255] = _v
    LOG[_v] = _i
    _v = (_v << 1) ^ (0x11D if _v & 0x80 else 0)


def mul(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def div(a, b):
    return EXP[(LOG[a] - LOG[b]) % 255] if a else 0


MUL = np.array([[mul(a, b) for b in range(256)] for a in range(256)], np.uint8)


def peval(poly, x):  # polynomial with lowest degree first
    y = 0
    for c in reversed(poly):
        y = mul(y, x) ^ c
    return y


def pmul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, u in enumerate(a):
        for j, w in enumerate(b):
            r[i + j] ^= mul(u, w)
    return r


def rs_parity(data, p):
    """7.3: remainder of data(x) * x^p by g(x) = prod (x - alpha^i), i < p, highest degree first; one codeword per row."""
    g = [1]
    for i in range(p):
        g = pmul(g, [EXP[i], 1])  # lowest first: alpha^i + x
    tg = MUL[:, g[-2::-1]]  # row f: f * g_(p-1), ..., f * g_0
    d = np.asarray(data, np.uint8)
    rem = np.zeros((len(np.atleast_2d(d)), p + 1), np.uint8)  # last column stays 0
    for col in np.atleast_2d(d).T:  # long division, one data byte per step, all rows at once
        rem[:, :p] = rem[:, 1:] ^ tg[col ^ rem[:, 0]]
    return rem[:, :p] if d.ndim == 2 else rem[0, :p]


def rs_decode(cw, p, erasures=()):
    """7.2, 7.3: errors and erasures decoding, 2e + s <= p. Returns the corrected codeword or None."""
    n = len(cw)
    syn = [peval(cw[::-1], EXP[j]) for j in range(p)]
    if not any(syn):
        return list(cw)
    erasures = sorted(set(erasures))
    s = len(erasures)
    if s > p:
        return None
    gamma = [1]  # erasure locator, X = alpha^(n-1-index)
    for i in erasures:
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


def rs_correct(x, e, k, first):
    """7.3.2: received blocks (rows of n bytes) with their erasures -> the k data bytes of each."""
    x = x.copy()
    p = x.shape[1] - k
    bad = e.any(1) | (rs_parity(x[:, :k], p) != x[:, k:]).any(1)  # a zero remainder means zero syndromes
    for i in np.flatnonzero(bad):
        r = rs_decode(x[i].tolist(), p, np.flatnonzero(e[i]).tolist())
        if r is None:
            raise ValueError(f'RS block {first + i} uncorrectable ({e[i].sum()} erasures, p = {p})')
        x[i] = r
    return x[:, :k]


# 7.3.1: LDPC
LDPC_NB, LDPC_MB = (48, 48, 24, 24), (3, 6, 6, 12)  # 7.2: base matrix columns and rows by level
SURE = 1e30  # confidence of a shortened bit


def ldpc_dims(n, nb, mb):
    """7.2: lifting size Z, shortened bits s and transmitted information bits k of an n bit codeword."""
    Z = -(-n // nb)
    s = nb * Z - n
    return Z, s, (nb - mb) * Z - s


@lru_cache(None)
def ldpc_shifts(nb, mb, Z):
    """7.3.1: shift(r, c) for block rows 0..mb-1 and block columns 0..nb-1, None where the block is empty."""
    st = (0x2545F491 + 65536 * nb + Z) % (1 << 32) or 1

    def step():  # 7.5, outputting the full 32 bit state
        nonlocal st
        st ^= st << 13 & 0xFFFFFFFF
        st ^= st >> 17
        st ^= st << 5 & 0xFFFFFFFF
        return st

    x = mb // 2
    t = [[None] * nb for _ in range(mb)]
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
def ldpc_layers(nb, mb, Z):
    """7.3.1: per block row, the frame bit of each (nonempty block, check j): bit c*Z + (j + t) mod Z."""
    j = np.arange(Z)
    return [np.array([c * Z + (j + t) % Z for c, t in enumerate(row) if t is not None]) for row in ldpc_shifts(nb, mb, Z)]


def ldpc_parity(u, nb, mb, Z):
    """7.3.1, the encoder: (nb-mb)*Z information bits u, shortened zeros included, one codeword per column if 2D
    -> the mb*Z parity bits P0 .. P(mb-1) that follow u in the frame."""
    t = ldpc_shifts(nb, mb, Z)
    u = np.asarray(u, np.uint8)
    blocks = u.reshape(nb - mb, Z, *u.shape[1:])
    L = [np.zeros_like(blocks[0]) for _ in range(mb)]
    for r in range(mb):
        for c in range(nb - mb):
            if t[r][c] is not None:
                L[r] ^= np.roll(blocks[c], -t[r][c], axis=0)  # u_c[j + shift(r, c)]
    x = mb // 2
    P = [np.bitwise_xor.reduce(L)]  # P0: the XOR of all block rows
    P.append(L[0] ^ np.roll(P[0], -1, axis=0))  # P1 from row 0, with P0[j + 1]
    for r in range(1, mb - 1):  # P(r+1) from row r
        P.append(P[r] ^ L[r] ^ P[0] if r == x else P[r] ^ L[r])
    return np.concatenate(P)


def ldpc_decode(llr, nb, mb, Z, iters=50, alpha=0.8):
    """7.3.1 (informative): layered normalized min sum on frame confidences (nb*Z, codewords), positive for 0, 0 when erased.
    Block rows in order. Returns the hard decisions and, per codeword, whether every check holds."""
    layers = ldpc_layers(nb, mb, Z)
    L = np.array(llr, np.float32).reshape(nb * Z, -1)
    msg = [np.zeros(idx.shape + L.shape[1:], np.float32) for idx in layers]
    for _ in range(iters):
        for idx, m in zip(layers, msg):
            x = L[idx] - m  # (blocks, Z, codewords): bit to check, one bit per block in each check
            a = np.abs(x)
            m1 = a.min(0)
            eq = a == m1
            m2 = np.where(eq.sum(0) > 1, m1, np.where(eq, np.inf, a).min(0))  # smallest of the others at the minimum
            m[...] = alpha * np.where(eq, m2, m1)  # check to bit: the smallest other magnitude...
            neg = x < 0
            np.negative(m, out=m, where=neg ^ np.logical_xor.reduce(neg, 0))  # ...with the sign of the others
            L[idx] = x + m
        hard = L < 0
        ok = ~np.any([np.logical_xor.reduce(hard[idx], 0).any(0) for idx in layers], 0)
        if ok.all():
            break
    return hard.astype(np.uint8), ok


def ldpc_codewords(info, n, nb, mb):
    """7.2, 7.3.1: rows of k information bits -> rows of the n transmitted bits: the information bits, P0 .. P(mb-1)."""
    Z, s, k = ldpc_dims(n, nb, mb)
    u = np.zeros(((nb - mb) * Z, len(info)), np.uint8)
    u[:k] = info.T  # the shortened bits stay 0 and are not transmitted
    return np.hstack([info, ldpc_parity(u, nb, mb, Z).T])


def ldpc_correct(x, e, nb, mb, first, iters=50):
    """7.3.1: received codewords (rows of n bits) with their erasures -> the k information bits of each."""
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


def scrambler(count):
    """7.5: xorshift32 output bytes 0 .. count-1, counting from the seed."""
    s, out = 0x2545F491, bytearray(count)
    for i in range(count):
        s ^= s << 13 & 0xFFFFFFFF
        s ^= s >> 17
        s ^= s << 5 & 0xFFFFFFFF
        out[i] = s & 0xFF
    return np.frombuffer(out, np.uint8)


def header_len(W, H, nh):  # 6: N
    return (24 if W > 4095 or H > 4095 else 8) + 8 * nh


def hole_grid(W, H):  # 4.5: ux, uy
    return W // 256 + 1, H // 256 + 1


def grid_positions(A):  # 4.4
    span = A - 13
    n = max(1, (span + 16) // 32)
    return [6 + (2 * i * span + n) // (2 * n) for i in range(n + 1)]


def band_xy(band, W, i, b):  # 4.3: module of header byte i, bit b (0 = MSB), band A or B
    return (8 + i, b) if band == 0 else (W - 8 + b, 8 + i)


def overlaps(a, b):  # inclusive rectangles (x0, y0, x1, y1)
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def layout(W, H, pal, holes):
    """Section 4: the symbol of every fixed module, DATA for data modules, HOLE for holes; and N."""
    N = header_len(W, H, len(holes))
    G = N + 4 * (pal > 0)
    dark, size = DARK[pal], SIZE[pal]
    if W < G + 17 or H < G + 17 or W * H >= 1 << 53:
        raise ValueError(f'{W}x{H} below the minimum {G + 17} (4.3)')
    corners = [(0, 0, 7, 7), (W - 8, 0, W - 1, 7), (0, H - 8, 7, H - 1)]
    bands = [(8, 0, G + 7, 8), (W - 9, 8, W - 1, G + 7)]
    cp = (W - 9, H - 9, W - 5, H - 5)
    hr = [(hx, hy, hx + hw - 1, hy + hh - 1) for hx, hy, hw, hh in holes]
    # 4.5 hole rules
    if len(holes) > 3 or holes != sorted(holes, key=lambda h: (h[1], h[0])):
        raise ValueError('more than 3 holes or holes not sorted (4.5)')
    ux, uy = hole_grid(W, H)
    for k, (hx, hy, hw, hh) in enumerate(holes):
        if hw < 1 or hh < 1 or hx + hw > W or hy + hh > H or any(overlaps(hr[k], o) for o in corners + bands + [cp] + hr[:k]) \
                or hx % ux or hw % ux or hy % uy or hh % uy:
            raise ValueError(f'hole {holes[k]} breaks 4.5')
    if 4 * sum(h[2] * h[3] for h in holes) > W * H:
        raise ValueError('holes cover more than a quarter (4.5)')

    m = np.full((H, W), DATA, np.uint8)
    for x0, y0, x1, y1 in corners:  # 4.2: finder with light separator
        m[y0:y1 + 1, x0:x1 + 1] = 0
    ring = np.maximum(*np.abs(np.mgrid[-3:4, -3:4]))  # distance from the center, as rings
    for fx, fy in ((0, 0), (W - 7, 0), (0, H - 7)):
        m[fy:fy + 7, fx:fx + 7] = dark * (ring != 2)
    # 4.3: bands (header bytes stay 0 until the encoder writes them), timing tracks, palette blocks
    m[0:9, 8:G + 8] = 0
    m[8, 8:G + 8:2] = dark  # (x, 8) dark for even x
    m[8:G + 8, W - 9:W] = 0
    m[8:G + 8:2, W - 9] = dark  # (W-9, y) dark for even y
    for k in range(8 if pal else 0):  # swatch k shows k mod size
        a, b = 2 * (k % 2), 2 * (k // 2)
        m[b:b + 2, 8 + N + a:10 + N + a] = k % size  # band A: column 8+N+a, row b
        m[8 + N + a:10 + N + a, W - 8 + b:W - 6 + b] = k % size  # band B: row 8+N+a, column W-8+b
    # 4.4: alignment patterns, the corner pattern always, with grid index bits
    ring = np.maximum(*np.abs(np.mgrid[-2:3, -2:3]))
    for i, x in enumerate(grid_positions(W)):
        for j, y in enumerate(grid_positions(H)):
            r = (x - 2, y - 2, x + 2, y + 2)
            if (x, y) != (W - 7, H - 7) and any(overlaps(r, o) for o in corners + bands + [cp] + hr):
                continue
            pat = dark * (ring != 1)
            pat[1, 1], pat[1, 3], pat[3, 1], pat[3, 3] = (dark * v for v in (i >> 1 & 1, i & 1, j >> 1 & 1, j & 1))
            m[y - 2:y + 3, x - 2:x + 3] = pat
    for hx, hy, hw, hh in holes:  # 4.5
        m[hy:hy + hh, hx:hx + hw] = HOLE
    return m, N


def cell_order(a, fill):
    """4.6: all modules of grid a, padded with fill to whole 4x2 cells, sorted by (y/2, x/4, y mod 2, x mod 4)."""
    H, W = a.shape
    p = np.full((-(-H // 2) * 2, -(-W // 4) * 4), fill, np.uint8)
    p[:H, :W] = a
    return p.reshape(len(p) // 2, 2, -1, 4).transpose(0, 2, 1, 3).ravel()  # axes (y/2, x/4, y mod 2, x mod 4)


def from_cell_order(v, H, W):  # inverse of cell_order
    H2, W4 = -(-H // 2) * 2, -(-W // 4) * 4
    return v.reshape(H2 // 2, W4 // 4, 2, 4).transpose(0, 2, 1, 3).reshape(H2, W4)[:H, :W]


def codewords(pal, M, level):
    """7.2: T, whether the data uses LDPC, the codewords as groups (count, n, k) of equal ones in codeword order, and K.
    n and k count bits for LDPC, bytes for Reed-Solomon."""
    T = (M, M // 2 * 3, 3 * M)[pal]
    ldpc = T >= 4096
    total = T if ldpc else T // 8
    B = -(-total // (8192 if ldpc else 255))
    if not B:
        return T, ldpc, [], 0
    sizes = [(c, n) for c, n in ((total % B, total // B + 1), (B - total % B, total // B)) if c]  # +1 for i < total mod B
    if ldpc:
        groups = [(c, n, ldpc_dims(n, LDPC_NB[level], LDPC_MB[level])[2]) for c, n in sizes]
        return T, True, groups, sum(c * k for c, _, k in groups) // 8
    groups = [(c, n, n - ((n << level) + 15) // 16) for c, n in sizes]  # k = n - ceil(n * 2^level / 16)
    return T, False, groups, sum(c * k for c, _, k in groups)


def chunks(groups, size=512):
    """Runs of at most size equal codewords as (rows, n, k), in codeword order; bounds the temporaries."""
    row = 0
    for c, n, k in groups:
        for a in range(row, row + c, size):
            yield slice(a, min(a + size, row + c)), n, k
        row += c


def interleave(X, total):
    """7.4: X has one codeword per row, the longer ones first; unit j of every codeword in turn, j outer."""
    return X.T.ravel()[:total]  # only the last unit row is cut short


def deinterleave(units, groups):  # 7.4 in reverse: one codeword per row, zero padded
    Xt = np.zeros((groups[0][1], sum(c for c, _, _ in groups)), units.dtype)
    Xt.reshape(-1)[:len(units)] = units
    return Xt.T


def to_modules(pal, bits, M):
    """7.6: the first T scrambled bits -> M data module symbols."""
    if pal == 0:
        return bits
    codes = bits.reshape(-1, 3) @ np.array([4, 2, 1], np.uint8)  # first bit is the MSB
    if pal == 2:
        return codes
    vals = np.zeros(M, np.uint8)  # 5.2: an odd last module is level 0
    vals[:M // 2 * 2] = P3_ENC[codes].ravel()
    return vals


def from_modules(pal, vals):
    """7.6 in reverse: data module symbols -> the T scrambled bits, and which of them are erased.
    5: symbols outside the palette and the P3 pair (1,1) are erasures."""
    if pal == 0:
        return vals & 1, vals > 1
    if pal == 1:
        q = len(vals) // 2
        a, b = vals[0:2 * q:2], vals[1:2 * q:2]
        codes = P3_DEC[np.where((a < 3) & (b < 3), 3 * a + b, 4)]
    else:
        codes = np.where(vals < 8, vals, 8)
    bits = codes[:, None] >> np.array([2, 1, 0], np.uint8)  # first bit is the MSB
    bits &= 1
    return bits.ravel(), np.repeat(codes > 7, 3)


def header_bytes(W, H, pal, level, holes):  # 6, before scrambling
    wide = W > 4095 or H > 4095
    a = [0x40 | pal << 4 | level << 2 | len(holes)] + list((0 if wide else W << 12 | H).to_bytes(3, 'big'))
    b = list(W.to_bytes(4, 'big') + H.to_bytes(4, 'big')) if wide else []
    ux, uy = hole_grid(W, H)
    for hx, hy, hw, hh in holes:  # one byte per field, in hole grid units
        b += [hx // ux, hy // uy, hw // ux, hh // uy]
    return a + rs_parity(a, 4).tolist() + (b + rs_parity(b, len(b)).tolist() if b else [])


def encode(stream, W, H, pal, level, holes):
    """Content stream bytes -> module grid (sections 4, 6, 7)."""
    holes = [tuple(h) for h in holes]
    m, N = layout(W, H, pal, holes)
    cells = cell_order(m, HOLE)
    is_data = cells == DATA
    M = int(is_data.sum())
    T, ldpc, groups, K = codewords(pal, M, level)
    if K < 7 or len(stream) > K:
        raise ValueError(f'stream of {len(stream)} bytes, capacity K = {K} (7.2)')
    s = np.frombuffer(bytes(stream) + bytes(K - len(stream)), np.uint8)
    if ldpc:  # 7.2: bits, MSB first, then zero bits up to sum(k_i)
        s = np.unpackbits(s, count=sum(c * k for c, _, k in groups))
    X = np.zeros((sum(c for c, _, _ in groups), groups[0][1]), np.uint8)
    at = 0
    for rows, n, k in chunks(groups):  # 7.2, 7.3: one codeword per row
        info = s[at:at + (rows.stop - rows.start) * k].reshape(-1, k)
        at += info.size
        X[rows, :n] = ldpc_codewords(info, n, LDPC_NB[level], LDPC_MB[level]) if ldpc else np.hstack([info, rs_parity(info, n - k)])
    units = interleave(X, sum(c * n for c, n, _ in groups))  # 7.4
    nbytes = (T + 7) // 8
    scr = scrambler(max(N, nbytes))
    b = np.packbits(units) if ldpc else np.concatenate([units, np.zeros(nbytes - len(units), np.uint8)])
    bits = np.unpackbits(b ^ scr[:nbytes])[:T]  # 7.5
    cells[is_data] = to_modules(pal, bits, M)  # 7.6
    g = from_cell_order(cells, H, W)
    g[g == HOLE] = 0  # 11: holes are 0 in the module grid
    for i, v in enumerate(header_bytes(W, H, pal, level, holes)):  # 4.3, 6: scrambled, both bands
        for band in (0, 1):
            for k in range(8):
                x, y = band_xy(band, W, i, k)
                g[y, x] = DARK[pal] * ((v ^ scr[i]) >> (7 - k) & 1)
    return g


def rs_candidates(a, b, p):
    """8.2: decode band A, then band B, then both combined with the differing bytes as erasures."""
    for cw, er in ((a, ()), (b, ()), (a, [i for i in range(len(a)) if a[i] != b[i]])):
        r = rs_decode(cw, p, er)
        if r is not None:
            yield r


def read_header(g):
    """6, 8.2-8.4: (W, H, pal, level, holes) or None."""
    H, W = g.shape
    if W < 25 or H < 25:
        return None
    scr = scrambler(48)  # 6: the longest header, wide with 3 holes

    def band(k, lo, hi):  # header bytes lo..hi-1, nonzero module = 1 (4.3), unscrambled
        out = []
        for i in range(lo, hi):
            v = 0
            for b in range(8):
                x, y = band_xy(k, W, i, b)
                v = v << 1 | int(g[y, x] != 0)
            out.append(v ^ int(scr[i]))
        return out

    for a in rs_candidates(band(0, 0, 8), band(1, 0, 8), 4):
        ver, pal, level, nh = a[0] >> 6, a[0] >> 4 & 3, a[0] >> 2 & 3, a[0] & 3
        w12, h12 = (a[1] << 16 | a[2] << 8 | a[3]) >> 12, (a[2] << 8 | a[3]) & 0xFFF
        if ver != 1 or pal == 3 or (w12 == 0) != (h12 == 0):
            continue
        wide = w12 == 0
        if not wide and (w12, h12) != (W, H):
            continue
        N = header_len(W, H, nh) if not wide else 24 + 8 * nh
        if N == 8:
            holes = []
        elif 8 + N > min(W, H):
            continue
        else:
            for b in rs_candidates(band(0, 8, N), band(1, 8, N), N // 2 - 4):
                d = b[:N // 2 - 4]
                if wide:
                    w32, h32, d = int.from_bytes(bytes(d[:4]), 'big'), int.from_bytes(bytes(d[4:8]), 'big'), d[8:]
                    if max(w32, h32) <= 4095 or (w32, h32) != (W, H):
                        continue
                ux, uy = hole_grid(W, H)
                holes = [(d[k] * ux, d[k + 1] * uy, d[k + 2] * ux, d[k + 3] * uy) for k in range(0, len(d), 4)]
                break
            else:
                continue
        try:
            layout(W, H, pal, holes)
        except ValueError:
            continue
        return W, H, pal, level, holes
    return None


def read_data(g, W, H, pal, level, holes):
    """7 in reverse: modules -> bits with erasures -> unscramble -> deinterleave -> correct -> content stream."""
    m, N = layout(W, H, pal, holes)
    vals = cell_order(g, 0)[cell_order(m, HOLE) == DATA]  # 4.6
    T, ldpc, groups, K = codewords(pal, len(vals), level)
    if K < 7:
        raise ValueError('K < 7 (7.2)')
    units, er = from_modules(pal, vals)
    scr = scrambler((T + 7) // 8)
    if ldpc:  # 7.5
        units ^= np.unpackbits(scr, count=T)
    else:  # 7.5; 8.7: a byte with an erased bit is an erased byte
        C = T // 8
        units, er = np.packbits(units[:8 * C]) ^ scr[:C], er[:8 * C].reshape(C, 8).any(1)
    X = deinterleave(units, groups)  # 7.4
    del units
    E = deinterleave(er, groups)
    del er
    data, at = np.empty(sum(c * k for c, _, k in groups), np.uint8), 0
    for rows, n, k in chunks(groups):  # 7.3
        x, e = X[rows, :n], E[rows, :n]
        d = (ldpc_correct(x, e, LDPC_NB[level], LDPC_MB[level], rows.start) if ldpc else rs_correct(x, e, k, rows.start)).ravel()
        data[at:at + d.size] = d
        at += d.size
    return parse_stream((np.packbits(data[:8 * K]) if ldpc else data).tobytes())  # 7.2: the first K bytes


def leb128(s, at):  # 7.1: unsigned, minimal, 1..8 bytes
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


def decompress(codec, payload, n):
    """7.1, 10: decode, stopping as soon as the output exceeds the declared decoded length n."""
    if codec == 0:
        out, done = payload, True
    elif codec == 1:
        d = zlib.decompressobj(wbits=-15)
        out = d.decompress(payload, n + 1)
        done = d.eof and not d.unused_data and not d.unconsumed_tail
    else:
        d = brotli.Decompressor()  # rejects the large window extension by default
        out = d.process(payload, output_buffer_limit=n + 1)
        while len(out) <= n and not d.is_finished() and not d.can_accept_more_data():
            out += d.process(b'', output_buffer_limit=n + 1 - len(out))
        done = d.is_finished()
    if len(out) != n or not done:
        raise ValueError(f'decoded {len(out)}{"" if done else "+"} bytes, declared {n} (7.1)')
    return out


def parse_stream(s):
    """7.1: content stream (padded to K) -> (payload, kind, codec, file name or None)."""
    c = s[0]
    codec, kind = c >> 6, c >> 4 & 3
    if codec == 3 or kind == 3 or c & 7:
        raise ValueError(f'content byte {c:02x} uses reserved values (7.1)')
    enc, at = leb128(s, 1)
    dec, at = leb128(s, at)
    if at + enc + 4 > len(s):
        raise ValueError('content stream longer than K (7.1)')
    if dec > LIMIT:
        raise ValueError(f'decoded length {dec} above the reader limit (10)')
    out = decompress(codec, s[at:at + enc], dec)
    if zlib.crc32(out) != int.from_bytes(s[at + enc:at + enc + 4], 'big'):
        raise ValueError('CRC mismatch (7.1)')
    at, name = 0, None
    if c & 8:  # named: F, then F bytes of UTF-8 file name
        if not out or not out[0] or out[0] >= len(out):
            raise ValueError('name empty or past the end of the payload (7.1)')
        name, at = out[1:1 + out[0]].decode('utf-8'), 1 + out[0]
    if kind == 1:
        out[at:].decode('utf-8')  # strict, BOM kept
    if kind == 2 and (len(out) <= at or out[at] >= len(out) - at or not out[at + 1:at + 1 + out[at]].isascii()):
        raise ValueError('typed payload without a media type (7.1)')
    return out, kind, codec, name


def decode(g):
    """Module grid -> (payload, kind, codec, file name, note). 8, 11: try the transposed grid when no header decodes."""
    g = np.asarray(g, np.uint8)
    for note, grid in (('', g), ('mirrored', g.T)):
        hdr = read_header(grid)
        if hdr:
            return (*read_data(grid, *hdr), note)
    raise ValueError('no header decodes, also not mirrored (8.3)')


def check(path):
    fails = 0
    for v in json.load(open(path)):
        grid = np.frombuffer(''.join(v['grid']).encode(), np.uint8).reshape(v['H'], v['W']) - ord('0')
        if v['stream'] is None:
            print(f"{v['name']}: writer skip, no stream")
        else:
            try:
                diff = np.argwhere(encode(bytes.fromhex(v['stream']), v['W'], v['H'], v['pal'], v['level'], v['holes']) != grid)
                why = f'{len(diff)} modules differ, first at (x, y) = {tuple(diff[0][::-1].tolist())}' if len(diff) else ''
            except ValueError as e:
                why = str(e)
            fails += bool(why)
            print(f"{v['name']}: writer {'FAIL ' + why if why else 'pass'}")
        try:
            out, kind, codec, name, note = decode(grid)
            got, want = (out.hex(), kind, codec, name), (v['decoded'], v['kind'], v['codec'], v['filename'])
            why = '' if got == want else f'got kind {kind} codec {codec} name {name} {len(out)} bytes, want {want[1:]} {len(v["decoded"]) // 2} bytes'
        except ValueError as e:
            why, note = str(e), ''
        fails += bool(why)
        print(f"{v['name']}: reader {'FAIL ' + why if why else 'pass'}{' (' + note + ')' if note and not why else ''}")
    return 1 if fails else 0


def selftest():
    assert scrambler(8).tobytes().hex() == '3aabac26af231a71'  # 7.5
    rnd = random.Random(1)
    for _ in range(300):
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
    print('selftest pass')
    return 0


def bench(W, H, pal, level):
    """Encode and decode a random codec none payload that fills the capacity; print the times and peak RSS."""
    import resource

    def leb(n):  # 7.1: unsigned LEB128
        return bytes([n & 0x7F | 0x80]) + leb(n >> 7) if n > 0x7F else bytes([n])

    m, _ = layout(W, H, pal, [])
    K = codewords(pal, int((m == DATA).sum()), level)[3]
    P = next(P for P in range(K - 7, -1, -1) if 5 + 2 * len(leb(P)) + P <= K)
    payload = random.randbytes(P)
    stream = b'\0' + 2 * leb(P) + payload + zlib.crc32(payload).to_bytes(4, 'big')
    t0 = time.perf_counter()
    g = encode(stream, W, H, pal, level, [])
    t1 = time.perf_counter()
    assert decode(g)[0] == payload
    t2 = time.perf_counter()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss << (0 if sys.platform == 'darwin' else 10)
    print(f'{W}x{H} P{SIZE[pal]} E{(6, 12, 25, 50)[level]}: {P} payload bytes, '
          f'encode {t1 - t0:.1f} s, decode {t2 - t1:.1f} s, peak RSS {rss >> 20} MiB')
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['--selftest']:
        sys.exit(selftest())
    if sys.argv[1:2] == ['check'] and len(sys.argv) == 3:
        sys.exit(check(sys.argv[2]))
    if sys.argv[1:2] == ['bench'] and len(sys.argv) == 6:
        sys.exit(bench(*map(int, sys.argv[2:])))
    sys.exit(__doc__)
