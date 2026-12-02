// SPDX-FileCopyrightText: 2026 ddelange
// SPDX-License-Identifier: BSD-3-Clause
// Tessera image reader (SPEC 8, informative): finds the finders, reads header part A beside them, refines an alignment mesh
// outward from the finders, calibrates the palette per mesh cell, then decodes the module grid with tessera.js.
// Self test: node reader.js
const T = await import(`./tessera.js${new URL(import.meta.url).search}`); // the page's cache key, so both share one module

const luma = (r, g, b) => (77 * r + 150 * g + 29 * b) / 256;

// 1 where a pixel is darker than the mean of a window of about a quarter of the shorter side; flat areas are light
function binarize(lum, w, h) {
  const b = Math.max(4, Math.round(Math.min(w, h) / 40));
  const [bw, bh] = [Math.ceil(w / b), Math.ceil(h / b)];
  const [sum, cnt, lo, hi] = [new Float64Array(bw * bh), new Uint32Array(bw * bh), new Uint8Array(bw * bh).fill(255), new Uint8Array(bw * bh)];
  for (let y = 0; y < h; y++)
    for (let x = 0, row = ((y / b) | 0) * bw; x < w; x++) {
      const k = row + ((x / b) | 0);
      const v = lum[y * w + x];
      sum[k] += v;
      cnt[k]++;
      if (v < lo[k]) lo[k] = v;
      if (v > hi[k]) hi[k] = v;
    }
  const thr = new Float32Array(bw * bh);
  for (let by = 0; by < bh; by++)
    for (let bx = 0; bx < bw; bx++) {
      let [s, c, mn, mx] = [0, 0, 255, 0];
      for (let y = Math.max(0, by - 5); y <= Math.min(bh - 1, by + 5); y++)
        for (let x = Math.max(0, bx - 5); x <= Math.min(bw - 1, bx + 5); x++) {
          const k = y * bw + x;
          s += sum[k];
          c += cnt[k];
          mn = Math.min(mn, lo[k]);
          mx = Math.max(mx, hi[k]);
        }
      thr[by * bw + bx] = mx - mn < 24 ? -1 : s / c;
    }
  const bin = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0, row = ((y / b) | 0) * bw; x < w; x++) bin[y * w + x] = lum[y * w + x] < thr[row + ((x / b) | 0)] ? 1 : 0;
  return bin;
}

// 1:1:3:1:1 within half a module per run, as ZXing
function ratioOk(a, b, c, d, e) {
  const m = (a + b + c + d + e) / 7;
  const v = m / 2;
  return m >= 1 && Math.abs(a - m) < v && Math.abs(b - m) < v && Math.abs(c - 3 * m) < 3 * v && Math.abs(d - m) < v && Math.abs(e - m) < v;
}

// From a pixel in a dark finder center, one way along (dx, dy): run lengths [dark center, light ring, dark ring], or null
function walk(at, x0, y0, dx, dy, max) {
  const r = [0, 0, 0];
  for (let k = 0, s = 0; ; k++) {
    if (at(Math.floor(x0 + k * dx), Math.floor(y0 + k * dy)) !== (s !== 1) && ++s === 3) return r;
    if (++r[s] > max) return null;
  }
}

// A finder cross section through (x0, y0) along the unit vector (dx, dy): its center and length, or null
function cross(at, x0, y0, dx, dy, max) {
  [x0, y0] = [Math.floor(x0) + 0.5, Math.floor(y0) + 0.5];
  const [a, b] = [walk(at, x0, y0, -dx, -dy, max), walk(at, x0, y0, dx, dy, max)];
  if (!a || !b || !ratioOk(a[2], a[1], a[0] + b[0] - 1, b[1], b[2])) return null;
  const off = (b[0] - a[0]) / 2;
  return { x: x0 + off * dx, y: y0 + off * dy, total: a[0] + a[1] + a[2] + b[0] + b[1] + b[2] - 1 };
}

