"""
Stages 2-5: deeper bot generation analysis.

Stage 2: time-of-day — Poisson rate variation within a day
Stage 3: state evolution — σ drift across days for option dealer Mark 22
Stage 4: pair synchronicity — strict same-tick fraction
Stage 5: post-trade mid drift vs mechanical book-bookkeeping prediction
"""
import pandas as pd
import numpy as np
import math
import matplotlib.pyplot as plt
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


# ── Stage 2: time-of-day Poisson rate variation ───────────────────────────
print("="*78)
print("STAGE 2: time-of-day Poisson rate variation (per Mark, per product)")
print("="*78)
print("Bin trades into 10 thirds (intra-day). If rate is constant, each bin = 10%.\n")

def tod_table(prod, mark_side_pairs):
    sub = trades[trades.symbol == prod]
    rows = []
    for m, side in mark_side_pairs:
        df = sub[sub.buyer == m] if side == "buy" else sub[sub.seller == m]
        if len(df) < 30: continue
        # bin into thirds within each day, sum across days
        df = df.copy()
        df["intra_ts"] = df["timestamp"]
        # 10 bins across the day (0..1M)
        df["bin"] = (df["intra_ts"] // 100_000).astype(int)
        counts = df.groupby("bin").size().reindex(range(10), fill_value=0)
        pct = counts / counts.sum()
        rows.append({"mark": f"{m} ({side})", "n_total": int(counts.sum()),
                     **{f"b{i}": int(counts.iloc[i]) for i in range(10)},
                     "max_bin_share": pct.max(),
                     "min_bin_share": pct.min(),
                     "ratio_max_min": (pct.max() / max(pct.min(), 0.001)),
                     "uniform_chi2": ((counts - counts.sum()/10) ** 2).sum() / (counts.sum()/10)})
    return pd.DataFrame(rows)

for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT", "VEV_5500", "VEV_6000"]:
    sub = trades[trades.symbol == prod]
    pairs = []
    for m in sorted(set(sub.buyer.unique()) | set(sub.seller.unique())):
        for side in ["buy","sell"]:
            df = sub[sub.buyer == m] if side == "buy" else sub[sub.seller == m]
            if len(df) >= 30: pairs.append((m, side))
    if not pairs: continue
    print(f"\n--- {prod} ---")
    t = tod_table(prod, pairs)
    if t.empty: continue
    show_cols = ["mark","n_total"] + [f"b{i}" for i in range(10)] + ["max_bin_share","ratio_max_min","uniform_chi2"]
    pd.set_option("display.max_columns", 30); pd.set_option("display.width", 220)
    print(t[show_cols].round(2).to_string(index=False))
    print(f"  (uniform_chi2: under H0=uniform, expected ~10. >20 = significant deviation.)")


# ── Stage 3: σ evolution for option dealer Mark 22 across days ────────────
print("\n" + "="*78)
print("STAGE 3: σ EVOLUTION for Mark 22 sells on option strikes (per day)")
print("="*78)
print("Fit Mark 22's implied σ from each sell trade (using BS inversion).\n")

def bs_call(S, K, T, sigma):
    if T <= 0 or sigma <= 0: return max(0.0, S - K)
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S/K) + 0.5*sigma*sigma*T) / (sigma*sqrt_T)
    d2 = d1 - sigma*sqrt_T
    return S * 0.5*(1+math.erf(d1/math.sqrt(2))) - K * 0.5*(1+math.erf(d2/math.sqrt(2)))

def implied_vol(C, S, K, T):
    if C <= max(0.0, S - K) + 0.005: return None
    lo, hi = 0.01, 2.0
    for _ in range(50):
        mid_s = 0.5*(lo+hi)
        if bs_call(S, K, T, mid_s) > C: hi = mid_s
        else: lo = mid_s
    return 0.5*(lo+hi)

# Use VELVETFRUIT_EXTRACT as the underlying S
vef_p = prices[prices["product"] == "VELVETFRUIT_EXTRACT"].set_index(["day","timestamp"])["mid_price"]

def get_S(day, ts):
    if (day, ts) in vef_p.index:
        return vef_p.loc[(day, ts)]
    sub = vef_p.xs(day, level="day")
    if ts in sub.index: return sub.loc[ts]
    pos = sub.index.searchsorted(ts, side="right") - 1
    return sub.iloc[pos] if pos >= 0 else None

ROUND_LEN_DAYS = 5  # IMC R4 ~5 days to expiry from start
# T at start of each day (in years)
T_start = {1: ROUND_LEN_DAYS/365.0, 2: 4/365.0, 3: 3/365.0}

