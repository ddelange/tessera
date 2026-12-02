// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// Generate vectors/vectors.json from the JS encoder. Usage: node vectors/generate.mjs
import { writeFileSync } from "node:fs";
import * as T from "../tessera.js";

const te = new TextEncoder();
const hex = (b) => Buffer.from(b).toString("hex");
const typed = (type, bytes) => Uint8Array.from([type.length, ...te.encode(type), ...bytes]);
const binary = Uint8Array.from({ length: 300 }, (_, i) => (i * 37 + 11) & 0xff);
const prose = te.encode("Tessera carries bytes from print, screens and projections to cameras. ".repeat(12));

const pdf = te.encode("%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n");

// name, W, H, palette code, level code, holes, codec, kind, decoded payload, file name of a named payload
const clean = [
  ["p2-min-none", 25, 25, 0, 0, [], 0, 1, te.encode("https://ex.am/p/8f3k")],
  ["p8-min-brotli", 29, 29, 2, 2, [], 2, 1, te.encode("Tessera is an open 2D matrix symbology with no size limit.")],
  ["p3-deflate", 64, 48, 1, 1, [], 1, 1, prose],
  ["p3-ldpc-deflate", 96, 64, 1, 1, [], 1, 1, prose],
  ["p2-hole-typed", 96, 72, 0, 2, [[38, 28, 20, 16]], 0, 2, typed("application/octet-stream", binary)],
  ["p2-e6-ldpc", 96, 72, 0, 0, [], 2, 1, prose],
  ["p8-two-holes-brotli", 120, 90, 2, 3, [[30, 40, 16, 12], [70, 40, 20, 12]], 2, 1, prose],
  ["p2-wide-hole", 4100, 73, 0, 1, [[2006, 30, 34, 20]], 0, 0, binary],
  ["p2-hole-grid", 512, 64, 0, 0, [[249, 24, 30, 24]], 0, 0, binary], // hole grid of 3 x 1 modules, at the side where it steps up
  ["p8-named-typed", 41, 41, 2, 2, [], 2, 2, T.payload({ kind: 2, name: "résumé.pdf", type: "application/pdf", body: pdf }), "résumé.pdf"],
  ["p2-named-text", 41, 41, 0, 1, [], 0, 1, T.payload({ kind: 1, name: "notes.txt", body: te.encode("a named text payload") }), "notes.txt"],
];

const vectors = [];
const symbols = {};
for (const [name, W, H, pal, level, holes, codec, kind, decoded, filename = null] of clean) {
  const stream = T.contentStream({ codec, kind, named: !!filename, encoded: await T.compress(decoded, codec), decoded });
  const sym = T.encode({ stream, W, H, pal, level, holes });
  const out = await T.decodeGrid(sym.grid, W, H);
  if (hex(out.decoded) !== hex(decoded) || out.name !== filename) throw new Error(`${name} does not round trip`);
  symbols[name] = sym;
  vectors.push({ name, damage: null, W, H, pal, level, holes, codec, kind, filename, stream: hex(stream), decoded: hex(decoded), grid: sym.grid });
}

// Damaged copies stay decodable: Reed-Solomon damage within the bounds of SPEC 7.2,
// LDPC damage checked by decoding it here within 10 iterations; tessera.js selfTest decodes every vector.
const variant = async (base, damage, change) => {
  const v = vectors.find((x) => x.name === base);
  const grid = Uint8Array.from(v.grid);
  const dims = change(grid, symbols[base]) ?? [v.W, v.H];
  const name = `${base}-${damage.split(":")[0]}`;
  if (symbols[base].ldpc && dims[0] === v.W && !damage.startsWith("band-a")) {
    const out = await T.decodeGrid(grid, v.W, v.H, 10); // SPEC 11: within 10 iterations
    if (hex(out.decoded) !== v.decoded) throw new Error(`${name} does not decode`);
  }
  vectors.push({ ...v, name, damage, stream: null, W: dims[0], H: dims[1], grid });
};
const dataModules = (sym) => [...sym.kind.keys()].filter((i) => sym.kind[i] === 0);
const orders = new Map();

