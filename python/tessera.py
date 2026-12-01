#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["brotli>=1.2"]  # output_buffer_limit bounds decoding
# ///
"""Independent Tessera (SPEC.md draft v0.2) reference writer and reader, on module grids.

Usage:
  tessera.py check vectors/vectors.json   run the writer and reader conformance checks (SPEC 11)
  tessera.py --selftest                   check the Reed-Solomon errors and erasures decoder
"""
import json
import random
import sys
import zlib

import brotli

DARK = (1, 2, 7)  # 5: darkest symbol of P2, P3, P8
SIZE = (2, 3, 8)
LIMIT = 16 << 20  # 10, 11: own bound on the decoded payload
# 5.2: 3 bit Gray code -> (first, second) level pair
P3_PAIR = {0b000: (0, 0), 0b001: (0, 1), 0b011: (0, 2), 0b010: (1, 2),
           0b110: (2, 2), 0b111: (2, 1), 0b101: (2, 0), 0b100: (1, 0)}
P3_CODE = {v: k for k, v in P3_PAIR.items()}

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
    """7.3: remainder of data(x) * x^p by g(x) = prod (x - alpha^i), i < p, highest degree first."""
    g = [1]
    for i in range(p):
        g = pmul(g, [EXP[i], 1])  # lowest first: alpha^i + x
    g = g[::-1]
    rem = [0] * p
    for d in data:
        f = d ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(p):
            rem[j] ^= mul(g[j + 1], f)
    return rem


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


def scrambler(count):
    """7.5: xorshift32 output bytes 0 .. count-1, counting from the seed."""
    s, out = 0x2545F491, bytearray(count)
    for i in range(count):
        s ^= s << 13 & 0xFFFFFFFF
        s ^= s >> 17
        s ^= s << 5 & 0xFFFFFFFF
        out[i] = s & 0xFF
    return out


def header_len(W, H, nh):  # 6: N
    return 24 + 32 * nh if W > 4095 or H > 4095 else 8 + 16 * nh


