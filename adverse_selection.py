"""Adverse-selection analysis per product (corrected).

For every tick, simulate two hypothetical passive fills:
  - We buy 1 unit at best_bid (passive bid filled). Close 20 ticks later at mid.
    Per-fill PnL: future_mid - bid. Positive = favorable, negative = toxic.
  - We sell 1 unit at best_ask. Close 20 ticks later at mid.
    Per-fill PnL: ask - future_mid. Positive = favorable, negative = toxic.

If the product mean-reverts within 20 ticks, both buy and sell fills capture
the full half-spread and PnL ≈ half-spread per fill. If the product trends
hard, one side captures > half-spread and the other goes deeply toxic.

The product is good for MM iff BOTH buy_pnl and sell_pnl are positive.
The "weakest side" tells us which direction is dangerous.
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DATA = ROOT / "imc-prosperity-4/data/round5"

H = 20  # close-out horizon in ticks


def analyze_day(day):
    df = pd.read_csv(DATA / f"prices_round_5_day_{day}.csv", sep=";")
    df = df.sort_values(["product", "timestamp"]).reset_index(drop=True)
    rows = []
    for product, sub in df.groupby("product", sort=False):
        sub = sub.reset_index(drop=True)
        bid = sub["bid_price_1"].astype(float).to_numpy()
        ask = sub["ask_price_1"].astype(float).to_numpy()
        mid = sub["mid_price"].astype(float).to_numpy()
        spread = ask - bid

        if np.isnan(mid).any() or len(mid) < 200:
            continue

        future_mid = np.concatenate([mid[H:], np.full(H, np.nan)])

        # Per-fill PnL: buy at bid, close at future_mid
        buy_pnl = future_mid - bid
        # Per-fill PnL: sell at ask, close at future_mid
        sell_pnl = ask - future_mid
        # mid-vol (RMS of H-tick changes)
        mid_change = future_mid - mid
        rms_drift = float(np.sqrt(np.nanmean(mid_change ** 2)))
        net_drift = float(np.nanmean(mid_change))

        rows.append({
            "product": product,
            "day": day,
            "n": int(np.sum(~np.isnan(buy_pnl))),
            "avg_spread": float(np.nanmean(spread)),
            "buy_pnl": float(np.nanmean(buy_pnl)),
            "sell_pnl": float(np.nanmean(sell_pnl)),
            "weakest_side": float(min(np.nanmean(buy_pnl), np.nanmean(sell_pnl))),
            "two_side_pnl": float(np.nanmean(buy_pnl) + np.nanmean(sell_pnl)),
            "rms_drift": rms_drift,
            "net_drift": net_drift,
            "spread_to_drift": float(np.nanmean(spread) / max(rms_drift, 1e-9)),
        })
    return rows


all_rows = []
for d in [2, 3, 4]:
    all_rows.extend(analyze_day(d))

df = pd.DataFrame(all_rows)
agg = df.groupby("product").agg({
    "avg_spread": "mean",
    "buy_pnl": "mean", "sell_pnl": "mean",
    "weakest_side": "mean", "two_side_pnl": "mean",
    "rms_drift": "mean", "net_drift": "mean",
    "spread_to_drift": "mean",
}).reset_index()

# Rank by weakest side (most asymmetric/toxic products surface)
agg = agg.sort_values("weakest_side", ascending=False).reset_index(drop=True)

print(f"\n=== ADVERSE SELECTION at h={H} ticks (3-day average) ===")
print(f"{'rank':>4}  {'product':<32}  {'spread':>7}  {'buy_pnl':>8}  {'sell_pnl':>9}  {'weak':>7}  {'2-way':>7}  {'sp/drift':>9}")
print("-" * 100)
for i, r in agg.iterrows():
    flag = " *TOXIC*" if r["weakest_side"] < 0 else ""
    print(f"{i+1:>4}  {r['product']:<32}  {r['avg_spread']:>7.2f}  {r['buy_pnl']:>+8.2f}  {r['sell_pnl']:>+9.2f}  {r['weakest_side']:>+7.2f}  {r['two_side_pnl']:>+7.2f}  {r['spread_to_drift']:>9.2f}{flag}")

# Toxic flag: weakest_side < 0 means one side is unprofitable on average
print("\n" + "=" * 100)
toxic = agg[agg["weakest_side"] < 0]
print(f"TOXIC products (weakest side < 0 — MM exposed on one direction): {len(toxic)}")
for _, r in toxic.iterrows():
    side = "buy" if r["buy_pnl"] < 0 else "sell"
    print(f"  {r['product']:<32}  {side}-fill avg PnL = ${min(r['buy_pnl'], r['sell_pnl']):+.2f}/fill  net_drift={r['net_drift']:+.2f}")

print("\n" + "=" * 100)
print("HEALTHY products (both sides positive, capturing > 80% of theoretical half-spread)")
print("=" * 100)
healthy = agg[(agg["buy_pnl"] > agg["avg_spread"] * 0.4) & (agg["sell_pnl"] > agg["avg_spread"] * 0.4)]
print(f"Count: {len(healthy)}")
for _, r in healthy.iterrows():
    print(f"  {r['product']:<32}  buy=${r['buy_pnl']:+.2f}  sell=${r['sell_pnl']:+.2f}  (half-spread theory=${r['avg_spread']/2:.2f})")

out = ROOT / "adverse_selection_results.csv"
agg.to_csv(out, index=False)
print(f"\nFull table saved: {out}")
