"""
Basis analysis on R3 data (days 0, 1, 2). Compare to R4.
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_genmodel"

def load(round_num, days):
    frames = []
    for d in days:
        df = pd.read_csv(ROOT / f"ROUND_{round_num}" / f"prices_round_{round_num}_day_{d}.csv", sep=";")
        df["t"] = (d - days[0]) * 1_000_000 + df["timestamp"]
        df["round_day"] = d
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def basis_stats(prices, label):
    vef = prices[prices["product"] == "VELVETFRUIT_EXTRACT"][["t","round_day","mid_price"]].rename(columns={"mid_price":"vef"})
    v4k = prices[prices["product"] == "VEV_4000"][["t","mid_price"]].rename(columns={"mid_price":"v4k"})
    v45 = prices[prices["product"] == "VEV_4500"][["t","mid_price"]].rename(columns={"mid_price":"v45"})
    m = vef.merge(v4k, on="t").merge(v45, on="t").sort_values("t")
    m["basis_4k"] = m["v4k"] - (m["vef"] - 4000)
    m["basis_45"] = m["v45"] - (m["vef"] - 4500)

    print(f"\n=== {label} ===")
    for name, col in [("V4000 basis", "basis_4k"), ("V4500 basis", "basis_45")]:
        s = m[col]
        print(f"\n  --- {name} ---")
        print(f"    n={len(s)}  mean={s.mean():.3f}  std={s.std():.3f}")
        print(f"    range: [{s.min():.2f}, {s.max():.2f}]")
        print(f"    autocorr lag 1: {s.autocorr(1):.4f}")
        print(f"    autocorr lag 5: {s.autocorr(5):.4f}")
        print(f"    autocorr lag 10: {s.autocorr(10):.4f}")
        # OU half-life
        delta = s.diff().dropna()
        lag = (s.shift(1) - s.mean()).dropna()
        common = delta.index.intersection(lag.index)
        d_arr = delta.loc[common].values
        l_arr = lag.loc[common].values
        if l_arr.std() > 0:
            beta = np.cov(d_arr, l_arr, ddof=0)[0,1] / np.var(l_arr)
            if beta < 0:
                hl = np.log(2) / -beta
                print(f"    half-life (OU): {hl:.2f} ticks")
        # Day-by-day std
        for d in sorted(m.round_day.unique()):
            sd = m[m.round_day == d][col].std()
            print(f"    day {d} std: {sd:.3f}")
    return m


# R3 full
print("=" * 60)
print("R3 (days 0, 1, 2)")
print("=" * 60)
r3 = load(3, [0, 1, 2])
m3 = basis_stats(r3, "R3 d0-d2")

# R3 d0 alone
print("\n" + "=" * 60)
print("R3 day 0 ONLY (the day not in R4)")
print("=" * 60)
r3_d0 = load(3, [0])
basis_stats(r3_d0, "R3 day 0")

# R3 d1, d2 (= R4 d1, d2)
r3_d12 = load(3, [1, 2])
basis_stats(r3_d12, "R3 d1+d2")

# R4 for comparison
print("\n" + "=" * 60)
print("R4 (d1, d2, d3) — for comparison")
print("=" * 60)
def load4(days):
    frames = []
    for d in days:
        df = pd.read_csv(ROOT / "ROUND_4" / f"prices_round_4_day_{d}.csv", sep=";")
        df["t"] = (d - days[0]) * 1_000_000 + df["timestamp"]
        df["round_day"] = d
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
r4 = load4([1,2,3])
basis_stats(r4, "R4 d1-d3")

# Plot R3 d0 specifically
fig, axes = plt.subplots(2, 1, figsize=(15, 8))
vef = r3_d0[r3_d0["product"] == "VELVETFRUIT_EXTRACT"][["t","mid_price"]].rename(columns={"mid_price":"vef"}).sort_values("t")
v4k = r3_d0[r3_d0["product"] == "VEV_4000"][["t","mid_price"]].rename(columns={"mid_price":"v4k"}).sort_values("t")
m = vef.merge(v4k, on="t")
m["basis"] = m["v4k"] - (m["vef"] - 4000)

axes[0].plot(m.t, m.vef, lw=0.5, label="VEF mid", color="navy")
axes[0].plot(m.t, m.v4k + 4000, lw=0.5, label="V4000 mid + 4000", color="orange")
axes[0].set_title("R3 day 0: VEF vs V4000 (shifted by +4000)")
axes[0].legend()
axes[0].grid(alpha=0.2)

axes[1].plot(m.t, m.basis, lw=0.5, color="purple")
axes[1].axhline(m.basis.mean(), color="black", lw=0.5)
axes[1].axhline(m.basis.mean() + 2*m.basis.std(), color="red", lw=0.5, ls="--")
axes[1].axhline(m.basis.mean() - 2*m.basis.std(), color="red", lw=0.5, ls="--")
axes[1].set_title(f"R3 d0 V4000 basis | μ={m.basis.mean():.2f}, σ={m.basis.std():.2f}")
axes[1].grid(alpha=0.2)

fig.tight_layout()
fig.savefig(OUT / "basis_r3_d0.png", dpi=120)
plt.close(fig)
print(f"\nWrote {OUT/'basis_r3_d0.png'}")
