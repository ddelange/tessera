// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// Tessera symbology, SPEC.md v0.6: layout, encoder, and a grid decoder with error correction.
// Self test: node tessera.js

export const PALETTE_SIZES = [2, 3, 8]; // palette code -> number of symbols
export const LEVELS = ["E6", "E12", "E25", "E50"]; // parity 2^code / 16
export const CODECS = ["none", "deflate-raw", "brotli"];
export const KINDS = ["binary", "text", "typed"];
const S = 32;

// GF(256) with 0x11D, as QR Code
const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++, x = x & 0x80 ? (x << 1) ^ 0x11d : x << 1) [EXP[i], LOG[x]] = [x, i];
EXP.copyWithin(255, 0, 255);
const mul = (a, b) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

const generators = new Map();
function generator(p) {
  if (!generators.has(p)) {
    let g = [1];
    for (let i = 0; i < p; i++) {
      const next = [...g, 0];
      g.forEach((c, j) => (next[j + 1] ^= mul(c, EXP[i])));
      g = next;
    }
    generators.set(p, g);
  }
  return generators.get(p);
}

export function rsParity(data, p) {
  const g = generator(p);
  const rem = new Uint8Array(p);
  for (const d of data) {
    const f = d ^ rem[0];
    rem.copyWithin(0, 1);
    rem[p - 1] = 0;
    if (f) for (let j = 0; j < p; j++) rem[j] ^= mul(g[j + 1], f);
  }
  return rem;
}

const syndromes = (cw, p) => Array.from({ length: p }, (_, j) => cw.reduce((s, c) => mul(s, EXP[j]) ^ c, 0));
const rsValid = (cw, p) => !syndromes(cw, p).some(Boolean);
const div = (a, b) => (a ? EXP[(LOG[a] + 255 - LOG[b]) % 255] : 0);
const pmul = (a, b) => {
  const r = new Array(a.length + b.length - 1).fill(0);
  a.forEach((u, i) => b.forEach((w, j) => (r[i + j] ^= mul(u, w))));
  return r;
};
const peval = (poly, x) => poly.reduceRight((y, c) => mul(y, x) ^ c, 0); // lowest degree first

// SPEC 7.2, 7.3.2: errors and erasures decoding (Forney syndromes, Berlekamp-Massey, Chien, Forney), 2e + s <= p.
// Returns the corrected codeword, or null. erasures: distinct byte positions.
export function rsDecode(cw, p, erasures = []) {
  const n = cw.length;
  const syn = syndromes(cw, p);
  if (!syn.some(Boolean)) return [...cw];
  const s = erasures.length;
  if (s > p) return null;
  const X = (i) => EXP[n - 1 - i]; // locator of position i
  const inv = (i) => EXP[(256 - n + i) % 255];
  let gamma = [1];
  for (const i of erasures) gamma = pmul(gamma, [1, X(i)]);
  const u = pmul(syn, gamma).slice(s, p);
  let [sigma, b, L] = [[1], [1], 0];
  for (let r = 0; r < u.length; r++) {
    let d = 0;
    for (let i = 0; i < Math.min(sigma.length, r + 1); i++) d ^= mul(sigma[i], u[r - i]);
    b = [0, ...b];
    if (!d) continue;
    const t = [...sigma, ...new Array(Math.max(0, b.length - sigma.length)).fill(0)];
    b.forEach((c, i) => (t[i] ^= mul(d, c)));
    if (2 * L <= r) [b, L] = [sigma.map((c) => div(c, d)), r + 1 - L];
    sigma = t;
  }
  if (2 * L + s > p) return null;
  const lam = pmul(sigma, gamma);
  while (lam.length > 1 && !lam[lam.length - 1]) lam.pop();
  const pos = [];
  for (let i = 0; i < n; i++) if (!peval(lam, inv(i))) pos.push(i);
  if (pos.length !== lam.length - 1) return null;
  const omega = pmul(syn, lam).slice(0, p);
  const dlam = lam.map((c, i) => (i % 2 ? c : 0)).slice(1); // formal derivative
  const out = [...cw];
  for (const i of pos) {
    const den = peval(dlam, inv(i));
    if (!den) return null;
    out[i] ^= mul(X(i), div(peval(omega, inv(i)), den));
  }
  return rsValid(out, p) ? out : null;
}

// SPEC 8.2: band A, then band B, then both combined. Bytes are -1 when erased; where the copies differ, the byte is erased.
function* rsCandidates(a, b, p) {
  const both = a.map((v, i) => (v < 0 ? b[i] : b[i] < 0 || b[i] === v ? v : -1));
  for (const cw of [a, b, both]) {
    const r = rsDecode(cw.map((v) => Math.max(v, 0)), p, cw.flatMap((v, i) => (v < 0 ? [i] : [])));
    if (r) yield r;
  }
}

export function scramblerBytes(n) {
  const out = new Uint8Array(n);
  let s = 0x2545f491;
  for (let i = 0; i < n; i++) {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    out[i] = s & 0xff;
  }
  return out;
}

