"""Forensic on PLANETARY_RINGS, Day 5-4 from v3 backtest log.

Same shape as forensic_d2.py:
  - Position trajectory (pinning, time at ±10)
  - PnL conditional on inventory state
  - Worst single-tick / 50-tick / 200-tick drawdowns
  - Cross-reference with mid drift (-1,767 net for PR Day 4)
"""
import json, re
from pathlib import Path
import numpy as np
import pandas as pd

LOG = Path("/tmp/v3_d4.log")
PRODUCT = "GALAXY_SOUNDS_PLANETARY_RINGS"
POS_LIMIT = 10


def parse_log():
    text = LOG.read_text()
    a_start = text.index("Activities log:\n") + len("Activities log:\n")
    t_start = text.index("\nTrade History:\n")
    activities_csv = text[a_start:t_start]

    rows = []
    cols = None
    for i, line in enumerate(activities_csv.splitlines()):
        if i == 0:
            cols = line.split(";")
            continue
        if not line.strip():
            continue
        rows.append(dict(zip(cols, line.split(";"))))
    df = pd.DataFrame(rows)
    for c in df.columns:
        if c == "product":
            continue
        df[c] = pd.to_numeric(df[c], errors="coerce")

    th_start = text.index("Trade History:\n") + len("Trade History:\n")
    cleaned = re.sub(r",(\s*[}\]])", r"\1", text[th_start:].strip())
    trades = json.loads(cleaned)
    return df, trades


def position_track(df, trades, product):
    df = df[df["product"] == product].sort_values("timestamp").reset_index(drop=True)
    pos_by_ts = {}
    pos = 0
    our = sorted([t for t in trades if t["symbol"] == product and (t["buyer"] == "SUBMISSION" or t["seller"] == "SUBMISSION")], key=lambda x: x["timestamp"])
    for tr in our:
        side = +1 if tr["buyer"] == "SUBMISSION" else -1
        pos += side * tr["quantity"]
        pos_by_ts[tr["timestamp"]] = pos
    df["pos"] = 0
    last = 0
    for i, ts in enumerate(df["timestamp"]):
        if ts in pos_by_ts:
            last = pos_by_ts[ts]
        df.loc[i, "pos"] = last
    return df, our


def hdr(s): print(f"\n{'='*82}\n{s}\n{'='*82}")