// SPEC 8.1: row scan for 1:1:3:1:1, checked across vertically and again horizontally; n counts the rows that found it
function finders(at, w, h) {
  const found = [];
  const lens = new Int32Array(w + 1);
  const starts = new Int32Array(w + 1);
  for (let y = 0; y < h; y++) {
    let n = 0;
    for (let x = 0, prev = -1; x < w; x++) {
      const d = at(x, y) ? 1 : 0;
      if (d !== prev) [starts[n], lens[n++], prev] = [x, 0, d];
      lens[n - 1]++;
    }
    for (let k = at(0, y) ? 0 : 1; k + 4 < n; k += 2) {
      if (!ratioOk(lens[k], lens[k + 1], lens[k + 2], lens[k + 3], lens[k + 4])) continue;
      const total = lens[k] + lens[k + 1] + lens[k + 2] + lens[k + 3] + lens[k + 4];
      const v = cross(at, starts[k + 2] + lens[k + 2] / 2, y, 0, 1, total);
      if (!v || 5 * Math.abs(v.total - total) >= 2 * total) continue;
      const c = cross(at, v.x, v.y, 1, 0, total);
      if (!c || 5 * Math.abs(c.total - total) >= 2 * total) continue;
      const [fx, fy, ms] = [c.x, v.y, (c.total + v.total) / 14];
      const f = found.find((f) => Math.abs(f.x - fx) <= f.ms && Math.abs(f.y - fy) <= f.ms && Math.abs(f.ms - ms) <= f.ms / 2 + 1);
      if (f) [f.x, f.y, f.ms, f.n] = [(f.x * f.n + fx) / (f.n + 1), (f.y * f.n + fy) / (f.n + 1), (f.ms * f.n + ms) / (f.n + 1), f.n + 1];
      else found.push({ x: fx, y: fy, ms, n: 1 });
    }
  }
  return found;
}

// Triples of finders that make a corner, best first: the right angle is the top left, and TR, BL turn clockwise
function triples(found) {
  const strong = found.filter((f) => f.n >= 2);
  const fs = (strong.length >= 3 ? strong : found).sort((a, b) => b.n - a.n).slice(0, 10);
  const out = [];
  for (let i = 0; i < fs.length; i++)
    for (let j = i + 1; j < fs.length; j++)
      for (let k = j + 1; k < fs.length; k++) {
        const best = [[fs[i], fs[j], fs[k]], [fs[j], fs[i], fs[k]], [fs[k], fs[i], fs[j]]]
          .map(([c, p, q]) => {
            const [a, b] = [[p.x - c.x, p.y - c.y], [q.x - c.x, q.y - c.y]];
            const [la, lb] = [Math.hypot(...a), Math.hypot(...b)];
            const cos = (a[0] * b[0] + a[1] * b[1]) / (la * lb);
            const [TR, BL] = a[0] * b[1] - a[1] * b[0] > 0 ? [p, q] : [q, p];
            const sizes = Math.abs(Math.log(p.ms / c.ms)) + Math.abs(Math.log(q.ms / c.ms));
            return { TL: c, TR, BL, score: Math.abs(cos) + sizes, ok: Math.abs(cos) < 0.5 && sizes < 1.4 && Math.min(la, lb) > 12 * c.ms };
          })
          .sort((a, b) => a.score - b.score)[0];
        if (best.ok) out.push(best);
      }
  return out.sort((a, b) => a.score - b.score).slice(0, 20); // a header read is cheap, and strong perspective skews the best looking triple
}

const unit = (a, b) => {
  const d = Math.hypot(b.x - a.x, b.y - a.y);
  return { x: (b.x - a.x) / d, y: (b.y - a.y) / d };
};

// SPEC 8.2: header part A beside the top left and top right finders, at module sizes measured across the finders themselves
function headerNear(at, { TL, TR, BL }) {
  const [ux, uy] = [unit(TL, TR), unit(TL, BL)];
  const along = (F, u) => cross(at, F.x, F.y, u.x, u.y, 7 * F.ms)?.total / 7 || F.ms;
  const ms = { TLx: along(TL, ux), TLy: along(TL, uy), TRx: along(TR, ux), TRy: along(TR, uy), BLx: along(BL, ux), BLy: along(BL, uy) };
  const W0 = Math.hypot(TR.x - TL.x, TR.y - TL.y) / ((ms.TLx + ms.TRx) / 2) + 7;
  const H0 = Math.hypot(BL.x - TL.x, BL.y - TL.y) / ((ms.TLy + ms.BLy) / 2) + 7;
  const sc = T.scramblerBytes(8);
  for (const s of [1, 0.97, 1.03, 0.94, 1.06, 0.91, 1.09, 0.88, 1.12]) {
    // byte i of band A: module (8 + i, b), at (5 + i, b - 3) from the top left finder; band B: (W - 8 + b, 8 + i), at (b - 4, 5 + i) from the top right one
    const band = (F, mx, my, k) => Array.from({ length: 8 }, (_, i) => {
      let v = 0;
      for (let b = 0; b < 8; b++) {
        const [dx, dy] = k ? [(b - 4) * mx, (5 + i) * my] : [(5 + i) * mx, (b - 3) * my];
        v = (v << 1) | at(Math.floor(F.x + s * (dx * ux.x + dy * uy.x)), Math.floor(F.y + s * (dx * ux.y + dy * uy.y)));
      }
      return v ^ sc[i];
    });
    for (const a of T.partA(band(TL, ms.TLx, ms.TLy, 0), band(TR, ms.TRx, ms.TRy, 1)))
      // ponytail: wide symbols, over 4095 modules per side, are skipped; read their sizes from part B when a capture can hold one
      if (!a.wide && Math.abs(a.W - W0) < 0.4 * W0 + 3 && Math.abs(a.H - H0) < 0.4 * H0 + 3) return { ...a, ux, uy, ms };
  }
  return null;
}