const CRC_TABLE = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n;
});
export function crc32(bytes) {
  let c = 0xffffffff;
  for (const b of bytes) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function leb128(v) {
  const out = [];
  do {
    const b = v % 128;
    v = Math.floor(v / 128);
    out.push(v ? b | 0x80 : b);
  } while (v);
  return out;
}

// Part A: 4 data + 4 parity bytes. Part B (32 bit dimensions when wide, 4 byte hole records) has 1:1 parity.
export const isWide = (W, H) => Math.max(W, H) > 4095;
export const headerLength = (wide, nh) => 8 + 2 * ((wide ? 8 : 0) + 4 * nh);
export const holeGrid = (W, H) => [Math.floor(W / 256) + 1, Math.floor(H / 256) + 1]; // SPEC 4.5: hole fields are multiples of ux, uy
const PALETTE_COLUMNS = [0, 4, 4]; // palette block width per palette code
export const minSide = (pal, nh) => headerLength(false, nh) + PALETTE_COLUMNS[pal] + 17;
const overlap = (a, b) => a[0] <= b[2] && b[0] <= a[2] && a[1] <= b[3] && b[1] <= a[3];

export function centers(A) {
  const span = A - 13;
  const n = Math.max(1, Math.floor((span + S / 2) / S));
  return Array.from({ length: n + 1 }, (_, i) => 6 + Math.floor((2 * i * span + n) / (2 * n)));
}

// kind grid: 0 data, 1 function pattern, 2 hole (SPEC 4)
export function layout(W, H, holes = [], pal = 0) {
  const N = headerLength(isWide(W, H), holes.length);
  const band = N + PALETTE_COLUMNS[pal];
  if (!(W >= band + 17 && H >= band + 17)) throw new Error(`symbol too small: W and H must be at least ${band + 17}`);
  if (W * H >= 2 ** 53) throw new Error("W × H must stay below 2^53");
  if (holes.length > 3) throw new Error("at most 3 holes");
  const fixed = [
    [0, 0, 7, 7], [W - 8, 0, W - 1, 7], [0, H - 8, 7, H - 1], // finders + separators
    [8, 0, band + 7, 8], [W - 9, 8, W - 1, band + 7], // bands: header, palette block, timing track
    [W - 9, H - 9, W - 5, H - 5], // corner alignment pattern
  ];
  const holeRects = holes.map(([x, y, w, h]) => [x, y, x + w - 1, y + h - 1]);
  const [ux, uy] = holeGrid(W, H);
  holes.forEach(([x, y, w, h], i) => {
    const r = holeRects[i];
    if (w < 1 || h < 1 || x < 0 || y < 0 || r[2] >= W || r[3] >= H) throw new Error(`hole ${i + 1} is outside the symbol`);
    if (x % ux || w % ux || y % uy || h % uy) throw new Error(`hole ${i + 1} is off the hole grid of ${ux} × ${uy} modules`);
    if (fixed.some((f) => overlap(r, f))) throw new Error(`hole ${i + 1} covers a finder, header band or the corner pattern`);
    if (holeRects.slice(0, i).some((o) => overlap(r, o))) throw new Error(`hole ${i + 1} overlaps another hole`);
    if (i && (y < holes[i - 1][1] || (y === holes[i - 1][1] && x < holes[i - 1][0]))) throw new Error("holes must be sorted by y, then x");
  });
  if (holes.reduce((a, [, , w, h]) => a + w * h, 0) * 4 > W * H) throw new Error("holes cover more than a quarter of the symbol");

  const kind = new Uint8Array(W * H);
  const fill = (r, v) => {
    for (let y = r[1]; y <= r[3]; y++) kind.fill(v, y * W + r[0], y * W + r[2] + 1);
  };
  fixed.forEach((r) => fill(r, 1));
  holeRects.forEach((r) => fill(r, 2));
  const xs = centers(W);
  const ys = centers(H);
  const patterns = [];
  xs.forEach((cx, i) =>
    ys.forEach((cy, j) => {
      const r = [cx - 2, cy - 2, cx + 2, cy + 2];
      const corner = i === xs.length - 1 && j === ys.length - 1;
      if (corner || ![...fixed, ...holeRects].some((f) => overlap(r, f))) {
        patterns.push([cx, cy, i, j]);
        fill(r, 1);
      }
    }),
  );
  let M = 0;
  for (const k of kind) M += k === 0;
  return { W, H, N, band, holes, kind, patterns, M };
}

// data module indices in SPEC 4.6 order: 4x2 cells in raster order, raster order inside a cell
function dataOrder({ W, H, kind, M }) {
  const order = new Int32Array(M);
  let m = 0;
  for (let cy = 0; cy < H; cy += 2)
    for (let cx = 0; cx < W; cx += 4)
      for (let y = cy; y < Math.min(cy + 2, H); y++)
        for (let x = cx; x < Math.min(cx + 4, W); x++) if (kind[y * W + x] === 0) order[m++] = y * W + x;
  return order;
}

const totalBits = (M, pal) => [M, Math.floor(M / 2) * 3, 3 * M][pal];

export function blocks(C, level) {
  const B = Math.ceil(C / 255);
  return Array.from({ length: B }, (_, i) => {
    const n = Math.floor(C / B) + (i < C % B ? 1 : 0);
    return [n, Math.floor((n * 2 ** level + 15) / 16)];
  });
}

// SPEC 7.2: symbols with T >= 4096 data bits use LDPC codewords of 4096 to 8192 bits, smaller ones Reed-Solomon
export const LDPC_MIN_BITS = 4096;
const NB = [48, 48, 24, 24]; // base matrix columns by level
const MB = [3, 6, 6, 12]; // base matrix rows by level, code rate (nb - mb) / nb

export function ldpcCodewords(T, level) {
  const [nb, mb] = [NB[level], MB[level]];
  const B = Math.ceil(T / 8192);
  return Array.from({ length: B }, (_, i) => {
    const n = Math.floor(T / B) + (i < T % B ? 1 : 0);
    const Z = Math.ceil(n / nb);
    const s = nb * Z - n;
    return { nb, mb, n, Z, s, k: (nb - mb) * Z - s };
  });
}

export function dataCapacity(M, pal, level) {
  const T = totalBits(M, pal);
  if (T >= LDPC_MIN_BITS) return Math.floor(ldpcCodewords(T, level).reduce((a, cw) => a + cw.k, 0) / 8);
  return blocks(Math.floor(T / 8), level).reduce((k, [n, p]) => k + n - p, 0);
}

// SPEC 7.3.1: the nonempty blocks [row, shift] of every block column: information columns with shifts from
// xorshift32 and a 4-cycle check, then the dual diagonal P0 .. P(mb-1)
const blockCache = new Map();
export function ldpcBlocks(nb, mb, Z) {
  const key = `${nb} ${mb} ${Z}`;
  if (!blockCache.has(key)) {
    const x = mb >> 1;
    let s = (0x2545f491 + 65536 * nb + Z) >>> 0 || 1;
    const next = () => {
      s ^= s << 13;
      s ^= s >>> 17;
      s ^= s << 5;
      return (s >>> 0) % Z;
    };
    const used = new Map(); // row pair q < r -> differences in use
    const D = (q, r) => used.get(q * mb + r) ?? used.set(q * mb + r, new Set([0])).get(q * mb + r);
    D(0, x).add(1);
    D(x, mb - 1).add(Z - 1);
    const cols = [];
    for (let c = 0; c < nb - mb; c++) {
      const rows = [...new Set([c, c + 1, c + 2, c + 4].map((r) => r % mb))].sort((a, b) => a - b);
      for (let draws = 0; ; draws++) {
        if (draws === 65536) throw new Error(`no 4-cycle free shifts for nb ${nb}, mb ${mb}, Z ${Z}`); // never at the sizes of SPEC 7.2
        const sh = rows.map(() => next());
        const diffs = [];
        for (let a = 0; a < rows.length; a++) for (let b = a + 1; b < rows.length; b++) diffs.push([rows[a], rows[b], (sh[a] - sh[b] + Z) % Z]);
        if (diffs.some(([q, r, d]) => D(q, r).has(d))) continue;
        diffs.forEach(([q, r, d]) => D(q, r).add(d));
        cols.push(rows.map((r, i) => [r, sh[i]]));
        break;
      }
    }
    cols.push([[0, 1], [x, 0], [mb - 1, 1]]); // P0
    for (let i = 1; i < mb; i++) cols.push([[i - 1, 0], [i, 0]]); // Pi
    blockCache.set(key, cols);
  }
  return blockCache.get(key);
}

// SPEC 7.3.1: the k information bits -> the n transmitted bits, parity along the dual diagonal in linear time
function ldpcEncode(info, { nb, mb, Z, k }) {
  const [kb, x] = [nb - mb, mb >> 1];
  const cols = ldpcBlocks(nb, mb, Z);
  const u = new Uint8Array(kb * Z); // shortened bits stay 0
  u.set(info);
  const L = Array.from({ length: mb }, () => new Uint8Array(Z));
  for (let c = 0; c < kb; c++)
    for (const [r, t] of cols[c]) {
      const [Lr, base] = [L[r], c * Z];
      for (let j = 0; j < Z; j++) Lr[j] ^= u[base + ((j + t) % Z)];
    }
  const out = new Uint8Array(k + mb * Z);
  out.set(info);
  const P = (i) => out.subarray(k + i * Z, k + (i + 1) * Z);
  const p0 = P(0);
  for (let j = 0; j < Z; j++) for (let r = 0; r < mb; r++) p0[j] ^= L[r][j];
  const p1 = P(1);
  for (let j = 0; j < Z; j++) p1[j] = L[0][j] ^ p0[(j + 1) % Z];
  for (let r = 1; r <= mb - 2; r++) {
    const [pr, pn] = [P(r), P(r + 1)];
    for (let j = 0; j < Z; j++) pn[j] = pr[j] ^ L[r][j] ^ (r === x ? p0[j] : 0);
  }
  return out;
}

// Check rows of the lifted matrix: per block row, the frame bit index of every edge, deg edges per check
const graphCache = new Map();
function ldpcGraph(nb, mb, Z) {
  const key = `${nb} ${mb} ${Z}`;
  if (!graphCache.has(key)) {
    const rows = Array.from({ length: mb }, () => []);
    ldpcBlocks(nb, mb, Z).forEach((blocks, c) => blocks.forEach(([r, t]) => rows[r].push([c, t])));
    graphCache.set(key, rows.map((list) => {
      const deg = list.length;
      const idx = new Int32Array(Z * deg);
      for (let j = 0; j < Z; j++) list.forEach(([c, t], e) => (idx[j * deg + e] = c * Z + ((j + t) % Z)));
      return { deg, idx };
    }));
  }
  return graphCache.get(key);
}

// Layered normalized min sum (SPEC 7.3.1, informative), block rows in order. llr per transmitted bit,
// positive for 0, 0 for an erasure. Returns the k information bits, or null when the codeword does not decode.
export function ldpcDecode(llr, { nb, mb, Z, k }, iterations = 50) {
  const kb = nb - mb;
  const graph = ldpcGraph(nb, mb, Z);
  const L = new Float64Array(nb * Z);
  L.set(llr.subarray(0, k));
  L.fill(1e9, k, kb * Z); // shortened bits are known zeros
  L.set(llr.subarray(k), kb * Z);
  const R = graph.map(({ idx }) => new Float64Array(idx.length));
  const valid = () =>
    graph.every(({ deg, idx }) => {
      for (let o = 0; o < idx.length; o += deg) {
        let parity = 0;
        for (let e = 0; e < deg; e++) parity ^= L[idx[o + e]] < 0;
        if (parity) return false;
      }
      return true;
    });
  for (let it = 0; ; it++) {
    if (valid()) return Uint8Array.from(L.subarray(0, k), (v) => (v < 0 ? 1 : 0));
    if (it === iterations) return null;
    graph.forEach(({ deg, idx }, r) => {
      const Rr = R[r];
      const q = new Float64Array(deg);
      for (let o = 0; o < idx.length; o += deg) {
        let [min1, min2, at, sign] = [Infinity, Infinity, -1, 1];
        for (let e = 0; e < deg; e++) {
          const v = (q[e] = L[idx[o + e]] - Rr[o + e]);
          const a = Math.abs(v);
          if (v < 0) sign = -sign;
          if (a < min1) [min2, min1, at] = [min1, a, e];
          else if (a < min2) min2 = a;
        }
        for (let e = 0; e < deg; e++) {
          const m = 0.8 * (e === at ? min2 : min1) * (q[e] < 0 ? -sign : sign);
          Rr[o + e] = m;
          L[idx[o + e]] = q[e] + m;
        }
      }
    });
  }
}

// max payload bytes with codec none, as tools/capacity.py
export function payloadCapacity(K) {
  let cap = K - 5;
  while (cap > 0 && cap + 2 * leb128(cap).length > K - 5) cap--;
  return Math.max(cap, 0);
}

// SPEC 7.1: the decoded payload, with the optional name (F, UTF-8 name) and, for kind typed, the media type (L, ASCII type)
export function payload({ kind, name = "", type = "", body }) {
  const nm = new TextEncoder().encode(name);
  if (nm.length > 255) throw new Error(`file name of ${nm.length} bytes, at most 255`);
  if (kind === 2 && !(type.length < 256 && /^[\x21-\x7e]+$/.test(type))) throw new Error("media type must be 1 to 255 printable ASCII characters");
  const head = [...(nm.length ? [nm.length, ...nm] : []), ...(kind === 2 ? [type.length, ...new TextEncoder().encode(type)] : [])];
  const out = new Uint8Array(head.length + body.length);
  out.set(head);
  out.set(body, head.length);
  return out;
}

export function contentStream({ codec, kind, named = false, encoded, decoded }) {
  const crc = crc32(decoded);
  return Uint8Array.from([
    (codec << 6) | (kind << 4) | (named ? 8 : 0), ...leb128(encoded.length), ...leb128(decoded.length), ...encoded,
    crc >>> 24, (crc >>> 16) & 0xff, (crc >>> 8) & 0xff, crc & 0xff,
  ]);
}

const u32 = (v) => [v >>> 24, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
const readU32 = (b, i) => ((b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]) >>> 0;

function headerBytes(W, H, pal, level, holes) {
  const wide = isWide(W, H);
  const [w, h] = wide ? [0, 0] : [W, H]; // 0 x 0: the 32 bit dimensions follow in part B
  const a = [(1 << 6) | (pal << 4) | (level << 2) | holes.length, w >> 4, ((w & 15) << 4) | (h >> 8), h & 0xff];
  const bytes = [...a, ...rsParity(a, 4)];
  const [ux, uy] = holeGrid(W, H);
  const b = [...(wide ? [...u32(W), ...u32(H)] : []), ...holes.flatMap(([x, y, w, h]) => [x / ux, y / uy, w / ux, h / uy])];
  if (b.length) bytes.push(...b, ...rsParity(b, b.length));
  const sc = scramblerBytes(bytes.length);
  return Uint8Array.from(bytes, (v, i) => v ^ sc[i]);
}

const GRAY3 = [[0, 0], [0, 1], [1, 2], [0, 2], [1, 0], [2, 0], [2, 2], [2, 1]]; // 3 bits -> P3 level pair (SPEC 5.2)

// Returns the symbol grid: palette symbol per module (hole modules are 0) and the kind grid.
export function encode({ stream, W, H, pal, level, holes = [] }) {
  const L = layout(W, H, holes, pal);
  const { N, M } = L;
  const size = PALETTE_SIZES[pal];
  const dark = size - 1;
  const T = totalBits(M, pal);
  const K = dataCapacity(M, pal, level);
  if (K < 7) throw new Error("symbol has no room for a content stream");
  if (stream.length > K) throw new Error(`content stream of ${stream.length} bytes does not fit capacity ${K}`);

  const padded = new Uint8Array(K);
  padded.set(stream);
  const sb = scramblerBytes(Math.ceil(T / 8)); // SPEC 7.5: the interleaved bits are XORed in below
  let r = 0;
  if (T >= LDPC_MIN_BITS) {
    const cws = ldpcCodewords(T, level);
    const info = new Uint8Array(cws.reduce((a, cw) => a + cw.k, 0));
    for (let i = 0; i < 8 * K; i++) info[i] = (padded[i >> 3] >> (7 - (i & 7))) & 1;
    let off = 0;
    const coded = cws.map((cw) => ldpcEncode(info.subarray(off, (off += cw.k)), cw));
    for (let j = 0; j < cws[0].n; j++)
      for (let i = 0; i < cws.length; i++)
        if (j < cws[i].n) {
          if (coded[i][j]) sb[r >> 3] ^= 0x80 >> (r & 7);
          r++;
        }
  } else {
    const bl = blocks(Math.floor(T / 8), level);
    let off = 0;
    const codewords = bl.map(([n, p]) => {
      const cw = new Uint8Array(n);
      cw.set(padded.subarray(off, (off += n - p)));
      cw.set(rsParity(cw.subarray(0, n - p), p), n - p);
      return cw;
    });
    for (let j = 0; j < (bl[0]?.[0] ?? 0); j++) for (let i = 0; i < bl.length; i++) if (j < bl[i][0]) sb[r++] ^= codewords[i][j];
  }
  const bit = (k) => (sb[k >> 3] >> (7 - (k & 7))) & 1;

  const grid = new Uint8Array(W * H);
  const order = dataOrder(L);
  if (pal === 0) for (let m = 0; m < M; m++) grid[order[m]] = bit(m);
  if (pal === 2) for (let m = 0; m < M; m++) grid[order[m]] = (bit(3 * m) << 2) | (bit(3 * m + 1) << 1) | bit(3 * m + 2);
  if (pal === 1)
    for (let q = 0; 2 * q + 1 < M; q++) {
      const [a, b] = GRAY3[(bit(3 * q) << 2) | (bit(3 * q + 1) << 1) | bit(3 * q + 2)];
      grid[order[2 * q]] = a;
      grid[order[2 * q + 1]] = b;
    }

  const set = (x, y, v) => (grid[y * W + x] = v);
  for (const [ox, oy] of [[0, 0], [W - 7, 0], [0, H - 7]])
    for (let y = 0; y < 7; y++) for (let x = 0; x < 7; x++) set(ox + x, oy + y, Math.max(Math.abs(x - 3), Math.abs(y - 3)) === 2 ? 0 : dark);
  const hb = headerBytes(W, H, pal, level, holes);
  for (let i = 0; i < N; i++)
    for (let b = 0; b < 8; b++) {
      const v = (hb[i] >> (7 - b)) & 1 ? dark : 0;
      set(8 + i, b, v); // band A: byte i in column 8+i, MSB at row 0
      set(W - 8 + b, 8 + i, v); // band B: byte i in row 8+i, MSB at column W-8
    }
  for (let k = 0; k < 8 && size > 2; k++)
    for (let d = 0; d < 4; d++) {
      const [u, v] = [2 * (k % 2) + (d & 1), 2 * Math.floor(k / 2) + (d >> 1)];
      set(8 + N + u, v, k % size); // band A palette block
      set(W - 8 + v, 8 + N + u, k % size); // band B palette block, transposed
    }
  for (let t = 8; t <= L.band + 7; t++) {
    set(t, 8, t % 2 ? 0 : dark);
    set(W - 9, t, t % 2 ? 0 : dark);
  }
  for (const [cx, cy, i, j] of L.patterns)
    for (let dy = -2; dy <= 2; dy++)
      for (let dx = -2; dx <= 2; dx++) {
        let v = Math.max(Math.abs(dx), Math.abs(dy)) === 1 ? 0 : dark;
        if (dx && dy && Math.abs(dx) === 1 && Math.abs(dy) === 1) {
          const idx = dy < 0 ? i % 4 : j % 4;
          v = (idx >> (dx < 0 ? 1 : 0)) & 1 ? dark : 0;
        }
        set(cx + dx, cy + dy, v);
      }
  const ldpc = T >= LDPC_MIN_BITS;
  const B = ldpc ? ldpcCodewords(T, level).length : blocks(Math.floor(T / 8), level).length;
  return { W, H, pal, level, grid, kind: L.kind, N, M, T, C: Math.floor(T / 8), K, B, ldpc };
}

async function pipe(bytes, stream) {
  return new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());
}
// Brotli comes from the vendored brotli-wasm build: Chrome has no brotli in compression streams,
// and native encoders do not promise quality 11.
let brotliWasm;
function brotli() {
  brotliWasm ??= (async () => {
    const mod = await import("./vendor/brotli-wasm/brotli_wasm.min.js");
    const wasm = new URL("./vendor/brotli-wasm/brotli_wasm_bg.wasm", import.meta.url);
    await mod.default(wasm.protocol === "file:" ? (await import("node:fs")).readFileSync(wasm) : wasm);
    return mod;
  })();
  return brotliWasm;
}

const channel = (v, c) => (v >>> (8 * c)) & 255; // c 0, 1, 2: red, green, blue of a little endian RGBA u32

// Median cut: splits the box with the widest channel range at the weighted median of that channel, until there are n boxes.
function medianCut(colors, counts, n) {
  const box = (vs) => {
    const b = { vs, c: 0, lo: 0, hi: -1 };
    for (let c = 0; c < 3; c++) {
      let [lo, hi] = [255, 0];
      for (const v of vs) {
        const x = channel(v, c);
        if (x < lo) lo = x;
        if (x > hi) hi = x;
      }
      if (hi - lo > b.hi - b.lo) Object.assign(b, { c, lo, hi });
    }
    return b;
  };
  const boxes = colors.length ? [box(colors)] : [];
  while (boxes.length && boxes.length < n) {
    const i = boxes.reduce((m, b, j) => (b.hi - b.lo > boxes[m].hi - boxes[m].lo ? j : m), 0);
    const { vs, c, lo, hi } = boxes[i];
    if (hi === lo) break; // every box holds one color
    const hist = new Float64Array(256);
    for (const v of vs) hist[channel(v, c)] += counts.get(v);
    const half = hist.reduce((s, x) => s + x) / 2;
    let [t, sum] = [lo, hist[lo]];
    while (sum < half && t < hi - 1) sum += hist[++t];
    boxes.splice(i, 1, box(vs.filter((v) => channel(v, c) <= t)), box(vs.filter((v) => channel(v, c) > t)));
  }
  return boxes.map((b) => b.vs);
}

// SPEC 9: an opaque image as an indexed PNG at 1, 2, 4 or 8 bits per pixel, 3 to 6 times smaller than a canvas PNG in 32 bit RGBA.
// Up to 256 colors stay exact. Above that the colors in keep, those of the modules, stay exact and median cut reduces the rest.
// image is an ImageData or alike: width, height and RGBA data; keep holds RGBA colors as little endian u32.
// The Blob's reduced tells whether median cut ran; null for an image with alpha.
export async function indexedPng({ width: w, height: h, data }, keep = []) {
  const pixels = new Uint32Array(data.buffer, data.byteOffset, w * h); // RGBA bytes read as little endian u32
  const counts = new Map();
  for (let i = 0, j = 0; i < pixels.length; i = j) {
    for (j = i + 1; j < pixels.length && pixels[j] === pixels[i]; j++);
    counts.set(pixels[i], (counts.get(pixels[i]) ?? 0) + j - i);
  }
  if ([...counts.keys()].some((v) => v >>> 24 !== 255)) return null;
  const exact = new Set(counts.size <= 256 ? counts.keys() : keep.filter((v) => counts.has(v)));
  const boxes = [...[...exact].map((v) => [v]), ...medianCut([...counts.keys()].filter((v) => !exact.has(v)), counts, 256 - exact.size)];
  const index = new Map(boxes.flatMap((b, i) => b.map((v) => [v, i])));
  const idx = new Uint8Array(w * h);
  for (let i = 0, last, k = 0; i < pixels.length; i++) idx[i] = pixels[i] === last ? k : (k = index.get((last = pixels[i])));
  const bits = [1, 2, 4, 8].find((b) => boxes.length <= 1 << b);
  const stride = 1 + Math.ceil((w * bits) / 8);
  const raw = new Uint8Array(h * stride); // each row: filter type 0, then the pixels, MSB first
  for (let y = 0; y < h; y++)
    for (let x = 0, p = 0; x < w; x++, p += bits) raw[y * stride + 1 + (p >> 3)] |= idx[y * w + x] << (8 - bits - (p & 7));
  const chunk = (type, data) => {
    const c = new Uint8Array(12 + data.length);
    const view = new DataView(c.buffer);
    view.setUint32(0, data.length);
    c.set([...type].map((ch) => ch.charCodeAt(0)), 4);
    c.set(data, 8);
    view.setUint32(8 + data.length, crc32(c.subarray(4, 8 + data.length)));
    return c;
  };
  const ihdr = new Uint8Array(13);
  const view = new DataView(ihdr.buffer);
  view.setUint32(0, w);
  view.setUint32(4, h);
  ihdr.set([bits, 3], 8); // color type 3, indexed; compression, filter and interlace method 0
  const idat = await pipe(raw, new CompressionStream("deflate")); // zlib, as IDAT needs
  const rgb = boxes.flatMap((b) => {
    const n = b.reduce((s, v) => s + counts.get(v), 0);
    return [0, 1, 2].map((c) => Math.round(b.reduce((s, v) => s + channel(v, c) * counts.get(v), 0) / n)); // the box's mean color
  });
  const parts = [[137, 80, 78, 71, 13, 10, 26, 10], chunk("IHDR", ihdr), chunk("PLTE", rgb), chunk("IDAT", idat), chunk("IEND", [])];
  return Object.assign(new Blob(parts.map((p) => Uint8Array.from(p)), { type: "image/png" }), { reduced: counts.size > 256 });
}

export async function compress(bytes, codec) {
  if (codec === 2) return (await brotli()).compress(bytes, { quality: 11 });
  return codec ? pipe(bytes, new CompressionStream(CODECS[codec])) : bytes;
}

export const LIMIT = 16 << 20; // SPEC 10, 11: this reader's bound on the decoded payload

// SPEC 7.1: exactly one complete stream that decodes to n bytes; stops as soon as the output runs past n.
async function decompress(bytes, codec, n) {
  if (!codec) {
    if (bytes.length !== n) throw new Error("decoded length mismatch");
    return bytes;
  }
  const out = new Uint8Array(n);
  let at = 0;
  const put = (chunk) => {
    if (at + chunk.length > n) throw new Error("payload decodes to more than its declared length");
    out.set(chunk, at);
    at += chunk.length;
  };
  if (codec === 2) {
    const { DecompressStream, BrotliStreamResultCode: Code } = await brotli();
    const ds = new DecompressStream(); // without the large window extension
    for (let input = bytes; ; ) {
      const r = ds.decompress(input, Math.min(1 << 20, n + 1 - at));
      put(r.buf);
      input = input.subarray(r.input_offset);
      if (r.code === Code.ResultSuccess && !input.length) break;
      if (r.code !== Code.NeedsMoreOutput) throw new Error("brotli payload is not one complete stream");
    }
  } else {
    // DecompressionStream rejects truncated input and trailing bytes
    const reader = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(CODECS[codec])).getReader();
    for (let r; !(r = await reader.read()).done; ) {
      try {
        put(r.value);
      } catch (e) {
        reader.cancel();
        throw e;
      }
    }
  }
  if (at !== n) throw new Error("decoded length mismatch");
  return out;
}

