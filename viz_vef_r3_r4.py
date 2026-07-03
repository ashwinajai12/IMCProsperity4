"""
Visualize VELVETFRUIT_EXTRACT mid price across R3 days 0-2 + R4 days 1-3.
Also overlay option strike mids for context.
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_genmodel"
OUT.mkdir(exist_ok=True)
DAY_LEN = 1_000_000

# Load all days, tag with global timeline ts
frames = []
day_index = 0  # 0..5 for d0r3, d1r3, d2r3, d1r4, d2r4, d3r4
day_labels = []
for round_num, days in [(3, [0, 1, 2]), (4, [1, 2, 3])]:
    for d in days:
        path = ROOT / f"ROUND_{round_num}" / f"prices_round_{round_num}_day_{d}.csv"
        df = pd.read_csv(path, sep=";")
        df["round"] = round_num
        df["abs_day"] = day_index
        df["t_global"] = day_index * DAY_LEN + df["timestamp"]
        frames.append(df)
        day_labels.append(f"R{round_num}d{d}")
        day_index += 1

prices = pd.concat(frames, ignore_index=True)

# Filter VEF and option strikes
vef = prices[prices["product"] == "VELVETFRUIT_EXTRACT"].sort_values("t_global")
strikes = [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]
opts = {K: prices[prices["product"] == f"VEV_{K}"].sort_values("t_global") for K in strikes}

# ── Plot 1: VEF underlying alone ──────────────────────────────────────────
fig, ax = plt.subplots(figsize=(16, 6))
ax.plot(vef.t_global, vef.mid_price, lw=0.8, color="black", label="VEF mid")
for i in range(1, day_index):
    color = "red" if i == 3 else "gray"   # red line for R3→R4 boundary
    lw = 1.2 if i == 3 else 0.5
    ls = "-" if i == 3 else "--"
    ax.axvline(i * DAY_LEN, color=color, lw=lw, ls=ls, alpha=0.5)
# Labels at midpoint of each day
for i, lbl in enumerate(day_labels):
    ax.text((i + 0.5) * DAY_LEN, ax.get_ylim()[1] * 0.99, lbl,
            ha="center", va="top", fontsize=10, color="black",
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.8))
# Annotation for R3→R4 boundary
ax.text(3 * DAY_LEN, vef.mid_price.mean(), "R3 → R4",
        ha="center", va="center", color="red", fontsize=11,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                  edgecolor="red", alpha=0.9), rotation=90)
ax.set_title("VELVETFRUIT_EXTRACT mid price — R3 d0-2 + R4 d1-3 (6-day continuous)")
ax.set_xlabel("global ts (days × 1M)")
ax.set_ylabel("mid price")
ax.grid(alpha=0.2)
fig.tight_layout()
fig.savefig(OUT / "vef_r3_r4_underlying.png", dpi=120)
plt.close(fig)
print(f"Wrote {OUT/'vef_r3_r4_underlying.png'}")


# ── Plot 2: VEF + all option strikes (sub-panels per group) ──────────────
fig, axes = plt.subplots(4, 1, figsize=(16, 14), sharex=True)

# Panel 1: VEF underlying
axes[0].plot(vef.t_global, vef.mid_price, lw=0.8, color="black")
axes[0].set_title("VELVETFRUIT_EXTRACT mid")
axes[0].set_ylabel("mid")
axes[0].grid(alpha=0.2)

# Panel 2: SYN forwards (V4000, V4500)
for K in [4000, 4500]:
    axes[1].plot(opts[K].t_global, opts[K].mid_price, lw=0.7, label=f"VEV_{K}")
axes[1].set_title("SYN forwards (deep ITM)")
axes[1].set_ylabel("mid")
axes[1].legend()
axes[1].grid(alpha=0.2)

# Panel 3: TRADE strikes (5200-5500)
for K in [5200, 5300, 5400, 5500]:
    axes[2].plot(opts[K].t_global, opts[K].mid_price, lw=0.7, label=f"VEV_{K}")
axes[2].set_title("Dealer strikes (TRADE_STRIKES)")
axes[2].set_ylabel("mid")
axes[2].legend()
axes[2].grid(alpha=0.2)

# Panel 4: EWMA + deep wings (5000, 5100, 6000, 6500)
for K in [5000, 5100]:
    axes[3].plot(opts[K].t_global, opts[K].mid_price, lw=0.7, label=f"VEV_{K} (EWMA)")
for K in [6000, 6500]:
    axes[3].plot(opts[K].t_global, opts[K].mid_price, lw=0.7, ls="--", label=f"VEV_{K} (deep wing)")
axes[3].set_title("EWMA strikes + deep wings")
axes[3].set_ylabel("mid")
axes[3].set_xlabel("global ts")
axes[3].legend()
axes[3].grid(alpha=0.2)

# Day boundaries on all panels
for ax in axes:
    for i in range(1, day_index):
        color = "red" if i == 3 else "gray"
        lw = 1.5 if i == 3 else 0.5
        ls = "-" if i == 3 else "--"
        ax.axvline(i * DAY_LEN, color=color, lw=lw, ls=ls, alpha=0.5)

# Day labels at the top
for i, lbl in enumerate(day_labels):
    axes[0].text((i + 0.5) * DAY_LEN, axes[0].get_ylim()[1],
                 lbl, ha="center", va="bottom", fontsize=9,
                 bbox=dict(boxstyle="round,pad=0.2", facecolor="white"))

fig.suptitle("Velvetfruit complex — R3 d0-2 + R4 d1-3 (red line = round boundary)",
             fontsize=13)
fig.tight_layout()
fig.savefig(OUT / "vef_r3_r4_chain.png", dpi=120)
plt.close(fig)
print(f"Wrote {OUT/'vef_r3_r4_chain.png'}")


# ── Stats summary ─────────────────────────────────────────────────────────
print("\n=== VEF mid statistics by day ===")
vef_by_day = vef.groupby(["round","abs_day"]).agg(
    open=("mid_price", "first"),
    close=("mid_price", "last"),
    high=("mid_price", "max"),
    low=("mid_price", "min"),
    mean=("mid_price", "mean"),
    std=("mid_price", "std"),
    range=("mid_price", lambda x: x.max() - x.min())
).round(2)
print(vef_by_day.to_string())

print(f"\n=== Continuity at R3→R4 transition ===")
last_r3 = vef[vef["round"] == 3].mid_price.iloc[-1]
first_r4 = vef[vef["round"] == 4].mid_price.iloc[0]
print(f"R3 d2 final mid: {last_r3}")
print(f"R4 d1 initial mid: {first_r4}")
print(f"gap: {first_r4 - last_r3:+.2f} ticks")

print(f"\n=== Day-over-day continuity within each round ===")
for r in [3, 4]:
    rv = vef[vef["round"] == r]
    days_r = sorted(rv.abs_day.unique())
    for i in range(len(days_r) - 1):
        d1 = days_r[i]; d2 = days_r[i+1]
        last = rv[rv.abs_day == d1].mid_price.iloc[-1]
        first = rv[rv.abs_day == d2].mid_price.iloc[0]
        print(f"  R{r} d{d1}→d{d2}: last={last} first={first} gap={first-last:+.2f}")