// Weighted least squares affine map from module to image coordinates around (u, v), weights falling off past 16 modules
function fit(known, u, v) {
  const m = new Float64Array(6);
  const r = new Float64Array(6);
  for (const k of known) {
    const [du, dv] = [k.u - u, k.v - v];
    const w = 1 / (1 + (du * du + dv * dv) / 256) ** 4; // fast, so far points with their leverage do not set the local scale
    const q = [1, du, dv, du * du, du * dv, dv * dv];
    for (let i = 0; i < 6; i++) m[i] += w * q[i];
    for (let i = 0; i < 3; i++) [r[i], r[i + 3]] = [r[i] + w * k.x * q[i], r[i + 3] + w * k.y * q[i]];
  }
  const [a, b, c, d, e, f] = m; // the symmetric normal matrix [[a b c] [b d e] [c e f]], by Cramer's rule
  const det = a * (d * f - e * e) - b * (b * f - c * e) + c * (b * e - c * d);
  const solve = (p, q, s) => [
    (p * (d * f - e * e) - b * (q * f - s * e) + c * (q * e - s * d)) / det,
    (a * (q * f - s * e) - p * (b * f - c * e) + c * (b * s - c * q)) / det,
    (a * (d * s - q * e) - b * (b * s - q * c) + p * (b * e - c * d)) / det,
  ];
  const [x, xu, xv] = solve(r[0], r[1], r[2]);
  const [y, yu, yv] = solve(r[3], r[4], r[5]);
  return { x, xu, xv, y, yu, yv };
}

// The perspective map of the unit square onto a quadrilateral (0,0) (1,0) (1,1) (0,1), as ZXing's PerspectiveTransform
function squareToQuad(x0, y0, x1, y1, x2, y2, x3, y3) {
  const [dx3, dy3] = [x0 - x1 + x2 - x3, y0 - y1 + y2 - y3];
  if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9) return [x1 - x0, x3 - x0, x0, y1 - y0, y3 - y0, y0, 0, 0];
  const [dx1, dx2, dy1, dy2] = [x1 - x2, x3 - x2, y1 - y2, y3 - y2];
  const den = dx1 * dy2 - dx2 * dy1;
  const [g, h] = [(dx3 * dy2 - dx2 * dy3) / den, (dx1 * dy3 - dx3 * dy1) / den];
  return [x1 - x0 + g * x1, x3 - x0 + h * x3, x0, y1 - y0 + g * y1, y3 - y0 + h * y3, y0, g, h];
}

// SPEC 4.4: the 25 modules of alignment pattern (i, j) as [dx, dy, dark], with its grid index bits
const template = (i, j) =>
  Array.from({ length: 25 }, (_, k) => {
    const [dx, dy] = [(k % 5) - 2, Math.floor(k / 5) - 2];
    const ring = Math.max(Math.abs(dx), Math.abs(dy));
    const corner = ring === 1 && dx && dy;
    return [dx, dy, corner ? (((dy < 0 ? i % 4 : j % 4) >> (dx < 0 ? 1 : 0)) & 1) === 1 : ring !== 1];
  });