def main():
    df, trades = parse_log()
    bh = df[df["product"] == PRODUCT].sort_values("timestamp").reset_index(drop=True)
    print(f"PLANETARY_RINGS Day 5-4: {len(bh)} ticks, final PnL = ${bh['profit_and_loss'].iloc[-1]:,.0f}")

    bh, our = position_track(df, trades, PRODUCT)
    print(f"Our fills: {len(our)}")
    bh["pnl_chg"] = bh["profit_and_loss"].diff()
    bh["mid_chg"] = bh["mid_price"].diff()

    # ========== INVENTORY PROFILE ==========
    hdr("Inventory profile (PR Day 5-4)")
    pinned_long = (bh["pos"] >= POS_LIMIT).sum()
    pinned_short = (bh["pos"] <= -POS_LIMIT).sum()
    near_long = ((bh["pos"] >= POS_LIMIT - 2) & (bh["pos"] < POS_LIMIT)).sum()
    near_short = ((bh["pos"] <= -POS_LIMIT + 2) & (bh["pos"] > -POS_LIMIT)).sum()
    print(f"  ticks at +{POS_LIMIT} (max long):   {pinned_long} ({pinned_long/len(bh)*100:.1f}%)")
    print(f"  ticks at -{POS_LIMIT} (max short):  {pinned_short} ({pinned_short/len(bh)*100:.1f}%)")
    print(f"  ticks at ±{POS_LIMIT-2}..±{POS_LIMIT-1}:  long={near_long} short={near_short}")
    print(f"  position percentiles: p5={bh['pos'].quantile(.05):.0f}  p25={bh['pos'].quantile(.25):.0f}  p50={bh['pos'].median():.0f}  p75={bh['pos'].quantile(.75):.0f}  p95={bh['pos'].quantile(.95):.0f}")
    print(f"  mean position over the day: {bh['pos'].mean():+.2f}")

    # ========== PNL BY INVENTORY STATE ==========
    hdr("PnL by inventory state (PR Day 5-4)")
    print(f"  {'state':<24}  {'ticks':>6}  {'total Δpnl':>11}  {'avg/tick':>9}")
    for label, mask in [
        ("flat (|pos|≤2)",     bh["pos"].abs() <= 2),
        ("medium (3-7)",       bh["pos"].abs().between(3, 7)),
        ("near limit (8-9)",   bh["pos"].abs().between(8, 9)),
        ("pinned long (=+10)", bh["pos"] == 10),
        ("pinned short (=-10)", bh["pos"] == -10),
    ]:
        sub = bh[mask]
        if len(sub) == 0:
            print(f"  {label:<24}  {len(sub):>6}  (no ticks)")
            continue
        print(f"  {label:<24}  {len(sub):>6}  ${sub['pnl_chg'].sum():>+10,.0f}  ${sub['pnl_chg'].mean():>+8.2f}")

    # ========== DRIFT vs INVENTORY ==========
    hdr("Drift accounting — mean position × mid drift")
    mid_first = bh["mid_price"].iloc[0]
    mid_last = bh["mid_price"].iloc[-1]
    drift = mid_last - mid_first
    mean_pos = bh["pos"].mean()
    print(f"  mid first={mid_first:,.1f}  last={mid_last:,.1f}  drift={drift:+,.1f} ticks")
    print(f"  mean position over the day: {mean_pos:+.3f}")
    print(f"  approx MTM PnL from drift × mean position: ${mean_pos * drift:+,.0f}")
    print(f"  (this is the 'unwitting bet' the strategy made by holding net long during a down-trend)")

    # ========== PIN TIMEOUT CROSS-FILLS ==========
    hdr("Time-out cross-fills on PR (qty matches dump pattern)")
    # In v3, time-out posts max_sell_qty = -MAX_POSITION - current_position when long >= 10,
    # which fills against best_bid. Look for trades at SUBMISSION SELL where price = bid_price_1.
    timeouts = []
    for tr in our:
        if tr.get("seller") == "SUBMISSION":
            ts = tr["timestamp"]
            row = bh[bh["timestamp"] == ts]
            if not row.empty:
                bp = row["bid_price_1"].iloc[0]
                if tr["price"] <= bp + 0.5:  # at or near best_bid
                    timeouts.append((ts, tr["price"], bp, tr["quantity"]))
        elif tr.get("buyer") == "SUBMISSION":
            ts = tr["timestamp"]
            row = bh[bh["timestamp"] == ts]
            if not row.empty:
                ap = row["ask_price_1"].iloc[0]
                if tr["price"] >= ap - 0.5:
                    timeouts.append((ts, tr["price"], ap, tr["quantity"]))
    print(f"  Cross-spread fills detected: {len(timeouts)}")
    if timeouts:
        print(f"  First 8 cross-fills:")
        for ts, p, mkt, q in timeouts[:8]:
            print(f"    ts={ts:>7}  px={p:>7}  mkt={mkt:>7}  qty={q}")

    # ========== WORST SINGLE-TICK DROPS ==========
    hdr("Worst single-tick PnL drops (PR Day 5-4)")
    worst = bh.nsmallest(15, "pnl_chg")
    print(f"  {'ts':>7}  {'pnl':>9}  {'Δpnl':>8}  {'pos':>5}  {'mid':>9}  {'Δmid':>7}  {'sprd':>5}")
    for _, r in worst.iterrows():
        sp = r["ask_price_1"] - r["bid_price_1"]
        print(f"  {int(r['timestamp']):>7}  {r['profit_and_loss']:>+9,.0f}  {r['pnl_chg']:>+8,.0f}  {int(r['pos']):>5}  {r['mid_price']:>9,.1f}  {r['mid_chg']:>+7,.1f}  {sp:>5.0f}")

    # ========== ROLLING DRAWDOWNS ==========
    hdr("Worst rolling 200-tick drawdowns (20s windows)")
    bh["pnl_200"] = bh["profit_and_loss"].diff(200)
    print(f"  {'ts_end':>7}  {'Δpnl_200':>10}  {'pos_start':>10}  {'pos_end':>8}  {'mid_start':>10}  {'mid_end':>9}  {'Δmid_200':>10}")
    for _, r in bh.nsmallest(8, "pnl_200").iterrows():
        idx = int(r.name)
        if idx < 200: continue
        s = bh.iloc[idx - 200]
        print(f"  {int(r['timestamp']):>7}  {r['pnl_200']:>+10,.0f}  {int(s['pos']):>10}  {int(r['pos']):>8}  {s['mid_price']:>10,.1f}  {r['mid_price']:>9,.1f}  {r['mid_price']-s['mid_price']:>+10,.1f}")


if __name__ == "__main__":
    main()
