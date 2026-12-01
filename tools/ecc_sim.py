#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Reed-Solomon (SPEC 7.2 to 7.6) against a QC LDPC code with soft min-sum decoding, on P2 symbols (SPEC open question 1).

Usage: ecc_sim.py [--trials N] [--workers N] [W H]...      default sizes 1000 800 and 128 128, about 5 min on 16 cores

Channel: each data module reads its level (+1 or -1) plus Gaussian noise sigma.
The sign is the bit, |y| the confidence; results are given as the raw module error rate Q(1/sigma).
Blobs: on top, DISCS random discs covering a share of the area; inside, modules read as random bits with zero confidence.
Metric: the highest module error rate at which the whole symbol decodes in at least 99% of trials.

RS hard     2e <= p per block, blob bytes count as errors. Exact over the noise: per block cost distributions.
RS erasures bytes whose least confident bit has |y| < tau, and blob bytes, are erasures; 2e + s <= p; best tau per sigma.
            Blob placements: RS_TRIALS random ones per share, averaged.
LDPC        regular (3, nb) QC code, 3 x nb circulants, no 4-cycles, codewords of at most NMAX bits filling the symbol,
            bit level block cyclic interleaving (SPEC 7.4 on bits), layered normalized min-sum, ITERS iterations, syndrome stop.
            Monte Carlo symbol trials with the all zero codeword (symmetric channel and decoder), N per sigma step:
            a step passes when at most N/100 symbols fail. Coarse search with one wave of trials, then N per step.