// SPEC 6, 8.2: header part A from 8 bytes of band A and of band B; yields every valid reading.
export function* partA(a, b) {
  for (const r of rsCandidates(a, b, 4)) {
    const [pal, level, nh] = [(r[0] >> 4) & 3, (r[0] >> 2) & 3, r[0] & 3];
    const [w, h] = [(r[1] << 4) | (r[2] >> 4), ((r[2] & 15) << 8) | r[3]];
    if (r[0] >> 6 === 1 && pal !== 3 && !w === !h) yield { pal, level, nh, W: w, H: h, wide: !w };
  }
}

// SPEC 6, 8.2: the header of a W x H grid of palette symbols, nonzero header modules read as 1, 255 for an erased module.
export function readHeader(grid, W, H) {
  if (W < 25 || H < 25) throw new Error("grid below 25 x 25 modules");
  const sc = scramblerBytes(headerLength(true, 3));
  const band = (k, lo, hi) => Array.from({ length: hi - lo }, (_, n) => {
    const i = lo + n;
    let v = 0;
    for (let b = 0; b < 8; b++) {
      const g = k ? grid[(8 + i) * W + W - 8 + b] : grid[b * W + 8 + i];
      if (g === 255) return -1; // SPEC 8.7: a byte with an erased bit is an erased byte
      v = (v << 1) | (g ? 1 : 0);
    }
    return v ^ sc[i];
  });
  for (const a of partA(band(0, 0, 8), band(1, 0, 8))) {
    if (a.wide !== isWide(W, H) || (!a.wide && (a.W !== W || a.H !== H))) continue;
    const N = headerLength(a.wide, a.nh);
    if (N + 17 > Math.min(W, H)) continue;
    let holes = [];
    if (N > 8) {
      const p = (N - 8) / 2;
      const [ux, uy] = holeGrid(W, H);
      holes = null;
      for (const b of rsCandidates(band(0, 8, N), band(1, 8, N), p)) {
        if (a.wide && (readU32(b, 0) !== W || readU32(b, 4) !== H)) continue;
        const d = b.slice(a.wide ? 8 : 0, p);
        holes = Array.from({ length: a.nh }, (_, k) => [ux, uy, ux, uy].map((u, f) => d[4 * k + f] * u));
        break;
      }
      if (!holes) continue;
    }
    try {
      layout(W, H, holes, a.pal); // SPEC 4.3, 4.5
    } catch {
      continue;
    }
    return { pal: a.pal, level: a.level, holes };
  }
  throw new Error("no header decodes");
}

