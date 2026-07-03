"""SNACKPACK basket-vs-basket mean reversion + realistic-execution PnL.

Phase 1 — find equal-weight basket pairs (sum of disjoint subsets) whose spread
mean-reverts. Equal-weight means hedge ratios of 1.0, which is the only thing
tradeable under the 10/leg cap (fractional ratios force you to under-hedge).

Phase 2 — for the top candidates, dump per-day β stability so we know the
relationship isn't day-specific.

Phase 3 — for the cleanest pair, simulate a z-score basket trade with the actual
L1 bid/ask execution cost on each leg and report 3-day PnL ceiling.
"""
import csv
import math
from itertools import combinations
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
DAYS = [2, 3, 4]
SNACKPACK = [
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
    "SNACKPACK_VANILLA",
]
LIMIT = 10


def short(p):
    return p.replace("SNACKPACK_", "")


def load_day(d):
    out = {p: {"t": [], "b1": [], "a1": [], "mid": []} for p in SNACKPACK}
    with (ROOT / f"prices_round_5_day_{d}.csv").open() as f:
        for row in csv.DictReader(f, delimiter=";"):
            if row["product"] in SNACKPACK:
                d_p = out[row["product"]]
                d_p["t"].append(int(row["timestamp"]))
                d_p["b1"].append(int(row["bid_price_1"]) if row["bid_price_1"] else None)
                d_p["a1"].append(int(row["ask_price_1"]) if row["ask_price_1"] else None)
                d_p["mid"].append(float(row["mid_price"]) if row["mid_price"] else None)
    return out


