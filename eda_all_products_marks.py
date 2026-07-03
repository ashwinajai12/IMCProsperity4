"""
Per-Mark behavioral scan across all R4 products.

For each product / each Mark / each side, compute:
  - n trades
  - mean edge_vs_mid_now (positive = aggressive taker; negative = passive maker)
  - std of edge (very low std + high mean = "deterministic taker" -> exploitable)
  - mean spread at trade time
  - flag: does this Mark look like a "Mark 38" (price-blind taker)?

Output:
  - per-product summary table printed to stdout
  - a CSV with all (product, mark, side) rows
  - a flagged "exploitable taker" list at the end
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_all"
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

# index price snapshots
p_idx = prices.set_index(["day", "timestamp", "product"])

PRODUCTS = sorted(trades.symbol.unique())
print(f"Products: {PRODUCTS}\n")

def mid_at(day, ts, prod):
    if (day, ts, prod) not in p_idx.index:
        return None, None, None
    r = p_idx.loc[(day, ts, prod)]
    bid1 = r.bid_price_1
    ask1 = r.ask_price_1
    if pd.isna(bid1) or pd.isna(ask1):
        return None, None, None
    mid = (bid1 + ask1) / 2.0
    return mid, ask1 - bid1, (bid1, ask1)

rows = []
for prod in PRODUCTS:
    sub = trades[trades.symbol == prod]
    if len(sub) == 0:
        continue
    marks = sorted(set(sub.buyer.unique()) | set(sub.seller.unique()))
    for m in marks:
        for side in ["buy", "sell"]:
            tdf = sub[sub.buyer == m] if side == "buy" else sub[sub.seller == m]
            if len(tdf) == 0:
                continue
            edges, spreads = [], []
            for _, r in tdf.iterrows():
                mid, sp, _ = mid_at(r.day, r.timestamp, prod)
                if mid is None:
                    continue
                edge = (r.price - mid) if side == "buy" else (mid - r.price)
                edges.append(edge); spreads.append(sp)
            if not edges:
                continue
            edges = np.array(edges); spreads = np.array(spreads)
            rows.append({
                "product": prod, "mark": m, "side": side,
                "n": len(edges),
                "edge_mean": edges.mean(),
                "edge_std": edges.std(ddof=1) if len(edges) > 1 else 0.0,
                "spread_mean": spreads.mean(),
                "edge_minus_halfspread": edges.mean() - spreads.mean()/2.0,
                "qty_mean": tdf.quantity.mean(),
            })
df = pd.DataFrame(rows)
df.to_csv(OUT / "per_product_mark_summary.csv", index=False)

# Print product-by-product table
for prod in PRODUCTS:
    sub = df[df["product"] == prod]
    if sub.empty:
        continue
    total = sub.n.sum()
    print(f"\n=== {prod}  (total {total} trades) ===")
    out = sub.copy()
    out["edge_mean"] = out["edge_mean"].round(2)
    out["edge_std"]  = out["edge_std"].round(3)
    out["spread_mean"] = out["spread_mean"].round(2)
    out["edge_minus_halfspread"] = out["edge_minus_halfspread"].round(3)
    print(out[["mark","side","n","edge_mean","edge_std","spread_mean","qty_mean","edge_minus_halfspread"]].to_string(index=False))

# Identify "exploitable takers" — Marks that pay positive edge with low variance
print("\n" + "="*80)
print("FLAGGED: deterministic takers (high mean edge, low std, n>=20)")
print("="*80)
flagged = df[(df.edge_mean > 0) & (df.edge_std < 0.5) & (df.n >= 20)].copy()
flagged = flagged.sort_values(["product", "edge_mean"], ascending=[True, False])
if flagged.empty:
    print("(none)")
else:
    for _, r in flagged.iterrows():
        print(f"  {r['product']:25s} {r['mark']:10s} {r['side']:4s} "
              f"n={int(r.n):4d} edge={r.edge_mean:+.2f}  std={r.edge_std:.3f}  "
              f"half_sp={r.spread_mean/2:.2f}  qty~{r.qty_mean:.1f}")

# Also flag MAKERS — negative-edge bots with low std (whose flow we'd undercut)
print("\nFLAGGED: deterministic makers (negative edge, low std, n>=20)")
makers = df[(df.edge_mean < 0) & (df.edge_std < 0.5) & (df.n >= 20)].copy()
makers = makers.sort_values(["product", "edge_mean"])
for _, r in makers.iterrows():
    print(f"  {r['product']:25s} {r['mark']:10s} {r['side']:4s} "
          f"n={int(r.n):4d} edge={r.edge_mean:+.2f}  std={r.edge_std:.3f}  "
          f"half_sp={r.spread_mean/2:.2f}  qty~{r.qty_mean:.1f}")

# Per-product exploitable-pnl estimate: takers' total paid edge
print("\n" + "="*80)
print("ESTIMATED MAKER RENT per product (sum of taker edge × n × qty)")
print("="*80)
takers = df[(df.edge_mean > 0) & (df.edge_std < 0.5) & (df.n >= 20)]
rent = (takers.assign(rent=lambda x: x.edge_mean * x.n * x.qty_mean)
              .groupby("product")["rent"].sum().sort_values(ascending=False))
print(rent.round(0).to_string())
print(f"\nWrote: {OUT/'per_product_mark_summary.csv'}")
