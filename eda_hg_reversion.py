"""
Measure post-print mean reversion for HYDROGEL_PACK by Mark.

For each trade where Mark X is the (buyer | seller), compute:
  fade_pnl(lag) = profit per share from taking the OPPOSITE side at the print
                 and exiting at mid(t + lag*100).
                  - Mark X buys at P  -> fade = sell at P, exit by buying back at mid -> P - mid(t+lag)
                  - Mark X sells at P -> fade = buy at P,  exit by selling at mid    -> mid(t+lag) - P

Aggregate mean fade_pnl by lag, per Mark, per side.

Outputs:
  hg_reversion_curve.png   -- mean fade pnl vs lag for each Mark/side
  hg_reversion_table.csv   -- same as a numeric table
  hg_reversion_signtest.csv -- t-stats and win rates per (mark, side, lag)
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_hydrogel"
OUT.mkdir(exist_ok=True)

DAYS = [1, 2, 3]
SYM = "HYDROGEL_PACK"
TICK = 100  # IMC snapshot interval
LAGS = [1, 2, 3, 5, 10, 20, 50, 100, 200]  # in ticks

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)

hg_t = trades[trades.symbol == SYM].copy()
hg_p = prices[prices["product"] == SYM][["day", "timestamp", "mid_price"]].copy()

# Build a per-day mid lookup: dict[day] -> Series indexed by timestamp
mid_by_day = {d: hg_p[hg_p.day == d].set_index("timestamp")["mid_price"].sort_index()
              for d in DAYS}

def mid_at(day, ts):
    s = mid_by_day[day]
    if ts in s.index:
        return s.loc[ts]
    # fallback: nearest <= ts
    pos = s.index.searchsorted(ts, side="right") - 1
    if pos < 0:
        return np.nan
    return s.iloc[pos]

MARKS = ["Mark 14", "Mark 22", "Mark 38"]

# Build (mark, side, price, day, ts) records
records = []
for m in MARKS:
    for side, sub in [("buy", hg_t[hg_t.buyer == m]), ("sell", hg_t[hg_t.seller == m])]:
        for _, r in sub.iterrows():
            records.append({
                "mark": m, "side": side, "price": r.price,
                "day": r.day, "ts": r.timestamp, "qty": r.quantity,
            })
df = pd.DataFrame(records)

# Compute fade pnl at each lag
for lag in LAGS:
    fades = []
    for _, r in df.iterrows():
        future_ts = r.ts + lag * TICK
        # only keep if still within the same day (avoid bleeding across days)
        if future_ts >= 1_000_000:
            fades.append(np.nan)
            continue
        m_future = mid_at(r.day, future_ts)
        if pd.isna(m_future):
            fades.append(np.nan)
            continue
        if r.side == "buy":
            # Mark BOUGHT at price -> fade = SELL at price, exit BUY at m_future
            fades.append(r.price - m_future)
        else:
            fades.append(m_future - r.price)
    df[f"fade_lag{lag}"] = fades

# Aggregate
agg_rows = []
for m in MARKS:
    for side in ["buy", "sell"]:
        sub = df[(df["mark"] == m) & (df["side"] == side)]
        for lag in LAGS:
            v = sub[f"fade_lag{lag}"].dropna()
            if len(v) == 0:
                continue
            t_stat = v.mean() / (v.std(ddof=1) / np.sqrt(len(v))) if v.std(ddof=1) > 0 else np.nan
            agg_rows.append({
                "mark": m, "side": side, "lag_ticks": lag, "lag_ts": lag*TICK,
                "n": len(v), "mean_fade": v.mean(), "median_fade": v.median(),
                "std_fade": v.std(ddof=1), "t_stat": t_stat,
                "win_rate": (v > 0).mean(),
            })
agg = pd.DataFrame(agg_rows)
agg.to_csv(OUT / "hg_reversion_table.csv", index=False)

# Plot mean fade vs lag, per (Mark, side)
fig, axes = plt.subplots(1, 2, figsize=(14, 5), sharey=True)
colors = {"Mark 14": "#1f77b4", "Mark 22": "#d62728", "Mark 38": "#2ca02c"}
for i, side in enumerate(["buy", "sell"]):
    ax = axes[i]
    for m in MARKS:
        sub = agg[(agg["mark"] == m) & (agg["side"] == side)].sort_values("lag_ticks")
        if len(sub) == 0:
            continue
        ax.plot(sub.lag_ticks, sub.mean_fade, marker="o", color=colors[m],
                label=f"{m} (n≈{int(sub.n.median())})")
    ax.axhline(0, color="black", lw=0.5)
    ax.set_title(f"Fade pnl vs lag — Mark side = {side.upper()}")
    ax.set_xlabel("lag (ticks of 100 ts)")
    ax.set_ylabel("mean fade pnl per share")
    ax.set_xscale("log")
    ax.grid(alpha=0.3)
    ax.legend()
fig.suptitle(f"{SYM} — post-print mean reversion (positive = fading is profitable)")
fig.tight_layout()
fig.savefig(OUT / "hg_reversion_curve.png", dpi=120)
plt.close(fig)

# Print summary table
print("\nReversion curve (mean fade pnl per share, positive = fade is profitable):")
pivot = agg.pivot_table(index=["mark", "side"], columns="lag_ticks",
                        values="mean_fade").round(3)
print(pivot.to_string())
print("\nT-stats:")
pivot_t = agg.pivot_table(index=["mark", "side"], columns="lag_ticks",
                          values="t_stat").round(2)
print(pivot_t.to_string())
print("\nWin rates:")
pivot_w = agg.pivot_table(index=["mark", "side"], columns="lag_ticks",
                          values="win_rate").round(3)
print(pivot_w.to_string())
print(f"\nWrote: {OUT/'hg_reversion_curve.png'}")
print(f"Wrote: {OUT/'hg_reversion_table.csv'}")