LDPC blind  as LDPC, but blob modules read as random bits at full confidence: the reader does not flag them.
Limits      channel capacity with the blob share erased: soft (BIAWGN) and hard (BSC), infinite length.
"""

import argparse
import math
import os
from functools import lru_cache
from multiprocessing import Pool

import numpy as np

import burst_sim  # module_order, cyclic; tools/ is on sys.path as the script directory
import capacity

LEVELS = ("E6", "E12", "E25", "E50")
SHARES = (0.0, 0.02, 0.05)
DISCS = 3
RS_TRIALS = 1000
TAUS = np.r_[1e-9, np.geomspace(0.005, 1, 31)]  # erasure thresholds on |y|; 1e-9 erases only blob bytes
NMAX = 8192
ITERS = 50
ALPHA = 0.8  # min-sum normalization; 0.8 to 0.85 was best at every level on a 0.75..0.95 grid
SIGMA_MIN = 0.2345  # module error rate 1e-5: below it a contestant counts as failing


def q(x):
    """Upper tail of the standard normal."""
    return 0.5 * math.erfc(x / math.sqrt(2))


def pm(sigma):
    return q(1 / sigma)


def bisect(ok, lo, hi, steps):
    """Highest x in [lo, hi] with ok(x), on a log scale; ok is monotone, ok(lo) assumed."""
    for _ in range(steps):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


@lru_cache(None)
def geometry(W, H):
    """Data module index per (y, x), -1 elsewhere, and the data module count T."""
    xs, ys = burst_sim.module_order(W, H, "P2")
    grid = np.full((H, W), -1, np.int64)
    grid[ys, xs] = np.arange(len(xs))
    return grid, len(xs)


def blob(W, H, share, rng):
    """Data module indices inside DISCS random discs of total area share * W * H (overlaps not corrected)."""
    grid, _ = geometry(W, H)
    r = math.sqrt(share * W * H / (DISCS * math.pi))
    hits = [np.zeros(0, np.int64)]
    for cx, cy in zip(rng.uniform(r, W - r, DISCS), rng.uniform(r, H - r, DISCS)) if share else ():
        x0, x1, y0, y1 = max(0, int(cx - r)), min(W, int(cx + r) + 2), max(0, int(cy - r)), min(H, int(cy + r) + 2)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        sub = grid[y0:y1, x0:x1]
        hits.append(sub[((xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2 <= r * r) & (sub >= 0)])
    return np.unique(np.concatenate(hits))


# Reed-Solomon


def rs_cdf(sigma, taus, pmax):
    """F[t, n, c]: probability that n noise only bytes cost at most c parity bytes (erasure 1, error 2) at threshold taus[t]."""
    wrong = np.array([q((1 + t) / sigma) for t in taus])  # bit read wrong with |y| >= tau
    unsure = np.array([q((1 - t) / sigma) for t in taus]) - wrong  # |y| < tau
    ps = 1 - (1 - unsure) ** 8  # byte erased: its least confident bit is unsure
    pc = (1 - unsure - wrong) ** 8
    pe = 1 - ps - pc
    D = np.zeros((len(taus), pmax + 3))
    D[:, 2] = 1  # cost distribution of 0 bytes, two zero columns in front for the shifts
    F = np.ones((len(taus), 256, pmax + 1))
    for n in range(1, 256):
        D[:, 2:] = pc[:, None] * D[:, 2:] + ps[:, None] * D[:, 1:-1] + pe[:, None] * D[:, :-2]
        F[:, n] = D[:, 2:].cumsum(1)
    return F


def rs_blobs(W, H, share, rng):
    """RS block lengths, and per blob trial and block: bytes touched by a blob, and those of them that read wrong."""
    _, T = geometry(W, H)
    C = T // 8
    n = np.array([b for b, _ in capacity.blocks(C, "E25")])  # the block lengths do not depend on the level
    block = burst_sim.cyclic(n)
    trials = RS_TRIALS if share else 1
    s, e = np.zeros((2, trials, len(n)), np.int64)
    for i in range(trials):
        k = np.bincount(blob(W, H, share, rng) // 8, minlength=C + 1)[:C]  # blob modules per byte; past 8C is padding
        s[i] = np.bincount(block[k > 0], minlength=len(n))
        # ponytail: a blob byte reads right with probability 2^-k, ignoring the noise on its other 8 - k bits
        e[i] = np.bincount(block[(k > 0) & (rng.random(C) >= 0.5**k)], minlength=len(n))
    return n, s, e


def rs_threshold(n, s, e, level, erasures):
    """Highest sigma at which the symbol decodes with probability >= 0.99, and the best tau there."""
    p = capacity.parity(n, level)
    trials = len(s)
    budget = p - (s if erasures else 2 * e)
    clean = n - s
    w = p.max() + 2
    key = clean * w + np.maximum(budget, -1) + 1
    u, inv = np.unique(key, return_inverse=True)
    counts = np.bincount((np.arange(trials)[:, None] * len(u) + inv.reshape(trials, -1)).ravel(), minlength=trials * len(u))
    counts = counts.reshape(trials, len(u)).astype(float)
    cu, bu = u // w, u % w - 1
    taus = TAUS if erasures else np.zeros(1)

    def success(sigma):
        F = rs_cdf(sigma, taus, p.max())[:, cu, np.maximum(bu, 0)] * (bu >= 0)
        ok = np.exp(counts @ np.log(np.maximum(F, 1e-300)).T).mean(0)  # mean over blob trials of the product over blocks
        return ok.max(), taus[ok.argmax()]

    sigma = bisect(lambda s_: success(s_)[0] >= 0.99, SIGMA_MIN, 1.5, 30)
    return sigma, success(sigma)[1]


# LDPC


@lru_cache(None)
def ldpc(W, H, level):
    """Codewords per symbol, and per row block the codeword bit index of each (column block, check) of a 3 x nb QC code."""
    _, T = geometry(W, H)
    nb = 48 >> LEVELS.index(level)  # parity 3 / nb = 2^level / 16
    count = -(-T // NMAX)
    Z = T // (nb * count)
    rng = np.random.default_rng([nb, Z])  # reproducible table for each (nb, Z)
    s = np.zeros((3, nb), np.int64)  # row block 0 keeps shift 0, which loses no generality
    used = [set(), set(), set()]  # shift differences of row block pairs (0,1), (0,2), (1,2): repeats make 4-cycles
    for j in range(nb):
        for _ in range(10000):
            a, b = rng.integers(0, Z, 2)
            d = (a, b, (a - b) % Z)
            if all(x not in u for x, u in zip(d, used)):
                break
        else:
            raise RuntimeError(f"no 4-cycle free shifts for nb={nb} Z={Z}")
        s[1:, j] = a, b
        for x, u in zip(d, used):
            u.add(x)
    # ponytail: girth 6 only, a 6 and 8 cycle search in the lifting lowers the error floor if it shows up
    return count, [np.arange(nb)[:, None] * Z + (np.arange(Z)[None, :] + s[r][:, None]) % Z for r in range(3)]


def decode(y, layers, alpha, iters=ITERS):
    """Layered normalized min-sum on channel values y (bits x codewords, any LLR scale); True where the all zero codeword came out."""
    L = y.astype(np.float32)  # codewords innermost, so each gather moves whole rows
    M = [np.zeros(idx.shape + (L.shape[1],), np.float32) for idx in layers]
    alive = np.arange(L.shape[1])
    ok = np.zeros(L.shape[1], bool)
    for _ in range(iters):
        for r, idx in enumerate(layers):
            X = L[idx]  # (nb, Z, codewords): each check of the row block sees one bit per column block
            X -= M[r]
            A = np.abs(X)
            m1 = A.min(0)
            eq = A == m1
            m2 = np.where(eq.sum(0) > 1, m1, np.where(eq, np.inf, A).min(0))  # a tie keeps m1, as erased bits at 0 do
            mag = np.where(eq, m2, m1)
            mag *= alpha
            neg = X < 0
            np.negative(mag, out=mag, where=neg ^ np.logical_xor.reduce(neg, 0))
            M[r] = mag
            X += mag
            L[idx] = X
        hard = L < 0
        bad = np.zeros(L.shape[1], bool)
        for idx in layers:
            bad |= np.logical_xor.reduce(hard[idx], 0).any(0)
        if not bad.all():
            ok[alive[~bad]] = ~hard[:, ~bad].any(0)  # a wrong codeword with a zero syndrome counts as a failure
            alive, L, M = alive[bad], L[:, bad], [m[..., bad] for m in M]
        if not len(alive):
            break
    return ok


def ldpc_task(args):
    """Number of failed symbols among `trials` symbol trials; blind blobs read as random bits at full confidence."""
    W, H, level, share, blind, sigma, seed, trials = args
    count, layers = ldpc(W, H, level)
    n = layers[0].size
    rng = np.random.default_rng(seed)
    y = 1 + sigma * rng.standard_normal((n, trials, count), np.float32)  # all zero codeword sent as +1
    for t in range(trials):
        m = blob(W, H, share, rng)
        m = m[m < count * n]
        # bit j of codeword i is data module j * count + i
        y[m // count, t, m % count] = rng.choice(np.float32([-1, 1]), len(m)) if blind else 0
    ok = decode(y.reshape(n, -1), layers, ALPHA)
    return int((~ok.reshape(trials, count).all(1)).sum())


def plan(W, H, trials, workers):
    """Symbol trials per task, waves of `workers` tasks, and the trials that run per sigma step."""
    count, layers = ldpc(W, H, "E25")
    per = max(1, 400_000 // (count * layers[0].size))
    waves = -(-trials // (per * workers))
    return per, waves, per * waves * workers


def ldpc_threshold(pool, workers, W, H, level, share, blind, trials, hi):
    per, waves, total = plan(W, H, trials, workers)

    def passes(sigma, waves=waves, allowed=total // 100):
        fails = 0
        for wave in range(waves):
            seeds = [[W, H, LEVELS.index(level), round(share * 1000), blind, round(sigma * 1e9), wave, i] for i in range(workers)]
            fails += sum(pool.map(ldpc_task, [(W, H, level, share, blind, sigma, sd, per) for sd in seeds]))
            if fails > allowed:
                return False
        return True

    # coarse search with one wave of trials, then the full trial count within -5% .. +1% of the coarse result
    sigma = bisect(lambda s: passes(s, 1, 0 if waves > 1 else total // 100), SIGMA_MIN, hi, 9 if waves == 1 else 7)
    if waves == 1 or sigma <= SIGMA_MIN:
        return sigma
    lo = sigma * 0.95
    fine = bisect(passes, lo, sigma * 1.01, 5)
    return fine if fine > lo or passes(lo) else bisect(passes, SIGMA_MIN, lo, 9)


# Limits


def biawgn(sigma):
    """Capacity of the +-1 input Gaussian channel, bits per module."""
    x, w = np.polynomial.hermite_e.hermegauss(80)
    y = 1 + sigma * x
    return 1 - (w * np.logaddexp(0, -2 * y / sigma**2)).sum() / math.sqrt(2 * math.pi) / math.log(2)


def h2(p):
    return -p * math.log2(p) - (1 - p) * math.log2(1 - p)


def limits(rate, share):
    """Highest sigma for soft and hard decisions at which capacity (1 - share) * C still reaches the rate."""
    soft = bisect(lambda s: (1 - share) * biawgn(s) >= rate, 0.05, 3, 40)
    hard = bisect(lambda s: (1 - share) * (1 - h2(pm(s))) >= rate, 0.05, 3, 40)
    return soft, hard


def cell(sigma):
    return "fails".rjust(15) if sigma <= SIGMA_MIN * 1.001 else f"{pm(sigma):7.3%} ({sigma:.3f})"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dims", nargs="*", type=int)
    ap.add_argument("--trials", type=int, default=200, help="LDPC symbol trials per sigma step (default 200)")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    a = ap.parse_args()
    sizes = list(zip(a.dims[::2], a.dims[1::2])) or [(1000, 800), (128, 128)]
    print(f"P2, {DISCS} blob discs. RS: exact over the noise, {RS_TRIALS} blob placements per share. "
          f"LDPC: {ITERS} layered iterations. Cells: module error rate (sigma) at 99% symbol success.")
    with Pool(a.workers) as pool:
        for W, H in sizes:
            _, T = geometry(W, H)
            C = T // 8
            nrs = [b for b, _ in capacity.blocks(C, "E25")]
            count, layers = ldpc(W, H, "E25")
            print(f"\n{W}x{H}: {T} data modules, RS {len(nrs)} blocks of {min(nrs)}..{max(nrs)} bytes, "
                  f"LDPC {count} codewords of {layers[0].size} bits ({T - count * layers[0].size} modules unused)")
            total = plan(W, H, a.trials, a.workers)[2]
            print(f"LDPC: {total} symbol trials per sigma step, pass at <= {total // 100} failed symbols")
            print("blob  level |        RS hard | RS erasures, tau       |     LDPC blind |           LDPC | LDPC/RSe |     soft limit |     hard limit")
            tol = {}
            for share in SHARES:
                n, s, e = rs_blobs(W, H, share, np.random.default_rng([W, H, round(share * 1000)]))
                for level in LEVELS:
                    frac = 2 ** LEVELS.index(level) / 16
                    soft, hard = limits(1 - frac, share)
                    rh, _ = rs_threshold(n, s, e, level, False)
                    re, tau = rs_threshold(n, s, e, level, True)
                    ld = ldpc_threshold(pool, a.workers, W, H, level, share, False, a.trials, soft)
                    lb = ldpc_threshold(pool, a.workers, W, H, level, share, True, a.trials, soft) if share else ld
                    tol[share, level] = pm(re), pm(ld)
                    alive = re > SIGMA_MIN * 1.001
                    gain = f"{pm(ld) / pm(re):7.2f}x" if alive else "      - "
                    tau = f"{tau:5.3f}" if alive else "    -"
                    print(f"{share:4.0%}  {level:5s} | {cell(rh)} | {cell(re)} {tau} | {cell(lb)} | {cell(ld)} | {gain} | {cell(soft)} | {cell(hard)}", flush=True)
            print("LDPC parity for the tolerance of RS with erasures (log-log interpolation between the LDPC levels that decode):")
            for share in SHARES:
                ok = [i for i, lvl in enumerate(LEVELS) if tol[share, lvl][1] > pm(SIGMA_MIN) * 1.01]
                lp = np.log([tol[share, LEVELS[i]][1] for i in ok])
                fr = [2**i / 16 for i in ok]
                out = []
                for i, level in enumerate(LEVELS):
                    t = math.log(tol[share, level][0])
                    f = ("-" if t <= math.log(pm(SIGMA_MIN) * 1.01) else f"<{fr[0]:.2%}" if t < lp[0] else f">{fr[-1]:.0%}" if t > lp[-1]
                         else f"{math.exp(np.interp(t, lp, np.log(fr))):.1%}")
                    out.append(f"{level} {2**i / 16:.2%} -> {f}")
                print(f"  blob {share:3.0%}: " + ", ".join(out))


def selftest():
    assert abs(biawgn(0.979) - 0.5) < 0.01  # rate 1/2 Shannon limit at Eb/N0 = 0.19 dB
    # RS hard, no blobs: the iid byte error rate at 99% symbol success matches the binomial tail in capacity.py
    n = np.array([b for b, _ in capacity.blocks(1937, "E25")])
    s = e = np.zeros((1, len(n)), np.int64)
    sigma, _ = rs_threshold(n, s, e, "E25", False)
    assert abs((1 - (1 - pm(sigma)) ** 8) / capacity.iid_tolerance(1937, "E25") - 1) < 0.01
    # LDPC at E50: noiseless with a third of the bits erased decodes, noise beyond the soft limit does not
    _, layers = ldpc(128, 128, "E50")
    y = np.ones((layers[0].size, 4), np.float32)
    y[np.random.default_rng(0).random(y.shape) < 1 / 3] = 0
    assert decode(y, layers, ALPHA).all()
    assert not decode(1 + 1.1 * np.random.default_rng(0).standard_normal(y.shape), layers, ALPHA).any()


if __name__ == "__main__":
    selftest()
    main()
