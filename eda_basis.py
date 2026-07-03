"""
Verify the Basis = Price(VEV_4000) - (VEF - 4000) mean-reversion claim.

Claims to test:
  - σ ≈ 11 ticks
  - Half-life ~8.8 ticks
  - Z > 2 entry, Z < 0.5 exit are sensible thresholds
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_genmodel"
DAYS = [1, 2, 3]

frames = []
for d in DAYS:
    df = pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";")
    df["t"] = (d - 1) * 1_000_000 + df["timestamp"]
    frames.append(df)
prices = pd.concat(frames, ignore_index=True)

vef = prices[prices["product"] == "VELVETFRUIT_EXTRACT"][["t", "mid_price"]].rename(columns={"mid_price": "vef"})
v4k = prices[prices["product"] == "VEV_4000"][["t", "mid_price"]].rename(columns={"mid_price": "v4k"})
v45 = prices[prices["product"] == "VEV_4500"][["t", "mid_price"]].rename(columns={"mid_price": "v45"})

merged = vef.merge(v4k, on="t").merge(v45, on="t").sort_values("t")
merged["basis_4k"] = merged["v4k"] - (merged["vef"] - 4000)
merged["basis_45"] = merged["v45"] - (merged["vef"] - 4500)

# Stats per basis
for name, col in [("V4000 basis", "basis_4k"), ("V4500 basis", "basis_45")]:
    s = merged[col]
    print(f"\n=== {name} ===")
    print(f"  mean: {s.mean():.3f}")
    print(f"  std:  {s.std():.3f}")
    print(f"  min:  {s.min():.2f}  max: {s.max():.2f}")

    # Autocorrelation lag 1
    ac1 = s.autocorr(lag=1)
    ac5 = s.autocorr(lag=5)
    ac10 = s.autocorr(lag=10)
    print(f"  autocorr lag 1: {ac1:.4f}")
    print(f"  autocorr lag 5: {ac5:.4f}")
    print(f"  autocorr lag 10: {ac10:.4f}")

    # Half-life via OLS on x_t vs x_{t-1} (Ornstein-Uhlenbeck approx)
    # x_t - x_{t-1} = -lambda * (x_{t-1} - mean) + epsilon
    delta = s.diff().dropna()
    lag = (s.shift(1) - s.mean()).dropna()
    # match indices
    common = delta.index.intersection(lag.index)
    delta = delta.loc[common].values
    lag = lag.loc[common].values
    if lag.std() > 0:
        beta = np.cov(delta, lag, ddof=0)[0, 1] / np.var(lag)
        # half-life = ln(2) / lambda where lambda = -beta
        if beta < 0:
            half_life = np.log(2) / -beta
            print(f"  half-life (OU fit): {half_life:.2f} ticks")
        else:
            print(f"  half-life: random walk or trending (beta={beta:.4f} >= 0)")

    # Z-score statistics
    rolling_window = 100
    rolling_mean = s.rolling(rolling_window, min_periods=20).mean()
    rolling_std = s.rolling(rolling_window, min_periods=20).std()
    z = (s - rolling_mean) / rolling_std
    print(f"  Z-score distribution:")
    print(f"    |Z| > 2.0: {(z.abs() > 2.0).sum()} ({(z.abs() > 2.0).mean()*100:.2f}%)")
    print(f"    |Z| > 1.5: {(z.abs() > 1.5).sum()} ({(z.abs() > 1.5).mean()*100:.2f}%)")
    print(f"    |Z| > 1.0: {(z.abs() > 1.0).sum()} ({(z.abs() > 1.0).mean()*100:.2f}%)")
    print(f"    |Z| < 0.5: {(z.abs() < 0.5).sum()} ({(z.abs() < 0.5).mean()*100:.2f}%)")

# Compare to HG mean-reversion claim
print(f"\n=== HG mean reversion (for comparison) ===")
hg = prices[prices["product"] == "HYDROGEL_PACK"][["t", "mid_price"]].rename(columns={"mid_price": "hg"}).sort_values("t")
hg_dev = hg["hg"] - 10000  # deviation from anchor
delta_hg = hg_dev.diff().dropna()
lag_hg = hg_dev.shift(1).dropna()
common = delta_hg.index.intersection(lag_hg.index)
delta_hg = delta_hg.loc[common].values
lag_hg = lag_hg.loc[common].values
if lag_hg.std() > 0:
    beta_hg = np.cov(delta_hg, lag_hg, ddof=0)[0, 1] / np.var(lag_hg)
    if beta_hg < 0:
        hl_hg = np.log(2) / -beta_hg
        print(f"  HG dev from 10000 half-life: {hl_hg:.2f} ticks")

# Plot
fig, axes = plt.subplots(3, 1, figsize=(15, 9))

axes[0].plot(merged.t, merged.basis_4k, lw=0.4, color="navy")
axes[0].axhline(merged.basis_4k.mean(), color="black", lw=0.5)
axes[0].axhline(merged.basis_4k.mean() + 2*merged.basis_4k.std(), color="red", lw=0.5, ls="--")
axes[0].axhline(merged.basis_4k.mean() - 2*merged.basis_4k.std(), color="red", lw=0.5, ls="--")
axes[0].set_title(f"V4000 basis = V4000 - (VEF-4000)  | mean={merged.basis_4k.mean():.2f}, σ={merged.basis_4k.std():.2f}")
axes[0].set_ylabel("basis ticks")
axes[0].grid(alpha=0.2)

axes[1].plot(merged.t, merged.basis_45, lw=0.4, color="darkgreen")
axes[1].axhline(merged.basis_45.mean(), color="black", lw=0.5)
axes[1].axhline(merged.basis_45.mean() + 2*merged.basis_45.std(), color="red", lw=0.5, ls="--")
axes[1].axhline(merged.basis_45.mean() - 2*merged.basis_45.std(), color="red", lw=0.5, ls="--")
axes[1].set_title(f"V4500 basis = V4500 - (VEF-4500)  | mean={merged.basis_45.mean():.2f}, σ={merged.basis_45.std():.2f}")
axes[1].set_ylabel("basis ticks")
axes[1].grid(alpha=0.2)

# Z-score
window = 100
rm = merged.basis_4k.rolling(window, min_periods=20).mean()
rs = merged.basis_4k.rolling(window, min_periods=20).std()
z = (merged.basis_4k - rm) / rs
axes[2].plot(merged.t, z, lw=0.4, color="purple")
axes[2].axhline(2.0, color="red", lw=0.5, ls="--")
axes[2].axhline(-2.0, color="red", lw=0.5, ls="--")
axes[2].axhline(0.5, color="green", lw=0.5, ls="--")
axes[2].axhline(-0.5, color="green", lw=0.5, ls="--")
axes[2].set_title(f"V4000 basis Z-score (rolling-{window}, |Z|>2 in {(z.abs()>2).mean()*100:.2f}% of ticks)")
axes[2].set_ylabel("Z")
axes[2].grid(alpha=0.2)

fig.tight_layout()
fig.savefig(OUT / "basis_analysis.png", dpi=120)
plt.close(fig)
print(f"\nWrote {OUT/'basis_analysis.png'}")