const transposed = (grid, W, H) => Uint8Array.from({ length: W * H }, (_, i) => grid[(i % H) * W + Math.floor(i / H)]);

// Decode a W x H grid of palette symbols, 255 or any symbol outside the palette for an erased module (SPEC 5).
// Tries the transposed grid, a mirror image, when no header decodes (SPEC 8.3, 11). Throws when the data does not decode.
export async function decodeGrid(grid, W, H, iterations = 50, header) {
  if (!header) {
    try {
      header = readHeader(grid, W, H);
    } catch {
      const t = transposed(grid, W, H);
      try {
        header = readHeader(t, H, W);
      } catch {
        throw new Error("no header decodes, also not mirrored");
      }
      return { ...(await decodeGrid(t, H, W, iterations, header)), mirrored: true };
    }
  }
  const { pal, level, holes } = header;
  const L = layout(W, H, holes, pal);
  const order = dataOrder(L);
  const T = totalBits(L.M, pal);
  if (dataCapacity(L.M, pal, level) < 7) throw new Error("symbol has no room for a content stream");
  const bits = new Uint8Array(T);
  const erased = new Uint8Array(T); // symbols outside the palette and invalid P3 pairs (SPEC 5)
  for (let m = 0; m < L.M && pal !== 1; m++) {
    const v = grid[order[m]];
    if (pal === 0) v > 1 ? (erased[m] = 1) : (bits[m] = v);
    if (pal === 2) [2, 1, 0].forEach((s, b) => (v > 7 ? (erased[3 * m + b] = 1) : (bits[3 * m + b] = (v >> s) & 1)));
  }
  if (pal === 1)
    for (let q = 0; 2 * q + 1 < L.M; q++) {
      const v = GRAY3.findIndex(([a, b]) => a === grid[order[2 * q]] && b === grid[order[2 * q + 1]]);
      [4, 2, 1].forEach((s, b) => (v < 0 ? (erased[3 * q + b] = 1) : (bits[3 * q + b] = v & s ? 1 : 0)));
    }
  const scr = scramblerBytes(Math.ceil(T / 8));
  for (let t = 0; t < T; t++) bits[t] ^= (scr[t >> 3] >> (7 - (t & 7))) & 1;

  let stream;
  if (T >= LDPC_MIN_BITS) {
    const cws = ldpcCodewords(T, level);
    const llrs = cws.map((cw) => new Float64Array(cw.n));
    let r = 0;
    for (let j = 0; j < cws[0].n; j++)
      for (let i = 0; i < cws.length; i++) if (j < cws[i].n) (llrs[i][j] = erased[r] ? 0 : bits[r] ? -1 : 1), r++;
    const K = Math.floor(cws.reduce((a, cw) => a + cw.k, 0) / 8);
    stream = new Uint8Array(K);
    let at = 0;
    cws.forEach((cw, i) => {
      const info = ldpcDecode(llrs[i], cw, iterations);
      if (!info) throw new Error(`LDPC codeword ${i} of ${cws.length} does not decode`);
      for (let b = 0; b < cw.k && at < 8 * K; b++, at++) stream[at >> 3] |= info[b] << (7 - (at & 7));
    });
  } else {
    const C = Math.floor(T / 8);
    const sb = new Uint8Array(C);
    const sbErased = new Uint8Array(C); // SPEC 8.7: a byte with an erased bit is an erased byte
    for (let t = 0; t < 8 * C; t++) {
      sb[t >> 3] |= bits[t] << (7 - (t & 7));
      sbErased[t >> 3] |= erased[t];
    }
    const bl = blocks(C, level);
    const codewords = bl.map(([n]) => [new Array(n), []]);
    let r = 0;
    for (let j = 0; j < (bl[0]?.[0] ?? 0); j++)
      for (let i = 0; i < bl.length; i++)
        if (j < bl[i][0]) {
          codewords[i][0][j] = sb[r];
          if (sbErased[r++]) codewords[i][1].push(j);
        }
    stream = [];
    codewords.forEach(([cw, er], i) => {
      const fixed = rsDecode(cw, bl[i][1], er);
      if (!fixed) throw new Error(`Reed-Solomon block ${i} of ${bl.length} does not decode`);
      stream.push(...fixed.slice(0, bl[i][0] - bl[i][1]));
    });
  }

  let pos = 1;
  const readLeb = () => {
    let v = 0;
    for (let k = 0; k < 8; k++) {
      if (pos >= stream.length) throw new Error("content stream longer than capacity");
      const c = stream[pos++];
      v += (c & 0x7f) * 128 ** k;
      if (c & 0x80) continue;
      if (k && !c) throw new Error("length not in minimal LEB128");
      return v;
    }
    throw new Error("length longer than 8 bytes");
  };
  const [codec, kind] = [stream[0] >> 6, (stream[0] >> 4) & 3];
  if (codec === 3 || kind === 3 || stream[0] & 0x07) throw new Error("reserved content byte value");
  const encLen = readLeb();
  const decLen = readLeb();
  if (pos + encLen + 4 > stream.length) throw new Error("content stream longer than capacity");
  if (decLen > LIMIT) throw new Error(`payload of ${decLen} bytes, above this reader's limit of ${LIMIT}`);
  const decoded = await decompress(Uint8Array.from(stream.slice(pos, pos + encLen)), codec, decLen);
  const crc = stream.slice(pos + encLen, pos + encLen + 4).reduce((c, b) => c * 256 + b, 0);
  if (crc !== crc32(decoded)) throw new Error("CRC mismatch");
  // SPEC 7.1: the optional name, then the media type of a typed payload, then the body
  const utf8 = new TextDecoder("utf-8", { fatal: true });
  let at = 0;
  let [name, type] = [null, null];
  if (stream[0] & 0x08) {
    if (!decoded[0] || decoded[0] >= decoded.length) throw new Error("name empty or longer than the payload");
    name = utf8.decode(decoded.subarray(1, 1 + decoded[0]));
    at = 1 + decoded[0];
  }
  if (kind === 2) {
    if (!(decoded.length > at + decoded[at] && decoded.subarray(at + 1, at + 1 + decoded[at]).every((c) => c < 128))) throw new Error("typed payload without an ASCII media type");
    type = String.fromCharCode(...decoded.subarray(at + 1, at + 1 + decoded[at]));
    at += 1 + decoded[at];
  }
  const body = decoded.subarray(at);
  if (kind === 1) utf8.decode(body);
  return { pal, level, holes, codec, kind, decoded, name, type, body };
}