// 1D k-means, ascending centers
function centers(vals, k) {
  let [lo, hi] = [Infinity, -Infinity];
  for (const v of vals) [lo, hi] = [Math.min(lo, v), Math.max(hi, v)];
  const c = Array.from({ length: k }, (_, i) => lo + ((hi - lo) * (2 * i + 1)) / (2 * k));
  for (let it = 0; it < 12; it++) {
    const [s, n] = [new Float64Array(k), new Float64Array(k)];
    for (const v of vals) {
      let b = 0;
      for (let q = 1; q < k; q++) if (Math.abs(v - c[q]) < Math.abs(v - c[b])) b = q;
      s[b] += v;
      n[b]++;
    }
    for (let q = 0; q < k; q++) if (n[q]) c[q] = s[q] / n[q];
  }
  return c;
}

// SPEC 8.4 to 8.8 for one finder triple with part A read: mesh, samples, palette per cell, header, data
async function readSymbol(img, lumAt, at, inverted, f, a) {
  const { W, H, pal } = a;
  const { TL, TR, BL } = f;
  const { ux, uy, ms } = a;
  // known points: the finder centers, and 3 modules out across each finder at its own module size, so the fit has the local scale
  const known = [];
  for (const [F, u0, v0, mx, my] of [[TL, 3.5, 3.5, ms.TLx, ms.TLy], [TR, W - 3.5, 3.5, ms.TRx, ms.TRy], [BL, 3.5, H - 3.5, ms.BLx, ms.BLy]])
    for (const [du, dv] of [[0, 0], [-3, 0], [3, 0], [0, -3], [0, 3]])
      known.push({ u: u0 + du, v: v0 + dv, x: F.x + du * mx * ux.x + dv * my * uy.x, y: F.y + du * mx * ux.y + dv * my * uy.y });
  const fixed = known.length;

  // SPEC 8.5: alignment patterns from the finders outward, each searched around the local fit of those found so far
  const G = T.headerLength(false, a.nh) + (pal ? 4 : 0);
  const bandHit = (x, y) => (y - 2 <= 8 && x + 2 >= 8 && x - 2 <= G + 7) || (x + 2 >= W - 9 && y + 2 >= 8 && y - 2 <= G + 7);
  const [xs, ys] = [T.centers(W), T.centers(H)];
  const corner = (x, y) => x === W - 7 && y === H - 7;
  const near = ([x, y]) => Math.min(Math.hypot(x - 3, y - 3), Math.hypot(x - W + 4, y - 3), Math.hypot(x - 3, y - H + 4));
  const patterns = T.layout(W, H, [], pal).patterns.filter(([x, y]) => corner(x, y) || !bandHit(x, y)).sort((p, q) => near(p) - near(q));
  const contrast = Math.abs(lumAt(TL.x, TL.y) - lumAt(TL.x + 2 * ms.TLx * ux.x, TL.y + 2 * ms.TLx * ux.y)); // dark center to light ring
  const found = [];
  for (const [cx, cy, i, j] of patterns) {
    const [u, v] = [cx + 0.5, cy + 0.5];
    const A = fit(known, u, v);
    const tpl = template(i, j);
    const score = (ox, oy) => {
      let [sl, nl, sd, nd, mn, mx] = [0, 0, 0, 0, 255, 0];
      for (const [dx, dy, dark] of tpl) {
        const l = lumAt(A.x + (ox + dx) * A.xu + (oy + dy) * A.xv, A.y + (ox + dx) * A.yu + (oy + dy) * A.yv);
        if (dark !== inverted) (sd += l), nd++;
        else (sl += l), nl++;
        if (l < mn) mn = l;
        if (l > mx) mx = l;
      }
      return mx - mn < contrast / 4 ? 0 : (sl / nl - sd / nd) / (mx - mn);
    };
    let best = [0, 0, -1];
    const R = found.some((k) => Math.hypot(k.u - u, k.v - v) < 48) ? 4 : 6; // wider until a pattern nearby is found
    const look = (ox, oy) => {
      const s = score(ox, oy);
      if (s > best[2]) best = [ox, oy, s];
    };
    for (let oy = -R; oy <= R; oy += 0.5) for (let ox = -R; ox <= R; ox += 0.5) look(ox, oy);
    const [bx, by] = best;
    for (let oy = by - 0.5; oy <= by + 0.5; oy += 0.125) for (let ox = bx - 0.5; ox <= bx + 0.5; ox += 0.125) look(ox, oy);
    if (best[2] < 0.5) continue;
    const [ox, oy] = best;
    known.push({ u, v, x: A.x + ox * A.xu + oy * A.xv, y: A.y + ox * A.yu + oy * A.yv, cx, cy });
    found.push(known.at(-1));
  }

  // The mesh: every grid node found or fitted; a module maps in perspective within its cell of nodes, edge cells extend outward
  const [nW, nH] = [xs.length - 1, ys.length - 1];
  const cellOf = (cs, A) => {
    const idx = new Int32Array(A);
    const t = new Float64Array(A);
    for (let x = 0, i = 0; x < A; x++) {
      while (i < cs.length - 2 && x + 0.5 >= cs[i + 1] + 0.5) i++;
      [idx[x], t[x]] = [i, (x - cs[i]) / (cs[i + 1] - cs[i])];
    }
    return [idx, t];
  };
  const [ci, ti] = cellOf(xs, W);
  const [cj, tj] = cellOf(ys, H);
  const mesh = (pts) => {
    const P = new Float64Array(2 * (nW + 1) * (nH + 1));
    const at = new Map(pts.map((p) => [`${p.cx} ${p.cy}`, p]));
    xs.forEach((x, i) =>
      ys.forEach((y, j) => {
        const p = at.get(`${x} ${y}`) ?? fit([...known.slice(0, fixed), ...pts], x + 0.5, y + 0.5);
        [P[2 * (j * (nW + 1) + i)], P[2 * (j * (nW + 1) + i) + 1]] = [p.x, p.y];
      }),
    );
    const cells = new Map();
    return (x, y) => {
      const [i, j, t, s] = [ci[x], cj[y], ti[x], tj[y]];
      if (!cells.has(j * nW + i)) {
        const k = 2 * (j * (nW + 1) + i);
        const l = k + 2 * (nW + 1);
        cells.set(j * nW + i, squareToQuad(P[k], P[k + 1], P[k + 2], P[k + 3], P[l + 2], P[l + 3], P[l], P[l + 1]));
      }
      const [a, b, c, d, e, f, g, h] = cells.get(j * nW + i);
      const z = g * t + h * s + 1;
      return [(a * t + b * s + c) / z, (d * t + e * s + f) / z];
    };
  };

  // SPEC 8.6: RGB of every module, five points across it when modules are large enough
  const { data, width: w, height: h } = img;
  const m = (ms.TLx + ms.TLy + ms.TRx + ms.BLy) / 4;
  const d = m > 3 ? 0.2 * m : 0;
  const sample = (pos) => {
    const rgb = new Float32Array(3 * W * H);
    const pts = d ? [[0, 0], [-d, -d], [d, -d], [-d, d], [d, d]] : [[0, 0]];
    for (let y = 0; y < H; y++)
      for (let x = 0; x < W; x++) {
        const [px, py] = pos(x, y);
        for (const [ox, oy] of pts) {
          const fx = Math.min(Math.max(px + ox - 0.5, 0), w - 1.001);
          const fy = Math.min(Math.max(py + oy - 0.5, 0), h - 1.001);
          const ix = Math.floor(fx);
          const iy = Math.floor(fy);
          const tx = fx - ix;
          const ty = fy - iy;
          const k = 4 * (iy * w + ix);
          for (let c = 0; c < 3; c++)
            rgb[3 * (y * W + x) + c] += ((1 - ty) * ((1 - tx) * data[k + c] + tx * data[k + 4 + c]) + ty * ((1 - tx) * data[k + 4 * w + c] + tx * data[k + 4 * w + 4 + c])) / pts.length;
        }
      }
    return rgb;
  };

  // SPEC 8.6, 8.7: per mesh cell and channel, k-means levels; a module near a midpoint is erased (255)
  // ponytail: hard decisions and erasures, so LDPC sees confidences 1 and 0; soft values from the distances to the levels would add tolerance
  const classify = (rgb, kind, palCode) => {
    const grid = new Uint8Array(W * H).fill(255);
    const cells = Array.from({ length: nW * nH }, () => []);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (!kind || kind[y * W + x] !== 2) cells[cj[y] * nW + ci[x]].push(y * W + x);
    const lum = (i) => luma(rgb[3 * i], rgb[3 * i + 1], rgb[3 * i + 2]);
    for (const list of cells) {
      if (!list.length) continue;
      if (palCode === 1) {
        const c = centers(list.map(lum), 3); // dark, mid, light
        const gap = (c[2] - c[0]) / 2;
        for (const i of list) {
          const dist = c.map((v) => Math.abs(lum(i) - v));
          const order = [0, 1, 2].sort((p, q) => dist[p] - dist[q]);
          if (gap > contrast / 8 && dist[order[1]] - dist[order[0]] > 0.2 * gap) grid[i] = 2 - order[0];
        }
        continue;
      }
      if (palCode === 2) {
        // SPEC 8.6: the 8 colors start at the swatches and follow the data modules of the cell (k-means in RGB), as cameras
        // mix the channels too much for a threshold per channel; a module about as near to two colors is erased
        const c = Float64Array.from(swatches.flat());
        let [q1, q2, d1, d2] = [0, 0, 0, 0];
        const near = (i) => {
          [d1, d2] = [Infinity, Infinity];
          for (let q = 0; q < 8; q++) {
            const d = (rgb[3 * i] - c[3 * q]) ** 2 + (rgb[3 * i + 1] - c[3 * q + 1]) ** 2 + (rgb[3 * i + 2] - c[3 * q + 2]) ** 2;
            if (d < d1) (q2 = q1), (d2 = d1), (q1 = q), (d1 = d);
            else if (d < d2) (q2 = q), (d2 = d);
          }
        };
        for (let it = 0; it < 6; it++) {
          const acc = new Float64Array(32);
          for (const i of list) {
            near(i);
            for (let k = 0; k < 3; k++) acc[4 * q1 + k] += rgb[3 * i + k];
            acc[4 * q1 + 3]++;
          }
          for (let q = 0; q < 8; q++) if (acc[4 * q + 3] >= 4) for (let k = 0; k < 3; k++) c[3 * q + k] = acc[4 * q + k] / acc[4 * q + 3];
        }
        for (const i of list) {
          near(i);
          const gap = Math.hypot(c[3 * q1] - c[3 * q2], c[3 * q1 + 1] - c[3 * q2 + 1], c[3 * q1 + 2] - c[3 * q2 + 2]);
          grid[i] = Math.sqrt(d2) - Math.sqrt(d1) < 0.2 * gap ? 255 : q1;
        }
        continue;
      }
      const [lo, hi] = centers(list.map(lum), 2);
      for (const i of list) {
        const t = (lum(i) - lo) / (hi - lo);
        grid[i] = !(hi - lo > contrast / 6) || Math.abs(t - 0.5) < 0.12 ? 255 : t < 0.5 !== inverted ? 1 : 0;
      }
    }
    return grid;
  };

  let pos = mesh(found);
  let rgb = sample(pos);
  // SPEC 4.3: swatch k, the 2 x 2 modules at column 8 + N + 2 (k mod 2), row 2 (k / 2) of band A, and transposed in band B
  const N = T.headerLength(false, a.nh);
  const swatches = Array.from({ length: 8 }, (_, k) => {
    const sum = [0, 0, 0];
    for (let d = 0; d < 4; d++) {
      const [u, v] = [2 * (k % 2) + (d & 1), 2 * Math.floor(k / 2) + (d >> 1)];
      for (const i of [v * W + 8 + N + u, (8 + N + u) * W + W - 8 + v]) for (let ch = 0; ch < 3; ch++) sum[ch] += rgb[3 * i + ch] / 8;
    }
    return sum;
  });
  const header = T.readHeader(classify(rgb, null, 0), W, H); // the header is black and white in every palette
  const L = T.layout(W, H, header.holes, header.pal);
  if (header.holes.length) {
    const inHole = ({ cx, cy }) => header.holes.some(([hx, hy, hw, hh]) => cx + 2 >= hx && cx - 2 < hx + hw && cy + 2 >= hy && cy - 2 < hy + hh);
    if (found.some(inHole)) rgb = sample((pos = mesh(found.filter((p) => !inHole(p))))); // artwork in a hole is no alignment pattern
  }
  const out = await T.decodeGrid(classify(rgb, L.kind, header.pal), W, H, 50, header);
  return { ...out, W, H, mirrored: (TR.x - TL.x) * (BL.y - TL.y) - (TR.y - TL.y) * (BL.x - TL.x) < 0, patterns: `${found.length} of ${patterns.length}` };
}

