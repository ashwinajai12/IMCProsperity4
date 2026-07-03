"""
EDA: Mark 67 on VELVETFRUIT_EXTRACT — relationship to Mark 22 and Mark 49.

Hypothesis to test: Mark 67 is a taker (analogous to Mark 38/Mark 55) whose
flow is being absorbed by Mark 22 / Mark 49 as makers. If true, undercutting
Mark 22/49 could capture Mark 67's flow.

Sections:
  A. Counterparty analysis — when Mark 67 BUYS, who is on the SELL side?
                              when Mark 67 SELLS, who is on the BUY side?
  B. Per-trade book context — at the moment of a Mark 67 trade, where is the
                              BBO and what's the spread?
  C. Time alignment — do Mark 67 trades cluster around Mark 22 / Mark 49 quotes?
  D. Reversion (fade) test — after a Mark 67 print, does mid revert?
  E. Undercut math — if Mark 22/49 are the inside makers, what edge would
                     an undercutter capture?
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_vef"
OUT.mkdir(exist_ok=True)

DAYS = [1, 2, 3]
SYM = "VELVETFRUIT_EXTRACT"
TICK = 100
DAY_LEN = 1_000_000

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)

vef_t = trades[trades.symbol == SYM].copy()
vef_p = prices[prices["product"] == SYM].copy()
vef_t["t"] = vef_t["day"].sub(1).mul(DAY_LEN) + vef_t["timestamp"]
vef_p["t"] = vef_p["day"].sub(1).mul(DAY_LEN) + vef_p["timestamp"]
p_idx = vef_p.set_index(["day","timestamp"])

print(f"VEF total trades 3-day: {len(vef_t)}")
print(f"all marks involved: {sorted(set(vef_t.buyer.unique()) | set(vef_t.seller.unique()))}\n")

# ─── A. Counterparty analysis ─────────────────────────────────────────────
print("="*70)
print("A. COUNTERPARTY MATRIX (rows=buyer, cols=seller, value=trade count)")
print("="*70)
matrix = vef_t.groupby(["buyer","seller"]).size().unstack(fill_value=0)
print(matrix.to_string())

print("\n--- Mark 67 specifically ---")
m67_buys  = vef_t[vef_t.buyer == "Mark 67"]
m67_sells = vef_t[vef_t.seller == "Mark 67"]
print(f"Mark 67 BUYS: {len(m67_buys)} trades — sellers were:")
print(m67_buys.seller.value_counts().to_string())
print(f"\nMark 67 SELLS: {len(m67_sells)} trades — buyers were:")
print(m67_sells.buyer.value_counts().to_string() if len(m67_sells) else "  (none)")

print("\n--- Mark 22 sell counterparties on VEF ---")
m22_sells = vef_t[vef_t.seller == "Mark 22"]
print(f"Mark 22 sells: {len(m22_sells)} — buyers:")
print(m22_sells.buyer.value_counts().to_string())

print("\n--- Mark 49 sell counterparties on VEF ---")
m49_sells = vef_t[vef_t.seller == "Mark 49"]
print(f"Mark 49 sells: {len(m49_sells)} — buyers:")
print(m49_sells.buyer.value_counts().to_string())

# ─── B. Per-trade book context for Mark 67 ───────────────────────────────
def book_at(day, ts):
    if (day, ts) not in p_idx.index:
        return None
    r = p_idx.loc[(day, ts)]
    return {"bid1": r.bid_price_1, "ask1": r.ask_price_1, "mid": r.mid_price,
            "spread": r.ask_price_1 - r.bid_price_1,
            "bvol1": r.bid_volume_1, "avol1": r.ask_volume_1}

print("\n" + "="*70)
print("B. WHERE IS THE BOOK WHEN MARK 67 TRADES?")
print("="*70)

def annotate(df, side):
    rows = []
    for _, r in df.iterrows():
        b = book_at(r.day, r.timestamp)
        if b is None:
            continue
        edge = (r.price - b["mid"]) if side == "buy" else (b["mid"] - r.price)
        rows.append({"day": r.day, "ts": r.timestamp, "price": r.price, "qty": r.quantity,
                     "bid1": b["bid1"], "ask1": b["ask1"], "mid": b["mid"],
                     "spread": b["spread"], "edge_vs_mid": edge,
                     "lifted_inside_ask": int(r.price == b["ask1"]),
                     "hit_inside_bid":   int(r.price == b["bid1"]),
                     "buyer": r.buyer, "seller": r.seller})
    return pd.DataFrame(rows)

m67b = annotate(m67_buys, "buy")
print(f"\nMark 67 BUYS — book context (n={len(m67b)}):")
print(f"  spread distribution at trade time:")
print(m67b.spread.value_counts().sort_index().to_string())
print(f"\n  edge_vs_mid distribution:")
print(m67b.edge_vs_mid.value_counts().sort_index().to_string())
print(f"\n  Lifted inside ask? {m67b.lifted_inside_ask.mean()*100:.1f}% of trades")
print(f"  Mean edge_vs_mid: {m67b.edge_vs_mid.mean():+.3f} (std {m67b.edge_vs_mid.std():.3f})")

# Is the half-spread = edge?
print("\n  edge_vs_mid by spread bucket (clean price-blind test):")
for sp in sorted(m67b.spread.unique()):
    sub = m67b[m67b.spread == sp]
    print(f"    spread={sp:>4.1f}  n={len(sub):>3}  edge={sub.edge_vs_mid.mean():+.3f}  "
          f"std={sub.edge_vs_mid.std():.3f}  half={sp/2:.2f}")

# ─── C. Time alignment between Mark 67 buys and Mark 22/49 sells ─────────
print("\n" + "="*70)
print("C. TIME ALIGNMENT")
print("="*70)

# Are Mark 67 buys synchronous with Mark 22/49 sells (same ts, same day)?
m67_ts = set(zip(m67_buys.day, m67_buys.timestamp))
m22s_ts = set(zip(m22_sells.day, m22_sells.timestamp))
m49s_ts = set(zip(m49_sells.day, m49_sells.timestamp))
both_2249 = m22s_ts | m49s_ts
print(f"Mark 67 buy timestamps: {len(m67_ts)} unique")
print(f"Mark 22 sell timestamps: {len(m22s_ts)}")
print(f"Mark 49 sell timestamps: {len(m49s_ts)}")
print(f"Mark 67-buy timestamps that ALSO have Mark 22 sell: {len(m67_ts & m22s_ts)}")
print(f"Mark 67-buy timestamps that ALSO have Mark 49 sell: {len(m67_ts & m49s_ts)}")
print(f"Mark 67-buy timestamps with EITHER 22 or 49 selling at same ts: {len(m67_ts & both_2249)}")
print(f"  (this is the synchronicity rate: {len(m67_ts & both_2249)/max(1,len(m67_ts))*100:.1f}%)")

# ─── D. Reversion test on Mark 67 prints ─────────────────────────────────
print("\n" + "="*70)
print("D. REVERSION (FADE) TEST FOR MARK 67")
print("="*70)
LAGS = [1, 5, 10, 20, 50, 100]

mid_by_day = {d: vef_p[vef_p.day == d].set_index("timestamp")["mid_price"].sort_index() for d in DAYS}
def mid_at(day, ts):
    s = mid_by_day[day]
    if ts in s.index: return s.loc[ts]
    pos = s.index.searchsorted(ts, side="right") - 1
    return s.iloc[pos] if pos >= 0 else np.nan

def fade_curve(df, side):
    rows = []
    for lag in LAGS:
        v = []
        for _, r in df.iterrows():
            future_ts = r.ts + lag * TICK
            if future_ts >= 1_000_000: continue
            mf = mid_at(r.day, future_ts)
            if pd.isna(mf): continue
            if side == "buy":
                v.append(r.price - mf)
            else:
                v.append(mf - r.price)
        if v:
            v = np.array(v)
            t = v.mean() / (v.std(ddof=1)/np.sqrt(len(v))) if v.std(ddof=1) > 0 else float('nan')
            rows.append({"lag": lag, "n": len(v), "mean_fade": v.mean(),
                         "std": v.std(ddof=1), "t": t, "win": (v>0).mean()})
    return pd.DataFrame(rows)

print("\nFading Mark 67 buys (would-be: sell at their print, exit at mid+lag):")
print(fade_curve(m67b, "buy").round(3).to_string(index=False))
m67s = annotate(m67_sells, "sell") if len(m67_sells) else pd.DataFrame()
if len(m67s):
    print("\nFading Mark 67 sells:")
    print(fade_curve(m67s, "sell").round(3).to_string(index=False))

# Compare with fading Mark 22 sells / Mark 49 sells (the CURRENT makers)
m22s_ann = annotate(m22_sells, "sell")
m49s_ann = annotate(m49_sells, "sell")
print("\nFor comparison — fading Mark 22 sells (would lose money if they're makers):")
print(fade_curve(m22s_ann, "sell").round(3).to_string(index=False))
print("\nFading Mark 49 sells:")
print(fade_curve(m49s_ann, "sell").round(3).to_string(index=False))

# ─── E. Undercut math ────────────────────────────────────────────────────
print("\n" + "="*70)
print("E. UNDERCUT FEASIBILITY")
print("="*70)
print(f"\nMark 67 buys n={len(m67b)} × avg qty {m67b.qty.mean():.2f}")
print(f"  Mean edge vs mid: +{m67b.edge_vs_mid.mean():.2f}")
print(f"  Total edge paid (m67_n × m67_qty × m67_edge):")
total_rent = len(m67b) * m67b.qty.mean() * m67b.edge_vs_mid.mean()
print(f"  ≈ ${total_rent:.0f} over 3 days = ~${total_rent/3:.0f}/day in maker rent")

# Where is Mark 67 trading vs Mark 22's quote (when both exist)?
# At each Mark 67 buy timestamp, was Mark 22 selling at the SAME price?
m22_sells_ts_price = m22_sells.set_index(["day","timestamp"])["price"].to_dict()
m67_buys_at_m22_price = []
for _, r in m67_buys.iterrows():
    key = (r.day, r.timestamp)
    if key in m22_sells_ts_price:
        m67_buys_at_m22_price.append(r.price == m22_sells_ts_price[key])
hit_count = sum(m67_buys_at_m22_price)
total_count = len(m67_buys_at_m22_price)
print(f"\nMark 67 buys at SAME timestamp as Mark 22 sells: {total_count}")
print(f"  Of those, same price (=Mark 67 lifted Mark 22's offer): {hit_count}")

m49_sells_ts_price = m49_sells.set_index(["day","timestamp"])["price"].to_dict()
m67_buys_at_m49_price = []
for _, r in m67_buys.iterrows():
    key = (r.day, r.timestamp)
    if key in m49_sells_ts_price:
        m67_buys_at_m49_price.append(r.price == m49_sells_ts_price[key])
hit_count_49 = sum(m67_buys_at_m49_price)
total_count_49 = len(m67_buys_at_m49_price)
print(f"\nMark 67 buys at SAME timestamp as Mark 49 sells: {total_count_49}")
print(f"  Of those, same price (=Mark 67 lifted Mark 49's offer): {hit_count_49}")

# Plot — Mark 67 buys, Mark 22 sells, Mark 49 sells over time
fig, ax = plt.subplots(figsize=(14, 6))
mid = vef_p[["t","mid_price"]].sort_values("t")
ax.plot(mid.t, mid.mid_price, color="#cccccc", lw=0.5, label="VEF mid")
ax.scatter(m67_buys.day.sub(1).mul(DAY_LEN) + m67_buys.timestamp,
           m67_buys.price, s=14, c="darkgreen", marker="^",
           alpha=0.7, label=f"Mark 67 BUY (n={len(m67_buys)})")
ax.scatter(m22_sells.day.sub(1).mul(DAY_LEN) + m22_sells.timestamp,
           m22_sells.price, s=10, c="red", marker="v",
           alpha=0.5, label=f"Mark 22 SELL (n={len(m22_sells)})")
ax.scatter(m49_sells.day.sub(1).mul(DAY_LEN) + m49_sells.timestamp,
           m49_sells.price, s=10, c="orange", marker="v",
           alpha=0.5, label=f"Mark 49 SELL (n={len(m49_sells)})")
for d in DAYS[:-1]:
    ax.axvline(d * DAY_LEN, color="black", lw=0.5, ls="--", alpha=0.4)
ax.set_title(f"VEF — Mark 67 buys vs Mark 22/49 sells")
ax.set_xlabel("timestamp (continuous across days)")
ax.set_ylabel("price")
ax.legend()
ax.grid(alpha=0.2)
fig.tight_layout()
fig.savefig(OUT / "vef_m67_vs_m22_m49.png", dpi=120)
plt.close(fig)
print(f"\nWrote {OUT/'vef_m67_vs_m22_m49.png'}")
