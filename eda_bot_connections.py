"""
Stage 6: are bots driven by a shared underlying process?

Tests:
  T1. Aggregate trade rate over time — is total flow stationary or bursty?
      Fano factor (variance/mean of trade count per window).
      Fano ≈ 1 → Poisson; >1 → super-Poisson clustered; <1 → regular.

  T2. Cross-product event-density correlation — when HG trades cluster,
      does VEF also cluster? Pearson r between trade-count series.

  T3. Cross-bot conditional rate — for each bot pair (A, B):
      P(B trades within K ticks of A trade) vs baseline P(B trades in any K-tick window).
      Excess ratio > 1 = excess co-firing beyond chance.

  T4. Hawkes-like self-excitation — for each bot, probability that bot trades
      again in next K ticks given just traded, vs baseline.

  T5. Aggregate rate vs realized vol — does trade activity correlate with
      mid-price volatility? (price-conditional firing test)
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_genmodel"
OUT.mkdir(exist_ok=True)
DAYS = [1, 2, 3]
DAY_LEN = 1_000_000
TICK = 100

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
trades["t"] = trades["day"].sub(1).mul(DAY_LEN) + trades["timestamp"]
prices["t"] = prices["day"].sub(1).mul(DAY_LEN) + prices["timestamp"]


# ── T1: Fano factor of aggregate trade rate ───────────────────────────────
print("="*80)
print("T1: AGGREGATE TRADE RATE STATIONARITY (Fano factor)")
print("="*80)

# Bin trades into windows; count events per window; compare variance to mean
for window_size in [1_000, 5_000, 10_000, 50_000, 100_000]:
    # Build window grid across all 3 days
    bins = np.arange(0, 3 * DAY_LEN + window_size, window_size)
    counts = np.histogram(trades["t"].values, bins=bins)[0]
    fano = counts.var() / counts.mean() if counts.mean() > 0 else 0
    # Also count UNIQUE TIMESTAMPS (since paired bots fire at same ts)
    unique_ts_per_bin = []
    for i in range(len(bins) - 1):
        in_bin = trades[(trades["t"] >= bins[i]) & (trades["t"] < bins[i+1])]
        unique_ts_per_bin.append(in_bin["t"].nunique())
    unique_ts_per_bin = np.array(unique_ts_per_bin)
    fano_unique = unique_ts_per_bin.var() / unique_ts_per_bin.mean() if unique_ts_per_bin.mean() > 0 else 0
    print(f"window={window_size:>6} ts | n_bins={len(counts)} | "
          f"trades: mean={counts.mean():.1f} var={counts.var():.1f} fano={fano:.2f} | "
          f"unique_ts: mean={unique_ts_per_bin.mean():.1f} fano_unique={fano_unique:.2f}")

# Also break down by product
print("\nFano factor per product (window=10,000):")
for prod in sorted(trades.symbol.unique()):
    sub = trades[trades.symbol == prod]
    if len(sub) < 50: continue
    bins = np.arange(0, 3 * DAY_LEN + 10_000, 10_000)
    c = np.histogram(sub["t"].values, bins=bins)[0]
    fano = c.var() / c.mean() if c.mean() > 0 else 0
    print(f"  {prod:>22s}: n={len(sub):4d} mean/window={c.mean():.2f} fano={fano:.2f}")


# ── T2: cross-product event-density correlation ───────────────────────────
print("\n" + "="*80)
print("T2: CROSS-PRODUCT EVENT-DENSITY CORRELATION (Pearson r per window)")
print("="*80)

window = 5_000
bins = np.arange(0, 3 * DAY_LEN + window, window)
prods = sorted(trades.symbol.unique())
counts_per_prod = {}
for p in prods:
    sub = trades[trades.symbol == p]
    counts_per_prod[p] = np.histogram(sub["t"].values, bins=bins)[0]

# Pearson r matrix
import numpy as np
pcs = list(counts_per_prod.keys())
mat = np.zeros((len(pcs), len(pcs)))
for i, p1 in enumerate(pcs):
    for j, p2 in enumerate(pcs):
        c1, c2 = counts_per_prod[p1], counts_per_prod[p2]
        if c1.std() == 0 or c2.std() == 0:
            mat[i, j] = 0
        else:
            mat[i, j] = np.corrcoef(c1, c2)[0, 1]

# Print abbreviated
print(f"\nPearson r between product trade-count series (window={window}):")
short = [p.replace("HYDROGEL_PACK","HG").replace("VELVETFRUIT_EXTRACT","VEF").replace("VEV_","V") for p in pcs]
print("            " + "  ".join(f"{s:>5}" for s in short))
for i, s in enumerate(short):
    print(f"{s:>10s}  " + "  ".join(f"{mat[i,j]:>+5.2f}" for j in range(len(pcs))))


# ── T3: cross-bot conditional co-firing ───────────────────────────────────
print("\n" + "="*80)
print("T3: CROSS-BOT CONDITIONAL CO-FIRING within ±K ticks")
print("="*80)

# Pick HG (closed pair) and VEF (multi-bot) for the test
def cross_bot_excess(prod, K_ticks=10):
    sub = trades[trades.symbol == prod]
    marks = sorted(set(sub.buyer.unique()) | set(sub.seller.unique()))
    # Use buy events as "fired"; per-bot firing times
    fired = {}
    for m in marks:
        ev = sub[(sub.buyer == m) | (sub.seller == m)]
        fired[m] = sorted(ev["t"].unique())  # unique ts each bot was involved at
    if len(fired) < 2: return None

    total_window = 3 * DAY_LEN
    K_ts = K_ticks * TICK

    rows = []
    for a in marks:
        for b in marks:
            if a == b: continue
            if not fired[a] or not fired[b]: continue
            # P(B fires within K ticks of any A) — count A events with at least one B nearby
            b_set = np.array(fired[b])
            hits = 0
            for ta in fired[a]:
                # binary search: any b in [ta - K_ts, ta + K_ts]
                lo = np.searchsorted(b_set, ta - K_ts, side="left")
                hi = np.searchsorted(b_set, ta + K_ts, side="right")
                if hi > lo: hits += 1
            cond_p = hits / len(fired[a])
            # Baseline: P(B in random K-ts window) = 2*K_ts*len(B)/total_window
            base_p = min(1.0, (2 * K_ts * len(fired[b])) / total_window)
            ratio = cond_p / base_p if base_p > 0 else float('inf')
            rows.append({"a": a, "b": b, "n_a": len(fired[a]), "n_b": len(fired[b]),
                         "cond_p": cond_p, "base_p": base_p, "excess": ratio})
    return pd.DataFrame(rows)

for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT", "VEV_5300", "VEV_4000"]:
    print(f"\n--- {prod} (K=10 ticks = 1000 ts each side) ---")
    df = cross_bot_excess(prod, K_ticks=10)
    if df is None: continue
    df = df.sort_values("excess", ascending=False)
    df["cond_p"] = df["cond_p"].round(3); df["base_p"] = df["base_p"].round(3)
    df["excess"] = df["excess"].round(2)
    print(df.head(15).to_string(index=False))


# ── T4: self-excitation (Hawkes test) ────────────────────────────────────
print("\n" + "="*80)
print("T4: SELF-EXCITATION — does a bot's trade raise its own next-K-tick rate?")
print("="*80)

K_check = 10  # ticks
K_ts = K_check * TICK
for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"]:
    sub = trades[trades.symbol == prod]
    marks = sorted(set(sub.buyer.unique()) | set(sub.seller.unique()))
    print(f"\n--- {prod} ---")
    print(f"{'mark':>10s} | {'n':>5} | {'cond_self':>10} | {'baseline':>10} | {'excess':>8}")
    for m in marks:
        ev = sub[(sub.buyer == m) | (sub.seller == m)]
        ts = sorted(ev["t"].unique())
        if len(ts) < 30: continue
        # P(another firing within K ticks of any firing)
        ts_arr = np.array(ts)
        hits = 0
        for i, t in enumerate(ts):
            window_end = t + K_ts
            # any subsequent event in window
            j = i + 1
            while j < len(ts) and ts[j] <= window_end:
                hits += 1
                j += 1
        # Don't divide by len because we're counting follow-up events not occurrences
        cond_per_event = hits / len(ts)
        # Baseline: expected # of B events in K ticks = K_ts * rate
        base_per_event = K_ts * len(ts) / (3 * DAY_LEN)
        ratio = cond_per_event / base_per_event if base_per_event > 0 else 0
        print(f"{m:>10s} | {len(ts):>5} | {cond_per_event:>10.3f} | {base_per_event:>10.3f} | {ratio:>8.2f}")


# ── T5: trade rate vs realized vol ────────────────────────────────────────
print("\n" + "="*80)
print("T5: AGGREGATE TRADE RATE vs MID-PRICE VOLATILITY")
print("="*80)

window = 10_000  # ts
bins = np.arange(0, 3 * DAY_LEN + window, window)
for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT", "VEV_5300", "VEV_5400"]:
    p_sub = prices[prices["product"] == prod].copy().sort_values("t")
    t_sub = trades[trades.symbol == prod]
    if len(p_sub) < 100: continue
    # Compute realized vol per window (std of mid-price changes)
    rv = []
    tc = []
    for i in range(len(bins) - 1):
        in_p = p_sub[(p_sub["t"] >= bins[i]) & (p_sub["t"] < bins[i+1])]
        in_t = t_sub[(t_sub["t"] >= bins[i]) & (t_sub["t"] < bins[i+1])]
        if len(in_p) < 5:
            rv.append(0); tc.append(len(in_t)); continue
        diffs = in_p.mid_price.diff().dropna().values
        rv.append(np.abs(diffs).mean() if len(diffs) > 0 else 0)
        tc.append(len(in_t))
    rv = np.array(rv); tc = np.array(tc)
    if rv.std() > 0 and tc.std() > 0:
        r = np.corrcoef(rv, tc)[0, 1]
    else:
        r = 0
    print(f"  {prod:>22s}: pearson r(realized_vol, trade_count) = {r:+.3f}")

print("\nDone. See output for mechanism evidence.")
