"""Forensic on Day 5-2 BLACK_HOLES backtest log.

Finds:
  - Top-N steepest PnL drawdowns over rolling windows.
  - Inventory at the start/end of each drawdown.
  - Mid-price move during the drawdown.
  - Whether we were pinned at the position limit.
"""
import json
from pathlib import Path
import pandas as pd
import numpy as np

LOG = Path("/tmp/bh_d2.log")
PRODUCT = "GALAXY_SOUNDS_BLACK_HOLES"
POS_LIMIT = 10


def parse_log():
    text = LOG.read_text()

    # Section 1: activities log (CSV after "Activities log:")
    a_start = text.index("Activities log:\n") + len("Activities log:\n")
    t_start = text.index("\nTrade History:\n")
    activities_csv = text[a_start:t_start]

    rows = []
    for i, line in enumerate(activities_csv.splitlines()):
        if i == 0:
            cols = line.split(";")
            continue
        if not line.strip():
            continue
        parts = line.split(";")
        rows.append(dict(zip(cols, parts)))
    df = pd.DataFrame(rows)

    # Cast numeric columns
    for c in df.columns:
        if c == "product":
            continue
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Section 2: trade history (JSON list)
    th_start = text.index("Trade History:\n") + len("Trade History:\n")
    trades_json = text[th_start:].strip()
    # The log can have trailing commas; strip them before JSON parse.
    import re
    cleaned = re.sub(r",(\s*[}\]])", r"\1", trades_json)
    trades = json.loads(cleaned)

    return df, trades