// An image (ImageData or { data: RGBA bytes, width, height }) -> the decodeGrid result with W, H and mirrored. Throws with how far it got.
export async function readImage(img) {
  const { data, width: w, height: h } = img;
  const lum = new Uint8Array(w * h);
  for (let i = 0; i < lum.length; i++) lum[i] = luma(data[4 * i], data[4 * i + 1], data[4 * i + 2]);
  const lumAt = (x, y) => {
    const fx = Math.min(Math.max(x - 0.5, 0), w - 1.001);
    const fy = Math.min(Math.max(y - 0.5, 0), h - 1.001);
    const ix = Math.floor(fx);
    const iy = Math.floor(fy);
    const tx = fx - ix;
    const ty = fy - iy;
    const k = iy * w + ix;
    return (1 - ty) * ((1 - tx) * lum[k] + tx * lum[k + 1]) + ty * ((1 - tx) * lum[k + w] + tx * lum[k + w + 1]);
  };
  const bin = binarize(lum, w, h);
  let [stage, why] = [0, "no Tessera symbol found"];
  for (const inverted of [false, true]) {
    const dark = inverted ? 0 : 1; // SPEC 5.1: inverted P2 symbols are light on dark
    const at = (x, y) => x >= 0 && y >= 0 && x < w && y < h && bin[y * w + x] === dark;
    for (const f of triples(finders(at, w, h))) {
      for (const g of [f, { ...f, TR: f.BL, BL: f.TR }]) { // SPEC 8.3: the swapped corners read a mirror image
        const a = headerNear(at, g);
        if (!a) {
          if (stage < 1) [stage, why] = [1, "found finder patterns, but no header beside them"];
          continue;
        }
        try {
          return await readSymbol(img, lumAt, at, inverted, g, a);
        } catch (e) {
          if (stage < 2) [stage, why] = [2, `found a ${a.W} × ${a.H} symbol, but ${e.message}`];
        }
      }
    }
  }
  throw new Error(why);
}

