"""
Price-sensitivity test for Mark 38 on HYDROGEL_PACK.

Question: when Mark 38 trades, do they always lift/hit the INSIDE quote
(price-blind taker), or do they always trade at exactly mid +/- 8
(price-targeting taker)?

Method:
  - For each Mark 38 trade, attach the prevailing book (use the snapshot
    at the SAME timestamp; in IMC the snapshot is post-trade, but bid1/ask1
    of the resting maker is unchanged unless his quote was the only one).
  - Also use the PREVIOUS snapshot (ts - 100) as a clean pre-trade book.
  - Check:
      A) Did Mark 38 trade at inside_ask (buy) / inside_bid (sell)?
      B) Did Mark 38 trade at exactly mid +/- 8?
      C) When the pre-trade BBO spread was less than 16, did Mark 38 still
         trade at the inside, or skip?

Also check Mark 22's footprint as a third data point.
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_hydrogel"

DAYS = [1, 2, 3]
SYM = "HYDROGEL_PACK"
TICK = 100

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

# Index price snapshots for fast lookup
p_idx = hg_p.set_index(["day", "timestamp"])

def book(day, ts):
    if (day, ts) in p_idx.index:
        r = p_idx.loc[(day, ts)]
        return {"bid1": r.bid_price_1, "ask1": r.ask_price_1,
                "bid2": r.bid_price_2, "ask2": r.ask_price_2,
                "bvol1": r.bid_volume_1, "avol1": r.ask_volume_1,
                "mid": r.mid_price}
    return None

# Build trade-level table with both same-ts and previous-ts books
def annotate(mark_filter):
    rows = []
    sub = hg_t[(hg_t.buyer == mark_filter) | (hg_t.seller == mark_filter)]
    for _, r in sub.iterrows():
        side = "buy" if r.buyer == mark_filter else "sell"
        b_now  = book(r.day, r.timestamp)
        b_prev = book(r.day, r.timestamp - TICK)
        if b_now is None:
            continue
        rows.append({
            "day": r.day, "ts": r.timestamp, "side": side, "price": r.price, "qty": r.quantity,
            "bid1_now": b_now["bid1"], "ask1_now": b_now["ask1"], "mid_now": b_now["mid"],
            "spread_now": b_now["ask1"] - b_now["bid1"],
            "bid1_prev": b_prev["bid1"] if b_prev else np.nan,
            "ask1_prev": b_prev["ask1"] if b_prev else np.nan,
            "mid_prev":  b_prev["mid"]  if b_prev else np.nan,
            "spread_prev": (b_prev["ask1"] - b_prev["bid1"]) if b_prev else np.nan,
        })
    return pd.DataFrame(rows)

print("="*70)
for m in ["Mark 38", "Mark 14", "Mark 22"]:
    df = annotate(m)
    if len(df) == 0:
        continue
    print(f"\n--- {m} ({len(df)} trades) ---")
    # spread distribution at the PREVIOUS snapshot (cleaner pre-trade book)
    print("pre-trade spread (ts-100) distribution:")
    print(df["spread_prev"].value_counts().sort_index().to_string())

    # Same-ts spread distribution
    print("\nsame-ts spread distribution:")
    print(df["spread_now"].value_counts().sort_index().to_string())

    # Did Mark trade exactly at mid ± 8?
    df["delta_mid"] = df.price - df.mid_prev
    print("\nprice - mid_prev distribution:")
    print(df["delta_mid"].value_counts().sort_index().to_string())

    # Did Mark trade at the inside?
    buys  = df[df.side == "buy"].copy()
    sells = df[df.side == "sell"].copy()
    if len(buys):
        buys["at_inside"]    = (buys.price == buys.ask1_prev)
        buys["price_minus_inside"] = buys.price - buys.ask1_prev
        print(f"\n  BUYS: at-inside (price==ask1_prev)? {buys.at_inside.mean()*100:.1f}% of {len(buys)}")
        print(f"  BUYS: price - ask1_prev distribution:")
        print(buys.price_minus_inside.value_counts().sort_index().to_string())
    if len(sells):
        sells["at_inside"]   = (sells.price == sells.bid1_prev)
        sells["price_minus_inside"] = sells.price - sells.bid1_prev
        print(f"\n  SELLS: at-inside (price==bid1_prev)? {sells.at_inside.mean()*100:.1f}% of {len(sells)}")
        print(f"  SELLS: price - bid1_prev distribution:")
        print(sells.price_minus_inside.value_counts().sort_index().to_string())

# CRITICAL TEST: did Mark 38 ever trade when prev-spread < 16?
print("\n" + "="*70)
print("CRITICAL: Mark 38 trades partitioned by pre-trade spread")
df38 = annotate("Mark 38")
df38["delta_mid"] = df38.price - df38.mid_prev
df38["edge"] = np.where(df38.side == "buy",
                        df38.price - df38.mid_prev,
                        df38.mid_prev - df38.price)
buckets = [(df38.spread_prev < 16, "prev-spread < 16"),
           (df38.spread_prev == 16, "prev-spread = 16"),
           (df38.spread_prev > 16, "prev-spread > 16")]
for mask, name in buckets:
    sub = df38[mask]
    if len(sub) == 0:
        print(f"  {name}: n=0")
        continue
    avg_edge = sub.edge.mean()
    avg_half_spread_then = (sub.spread_prev / 2).mean()
    inside_match = (
        ((sub.side == "buy")  & (sub.price == sub.ask1_prev)) |
        ((sub.side == "sell") & (sub.price == sub.bid1_prev))
    ).mean() * 100
    print(f"  {name}: n={len(sub):4d} | mean signed edge vs mid = {avg_edge:+.3f} "
          f"| mean half-spread = {avg_half_spread_then:.2f} "
          f"| % at inside = {inside_match:.1f}%")

# How often does the BBO spread go below 16 at all (across snapshots)?
hg_p2 = hg_p.copy()
hg_p2["spread"] = hg_p2.ask_price_1 - hg_p2.bid_price_1
print(f"\nOverall spread distribution across all HG snapshots (n={len(hg_p2)}):")
print(hg_p2["spread"].value_counts().sort_index().head(20).to_string())
print(f"\n  fraction snapshots with spread<16: {(hg_p2.spread<16).mean()*100:.2f}%")
print(f"  fraction snapshots with spread=16: {(hg_p2.spread==16).mean()*100:.2f}%")