export async function selfTest() {
  const check = (ok, msg) => {
    if (!ok) throw new Error(`selfTest failed: ${msg}`);
  };
  const hex = (b) => [...b].map((v) => v.toString(16).padStart(2, "0")).join(" ");
  check(hex(scramblerBytes(8)) === "3a ab ac 26 af 23 1a 71", "scrambler test vector");
  check(crc32(new TextEncoder().encode("123456789")) === 0xcbf43926, "crc32 check value");
  // numbers from tools/capacity.py
  check(layout(25, 25).M === 264 && layout(29, 29, [], 2).M === 408, "minimum symbols");
  check(minSide(0, 3) === 49 && minSide(2, 1) === 37 && layout(37, 37, [[20, 20, 8, 8]], 2).N === 16, "8 header bytes per hole");
  let offGrid = "";
  try {
    layout(257, 257, [[101, 60, 40, 30]]); // the hole grid is 2 x 2 modules
  } catch (e) {
    offGrid = e.message;
  }
  check(offGrid.includes("off the hole grid"), "holes off the hole grid are rejected");
  for (const [W, H, pal, level, want] of [[25, 25, 0, 2, 17], [29, 29, 2, 2, 107], [177, 177, 1, 3, 2808], [800, 600, 0, 2, 43796], [8000, 6000, 2, 3, 8761468]])
    check(payloadCapacity(dataCapacity(layout(W, H, [], pal).M, pal, level)) === want, `capacity ${W}x${H}`);
  const text = new TextEncoder().encode("https://example.com/ ".repeat(40));
  let n = 0;
  for (const pal of [0, 1, 2])
    for (const level of [0, 1, 2, 3])
      for (const codec of [0, 1, 2])
        for (const holes of [[], [[40, 50, 30, 20]], [[40, 50, 30, 20], [90, 50, 10, 10]]]) {
          const stream = contentStream({ codec, kind: 1, encoded: await compress(text, codec), decoded: text });
          const sym = encode({ stream, W: 150, H: 130 + pal, pal, level, holes });
          const out = await decodeGrid(sym.grid, sym.W, sym.H);
          check(hex(out.decoded) === hex(text) && out.pal === pal && out.level === level, `round trip ${pal} ${level} ${codec}`);
          n++;
        }
  const url = new TextEncoder().encode("https://ex.am/p/8f3k"); // 20 bytes, fits 25x25 P2 E6
  for (const [W, pal, holes, length] of [[25, 0, [], 25], [29, 2, [], 29], [256, 0, [[0, 100, 256, 20]], 256], [257, 0, [[100, 60, 40, 30]], 257], [70000, 0, [[30140, 30, 274, 20]], 80]]) {
    const sym = encode({ stream: contentStream({ codec: 0, kind: 1, encoded: url, decoded: url }), W, H: length, pal, level: 0, holes });
    const out = await decodeGrid(sym.grid, sym.W, sym.H);
    check(hex(out.decoded) === hex(url) && hex(out.holes.flat()) === hex(holes.flat()), `round trip ${W}x${length}`);
    n++;
  }
  // SPEC 7.1: names are optional and round trip for every kind; an empty name is rejected
  const pdf = new TextEncoder().encode("%PDF-1.4");
  for (const [kind, name, type] of [[0, "data.bin", ""], [1, "notes.txt", ""], [2, "résumé.pdf", "application/pdf"], [2, "", "application/pdf"]]) {
    const decoded = payload({ kind, name, type, body: pdf });
    const sym = encode({ stream: contentStream({ codec: 2, kind, named: !!name, encoded: await compress(decoded, 2), decoded }), W: 29, H: 29, pal: 2, level: 0 });
    const out = await decodeGrid(sym.grid, sym.W, sym.H);
    check(out.name === (name || null) && out.type === (type || null) && hex(out.body) === hex(pdf), `named payload ${kind} ${name}`);
    n++;
  }
  const empty = Uint8Array.from([0, ...pdf]);
  const unnamed = encode({ stream: contentStream({ codec: 0, kind: 0, named: true, encoded: empty, decoded: empty }), W: 29, H: 29, pal: 2, level: 0 });
  check(await decodeGrid(unnamed.grid, 29, 29).then(() => false, (e) => e.message.includes("name")), "an empty name is rejected");
  // Reed-Solomon corrects e errors and s erasures when 2e + s <= p
  const R = scramblerBytes(1 << 20);
  let ri = 0;
  const rnd = (k) => (R[ri++] * 256 + R[ri++]) % k;
  for (let t = 0; t < 300; t++) {
    const n = 2 + rnd(254);
    const p = 1 + rnd(n - 1);
    const data = Array.from({ length: n - p }, () => rnd(256));
    const cw = [...data, ...rsParity(data, p)];
    const s = rnd(p + 1);
    const e = rnd(Math.floor((p - s) / 2) + 1);
    const idx = [];
    for (let i; idx.length < s + e; ) if (!idx.includes((i = rnd(n)))) idx.push(i);
    const bad = cw.map((v, i) => (idx.indexOf(i) < 0 ? v : idx.indexOf(i) < s ? rnd(256) : v ^ (1 + rnd(255))));
    check(hex(rsDecode(bad, p, idx.slice(0, s)) ?? []) === hex(cw), `Reed-Solomon n ${n} p ${p} s ${s} e ${e}`);
  }
  // SPEC 7.1: decoding stops past the declared length, and rejects truncated streams and trailing bytes
  const zeros = new Uint8Array(1 << 16);
  for (const codec of [1, 2]) {
    const z = await compress(zeros, codec);
    for (const [bytes, length, why] of [[z, 1000, "more than"], [z.subarray(0, z.length - 1), zeros.length, ""], [Uint8Array.from([...z, 0]), zeros.length, ""]]) {
      const err = await decompress(bytes, codec, length).then(() => "", (e) => e.message || "rejected");
      check(err && err.includes(why), `${CODECS[codec]} bomb, truncation and trailing bytes: ${err}`);
    }
    check((await decompress(z, codec, zeros.length)).length === zeros.length, `${CODECS[codec]} decodes`);
  }
  // Every test vector decodes (SPEC 11): damaged, both bands, mirrored
  if (typeof process !== "undefined") {
    const fs = await import("node:fs");
    for (const v of JSON.parse(fs.readFileSync(new URL("vectors/vectors.json", import.meta.url)))) {
      const out = await decodeGrid(Uint8Array.from(v.grid.join(""), Number), v.W, v.H);
      check(hex(out.decoded).replaceAll(" ", "") === v.decoded && out.kind === v.kind && out.codec === v.codec && out.name === v.filename, `vector ${v.name}`);
      n++;
    }
  }
  for (const [nb, mb] of [[48, 3], [48, 6], [24, 6], [24, 12]])
    for (let Z = Math.ceil(4096 / nb); Z <= Math.ceil(8192 / nb); Z++) ldpcBlocks(nb, mb, Z); // throws when a column needs more than 65536 draws
  // LDPC repairs damage: every 100th data module of a P2 E25 symbol inverted (1% module errors)
  const stream = contentStream({ codec: 0, kind: 1, encoded: text, decoded: text });
  const sym = encode({ stream, W: 160, H: 120, pal: 0, level: 2 });
  let flipped = 0;
  sym.kind.forEach((k, i) => k === 0 && flipped++ % 100 === 0 && (sym.grid[i] ^= 1));
  check(hex((await decodeGrid(sym.grid, sym.W, sym.H)).decoded) === hex(text), "LDPC repairs 1% module errors");
  // SPEC 9: the indexed PNG holds every pixel at 1, 2, 4 and 8 bits per pixel, with valid CRCs; above 256 colors the kept
  // colors stay exact; images with alpha get none
  const image = (w, h, colors, alpha = 255) => {
    const data = new Uint8ClampedArray(4 * w * h);
    for (let j = 0; j < w * h; j++) data.set([(j % colors) & 255, ((j % colors) >> 8) * 40, 99, alpha], 4 * j);
    return { width: w, height: h, data };
  };
  for (const [w, h, colors] of [[61, 7, 2], [13, 9, 3], [27, 5, 8], [40, 30, 200], [40, 30, 600]]) {
    const img = image(w, h, colors);
    const keep = [0, 1].map((j) => new Uint32Array(img.data.buffer)[j]); // the colors of pixels 0 and 1
    const blob = await indexedPng(img, keep);
    const png = new Uint8Array(await blob.arrayBuffer());
    const u32 = (at) => new DataView(png.buffer).getUint32(at);
    const [bits, n] = [png[24], u32(33) / 3]; // IHDR bit depth, PLTE length
    const at = 8 + 25 + 12 + 3 * n; // the IDAT chunk, after the signature, IHDR and PLTE
    const raw = await pipe(png.subarray(at + 8, at + 8 + u32(at)), new DecompressionStream("deflate"));
    const stride = 1 + Math.ceil((w * bits) / 8);
    let ok = n === Math.min(colors, 256) && bits === [1, 2, 4, 8].find((b) => n <= 1 << b) && raw.length === h * stride;
    ok &&= blob.reduced === colors > 256 && crc32(png.subarray(at + 4, png.length - 16)) === u32(png.length - 16);
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) {
        const j = y * w + x;
        const k = (raw[y * stride + 1 + ((x * bits) >> 3)] >> (8 - bits - ((x * bits) & 7))) & ((1 << bits) - 1);
        const exact = colors <= 256 || j % colors < 2;
        ok &&= raw[y * stride] === 0 && k < n && (!exact || [0, 1, 2].every((c) => png[41 + 3 * k + c] === img.data[4 * j + c]));
      }
    check(ok, `indexed PNG, ${colors} colors`);
  }
  check((await indexedPng(image(4, 4, 2, 128))) === null, "no indexed PNG with alpha");
  console.log(`selfTest: ${n + 1} round trips done, ${flipped / 100 | 0} flipped modules repaired`);
}

if (typeof process !== "undefined" && import.meta.url === `file://${process.argv[1]}`) await selfTest();
