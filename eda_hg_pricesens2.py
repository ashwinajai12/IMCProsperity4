"""
Cleaner price-sensitivity test for Mark 38, using SAME-timestamp book.

Question: when the spread is < 16 (someone is inside Mark 14), does
Mark 38 lift the inside (price-blind) or skip and wait for spread=16
(price-targeting)?

If price-blind: when same-ts spread = 8, Mark 38's `price - mid_now`
will be ~+4 (half of 8), not +8.

If price-targeting: `price - mid_now` will be ~+8 even when spread is 8,
which is impossible (no ask above mid+4 if spread is 8) — meaning Mark 38
just doesn't trade at those snapshots.
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DAYS = [1, 2, 3]
SYM = "HYDROGEL_PACK"

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)

hg_t = trades[trades.symbol == SYM].copy()
hg_p = prices[prices["product"] == SYM].copy()
p_idx = hg_p.set_index(["day", "timestamp"])

def book_now(day, ts):
    if (day, ts) not in p_idx.index:
        return None
    r = p_idx.loc[(day, ts)]
    return {"bid1": r.bid_price_1, "ask1": r.ask_price_1, "mid": r.mid_price,
            "spread": r.ask_price_1 - r.bid_price_1}

def mark38_table():
    rows = []
    sub = hg_t[(hg_t.buyer == "Mark 38") | (hg_t.seller == "Mark 38")]
    for _, r in sub.iterrows():
        b = book_now(r.day, r.timestamp)
        if b is None:
            continue
        side = "buy" if r.buyer == "Mark 38" else "sell"
        edge = (r.price - b["mid"]) if side == "buy" else (b["mid"] - r.price)
        rows.append({"day": r.day, "ts": r.timestamp, "side": side, "price": r.price,
                     "qty": r.quantity, "mid": b["mid"], "spread_now": b["spread"],
                     "edge_vs_mid_now": edge})
    return pd.DataFrame(rows)

df = mark38_table()
print(f"Mark 38 trades with valid same-ts book: {len(df)}")

print("\nspread_now distribution:")
print(df.spread_now.value_counts().sort_index().to_string())

print("\nedge_vs_mid_now (same-ts) by spread_now bucket:")
out = (df.groupby("spread_now")["edge_vs_mid_now"]
         .agg(["count", "mean", "median", "std", "min", "max"])
         .round(3))
print(out.to_string())

print("\nFor each bucket: also show same-ts half-spread (= spread_now/2):")
out["half_spread"] = out.index / 2
out["edge - half_spread"] = (out["mean"] - out["half_spread"]).round(3)
print(out[["count", "mean", "half_spread", "edge - half_spread"]].to_string())

# Bottom line: if `mean edge` ~= `half_spread` in every bucket, Mark 38 is
# lifting the inside (price-blind). If `mean edge` is always ~8 regardless,
# Mark 38 is price-targeting.

print("\n--- INTERPRETATION ---")
for sp in sorted(df.spread_now.unique()):
    sub = df[df.spread_now == sp]
    expected_blind = sp / 2
    expected_target = 8
    actual = sub.edge_vs_mid_now.mean()
    diff_blind = abs(actual - expected_blind)
    diff_target = abs(actual - expected_target)
    verdict = "PRICE-BLIND" if diff_blind < diff_target else "PRICE-TARGETING"
    print(f"  spread_now={sp:2d} (n={len(sub):3d}): edge={actual:+.2f}  "
          f"vs blind={expected_blind:.1f} vs target={expected_target} -> {verdict}")