// A synthetic photo of a symbol: rotated, in perspective, 2x2 supersampled, box blurred, with noise and art in the holes.
export function photo(sym, { px, quiet = 4, angle = 0, tilt = 0, blur = 1, noise = 6, mirror = false, invert = false, colors }) {
  const { W, H, grid, kind, pal } = sym;
  const ink = [[[230, 226, 214], [28, 28, 40]], [[230, 226, 214], [128, 126, 128], [28, 28, 40]]][pal];
  colors = [...(colors ?? ink ?? [0, 1, 2, 3, 4, 5, 6, 7].map((k) => [k & 4 ? 30 : 235, k & 2 ? 35 : 230, k & 1 ? 40 : 215]))];
  if (invert) colors.reverse();
  const [c, s, g] = [Math.cos(angle), Math.sin(angle), tilt / ((W + 2 * quiet) * px)];
  const [sw, sh] = [(W + 2 * quiet) * px, (H + 2 * quiet) * px];
  const [w, h] = [Math.abs(c) * sw + Math.abs(s) * sh, Math.abs(s) * sw + Math.abs(c) * sh].map((v) => Math.ceil(v * (1.15 + 2 * tilt)));
  const img = new Uint8ClampedArray(4 * w * h);
  let seed = 7;
  const rnd = () => ((seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) / 2 ** 32) * 2 - 1;
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++)
      for (let k = 0; k < 4; k++) {
        // image point -> undo the perspective X' = X / (1 + g X) about the center -> undo rotation and scale -> module
        let [X, Y] = [x + 0.25 + 0.5 * (k & 1) - w / 2, y + 0.25 + 0.5 * (k >> 1) - h / 2];
        [X, Y] = [X / (1 - g * X), Y / (1 - g * X)];
        let [u, v] = [(c * X + s * Y) / px, (-s * X + c * Y) / px];
        if (mirror) u = -u;
        [u, v] = [Math.floor(u + W / 2), Math.floor(v + H / 2)];
        let rgb = [120, 118, 110]; // the table
        if (u >= -quiet && v >= -quiet && u < W + quiet && v < H + quiet) rgb = colors[0];
        if (u >= 0 && v >= 0 && u < W && v < H) rgb = kind[v * W + u] === 2 ? (((u >> 1) + (v >> 1)) % 2 ? colors[0] : colors.at(-1)) : colors[grid[v * W + u]];
        for (let ch = 0; ch < 3; ch++) img[4 * (y * w + x) + ch] += rgb[ch] / 4 + 0.25;
      }
  for (let r = 0; r < blur; r++)
    for (const [dx, dy] of [[1, 0], [0, w]]) {
      const src = Uint8ClampedArray.from(img);
      for (let i = 4 * (w + 1); i < 4 * (w * h - w - 1); i++) img[i] = (src[i - 4 * (dx + dy)] + src[i] + src[i + 4 * (dx + dy)]) / 3;
    }
  for (let i = 0; i < w * h; i++) {
    for (let ch = 0; ch < 3; ch++) img[4 * i + ch] += noise * rnd();
    img[4 * i + 3] = 255;
  }
  return { data: img, width: w, height: h };
}

