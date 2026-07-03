"""
Stage 1: Per-Mark distributional fingerprints across all R4 products.

For each (product, Mark, side):
  - quantity distribution (mode? variance? specific values?)
  - inter-arrival time distribution (Poisson? scheduled? bursty?)
  - price-relative-to-mid (deterministic? distribution?)

Goal: identify which bots are STOCHASTIC (random within target distribution)
vs SCHEDULED (deterministic timing) vs CONDITIONAL (price/state-driven).
"""
import pandas as pd
import numpy as np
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
trades["t"] = trades["day"].sub(1).mul(DAY_LEN) + trades["timestamp"]

PRODUCTS = sorted(trades.symbol.unique())

# Add same-ts mid for each trade
mids = (prices.set_index(["day","timestamp","product"])["mid_price"])

def attach_mid(df):
    keys = list(zip(df.day, df.timestamp, df.symbol))
    rows = mids.reindex(keys).values
    df = df.copy()
    df["mid"] = rows
    return df

trades = attach_mid(trades)


def fingerprint(prod):
    """Return per-Mark per-side fingerprint table for a product."""
    sub = trades[trades.symbol == prod]
    if len(sub) < 5: return None
    rows = []
    marks = sorted(set(sub.buyer.unique()) | set(sub.seller.unique()))
    for m in marks:
        for side, df in [("buy", sub[sub.buyer == m]), ("sell", sub[sub.seller == m])]:
            if len(df) < 2: continue
            df = df.sort_values("t")
            iats = np.diff(df["t"].values)  # inter-arrivals across days (continuous)
            qty = df["quantity"].values
            edge = np.where(side == "buy", df["price"] - df["mid"], df["mid"] - df["price"])
            edge = edge[~np.isnan(edge)]
            rows.append({
                "product": prod, "mark": m, "side": side, "n": len(df),
                "qty_mode": int(pd.Series(qty).mode().iloc[0]) if len(qty) else 0,
                "qty_mean": qty.mean(), "qty_std": qty.std(ddof=1) if len(qty) > 1 else 0,
                "qty_unique": len(np.unique(qty)),
                "iat_mean": iats.mean() if len(iats) else 0,
                "iat_std": iats.std(ddof=1) if len(iats) > 1 else 0,
                "iat_cv": (iats.std(ddof=1) / iats.mean()) if len(iats) > 1 and iats.mean() > 0 else 0,
                # cv (coefficient of variation): 1.0 = Poisson, 0 = constant interval
                "edge_mean": edge.mean() if len(edge) else 0,
                "edge_std": edge.std(ddof=1) if len(edge) > 1 else 0,
            })
    return pd.DataFrame(rows)


print("="*100)
print("PER-MARK FINGERPRINTS (qty + inter-arrival + edge stats)")
print("="*100)
all_rows = []
for p in PRODUCTS:
    fp = fingerprint(p)
    if fp is None: continue
    all_rows.append(fp)
big = pd.concat(all_rows, ignore_index=True)
big.to_csv(OUT / "fingerprints.csv", index=False)

# Print compact view, focused on HG and VEF (highest volume)
for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"]:
    fp = big[big["product"] == prod]
    if fp.empty: continue
    print(f"\n--- {prod} ---")
    cols = ["mark","side","n","qty_mode","qty_mean","qty_std","qty_unique",
            "iat_mean","iat_std","iat_cv","edge_mean","edge_std"]
    show = fp[cols].copy()
    for c in ["qty_mean","qty_std","iat_mean","iat_std","iat_cv","edge_mean","edge_std"]:
        show[c] = show[c].round(2)
    print(show.to_string(index=False))

# Cross-product summary: which marks have the lowest qty_std (most deterministic) per product?
print("\n" + "="*100)
print("BOT TYPOLOGY SUMMARY")
print("="*100)
print("\nLow qty_std + low iat_cv = SCHEDULED (deterministic)")
print("High qty_std + high iat_cv ≈ 1.0 = STOCHASTIC (Poisson-like)")
print("Low edge_std = price-deterministic (rule-based pricing)")
print("\nCOEFFICIENT-OF-VARIATION (iat_cv) interpretation:")
print("  cv ≈ 0   : perfectly periodic (scheduled)")
print("  cv ≈ 1   : Poisson process (random)")
print("  cv >> 1  : bursty / clustered\n")

# Sort all rows by iat_cv to spot scheduled bots
print("Most schedule-like (lowest iat_cv) — n>=20:")
sorted_sched = big[big.n >= 20].sort_values("iat_cv").head(15)
print(sorted_sched[["product","mark","side","n","iat_cv","iat_mean","qty_unique","edge_std"]].round(2).to_string(index=False))

print("\nMost stochastic (iat_cv near 1) — n>=20:")
near1 = big[big.n >= 20].copy()
near1["dist1"] = (near1["iat_cv"] - 1).abs()
near1 = near1.sort_values("dist1").head(15)
print(near1[["product","mark","side","n","iat_cv","iat_mean","qty_unique","edge_std"]].round(2).to_string(index=False))


# Histograms — one figure per (Mark, product, qty + IAT) for the HG and VEF marks
import matplotlib.pyplot as plt
for prod in ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"]:
    sub = trades[trades.symbol == prod]
    marks = sorted(set(sub.buyer.unique()) | set(sub.seller.unique()))
    fig, axes = plt.subplots(2, len(marks), figsize=(4*len(marks), 7))
    if len(marks) == 1: axes = axes.reshape(2, 1)
    for i, m in enumerate(marks):
        df = pd.concat([sub[sub.buyer == m].assign(side="buy"),
                        sub[sub.seller == m].assign(side="sell")])
        if df.empty: continue
        df = df.sort_values("t")
        iats = np.diff(df["t"].values)
        # qty hist
        ax = axes[0, i]
        ax.hist(df.quantity, bins=range(int(df.quantity.min()), int(df.quantity.max())+2),
                edgecolor="black")
        ax.set_title(f"{m}\nqty (n={len(df)})")
        ax.set_yscale("log")
        # iat hist (log-x)
        ax = axes[1, i]
        if len(iats) > 0:
            ax.hist(iats, bins=50, edgecolor="black")
            ax.set_xscale("log"); ax.set_yscale("log")
        ax.set_title(f"inter-arrival (cv={iats.std()/iats.mean():.2f})" if len(iats) > 1 else "")
        ax.set_xlabel("ticks")
    fig.suptitle(f"{prod} — bot fingerprints")
    fig.tight_layout()
    fig.savefig(OUT / f"fingerprints_{prod}.png", dpi=120)
    plt.close(fig)

print(f"\nWrote: {OUT/'fingerprints.csv'} and per-product histograms")