await variant("p2-hole-typed", "flips: 1.5% of the data modules inverted (LDPC)", (grid, sym) => {
  const data = dataModules(sym);
  const count = Math.floor(data.length * 0.015);
  for (let k = 0; k < count; k++) grid[data[Math.floor(((k + 0.5) * data.length) / count)]] ^= 1;
});
await variant("p2-e6-ldpc", "flips: 0.2% of the data modules inverted (LDPC)", (grid, sym) => {
  const data = dataModules(sym);
  const count = Math.floor(data.length * 0.002);
  for (let k = 0; k < count; k++) grid[data[Math.floor(((k + 0.5) * data.length) / count)]] ^= 1;
});
await variant("p8-two-holes-brotli", "flips: 1% of the data modules with one color channel inverted (LDPC)", (grid, sym) => {
  const data = dataModules(sym);
  const count = Math.floor(data.length * 0.01);
  for (let k = 0; k < count; k++) grid[data[Math.floor(((k + 0.5) * data.length) / count)]] ^= 1 << (k % 3);
});
await variant("p3-ldpc-deflate", "mixed: 1.5% of the data module pairs set to the invalid pair (1,1), 0.5% of the data modules shifted one level (LDPC)", (grid, sym) => {
  const order = orderOf(sym);
  const pairs = Math.floor(order.length / 2);
  const erasures = Math.floor(pairs * 0.015);
  for (let k = 0; k < erasures; k++) {
    const q = 2 * Math.floor(((k + 0.5) * pairs) / erasures);
    grid[order[q]] = grid[order[q + 1]] = 1;
  }
  const errors = Math.floor(order.length * 0.005);
  for (let k = 0; k < errors; k++) {
    const i = order[Math.floor(((k + 0.25) * order.length) / errors)];
    grid[i] = grid[i] === 2 ? 1 : grid[i] + 1;
  }
});
await variant("p3-deflate", "erasures: 15 data module pairs set to the invalid level pair (1,1), within the Reed-Solomon bound", (grid, sym) => {
  const order = orderOf(sym);
  const erased = [];
  for (let k = 0; k < 15; k++) {
    const q = 2 * Math.floor(((k + 0.5) * order.length) / 30);
    grid[order[q]] = grid[order[q + 1]] = 1;
    erased.push((3 * q) / 2 >> 3, ((3 * q) / 2 + 2) >> 3); // the pair's 3 bits span one or two bytes
  }
  checkBlocks(sym, erased, (p) => p);
});
await variant("p2-hole-typed", "band-a: header band A erased to light, band B intact", (grid, sym) => {
  for (let i = 0; i < sym.N; i++) for (let r = 0; r < 8; r++) grid[r * sym.W + 8 + i] = 0;
});
await variant("p8-two-holes-brotli", "hole-junk: hole modules filled with arbitrary symbols", (grid, sym) => {
  sym.kind.forEach((k, i) => k === 2 && (grid[i] = (i * 7 + 3) % 8));
});
await variant("p8-two-holes-brotli", "mirrored: a mirror image read in the normal finder orientation, which is the transposed grid", (grid, sym) => {
  const t = Uint8Array.from({ length: sym.W * sym.H }, (_, i) => grid[(i % sym.H) * sym.W + Math.floor(i / sym.H)]);
  grid.set(t);
  return [sym.H, sym.W];
});

// Placed byte r belongs to block r mod B in full rounds of SPEC 7.4, else to block r - B * min(n).
function checkBlocks(sym, bytes, limit) {
  const bl = T.blocks(sym.C, sym.level);
  const lo = Math.min(...bl.map(([n]) => n));
  const hits = new Map();
  for (const r of new Set(bytes)) {
    const b = r < bl.length * lo ? r % bl.length : r - bl.length * lo;
    hits.set(b, (hits.get(b) ?? 0) + 1);
  }
  for (const [b, h] of hits) if (h > limit(bl[b][1])) throw new Error(`block ${b} gets ${h} damaged bytes, over the bound`);
}

function orderOf(sym) {
  if (!orders.has(sym)) orders.set(sym, dataModules(sym).sort((a, b) => cellKey(a, sym.W) - cellKey(b, sym.W))); // SPEC 4.6 order
  return orders.get(sym);
}

function cellKey(i, W) {
  const [x, y] = [i % W, Math.floor(i / W)];
  return ((Math.floor(y / 2) * Math.ceil(W / 4) + Math.floor(x / 4)) * 2 + (y % 2)) * 4 + (x % 4);
}

const rows = (v) => Array.from({ length: v.H }, (_, y) => Array.from(v.grid.subarray(y * v.W, (y + 1) * v.W)).join(""));
writeFileSync(new URL("vectors.json", import.meta.url), JSON.stringify(vectors.map((v) => ({ ...v, grid: rows(v) })), null, 1) + "\n");
console.log(`${vectors.length} vectors written`);