def grid_positions(A):  # 4.4
    span = A - 13
    n = max(1, (span + 16) // 32)
    return [6 + (2 * i * span + n) // (2 * n) for i in range(n + 1)]


def band_xy(band, W, i, b):  # 4.3: module of header byte i, bit b (0 = MSB), band A or B
    return (8 + i, b) if band == 0 else (W - 8 + b, 8 + i)


def overlaps(a, b):  # inclusive rectangles (x0, y0, x1, y1)
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def layout(W, H, pal, holes):
    """Section 4: fixed module values (None = data, -1 = hole), the data module order, and N."""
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
    for k, (hx, hy, hw, hh) in enumerate(holes):
        if hw < 1 or hh < 1 or hx + hw > W or hy + hh > H or any(overlaps(hr[k], o) for o in corners + bands + [cp] + hr[:k]):
            raise ValueError(f'hole {holes[k]} breaks 4.5')
    if 4 * sum(h[2] * h[3] for h in holes) > W * H:
        raise ValueError('holes cover more than a quarter (4.5)')

    m = [[None] * W for _ in range(H)]

    def fill(r, f):
        for y in range(r[1], r[3] + 1):
            for x in range(r[0], r[2] + 1):
                m[y][x] = f(x, y)

    for r in corners:  # 4.2: finder with light separator
        fill(r, lambda x, y: 0)
    for fx, fy in ((0, 0), (W - 7, 0), (0, H - 7)):
        fill((fx, fy, fx + 6, fy + 6), lambda x, y: dark * (max(abs(x - fx - 3), abs(y - fy - 3)) != 2))
    # 4.3: band A, header bytes (written by the encoder), palette block, timing row 8
    fill(bands[0], lambda x, y: dark * (x % 2 == 0) if y == 8 else 0 if x < 8 + N else (2 * (y // 2) + (x - 8 - N) // 2) % size)
    # band B, timing column W-9
    fill(bands[1], lambda x, y: dark * (y % 2 == 0) if x == W - 9 else 0 if y < 8 + N else (2 * ((x - W + 8) // 2) + (y - 8 - N) // 2) % size)
    # 4.4: alignment patterns, the corner pattern always, with grid index bits
    for i, x in enumerate(grid_positions(W)):
        for j, y in enumerate(grid_positions(H)):
            r = (x - 2, y - 2, x + 2, y + 2)
            if (x, y) != (W - 7, H - 7) and any(overlaps(r, o) for o in corners + bands + [cp] + hr):
                continue
            idx = {(-1, -1): i >> 1 & 1, (1, -1): i & 1, (-1, 1): j >> 1 & 1, (1, 1): j & 1}
            fill(r, lambda u, w: dark * idx.get((u - x, w - y), max(abs(u - x), abs(w - y)) != 1))
    for r in hr:  # 4.5
        fill(r, lambda x, y: -1)
    # 4.6: data modules by 4x2 cells, sorted by (y/2, x/4, y mod 2, x mod 4)
    # ponytail: lists of tuples, about 4 GB and 50 s at 4096x4096 P8 (SPEC 11 minimum); flat bytearrays if that matters
    data =[(x, y) for y0 in range(0, H, 2) for x0 in range(0, W, 4)
            for y in range(y0, min(y0 + 2, H)) for x in range(x0, min(x0 + 4, W)) if m[y][x] is None]
    return m, data, N


def blocks(pal, M, level):
    """7.2: T, C and the (n_i, p_i) of every RS block."""
    T = (M, M // 2 * 3, 3 * M)[pal]
    C = T // 8
    B = -(-C // 255)
    ns = [C // B + (i < C % B) for i in range(B)]
    return T, C, [(n, -(-(n << level) // 16)) for n in ns]


def interleave_order(bl):  # 7.4: (block, byte) for each interleaved byte
    return [(i, j) for j in range(max(n for n, _ in bl)) for i, (n, _) in enumerate(bl) if j < n]


def header_bytes(W, H, pal, level, holes):  # 6, before scrambling
    wide = W > 4095 or H > 4095
    a = [0x40 | pal << 4 | level << 2 | len(holes)] + list((0 if wide else W << 12 | H).to_bytes(3, 'big'))
    b = list(W.to_bytes(4, 'big') + H.to_bytes(4, 'big')) if wide else []
    for h in holes:
        for v in h:
            b += v.to_bytes(4 if wide else 2, 'big')
    return a + rs_parity(a, 4) + (b + rs_parity(b, len(b)) if b else [])


def encode(stream, W, H, pal, level, holes):
    """Content stream bytes -> module grid (sections 4, 6, 7)."""
    holes = [tuple(h) for h in holes]
    m, data, N = layout(W, H, pal, holes)
    T, C, bl = blocks(pal, len(data), level)
    K = sum(n - p for n, p in bl)
    if K < 7 or len(stream) > K:
        raise ValueError(f'stream of {len(stream)} bytes, capacity K = {K} (7.2)')
    stream = bytes(stream) + bytes(K - len(stream))
    cws, at = [], 0
    for n, p in bl:  # 7.2, 7.3
        d = list(stream[at:at + n - p])
        at += n - p
        cws.append(d + rs_parity(d, p))
    inter = [cws[i][j] for i, j in interleave_order(bl)]  # 7.4
    nbytes = (T + 7) // 8
    scr = scrambler(max(N, nbytes))
    bits = [((inter[i] if i < C else 0) ^ scr[i]) >> (7 - k) & 1 for i in range(nbytes) for k in range(8)][:T]  # 7.5
    g = [[0 if v is None or v < 0 else v for v in row] for row in m]
    if pal == 0:  # 7.6
        for (x, y), b in zip(data, bits):
            g[y][x] = b
    elif pal == 1:
        for q in range(len(data) // 2):
            pair = P3_PAIR[bits[3 * q] << 2 | bits[3 * q + 1] << 1 | bits[3 * q + 2]]
            for (x, y), v in zip(data[2 * q:2 * q + 2], pair):
                g[y][x] = v
    else:
        for q, (x, y) in enumerate(data):
            g[y][x] = bits[3 * q] << 2 | bits[3 * q + 1] << 1 | bits[3 * q + 2]
    for i, v in enumerate(header_bytes(W, H, pal, level, holes)):  # 4.3, 6: scrambled, both bands
        for band in (0, 1):
            for b in range(8):
                x, y = band_xy(band, W, i, b)
                g[y][x] = DARK[pal] * ((v ^ scr[i]) >> (7 - b) & 1)
    return g


def rs_candidates(a, b, p):
    """8.2: decode band A, then band B, then both combined with the differing bytes as erasures."""
    for cw, er in ((a, ()), (b, ()), (a, [i for i in range(len(a)) if a[i] != b[i]])):
        r = rs_decode(cw, p, er)
        if r is not None:
            yield r


def read_header(g):
    """6, 8.2-8.4: (W, H, pal, level, holes) or None."""
    H, W = len(g), len(g[0])
    if W < 25 or H < 25:
        return None
    scr = scrambler(120)

    def band(k, lo, hi):  # header bytes lo..hi-1, nonzero module = 1, unscrambled
        out = []
        for i in range(lo, hi):
            v = 0
            for b in range(8):
                x, y = band_xy(k, W, i, b)
                v = v << 1 | (g[y][x] != 0)
            out.append(v ^ scr[i])
        return out

    for a in rs_candidates(band(0, 0, 8), band(1, 0, 8), 4):
        ver, pal, level, nh = a[0] >> 6, a[0] >> 4 & 3, a[0] >> 2 & 3, a[0] & 3
        w12, h12 = (a[1] << 16 | a[2] << 8 | a[3]) >> 12, (a[2] << 8 | a[3]) & 0xFFF
        if ver != 1 or pal == 3 or (w12 == 0) != (h12 == 0):
            continue
        wide = w12 == 0
        if not wide and (w12, h12) != (W, H):
            continue
        N = header_len(W, H, nh) if not wide else 24 + 32 * nh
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
                f = 4 if wide else 2
                vals = [int.from_bytes(bytes(d[k:k + f]), 'big') for k in range(0, len(d), f)]
                holes = [tuple(vals[k:k + 4]) for k in range(0, len(vals), 4)]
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
    """7 in reverse: modules -> bytes with erasures -> unscramble -> deinterleave -> RS -> content stream."""
    m, data, N = layout(W, H, pal, holes)
    T, C, bl = blocks(pal, len(data), level)
    K = sum(n - p for n, p in bl)
    if K < 7:
        raise ValueError(f'K = {K} < 7 (7.2)')
    bits = []  # None marks an erased bit
    if pal == 0:
        bits = [v if v < 2 else None for v in (g[y][x] for x, y in data)]
    elif pal == 1:
        for q in range(len(data) // 2):
            (x0, y0), (x1, y1) = data[2 * q:2 * q + 2]
            c = P3_CODE.get((g[y0][x0], g[y1][x1]))  # 5.2: (1,1) and unknown levels are erasures
            bits += [None] * 3 if c is None else [c >> 2, c >> 1 & 1, c & 1]
    else:
        for x, y in data:
            v = g[y][x]
            bits += [None] * 3 if v > 7 else [v >> 2, v >> 1 & 1, v & 1]
    scr = scrambler(C)
    raw, erased = [], []
    for i in range(C):
        chunk = bits[8 * i:8 * i + 8]
        if None in chunk:
            erased.append(i)
        raw.append(sum((b or 0) << (7 - k) for k, b in enumerate(chunk)) ^ scr[i])
    cws = [[0] * n for n, _ in bl]  # 7.4 in reverse
    ers = [[] for _ in bl]
    erased = set(erased)
    for t, (i, j) in enumerate(interleave_order(bl)):
        cws[i][j] = raw[t]
        if t in erased:
            ers[i].append(j)
    stream = []
    for i, ((n, p), cw) in enumerate(zip(bl, cws)):
        r = rs_decode(cw, p, ers[i])
        if r is None:
            raise ValueError(f'RS block {i} of {len(bl)} uncorrectable ({len(ers[i])} erasures, p = {p})')
        stream += r[:n - p]
    return parse_stream(bytes(stream))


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
    """7.1: content stream (padded to K) -> (payload, kind, codec)."""
    c = s[0]
    codec, kind = c >> 6, c >> 4 & 3
    if codec == 3 or kind == 3 or c & 15:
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
    if kind == 1:
        out.decode('utf-8')  # strict, BOM kept
    if kind == 2 and (not out or out[0] >= len(out) or not out[1:1 + out[0]].isascii()):
        raise ValueError('typed payload without a media type (7.1)')
    return out, kind, codec


def decode(g):
    """Module grid -> (payload, kind, codec, note). 8, 11: try the transposed grid when no header decodes."""
    for note, grid in (('', g), ('mirrored', [list(r) for r in zip(*g)])):
        hdr = read_header(grid)
        if hdr:
            return (*read_data(grid, *hdr), note)
    raise ValueError('no header decodes, also not mirrored (8.3)')


def check(path):
    fails = 0
    for v in json.load(open(path)):
        grid = [[int(c) for c in row] for row in v['grid']]
        if v['stream'] is None:
            print(f"{v['name']}: writer skip, no stream")
        else:
            try:
                g = encode(bytes.fromhex(v['stream']), v['W'], v['H'], v['pal'], v['level'], v['holes'])
                diff = [(x, y) for y in range(v['H']) for x in range(v['W']) if g[y][x] != grid[y][x]]
                why = f'{len(diff)} modules differ, first at {diff[0]}' if diff else ''
            except ValueError as e:
                why = str(e)
            fails += bool(why)
            print(f"{v['name']}: writer {'FAIL ' + why if why else 'pass'}")
        try:
            out, kind, codec, note = decode(grid)
            got, want = (out.hex(), kind, codec), (v['decoded'], v['kind'], v['codec'])
            why = '' if got == want else f'got kind {kind} codec {codec} {len(out)} bytes, want {want[1:]} {len(v["decoded"]) // 2} bytes'
        except ValueError as e:
            why, note = str(e), ''
        fails += bool(why)
        print(f"{v['name']}: reader {'FAIL ' + why if why else 'pass'}{' (' + note + ')' if note and not why else ''}")
    return 1 if fails else 0


def selftest():
    assert bytes(scrambler(8)).hex() == '3aabac26af231a71'  # 7.5
    rnd = random.Random(1)
    for _ in range(300):
        n = rnd.randint(2, 255)
        p = rnd.randint(1, n - 1)
        data = [rnd.randrange(256) for _ in range(n - p)]
        cw = data + rs_parity(data, p)
        assert rs_decode(cw, p) == cw
        s = rnd.randint(0, p)
        e = rnd.randint(0, (p - s) // 2)
        idx = rnd.sample(range(n), s + e)
        bad = list(cw)
        for i in idx:
            bad[i] ^= rnd.randrange(1, 256) if i in idx[s:] else rnd.randrange(256)
        assert rs_decode(bad, p, idx[:s]) == cw, (n, p, s, e)
    print('selftest pass')
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['--selftest']:
        sys.exit(selftest())
    if sys.argv[1:2] == ['check'] and len(sys.argv) == 3:
        sys.exit(check(sys.argv[2]))
    sys.exit(__doc__)