def fit_sigma_for_strike(K):
    rows = []
    sub = trades[(trades.symbol == f"VEV_{K}") & (trades.seller == "Mark 22")]
    for d, dfd in sub.groupby("day"):
        sigmas = []
        for _, r in dfd.iterrows():
            S = get_S(d, r.timestamp)
            if S is None: continue
            # Linear interp T within day: at start ~T_start[d], decreasing toward T_start[d+1]
            T = T_start[d] - (r.timestamp / 1_000_000.0) * (1.0/365.0)
            iv = implied_vol(r.price, S, K, T)
            if iv is not None: sigmas.append(iv)
        if sigmas:
            rows.append({"K": K, "day": d, "n": len(sigmas), "median_sigma": np.median(sigmas),
                         "mean_sigma": np.mean(sigmas), "std_sigma": np.std(sigmas, ddof=1) if len(sigmas) > 1 else 0})
    return pd.DataFrame(rows)

sig_rows = []
for K in [5200, 5300, 5400, 5500]:
    s = fit_sigma_for_strike(K)
    sig_rows.append(s)
sig_evo = pd.concat(sig_rows, ignore_index=True)
print(sig_evo.round(4).to_string(index=False))

# Drift per strike
print("\nσ DRIFT per strike (day 3 - day 1):")
for K in [5200, 5300, 5400, 5500]:
    s = sig_evo[sig_evo.K == K].sort_values("day")
    if len(s) >= 2:
        drift = s.median_sigma.iloc[-1] - s.median_sigma.iloc[0]
        per_day = drift / (len(s)-1)
        print(f"  K={K}: σ drift {drift:+.4f} total ({per_day:+.4f}/day) — teammate's 0.015/day claim")


# ── Stage 4: pair synchronicity (strict same-tick) ────────────────────────
print("\n" + "="*78)
print("STAGE 4: PAIR SYNCHRONICITY (strict same-tick)")
print("="*78)

def pair_sync(prod, m_a, side_a, m_b, side_b):
    sub = trades[trades.symbol == prod]
    a_df = sub[sub.buyer == m_a] if side_a == "buy" else sub[sub.seller == m_a]
    b_df = sub[sub.buyer == m_b] if side_b == "buy" else sub[sub.seller == m_b]
    a_keys = set(zip(a_df.day, a_df.timestamp))
    b_keys = set(zip(b_df.day, b_df.timestamp))
    if not a_keys or not b_keys: return None
    overlap = len(a_keys & b_keys)
    return {
        "product": prod,
        "pair": f"{m_a}({side_a}) ↔ {m_b}({side_b})",
        "n_a": len(a_keys), "n_b": len(b_keys), "same_ts": overlap,
        "a_paired_pct": overlap/len(a_keys)*100,
        "b_paired_pct": overlap/len(b_keys)*100,
    }

pairs_to_test = [
    # HG pair
    ("HYDROGEL_PACK", "Mark 14", "sell", "Mark 38", "buy"),
    ("HYDROGEL_PACK", "Mark 14", "buy",  "Mark 38", "sell"),
    # VEF wide pair
    ("VELVETFRUIT_EXTRACT", "Mark 14", "sell", "Mark 55", "buy"),
    ("VELVETFRUIT_EXTRACT", "Mark 14", "buy",  "Mark 55", "sell"),
    ("VELVETFRUIT_EXTRACT", "Mark 01", "sell", "Mark 55", "buy"),
    ("VELVETFRUIT_EXTRACT", "Mark 01", "buy",  "Mark 55", "sell"),
    # VEF tight pair (Mark 67 ↔ Mark 22/49)
    ("VELVETFRUIT_EXTRACT", "Mark 22", "sell", "Mark 67", "buy"),
    ("VELVETFRUIT_EXTRACT", "Mark 49", "sell", "Mark 67", "buy"),
    # Option dealer pair (Mark 22 ↔ Mark 01) on TRADE strikes
    ("VEV_5200", "Mark 22", "sell", "Mark 01", "buy"),
    ("VEV_5300", "Mark 22", "sell", "Mark 01", "buy"),
    ("VEV_5400", "Mark 22", "sell", "Mark 01", "buy"),
    ("VEV_5500", "Mark 22", "sell", "Mark 01", "buy"),
    # Deep OTM
    ("VEV_6000", "Mark 22", "sell", "Mark 01", "buy"),
    ("VEV_6500", "Mark 22", "sell", "Mark 01", "buy"),
    # SYN forward
    ("VEV_4000", "Mark 14", "sell", "Mark 38", "buy"),
    ("VEV_4000", "Mark 14", "buy",  "Mark 38", "sell"),
]
sync_rows = []
for args in pairs_to_test:
    r = pair_sync(*args)
    if r: sync_rows.append(r)
sync = pd.DataFrame(sync_rows)
print(sync.to_string(index=False))


# ── Stage 5: post-trade mid drift vs mechanical book-bookkeeping ──────────
print("\n" + "="*78)
print("STAGE 5: post-trade mid drift vs MECHANICAL book-bookkeeping prediction")
print("="*78)
print("""
For each bot trade, predict the post-trade mid using ONLY book bookkeeping:
  - If bot is BUYER (lifted ask), inside ask is consumed → new ask = level 2
  - If bot is SELLER (hit bid), inside bid is consumed → new bid = level 2

Mechanical predicted mid drift:
  buy:  Δmid_mech = (ask2 - ask1) / 2  (ask shifts up to next level)
  sell: Δmid_mech = -(bid1 - bid2) / 2

Compare to OBSERVED mid drift at lag 1.
If observed ≈ mechanical, bot trades carry NO information beyond their lift/hit.
""")

