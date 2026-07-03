"""
Test the stair-step σ hypothesis: does Mark 22's implied σ jump at discrete
moments within a day, or drift smoothly?

If stair-step:
  - σ should be approximately CONSTANT within intra-day buckets
  - Sudden jumps at specific times
  - Our continuous formula (σ_base + 0.015 × days_elapsed) is wrong

If smooth drift:
  - σ should drift gradually
  - Linear formula is approximately right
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

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)


def bs_call(S, K, T, sigma):
    if T <= 0 or sigma <= 0: return max(0.0, S - K)
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S/K) + 0.5*sigma*sigma*T) / (sigma*sqrt_T)
    d2 = d1 - sigma*sqrt_T
    return S * 0.5*(1+math.erf(d1/math.sqrt(2))) - K * 0.5*(1+math.erf(d2/math.sqrt(2)))


def implied_vol(C, S, K, T):
    if C <= max(0.0, S - K) + 0.005: return None
    lo, hi = 0.005, 3.0
    for _ in range(60):
        mid = 0.5*(lo+hi)
        if bs_call(S, K, T, mid) > C: hi = mid
        else: lo = mid
    return 0.5*(lo+hi)


vef_p = prices[prices["product"] == "VELVETFRUIT_EXTRACT"].set_index(["day","timestamp"])["mid_price"]

def get_S(day, ts):
    if (day, ts) in vef_p.index: return vef_p.loc[(day, ts)]
    sub = vef_p.xs(day, level="day")
    if ts in sub.index: return sub.loc[ts]
    pos = sub.index.searchsorted(ts, side="right") - 1
    return sub.iloc[pos] if pos >= 0 else None

T_start = {1: 5/365.0, 2: 4/365.0, 3: 3/365.0}


# ── Intra-day σ fit per Mark 22 trade, plot trajectory ──────────────────
print("="*78)
print("INTRA-DAY σ TRAJECTORY FOR MARK 22 (per option strike)")
print("="*78)

fig, axes = plt.subplots(4, 3, figsize=(15, 12), sharey=False)
N_BUCKETS = 10  # 10 intra-day buckets

for col_i, day in enumerate(DAYS):
    for row_i, K in enumerate([5200, 5300, 5400, 5500]):
        sub = trades[(trades.symbol == f"VEV_{K}") & (trades.seller == "Mark 22") &
                     (trades.day == day)]
        if len(sub) < 5:
            axes[row_i, col_i].text(0.5, 0.5, f"K={K} d{day}\nn={len(sub)}", ha="center")
            axes[row_i, col_i].set_xticks([]); axes[row_i, col_i].set_yticks([])
            continue
        sigmas = []
        for _, r in sub.iterrows():
            S = get_S(day, r.timestamp)
            if S is None: continue
            T = T_start[day] - (r.timestamp / 1_000_000.0) * (1.0/365.0)
            iv = implied_vol(r.price, S, K, T)
            if iv is not None: sigmas.append((r.timestamp, iv))
        if not sigmas: continue
        ts_arr = np.array([s[0] for s in sigmas])
        sig_arr = np.array([s[1] for s in sigmas])
        ax = axes[row_i, col_i]
        ax.scatter(ts_arr, sig_arr, s=10, alpha=0.6, label=f"σ fit")
        # Linear trend
        if len(ts_arr) >= 2:
            slope, intercept = np.polyfit(ts_arr, sig_arr, 1)
            ax.plot(ts_arr, slope * ts_arr + intercept, "r-", lw=1, label=f"linear fit")
        # Bucket median
        bucket_size = 1_000_000 // N_BUCKETS
        bucket_meds = []
        for b in range(N_BUCKETS):
            mask = (ts_arr >= b * bucket_size) & (ts_arr < (b+1) * bucket_size)
            if mask.sum() >= 1:
                bucket_meds.append(((b + 0.5) * bucket_size, np.median(sig_arr[mask])))
        if len(bucket_meds) >= 2:
            bms = np.array(bucket_meds)
            ax.plot(bms[:, 0], bms[:, 1], "g-o", lw=1.5, label=f"bucket median")
        ax.set_title(f"K={K} day={day} (n={len(sigmas)})")
        if row_i == 0: ax.set_xlabel("intra-day ts")
        if col_i == 0: ax.set_ylabel("implied σ")
        ax.legend(fontsize=7)

fig.suptitle("Mark 22 implied σ — intra-day trajectory")
fig.tight_layout()
fig.savefig(OUT / "sigma_intraday.png", dpi=120)
plt.close(fig)
print(f"Wrote: {OUT/'sigma_intraday.png'}")

# Now numerically: is intra-day σ fitted by linear or by stair-step?
print("\n" + "="*78)
print("INTRA-DAY σ DRIFT TEST: linear regression slope vs zero")
print("="*78)
for K in [5200, 5300, 5400, 5500]:
    print(f"\n--- K={K} ---")
    for day in DAYS:
        sub = trades[(trades.symbol == f"VEV_{K}") & (trades.seller == "Mark 22") &
                     (trades.day == day)]
        if len(sub) < 5: continue
        sigmas = []
        for _, r in sub.iterrows():
            S = get_S(day, r.timestamp)
            if S is None: continue
            T = T_start[day] - (r.timestamp / 1_000_000.0) * (1.0/365.0)
            iv = implied_vol(r.price, S, K, T)
            if iv is not None: sigmas.append((r.timestamp, iv))
        if len(sigmas) < 5: continue
        ts_arr = np.array([s[0] for s in sigmas])
        sig_arr = np.array([s[1] for s in sigmas])
        slope, intercept = np.polyfit(ts_arr, sig_arr, 1)
        # σ change from start to end of day = slope × 1M
        end_to_start = slope * 1_000_000
        # Std of residuals
        residuals = sig_arr - (slope * ts_arr + intercept)
        ss_total = np.sum((sig_arr - sig_arr.mean()) ** 2)
        ss_res = np.sum(residuals ** 2)
        r2 = 1 - ss_res / ss_total if ss_total > 0 else 0
        print(f"  d{day} (n={len(sigmas):3d}): slope×1M = {end_to_start:+.4f}  "
              f"intercept = {intercept:.4f}  R² = {r2:.3f}  std(σ) = {sig_arr.std():.4f}")

# Stair-step test: does the bucket-median σ jump in discrete steps?
# Compute differences between consecutive bucket medians; look at distribution
print("\n" + "="*78)
print("STAIR-STEP TEST: do bucket-medians jump in discrete amounts?")
print("="*78)

for K in [5300, 5400]:  # focus on highest-volume strikes
    print(f"\n--- K={K}, all 3 days concatenated ---")
    sigmas_all = []
    for day in DAYS:
        sub = trades[(trades.symbol == f"VEV_{K}") & (trades.seller == "Mark 22") &
                     (trades.day == day)]
        for _, r in sub.iterrows():
            S = get_S(day, r.timestamp)
            if S is None: continue
            T = T_start[day] - (r.timestamp / 1_000_000.0) * (1.0/365.0)
            iv = implied_vol(r.price, S, K, T)
            if iv is not None:
                sigmas_all.append((day, r.timestamp, iv))
    sigmas_all.sort()
    if len(sigmas_all) < 20: continue
    sig_seq = np.array([s[2] for s in sigmas_all])
    # Lag-1 differences
    deltas = np.diff(sig_seq)
    print(f"  total fits: {len(sig_seq)}")
    print(f"  σ range: {sig_seq.min():.4f} to {sig_seq.max():.4f}")
    print(f"  Lag-1 Δσ stats: mean={deltas.mean():+.5f}  std={deltas.std():.5f}")
    print(f"  |Δσ| > 0.005: {(np.abs(deltas) > 0.005).sum()} ({(np.abs(deltas) > 0.005).mean()*100:.1f}%)")
    print(f"  |Δσ| > 0.010: {(np.abs(deltas) > 0.010).sum()} ({(np.abs(deltas) > 0.010).mean()*100:.1f}%)")
    print(f"  |Δσ| > 0.020: {(np.abs(deltas) > 0.020).sum()} ({(np.abs(deltas) > 0.020).mean()*100:.1f}%)")

# Compare current code's σ_passive prediction to actual fitted σ
print("\n" + "="*78)
print("CURRENT FORMULA vs OBSERVED σ — divergence over time")
print("="*78)
print("Code: σ_p = MARK22_SIGMA_PASSIVE_BASE[K] + 0.015 × max(0, 5 - tte_days)")
print()

PASSIVE_BASE = {5200: 0.292, 5300: 0.293, 5400: 0.272, 5500: 0.294}

for K in [5300, 5400]:
    print(f"\n--- K={K} ---")
    print(f"{'day':>4} {'mid_ts':>10} {'tte_d':>6} {'formula_σ':>10} {'observed_σ':>10} {'Δ':>+8}")
    for day in DAYS:
        sub = trades[(trades.symbol == f"VEV_{K}") & (trades.seller == "Mark 22") &
                     (trades.day == day)]
        if len(sub) < 3: continue
        # Sample 5 times across the day
        for f in [0.1, 0.3, 0.5, 0.7, 0.9]:
            ts = int(f * 1_000_000)
            # Find nearest trade
            sub_sorted = sub.sort_values("timestamp")
            idx = (sub_sorted.timestamp - ts).abs().idxmin()
            r = sub_sorted.loc[idx]
            S = get_S(day, r.timestamp)
            if S is None: continue
            T = T_start[day] - (r.timestamp / 1_000_000.0) * (1.0/365.0)
            tte_d = T * 365.0
            iv = implied_vol(r.price, S, K, T)
            formula = PASSIVE_BASE.get(K, 0.245) + 0.015 * max(0, 5 - tte_d)
            if iv is not None:
                print(f"{day:>4} {r.timestamp:>10d} {tte_d:>6.3f} {formula:>10.4f} {iv:>10.4f} {iv - formula:>+8.4f}")