def main():
    df, trades = parse_log()
    bh = df[df["product"] == PRODUCT].sort_values("timestamp").reset_index(drop=True)
    print(f"BLACK_HOLES rows: {len(bh)} (Day 2)  PnL final: ${bh['profit_and_loss'].iloc[-1]:,.0f}")

    # Build position track from our trades
    our_trades = [t for t in trades if t["symbol"] == PRODUCT and (t["buyer"] == "SUBMISSION" or t["seller"] == "SUBMISSION")]
    print(f"Our fills: {len(our_trades)}")
    pos_by_ts = {}
    pos = 0
    for tr in sorted(our_trades, key=lambda x: x["timestamp"]):
        side = +1 if tr["buyer"] == "SUBMISSION" else -1
        pos += side * tr["quantity"]
        pos_by_ts[tr["timestamp"]] = pos
    # Forward-fill inventory at each tick
    bh["pos"] = 0
    last_pos = 0
    for i, ts in enumerate(bh["timestamp"]):
        if ts in pos_by_ts:
            last_pos = pos_by_ts[ts]
        bh.loc[i, "pos"] = last_pos

    bh["pnl_chg"] = bh["profit_and_loss"].diff()
    bh["mid_chg"] = bh["mid_price"].diff()

    # Rolling drawdowns: PnL change over W ticks
    print("\n=== Steepest single-tick PnL drops ===")
    print(f"{'ts':>7}  {'pnl':>10}  {'Δpnl':>9}  {'pos':>5}  {'mid':>9}  {'Δmid':>7}  {'spread':>7}")
    worst_single = bh.nsmallest(15, "pnl_chg")
    for _, r in worst_single.iterrows():
        sp = r["ask_price_1"] - r["bid_price_1"]
        print(f"  {int(r['timestamp']):>7}  {r['profit_and_loss']:>10,.0f}  {r['pnl_chg']:>+9,.0f}  {int(r['pos']):>5}  {r['mid_price']:>9,.1f}  {r['mid_chg']:>+7,.1f}  {sp:>7.0f}")

    print("\n=== Steepest rolling 50-tick PnL drops (5-second windows) ===")
    bh["pnl_50"] = bh["profit_and_loss"].diff(50)
    print(f"{'ts_end':>7}  {'pnl_end':>9}  {'Δpnl_50':>9}  {'pos_start':>10}  {'pos_end':>8}  {'mid_start':>10}  {'mid_end':>9}  {'Δmid_50':>9}")
    worst_50 = bh.nsmallest(10, "pnl_50")
    for _, r in worst_50.iterrows():
        idx = int(r.name)
        if idx < 50: continue
        start = bh.iloc[idx - 50]
        print(f"  {int(r['timestamp']):>7}  {r['profit_and_loss']:>9,.0f}  {r['pnl_50']:>+9,.0f}  {int(start['pos']):>10}  {int(r['pos']):>8}  {start['mid_price']:>10,.1f}  {r['mid_price']:>9,.1f}  {r['mid_price']-start['mid_price']:>+9,.1f}")

    print("\n=== Steepest rolling 200-tick PnL drops (20-second windows) ===")
    bh["pnl_200"] = bh["profit_and_loss"].diff(200)
    worst_200 = bh.nsmallest(10, "pnl_200")
    print(f"{'ts_end':>7}  {'Δpnl_200':>10}  {'pos_start':>10}  {'pos_end':>8}  {'mid_start':>10}  {'mid_end':>9}  {'Δmid_200':>10}")
    for _, r in worst_200.iterrows():
        idx = int(r.name)
        if idx < 200: continue
        start = bh.iloc[idx - 200]
        print(f"  {int(r['timestamp']):>7}  {r['pnl_200']:>+10,.0f}  {int(start['pos']):>10}  {int(r['pos']):>8}  {start['mid_price']:>10,.1f}  {r['mid_price']:>9,.1f}  {r['mid_price']-start['mid_price']:>+10,.1f}")

    # Inventory pinning analysis
    pinned_long = (bh["pos"] >= POS_LIMIT).sum()
    pinned_short = (bh["pos"] <= -POS_LIMIT).sum()
    near_long = ((bh["pos"] >= POS_LIMIT - 2) & (bh["pos"] < POS_LIMIT)).sum()
    near_short = ((bh["pos"] <= -POS_LIMIT + 2) & (bh["pos"] > -POS_LIMIT)).sum()
    print(f"\n=== Inventory pinning ===")
    print(f"  ticks at +{POS_LIMIT} (max long):   {pinned_long} ({pinned_long/len(bh)*100:.1f}%)")
    print(f"  ticks at -{POS_LIMIT} (max short):  {pinned_short} ({pinned_short/len(bh)*100:.1f}%)")
    print(f"  ticks at ±{POS_LIMIT-2}..±{POS_LIMIT-1}:  long={near_long} short={near_short}")
    print(f"  position distribution percentiles: p5={bh['pos'].quantile(.05):.0f}  p50={bh['pos'].median():.0f}  p95={bh['pos'].quantile(.95):.0f}")

    # PnL conditional on inventory state
    print("\n=== PnL change conditional on inventory state at start of tick ===")
    states = [
        ("flat (|pos|<=2)",        (bh["pos"].abs() <= 2)),
        ("medium (3-7)",           (bh["pos"].abs().between(3, 7))),
        ("near limit (8-9)",       (bh["pos"].abs().between(8, 9))),
        ("pinned (==10)",          (bh["pos"].abs() == 10)),
    ]
    for label, mask in states:
        sub = bh[mask]
        if len(sub) == 0:
            print(f"  {label:<24}  (no ticks)")
            continue
        total_chg = sub["pnl_chg"].sum()
        avg_chg = sub["pnl_chg"].mean()
        print(f"  {label:<24}  ticks={len(sub):<5}  total Δpnl=${total_chg:>+8,.0f}  avg=${avg_chg:>+6.2f}/tick")

    # The mid-move correlation with PnL
    print("\n=== Big-mid-move ticks (|Δmid| >= 30, single tick) ===")
    big_moves = bh[bh["mid_chg"].abs() >= 30].copy()
    print(f"  count = {len(big_moves)}")
    if len(big_moves):
        print(f"  total PnL contribution from these ticks: ${big_moves['pnl_chg'].sum():+,.0f}")
        print(f"  mean position when big move hit: {big_moves['pos'].mean():+.2f}")
        print("\n  Top 8 big-move events:")
        print(f"  {'ts':>7}  {'Δmid':>6}  {'pos':>5}  {'Δpnl':>9}")
        for _, r in big_moves.nlargest(8, "mid_chg").iterrows():
            print(f"  {int(r['timestamp']):>7}  {r['mid_chg']:>+6,.0f}  {int(r['pos']):>5}  {r['pnl_chg']:>+9,.0f}")
        for _, r in big_moves.nsmallest(8, "mid_chg").iterrows():
            print(f"  {int(r['timestamp']):>7}  {r['mid_chg']:>+6,.0f}  {int(r['pos']):>5}  {r['pnl_chg']:>+9,.0f}")


if __name__ == "__main__":
    main()