// The writer's image: exact palette colors, an integer number of pixels per module, white quiet zone and holes
export function rendered({ W, H, grid, kind, pal }, px, quiet) {
  const colors = [["#ffffff", "#000000"], ["#ffffff", "#808080", "#000000"], ["#ffffff", "#ffff00", "#ff00ff", "#ff0000", "#00ffff", "#00ff00", "#0000ff", "#000000"]][pal];
  const rgb = colors.map((c) => c.slice(1).match(/../g).map((v) => parseInt(v, 16)));
  const [w, h] = [(W + 2 * quiet) * px, (H + 2 * quiet) * px];
  const data = new Uint8ClampedArray(4 * w * h).fill(255);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const [u, v] = [Math.floor(x / px) - quiet, Math.floor(y / px) - quiet];
      if (u >= 0 && v >= 0 && u < W && v < H && kind[v * W + u] !== 2) data.set(rgb[grid[v * W + u]], 4 * (y * w + x));
    }
  return { data, width: w, height: h };
}

export async function selfTest() {
  const letters = T.scramblerBytes(1 << 20);
  const symbol = (W, H, pal, level, holes = []) => {
    const K = T.dataCapacity(T.layout(W, H, holes, pal).M, pal, level);
    const text = Uint8Array.from({ length: T.payloadCapacity(K) - 1 }, (_, i) => 32 + (letters[i] % 95));
    return { ...T.encode({ stream: T.contentStream({ codec: 0, kind: 1, encoded: text, decoded: text }), W, H, pal, level, holes }), text };
  };
  for (const [name, sym, view] of [
    ["P2 E25, Reed-Solomon, 25 × 25", symbol(25, 25, 0, 2), { px: 9, angle: 0.3, tilt: 0.15 }],
    ["P2 E25, LDPC, a hole", symbol(96, 72, 0, 2, [[38, 28, 20, 16]]), { px: 5.5, angle: -0.15, tilt: 0.2 }],
    ["P8 E25", symbol(64, 48, 2, 2), { px: 7, angle: 0.5 }],
    ["P3 E25", symbol(80, 60, 1, 2), { px: 6, angle: 0.1, tilt: 0.1 }],
    // a phone screen through a laptop webcam: the mean RGB of each P8 color in a real capture, with the channels mixed
    ["P8 E25 in a webcam's colors", symbol(49, 37, 2, 2, [[17, 9, 15, 18]]), { px: 9, angle: -0.35, tilt: 0.15, colors: [[215, 203, 236], [214, 201, 157], [169, 79, 191], [183, 85, 81], [129, 173, 222], [134, 180, 130], [41, 25, 202], [55, 45, 58]] }],
    ["P2 E12 mirrored", symbol(60, 45, 0, 1), { px: 5, mirror: true }],
    ["P2 E25 inverted", symbol(40, 40, 0, 2), { px: 6, invert: true }],
    ["P8 E6 as the writer renders it, 1 px per module", symbol(120, 90, 2, 0), { px: 1, quiet: 1, exact: true }],
    ["P2 E25 with a hole as the writer renders it, 3 px per module", symbol(70, 50, 0, 2, [[30, 20, 12, 10]]), { px: 3, quiet: 1, exact: true }],
    ["P2 E25 400 × 300 at 3.2 px per module", symbol(400, 300, 0, 2), { px: 3.2, angle: 0.05, tilt: 0.1 }],
  ]) {
    const img = view.exact ? rendered(sym, view.px, view.quiet) : photo(sym, view);
    const t0 = performance.now();
    const out = await readImage(img);
    const ok = out.decoded.length === sym.text.length && out.decoded.every((v, i) => v === sym.text[i]);
    if (!ok || out.mirrored !== !!view.mirror) throw new Error(`selfTest failed: ${name}`);
    console.log(`${name}: ${img.width} × ${img.height} px read in ${Math.round(performance.now() - t0)} ms, ${out.patterns} alignment patterns found`);
  }
}

if (typeof process !== "undefined" && import.meta.url === `file://${process.argv[1]}`) await selfTest();