def hurst_var(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if x.size < 200: return float("nan")
    max_lag = max(20, min(x.size // 4, 200))
    lags = np.unique(np.round(np.geomspace(2, max_lag, num=20)).astype(int))
    ll, lv = [], []
    for tau in lags:
        if tau >= x.size: continue
        diff = x[tau:] - x[:-tau]
        v = float(np.var(diff, ddof=1))
        if v > 0:
            ll.append(math.log(tau)); lv.append(math.log(v))
    if len(ll) < 4: return float("nan")
    return float(np.polyfit(ll, lv, 1)[0] / 2.0)


def adf_p(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if x.size < 50: return float("nan")
    try:
        return float(adfuller(x, regression="c", autolag="AIC")[1])
    except Exception:
        return float("nan")


def ar1_hl(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if x.size < 50: return float("nan")
    y, yL = x[1:], x[:-1]
    A = np.column_stack([np.ones_like(yL), yL])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    phi = float(coef[1])
    if phi <= 0 or phi >= 1: return float("nan")
    return -math.log(2) / math.log(phi)


def fmt_p(p):
    return "n/a" if not math.isfinite(p) else ("<1e-3" if p < 1e-3 else f"{p:.4f}")


def fmt_h(h):
    return "n/a" if not math.isfinite(h) else f"{h:.3f}"


def passes(h, p):
    return math.isfinite(h) and math.isfinite(p) and h < 0.45 and p < 0.05


def load_pooled():
    """Returns (pooled_mid_matrix, pooled_bid_matrix, pooled_ask_matrix, day_lengths)."""
    mids, bids, asks = [], [], []
    lens = []
    for d in DAYS:
        data = load_day(d)
        common = sorted(set.intersection(*[set(data[p]["t"]) for p in SNACKPACK]))
        idx_by_p = {p: {t: i for i, t in enumerate(data[p]["t"])} for p in SNACKPACK}
        m = np.array([[data[p]["mid"][idx_by_p[p][t]] for p in SNACKPACK] for t in common])
        b = np.array([[data[p]["b1"][idx_by_p[p][t]] for p in SNACKPACK] for t in common], dtype=float)
        a = np.array([[data[p]["a1"][idx_by_p[p][t]] for p in SNACKPACK] for t in common], dtype=float)
        mids.append(m); bids.append(b); asks.append(a); lens.append(len(common))
    return np.vstack(mids), np.vstack(bids), np.vstack(asks), lens


# ---------- Phase 1 — equal-weight basket-vs-basket scan ----------

def phase1(M):
    print("=" * 110)
    print("(P1) Equal-weight SNACKPACK basket-vs-basket spread = sum(S1) - sum(S2)")
    print("=" * 110)
    print(f"{'pass':<5} {'|S1|':<5} {'|S2|':<5} {'mean':<10} {'std':<8} {'Hurst':<7} {'ADF p':<7} {'HL':<5}  S1 vs S2")
    print("-" * 110)
    rows = []
    for k1 in range(1, 4):
        for S1 in combinations(range(5), k1):
            rest = [i for i in range(5) if i not in S1]
            for k2 in range(k1, len(rest) + 1):
                for S2 in combinations(rest, k2):
                    if k1 == k2 and tuple(sorted(S2)) < tuple(sorted(S1)):
                        continue
                    spread = M[:, list(S1)].sum(axis=1) - M[:, list(S2)].sum(axis=1)
                    mu = float(spread.mean()); sd = float(spread.std())
                    h = hurst_var(spread); p = adf_p(spread); hl = ar1_hl(spread)
                    rows.append({
                        "S1": S1, "S2": S2, "spread": spread, "mu": mu, "sd": sd,
                        "h": h, "p": p, "hl": hl, "pass": passes(h, p),
                    })
    rows.sort(key=lambda r: (not r["pass"], r["h"], r["p"]))
    for r in rows[:25]:
        s1 = "+".join(short(SNACKPACK[i]) for i in r["S1"])
        s2 = "+".join(short(SNACKPACK[i]) for i in r["S2"])
        tag = "PASS" if r["pass"] else "fail"
        hl = f"{r['hl']:.0f}" if math.isfinite(r["hl"]) else "-"
        print(f"{tag:<5} {len(r['S1']):<5} {len(r['S2']):<5} {r['mu']:<10.2f} {r['sd']:<8.2f} {fmt_h(r['h']):<7} {fmt_p(r['p']):<7} {hl:<5}  {s1}  vs  {s2}")
    return rows


# ---------- Phase 2 — per-day β stability for top candidates ----------

def phase2(top, day_lens):
    print()
    print("=" * 110)
    print("(P2) Per-day std of spread for top candidates (constant relationship if std stable)")
    print("=" * 110)
    starts = [0]
    for L in day_lens[:-1]:
        starts.append(starts[-1] + L)
    print(f"  {'rank':<5} {'pass':<5} {'pair':<55} {'std D2':<8} {'std D3':<8} {'std D4':<8} {'std pool':<10}")
    for i, r in enumerate(top[:10]):
        s1 = "+".join(short(SNACKPACK[k]) for k in r["S1"])
        s2 = "+".join(short(SNACKPACK[k]) for k in r["S2"])
        pair = f"{s1}  vs  {s2}"
        sd_pool = r["spread"].std()
        sds = []
        sp = r["spread"]
        for d_idx, L in enumerate(day_lens):
            seg = sp[starts[d_idx]:starts[d_idx] + L]
            sds.append(float(seg.std()))
        tag = "PASS" if r["pass"] else "fail"
        print(f"  {i+1:<5} {tag:<5} {pair:<55} {sds[0]:<8.2f} {sds[1]:<8.2f} {sds[2]:<8.2f} {sd_pool:<10.2f}")


# ---------- Phase 3 — realistic-execution basket trade simulation ----------

def sim_basket_trade(top_row, M, B, A, theta_in_sigma, theta_out_sigma):
    """For one basket pair (S1 vs S2), simulate buy_basket_1 + sell_basket_2
    when spread is below mean by theta_in_sigma; opposite when above."""
    S1, S2 = list(top_row["S1"]), list(top_row["S2"])
    spread = top_row["spread"]
    mu = spread.mean(); sd = spread.std()
    n = len(spread)
    pos = 0  # in basket units
    cash = 0.0
    fills = 0
    in_thr = theta_in_sigma * sd
    out_thr = theta_out_sigma * sd

    for i in range(n):
        sp = spread[i] - mu
        # Cost of buying basket1 (lift S1 asks) - selling basket2 (hit S2 bids)
        cost_long  = A[i, S1].sum() - B[i, S2].sum()
        cost_short = A[i, S2].sum() - B[i, S1].sum()
        # Exit
        if pos > 0 and sp > -out_thr:
            # close 1 long: sell S1 at bids, buy S2 at asks
            cash += B[i, S1].sum() - A[i, S2].sum()
            pos -= 1; fills += 1
        elif pos < 0 and sp < out_thr:
            cash += B[i, S2].sum() - A[i, S1].sum()
            pos += 1; fills += 1
        # Entry
        if sp < -in_thr and pos < LIMIT:
            cash -= cost_long
            pos += 1; fills += 1
        elif sp > in_thr and pos > -LIMIT:
            cash -= cost_short
            pos -= 1; fills += 1

    # Mark to market at end mid
    if pos != 0:
        last_mid_S1 = M[-1, S1].sum()
        last_mid_S2 = M[-1, S2].sum()
        cash += pos * (last_mid_S1 - last_mid_S2)
    return cash, fills


def phase3(top, M, B, A):
    print()
    print("=" * 110)
    print("(P3) Z-score basket trade with L1 bid/ask execution — top mean-reverting pair")
    print("=" * 110)
    survivors = [r for r in top if r["pass"]]
    if not survivors:
        print("No passing candidates to simulate.")
        return
    candidates = survivors[:3]
    for rank, r in enumerate(candidates):
        S1 = "+".join(short(SNACKPACK[i]) for i in r["S1"])
        S2 = "+".join(short(SNACKPACK[i]) for i in r["S2"])
        sd = r["spread"].std()
        print(f"\n#{rank+1}  {S1}  vs  {S2}    spread σ={sd:.2f}")
        print(f"  {'in (σ)':<8} {'out (σ)':<8} {'PnL':<12} {'fills':<7}")
        for in_s, out_s in [(0.5, 0.0), (1.0, 0.0), (1.5, 0.0), (2.0, 0.0), (2.0, 0.5)]:
            pnl, fills = sim_basket_trade(r, M, B, A, in_s, out_s)
            print(f"  {in_s:<8.2f} {out_s:<8.2f} {pnl:<12.0f} {fills:<7}")


# ---------- Per-leg L1 spread + bot volume ----------

def phase0(M, B, A):
    print("=" * 110)
    print("(P0) Per-leg L1 widths and bot trade volume (mid-execution ceiling depends on these)")
    print("=" * 110)
    # L1 widths
    widths = A - B
    print(f"  {'leg':<14} {'med L1':<8} {'mean L1':<10} {'min L1':<8} {'max L1':<8}")
    for j, p in enumerate(SNACKPACK):
        w = widths[:, j]; w = w[np.isfinite(w)]
        print(f"  {short(p):<14} {np.median(w):<8.0f} {w.mean():<10.2f} {w.min():<8.0f} {w.max():<8.0f}")

    # Bot volumes
    print(f"\n  bot trade volumes per leg per day (sum across all 3 days):")
    total_qty = {p: 0 for p in SNACKPACK}
    total_n = {p: 0 for p in SNACKPACK}
    for d in DAYS:
        with (ROOT / f"trades_round_5_day_{d}.csv").open() as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row["symbol"] in SNACKPACK:
                    total_qty[row["symbol"]] += int(row["quantity"])
                    total_n[row["symbol"]] += 1
    print(f"  {'leg':<14} {'n_trades':<10} {'total_qty':<12}")
    for p in SNACKPACK:
        print(f"  {short(p):<14} {total_n[p]:<10} {total_qty[p]:<12}")
    print()


def main():
    M, B, A, lens = load_pooled()
    print(f"loaded {M.shape[0]} pooled rows ({lens[0]} D2 + {lens[1]} D3 + {lens[2]} D4)")
    print()
    phase0(M, B, A)
    rows = phase1(M)
    phase2(rows, lens)
    phase3(rows, M, B, A)


if __name__ == "__main__":
    main()