# Build a per-(day, ts, product) book lookup including levels 1 and 2
book = prices.set_index(["day","timestamp","product"])

def predict_drift(prod, day, ts, side):
    """Predict mechanical mid drift from book level 1->2 transition."""
    if (day, ts, prod) not in book.index: return None
    r = book.loc[(day, ts, prod)]
    bid1, bid2 = r.bid_price_1, r.bid_price_2
    ask1, ask2 = r.ask_price_1, r.ask_price_2
    mid = r.mid_price
    if side == "buy":
        # Inside ask consumed; new ask is level 2 (if exists)
        new_ask = ask2 if not pd.isna(ask2) else ask1
        new_mid = (bid1 + new_ask) / 2.0
        return new_mid - mid
    else:
        new_bid = bid2 if not pd.isna(bid2) else bid1
        new_mid = (new_bid + ask1) / 2.0
        return new_mid - mid

# Compute observed lag-1 drift and predicted drift for select bots
prod_mids = {p: prices[prices["product"] == p].set_index(["day","timestamp"])["mid_price"].sort_index()
              for p in trades.symbol.unique()}

def mid_at_lag(prod, day, ts, lag_ticks=1):
    s = prod_mids[prod]
    fut = ts + lag_ticks * TICK
    if fut >= 1_000_000: return None
    sd = s.xs(day, level="day") if day in s.index.get_level_values(0) else None
    if sd is None: return None
    if fut in sd.index: return sd.loc[fut]
    pos = sd.index.searchsorted(fut, side="right") - 1
    return sd.iloc[pos] if pos >= 0 else None

def drift_test(prod, mark, side, n_max=2000):
    sub = trades[trades.symbol == prod]
    df = sub[sub.buyer == mark] if side == "buy" else sub[sub.seller == mark]
    df = df.head(n_max)
    rows = []
    for _, r in df.iterrows():
        if (r.day, r.timestamp) not in prod_mids[prod].index: continue
        cur_mid = prod_mids[prod].loc[(r.day, r.timestamp)]
        future_mid = mid_at_lag(prod, r.day, r.timestamp, 1)
        if future_mid is None: continue
        observed = future_mid - cur_mid
        mech = predict_drift(prod, r.day, r.timestamp, side)
        if mech is None: continue
        rows.append((observed, mech))
    if not rows: return None
    obs = np.array([x[0] for x in rows])
    mech = np.array([x[1] for x in rows])
    return {
        "product": prod, "mark": mark, "side": side, "n": len(rows),
        "obs_mean": obs.mean(), "obs_std": obs.std(ddof=1),
        "mech_mean": mech.mean(), "mech_std": mech.std(ddof=1),
        "diff_mean": (obs - mech).mean(),
        "diff_std": (obs - mech).std(ddof=1),
        "diff_t": (obs - mech).mean() / (((obs - mech).std(ddof=1) / np.sqrt(len(rows))) or 1.0),
    }

bots_to_test = [
    ("HYDROGEL_PACK","Mark 14","sell"), ("HYDROGEL_PACK","Mark 14","buy"),
    ("HYDROGEL_PACK","Mark 38","buy"), ("HYDROGEL_PACK","Mark 38","sell"),
    ("VELVETFRUIT_EXTRACT","Mark 14","buy"), ("VELVETFRUIT_EXTRACT","Mark 14","sell"),
    ("VELVETFRUIT_EXTRACT","Mark 01","buy"), ("VELVETFRUIT_EXTRACT","Mark 01","sell"),
    ("VELVETFRUIT_EXTRACT","Mark 55","buy"), ("VELVETFRUIT_EXTRACT","Mark 55","sell"),
    ("VELVETFRUIT_EXTRACT","Mark 67","buy"),
    ("VELVETFRUIT_EXTRACT","Mark 49","sell"), ("VELVETFRUIT_EXTRACT","Mark 22","sell"),
    ("VEV_5300","Mark 22","sell"), ("VEV_5300","Mark 01","buy"),
    ("VEV_5400","Mark 22","sell"), ("VEV_5400","Mark 01","buy"),
]
drift_rows = []
for args in bots_to_test:
    r = drift_test(*args)
    if r: drift_rows.append(r)
drift = pd.DataFrame(drift_rows)
print(drift.round(3).to_string(index=False))
print("\nINTERPRETATION:")
print("  diff_mean ≈ 0 → observed drift = mechanical (NO bot signal)")
print("  diff_mean > 0 (with high t-stat) → bot is a leading indicator (real signal)")
print("  diff_t = (observed - mechanical) / SE — magnitude of true signal in standard errors")
