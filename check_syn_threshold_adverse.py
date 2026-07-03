"""
Adverse-selection check for lowering SYN_TAKE_THRESHOLD from 0.5 to 0.0
on VEV_4000 (deep ITM call, fair = max(S - 4000, 0)).

For each tick, compute:
    fair = mid(VELVETFRUIT_EXTRACT) - 4000
    ba   = inside ask of VEV_4000
    bb   = inside bid of VEV_4000
    buy_dev  = fair - ba   (positive = ask is cheap, lift to buy)
    sell_dev = bb - fair   (positive = bid is rich, sell into it)

Partition take opportunities into:
    "mandatory"  buy_dev >= 0.5  (current threshold fires)
    "marginal"   0 <= buy_dev < 0.5  (new fills if threshold drops to 0.0)

For each opportunity, compute the realized PnL at lag K =
    fair(t+K) - ba      for buys
    bb - fair(t+K)      for sells

and compare the mean / std / win-rate between mandatory and marginal sets.

If marginal fills have negative mean PnL at meaningful lags, threshold=0.0
is adverse-selected and should NOT be applied.
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DAYS = [1, 2, 3]
TICK = 100
LAGS = [1, 5, 10, 50, 100, 500]
STRIKES = [4000, 4500]  # SYN_FORWARD_STRIKES

prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)

vef = prices[prices["product"] == "VELVETFRUIT_EXTRACT"][
    ["day","timestamp","bid_price_1","ask_price_1","mid_price"]].rename(
    columns={"bid_price_1":"vef_bb","ask_price_1":"vef_ba","mid_price":"S"})

# Build per-day mid lookup for both products
vef_idx = vef.set_index(["day","timestamp"])["S"]


def vef_mid(day, ts):
    if (day, ts) in vef_idx.index:
        return vef_idx.loc[(day, ts)]
    pos = vef_idx.index.get_loc((day, ts), method=None) if False else None
    # fallback nearest
    s = vef_idx.xs(day, level="day")
    if ts in s.index:
        return s.loc[ts]
    pos = s.index.searchsorted(ts, side="right") - 1
    if pos < 0:
        return None
    return s.iloc[pos]


def analyze(strike: int):
    sym = f"VEV_{strike}"
    opt = prices[prices["product"] == sym][
        ["day","timestamp","bid_price_1","ask_price_1"]].copy()
    opt = opt.merge(vef[["day","timestamp","S"]], on=["day","timestamp"], how="left")
    opt["fair"] = (opt["S"] - strike).clip(lower=0)
    opt["buy_dev"]  = opt["fair"] - opt["ask_price_1"]
    opt["sell_dev"] = opt["bid_price_1"] - opt["fair"]

    # Per-day fair lookup for lag analysis (fair = S - K, depends only on VEF mid)
    fair_idx = opt.set_index(["day","timestamp"])["fair"]

    def fair_at(day, ts):
        try:
            return fair_idx.loc[(day, ts)]
        except KeyError:
            s = fair_idx.xs(day, level="day")
            if len(s) == 0:
                return None
            pos = s.index.searchsorted(ts, side="right") - 1
            if pos < 0:
                return None
            return s.iloc[pos]

    # Build buy and sell take opportunity tables
    buys = opt[opt.buy_dev >= 0].copy()
    sells = opt[opt.sell_dev >= 0].copy()

    # Compute lag-K PnL for each opportunity
    for lag in LAGS:
        b_pnl = []
        for _, r in buys.iterrows():
            f_future = fair_at(r.day, int(r.timestamp + lag * TICK))
            if f_future is None or pd.isna(f_future):
                b_pnl.append(np.nan); continue
            b_pnl.append(f_future - r.ask_price_1)
        buys[f"pnl_lag{lag}"] = b_pnl
        s_pnl = []
        for _, r in sells.iterrows():
            f_future = fair_at(r.day, int(r.timestamp + lag * TICK))
            if f_future is None or pd.isna(f_future):
                s_pnl.append(np.nan); continue
            s_pnl.append(r.bid_price_1 - f_future)
        sells[f"pnl_lag{lag}"] = s_pnl

    print(f"\n=== {sym}  (fair = S - {strike}) ===")
    print(f"  buy opportunities  (buy_dev >= 0.0): {len(buys)}")
    print(f"  sell opportunities (sell_dev >= 0.0): {len(sells)}")
    print(f"  marginal buys  [0, 0.5):  {(buys.buy_dev  < 0.5).sum()}")
    print(f"  mandatory buys [0.5, +∞): {(buys.buy_dev  >= 0.5).sum()}")
    print(f"  marginal sells [0, 0.5):  {(sells.sell_dev < 0.5).sum()}")
    print(f"  mandatory sells [0.5,+∞): {(sells.sell_dev >= 0.5).sum()}")

    # Compare PnL distributions
    rows = []
    for label, mask, df in [
        ("BUY-marginal",  (buys.buy_dev  < 0.5),  buys),
        ("BUY-mandatory", (buys.buy_dev  >= 0.5), buys),
        ("SELL-marginal", (sells.sell_dev < 0.5), sells),
        ("SELL-mandatory",(sells.sell_dev >= 0.5), sells),
    ]:
        sub = df[mask]
        if len(sub) == 0: continue
        for lag in LAGS:
            v = sub[f"pnl_lag{lag}"].dropna()
            if len(v) == 0: continue
            rows.append({
                "bucket": label, "lag": lag, "n": len(v),
                "mean":   v.mean(),
                "median": v.median(),
                "std":    v.std(ddof=1) if len(v)>1 else 0.0,
                "win":    (v > 0).mean(),
            })
    table = pd.DataFrame(rows)
    pivot = table.pivot_table(index="bucket", columns="lag", values="mean").round(3)
    win   = table.pivot_table(index="bucket", columns="lag", values="win").round(3)
    n_t   = table.pivot_table(index="bucket", columns="lag", values="n")
    print(f"\n  mean PnL per share, by bucket × lag (positive = good):")
    print(pivot.to_string())
    print(f"\n  win-rate (frac > 0):")
    print(win.to_string())
    print(f"\n  n:")
    print(n_t.to_string())
    return table


tables = {k: analyze(k) for k in STRIKES}

# Headline: marginal mean PnL at lag 1 - is it positive?
print("\n" + "="*70)
print("VERDICT")
print("="*70)
for strike, t in tables.items():
    for label in ["BUY-marginal", "SELL-marginal"]:
        row = t[(t.bucket == label) & (t.lag == 1)]
        if row.empty: continue
        m = row["mean"].iloc[0]; n = int(row.n.iloc[0]); w = row.win.iloc[0]
        verdict = "OK (positive)" if m > 0 else ("ADVERSE" if m < -0.1 else "neutral")
        print(f"  VEV_{strike}  {label:14s}  n={n:5d}  mean@lag1 = {m:+.3f}  win={w:.2%}  -> {verdict}")
