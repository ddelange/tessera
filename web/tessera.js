// Tessera symbology, SPEC.md v0.2: layout, encoder, and a grid decoder without error correction yet.
// Self test: node web/tessera.js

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

function rsValid(codeword, p) {
  for (let i = 0; i < p; i++) {
    let s = 0;
    for (const c of codeword) s = mul(s, EXP[i]) ^ c;
    if (s) return false;
  }
  return true;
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

// Part A: 4 data + 4 parity bytes. Part B (32 bit dimensions when wide, hole records) has 1:1 parity.
export const isWide = (W, H) => Math.max(W, H) > 4095;
export const headerLength = (wide, nh) => 8 + 2 * ((wide ? 8 : 0) + nh * (wide ? 16 : 8));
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
  holes.forEach(([x, y, w, h], i) => {
    const r = holeRects[i];
    if (w < 1 || h < 1 || x < 0 || y < 0 || r[2] >= W || r[3] >= H) throw new Error(`hole ${i + 1} is outside the symbol`);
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

export const dataCapacity = (M, pal, level) => blocks(Math.floor(totalBits(M, pal) / 8), level).reduce((k, [n, p]) => k + n - p, 0);

// max payload bytes with codec none, as tools/capacity.py
export function payloadCapacity(K) {
  let cap = K - 5;
  while (cap > 0 && cap + 2 * leb128(cap).length > K - 5) cap--;
  return Math.max(cap, 0);
}

export function contentStream({ codec, kind, encoded, decoded }) {
  const crc = crc32(decoded);
  return Uint8Array.from([
    (codec << 6) | (kind << 4), ...leb128(encoded.length), ...leb128(decoded.length), ...encoded,
    crc >>> 24, (crc >>> 16) & 0xff, (crc >>> 8) & 0xff, crc & 0xff,
  ]);
}

const u32 = (v) => [v >>> 24, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
const readU32 = (b, i) => ((b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]) >>> 0;

const u16 = (v) => [v >>> 8, v & 0xff];
const readU16 = (b, i) => (b[i] << 8) | b[i + 1];

function headerBytes(W, H, pal, level, holes) {
  const wide = isWide(W, H);
  const [w, h] = wide ? [0, 0] : [W, H]; // 0 x 0: the 32 bit dimensions follow in part B
  const a = [(1 << 6) | (pal << 4) | (level << 2) | holes.length, w >> 4, ((w & 15) << 4) | (h >> 8), h & 0xff];
  const bytes = [...a, ...rsParity(a, 4)];
  const b = [...(wide ? [...u32(W), ...u32(H)] : []), ...holes.flatMap((r) => r.flatMap(wide ? u32 : u16))];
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
  const C = Math.floor(T / 8);
  const bl = blocks(C, level);
  const K = bl.reduce((k, [n, p]) => k + n - p, 0);
  if (K < 7) throw new Error("symbol has no room for a content stream");
  if (stream.length > K) throw new Error(`content stream of ${stream.length} bytes does not fit capacity ${K}`);

  const padded = new Uint8Array(K);
  padded.set(stream);
  let off = 0;
  const codewords = bl.map(([n, p]) => {
    const cw = new Uint8Array(n);
    cw.set(padded.subarray(off, (off += n - p)));
    cw.set(rsParity(cw.subarray(0, n - p), p), n - p);
    return cw;
  });
  const sb = scramblerBytes(Math.ceil(T / 8));
  let r = 0;
  for (let j = 0; j < (bl[0]?.[0] ?? 0); j++) for (let i = 0; i < bl.length; i++) if (j < bl[i][0]) sb[r++] ^= codewords[i][j];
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
  return { W, H, pal, level, grid, kind: L.kind, N, M, C, K, B: bl.length };
}

async function pipe(bytes, stream) {
  return new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());
}
// Brotli comes from the vendored brotli-wasm build: Chrome has no brotli in compression streams,
// and native encoders do not promise quality 11.
let brotliWasm;
function brotli() {
  brotliWasm ??= (async () => {
    const mod = await import("./vendor/brotli-wasm/brotli_wasm.js");
    const wasm = new URL("./vendor/brotli-wasm/brotli_wasm_bg.wasm", import.meta.url);
    await mod.default(wasm.protocol === "file:" ? (await import("node:fs")).readFileSync(wasm) : wasm);
    return mod;
  })();
  return brotliWasm;
}

export async function compress(bytes, codec) {
  if (codec === 2) return (await brotli()).compress(bytes, { quality: 11 });
  return codec ? pipe(bytes, new CompressionStream(CODECS[codec])) : bytes;
}

// ponytail: no output cap, fine for checking our own symbols; the camera reader must stop at the declared decoded length (SPEC 7.1)
async function decompress(bytes, codec) {
  if (codec === 2) return (await brotli()).decompress(bytes);
  return codec ? pipe(bytes, new DecompressionStream(CODECS[codec])) : bytes;
}

// Decode a clean symbol grid (W*H palette symbols). Throws on any damage: error correction comes with the reader.
export async function decodeGrid(grid, W, H) {
  const sc = scramblerBytes(headerLength(true, 3));
  const band = (n) => Uint8Array.from({ length: n }, (_, i) => {
    let v = 0;
    for (let b = 0; b < 8; b++) v = (v << 1) | (grid[b * W + 8 + i] ? 1 : 0);
    return v ^ sc[i];
  });
  let hb = band(8);
  if (!rsValid(hb, 4) || hb[0] >> 6 !== 1) throw new Error("header part A invalid");
  const [pal, level, nh] = [(hb[0] >> 4) & 3, (hb[0] >> 2) & 3, hb[0] & 3];
  const [w, h] = [(hb[1] << 4) | (hb[2] >> 4), ((hb[2] & 15) << 8) | hb[3]];
  const wide = w === 0 && h === 0;
  hb = band(headerLength(wide, nh));
  if (hb.length > 8 && !rsValid(hb.subarray(8), (hb.length - 8) / 2)) throw new Error("header part B invalid");
  const [hw, hh] = wide ? [readU32(hb, 8), readU32(hb, 12)] : [w, h];
  if (pal === 3 || hw !== W || hh !== H || wide !== isWide(W, H)) throw new Error("header does not match the grid");
  const [read, size, off] = wide ? [readU32, 4, 16] : [readU16, 2, 8];
  const holes = Array.from({ length: nh }, (_, i) => [0, 1, 2, 3].map((f) => read(hb, off + 4 * size * i + size * f)));

  const L = layout(W, H, holes, pal);
  const order = dataOrder(L);
  const T = totalBits(L.M, pal);
  const sb = new Uint8Array(Math.ceil(T / 8));
  const put = (k, v) => (sb[k >> 3] |= v << (7 - (k & 7)));
  for (let m = 0; m < L.M; m++) {
    const v = grid[order[m]];
    if (pal === 0) put(m, v);
    if (pal === 2) [2, 1, 0].forEach((s, b) => put(3 * m + b, (v >> s) & 1));
  }
  if (pal === 1)
    for (let q = 0; 2 * q + 1 < L.M; q++) {
      const v = GRAY3.findIndex(([a, b]) => a === grid[order[2 * q]] && b === grid[order[2 * q + 1]]);
      if (v < 0) throw new Error("P3 erasure");
      [4, 2, 1].forEach((s, b) => put(3 * q + b, v & s ? 1 : 0));
    }
  scramblerBytes(sb.length).forEach((s, i) => (sb[i] ^= s));

  const bl = blocks(Math.floor(T / 8), level);
  const codewords = bl.map(([n]) => new Uint8Array(n));
  let r = 0;
  for (let j = 0; j < (bl[0]?.[0] ?? 0); j++) for (let i = 0; i < bl.length; i++) if (j < bl[i][0]) codewords[i][j] = sb[r++];
  const stream = [];
  codewords.forEach((cw, i) => {
    if (!rsValid(cw, bl[i][1])) throw new Error(`block ${i} has errors`);
    stream.push(...cw.subarray(0, bl[i][0] - bl[i][1]));
  });

  let pos = 1;
  const readLeb = () => {
    let v = 0;
    for (let shift = 1, b = 0x80; b & 0x80; shift *= 128) v += ((b = stream[pos++]) & 0x7f) * shift;
    return v;
  };
  const [codec, kind] = [stream[0] >> 6, (stream[0] >> 4) & 3];
  if (codec === 3 || kind === 3 || stream[0] & 0x0f) throw new Error("reserved content byte value");
  const encLen = readLeb();
  const decLen = readLeb();
  if (pos + encLen + 4 > stream.length) throw new Error("content stream longer than capacity");
  const decoded = await decompress(Uint8Array.from(stream.slice(pos, pos + encLen)), codec);
  if (decoded.length !== decLen) throw new Error("decoded length mismatch");
  const crc = stream.slice(pos + encLen, pos + encLen + 4).reduce((c, b) => c * 256 + b, 0);
  if (crc !== crc32(decoded)) throw new Error("CRC mismatch");
  if (kind === 1) new TextDecoder("utf-8", { fatal: true }).decode(decoded);
  return { pal, level, holes, codec, kind, decoded };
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
  for (const [W, H, pal, level, want] of [[25, 25, 0, 2, 17], [29, 29, 2, 2, 107], [177, 177, 1, 3, 2805], [800, 600, 0, 2, 43692], [8000, 6000, 2, 3, 8744318]])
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
  for (const [W, pal, holes, length] of [[25, 0, [], 25], [29, 2, [], 29], [70000, 0, [[30000, 30, 100, 20]], 80]]) {
    const sym = encode({ stream: contentStream({ codec: 0, kind: 1, encoded: url, decoded: url }), W, H: length, pal, level: 0, holes });
    const out = await decodeGrid(sym.grid, sym.W, sym.H);
    check(hex(out.decoded) === hex(url) && hex(out.holes.flat()) === hex(holes.flat()), `round trip ${W}x${length}`);
    n++;
  }
  console.log(`selfTest: ${n} round trips done`);
}

if (typeof process !== "undefined" && import.meta.url === `file://${process.argv[1]}`) await selfTest();
