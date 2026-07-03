"""
EDA: HYDROGEL_PACK by Mark (counterparty bot)
- Per-Mark buy/sell timing scatter on price
- Overlay of all Marks
- Spread / volume comparison stats between Marks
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

# ------- load -------
trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)

hg_trades = trades[trades.symbol == SYM].copy()
hg_prices = prices[prices["product"] == SYM].copy()

# Continuous time across days: each day is 1_000_000 ts wide in IMC sim
DAY_LEN = 1_000_000
hg_trades["t"] = hg_trades["day"].sub(1).mul(DAY_LEN) + hg_trades["timestamp"]
hg_prices["t"] = hg_prices["day"].sub(1).mul(DAY_LEN) + hg_prices["timestamp"]

MARKS = sorted(set(hg_trades.buyer.unique()) | set(hg_trades.seller.unique()))
print("Marks:", MARKS)

# Build a per-Mark side-tagged table.
# A trade where Mark is the BUYER -> Mark bought (side='buy')
# A trade where Mark is the SELLER -> Mark sold (side='sell')
def mark_view(mark):
    bought = hg_trades[hg_trades.buyer == mark].assign(side="buy", cpty=lambda x: x.seller)
    sold   = hg_trades[hg_trades.seller == mark].assign(side="sell", cpty=lambda x: x.buyer)
    return pd.concat([bought, sold], ignore_index=True).sort_values("t")

views = {m: mark_view(m) for m in MARKS}
for m, v in views.items():
    print(f"{m}: total={len(v):4d}  buys={(v.side=='buy').sum():4d}  sells={(v.side=='sell').sum():4d}")

# ------- per-Mark plots: buys vs sells over time, with mid for context -------
mid = hg_prices[["t", "mid_price"]].sort_values("t")

fig_all, ax_all = plt.subplots(figsize=(14, 6))
ax_all.plot(mid.t, mid.mid_price, color="#cccccc", lw=0.6, label="mid")
mark_colors = {"Mark 14": "#1f77b4", "Mark 22": "#d62728", "Mark 38": "#2ca02c"}

for m in MARKS:
    v = views[m]
    fig, ax = plt.subplots(figsize=(14, 6))
    ax.plot(mid.t, mid.mid_price, color="#cccccc", lw=0.6, label="mid")
    buys  = v[v.side == "buy"]
    sells = v[v.side == "sell"]
    ax.scatter(buys.t,  buys.price,  s=10, c="green", marker="^", alpha=0.6, label=f"{m} BUY ({len(buys)})")
    ax.scatter(sells.t, sells.price, s=10, c="red",   marker="v", alpha=0.6, label=f"{m} SELL ({len(sells)})")
    for d in DAYS[:-1]:
        ax.axvline(d * DAY_LEN, color="black", lw=0.5, ls="--", alpha=0.4)
    ax.set_title(f"{SYM} — {m} buys vs sells (R4 days 1-3)")
    ax.set_xlabel("timestamp (continuous across days)")
    ax.set_ylabel("price")
    ax.legend(loc="best")
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(OUT / f"hg_{m.replace(' ', '_')}_buy_sell.png", dpi=120)
    plt.close(fig)

    # overlay
    ax_all.scatter(buys.t,  buys.price,  s=8, c=mark_colors[m], marker="^", alpha=0.6,
                   label=f"{m} BUY")
    ax_all.scatter(sells.t, sells.price, s=8, c=mark_colors[m], marker="v", alpha=0.6,
                   label=f"{m} SELL")

for d in DAYS[:-1]:
    ax_all.axvline(d * DAY_LEN, color="black", lw=0.5, ls="--", alpha=0.4)
ax_all.set_title(f"{SYM} — all Marks overlay")
ax_all.set_xlabel("timestamp (continuous across days)")
ax_all.set_ylabel("price")
ax_all.legend(loc="best", ncol=2, fontsize=8)
ax_all.grid(alpha=0.2)
fig_all.tight_layout()
fig_all.savefig(OUT / "hg_all_marks_overlay.png", dpi=120)
plt.close(fig_all)

# ------- spread / volume context per Mark -------
# At each trade, attach the prevailing top-of-book spread + mid + bid/ask volumes
# from prices snapshot at the same (day, timestamp).
prices_idx = hg_prices.set_index(["day", "timestamp"])

def attach_book(df):
    df = df.copy()
    keys = list(zip(df.day, df.timestamp))
    rows = prices_idx.reindex(keys)
    df["bid1"] = rows["bid_price_1"].values
    df["ask1"] = rows["ask_price_1"].values
    df["bvol1"] = rows["bid_volume_1"].values
    df["avol1"] = rows["ask_volume_1"].values
    df["mid"]  = rows["mid_price"].values
    df["spread"] = df["ask1"] - df["bid1"]
    # how aggressive was the trade vs mid: positive means buyer paid premium (lifted offer)
    df["edge_vs_mid"] = np.where(df.side == "buy", df.price - df["mid"], df["mid"] - df.price)
    return df

stats_rows = []
for m in MARKS:
    v = attach_book(views[m])
    for side in ["buy", "sell"]:
        sub = v[v.side == side]
        if len(sub) == 0:
            continue
        stats_rows.append({
            "Mark": m,
            "side": side,
            "n": len(sub),
            "avg_qty": sub["quantity"].mean(),
            "med_qty": sub["quantity"].median(),
            "avg_spread": sub["spread"].mean(),
            "med_spread": sub["spread"].median(),
            "avg_edge_vs_mid": sub["edge_vs_mid"].mean(),
            "med_edge_vs_mid": sub["edge_vs_mid"].median(),
            "avg_price": sub["price"].mean(),
        })
stats = pd.DataFrame(stats_rows)
stats.to_csv(OUT / "hg_mark_stats.csv", index=False)
print("\nPer-Mark / per-side stats:")
print(stats.to_string(index=False))

# ------- visual: spread distribution + qty distribution by Mark -------
fig, axes = plt.subplots(1, 3, figsize=(18, 5))
for m in MARKS:
    v = attach_book(views[m])
    axes[0].hist(v["spread"].dropna(), bins=range(0, int(v.spread.max())+2),
                 alpha=0.5, label=m, color=mark_colors[m])
    axes[1].hist(v["quantity"], bins=range(0, int(v.quantity.max())+2),
                 alpha=0.5, label=m, color=mark_colors[m])
    axes[2].hist(v["edge_vs_mid"].dropna(), bins=40,
                 alpha=0.5, label=m, color=mark_colors[m])
axes[0].set_title("Spread at trade time"); axes[0].set_xlabel("ask1 - bid1"); axes[0].legend()
axes[1].set_title("Trade quantity"); axes[1].set_xlabel("qty"); axes[1].legend()
axes[2].set_title("Edge vs mid (positive = aggressive)"); axes[2].set_xlabel("price - mid (signed by side)"); axes[2].legend()
for a in axes:
    a.grid(alpha=0.2)
fig.suptitle(f"{SYM} — Mark spread / volume / edge profiles")
fig.tight_layout()
fig.savefig(OUT / "hg_mark_spread_qty_edge.png", dpi=120)
plt.close(fig)

# ------- inventory path per Mark (cumulative net position) -------
fig, ax = plt.subplots(figsize=(14, 5))
for m in MARKS:
    v = views[m].sort_values("t").copy()
    v["signed"] = np.where(v.side == "buy", v.quantity, -v.quantity)
    v["cum"] = v["signed"].cumsum()
    ax.plot(v.t, v.cum, label=m, color=mark_colors[m], lw=1.0)
for d in DAYS[:-1]:
    ax.axvline(d * DAY_LEN, color="black", lw=0.5, ls="--", alpha=0.4)
ax.axhline(0, color="black", lw=0.4)
ax.set_title(f"{SYM} — cumulative net inventory by Mark (buys+, sells-)")
ax.set_xlabel("timestamp")
ax.set_ylabel("cumulative qty")
ax.legend()
ax.grid(alpha=0.2)
fig.tight_layout()
fig.savefig(OUT / "hg_mark_inventory.png", dpi=120)
plt.close(fig)

print("\nWrote outputs to:", OUT)
for p in sorted(OUT.iterdir()):
    print(" ", p.name)
