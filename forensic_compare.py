"""Forensic comparison of v1 vs v2 on Day 5-4 BLACK_HOLES.

Pulls per-tick PnL trajectory + position state from each log and
identifies where v2 diverged (lost ground) vs v1.
"""
import json
import re
from pathlib import Path
import pandas as pd
import numpy as np

PRODUCT = "GALAXY_SOUNDS_BLACK_HOLES"


def parse_log(path):
    text = Path(path).read_text()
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


def position_track(df, trades):
    df = df[df["product"] == PRODUCT].sort_values("timestamp").reset_index(drop=True)
    pos_by_ts = {}
    pos = 0
    our = sorted([t for t in trades if t["symbol"] == PRODUCT and (t["buyer"] == "SUBMISSION" or t["seller"] == "SUBMISSION")], key=lambda x: x["timestamp"])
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


def main():
    df1, tr1 = parse_log("/tmp/bh_d2.log")
    print("(Note: v1 day-2 log was the file we already had; we need v1 day-4 too)")

    # We don't have v1 day 4 log. Just analyze v2 day 4 in depth.
    df2, tr2 = parse_log("/tmp/bh_v2_d4.log")
    df2, _ = position_track(df2, tr2)
    print(f"\nv2 Day 4: {len(df2)} ticks, final PnL = {df2['profit_and_loss'].iloc[-1]:,.0f}, fills = {len(_)}")

    # Inventory state breakdown
    states = [
        ("flat (|pos|<=2)",    df2["pos"].abs() <= 2),
        ("medium (3-7)",       df2["pos"].abs().between(3, 7)),
        ("near limit (8-9)",   df2["pos"].abs().between(8, 9)),
        ("pinned (==10)",      df2["pos"].abs() == 10),
    ]
    df2["pnl_chg"] = df2["profit_and_loss"].diff()
    print("\n=== v2 Day 4 PnL by inventory state ===")
    print(f"  {'state':<22}  {'ticks':>6}  {'total Δpnl':>11}  {'avg/tick':>9}")
    for label, mask in states:
        sub = df2[mask]
        if len(sub) == 0: continue
        print(f"  {label:<22}  {len(sub):>6}  ${sub['pnl_chg'].sum():>+10,.0f}  ${sub['pnl_chg'].mean():>+8.2f}")

    # How often did the trend filter fire? Reconstruct mid history rolling MA.
    df2["touch_mid"] = (df2["bid_price_1"] + df2["ask_price_1"]) / 2
    fast = df2["touch_mid"].rolling(5).mean()
    slow = df2["touch_mid"].rolling(20).mean()
    trend = fast - slow
    block_buys = (trend < -20).fillna(False)
    block_sells = (trend > 20).fillna(False)
    blocked = block_buys | block_sells
    print(f"\n=== Trend filter activity (v2 Day 4) ===")
    print(f"  block_buys (trend<-20):  {block_buys.sum()} ({block_buys.mean()*100:.1f}%)")
    print(f"  block_sells (trend>20):  {block_sells.sum()} ({block_sells.mean()*100:.1f}%)")
    print(f"  any block:               {blocked.sum()} ({blocked.mean()*100:.1f}%)")
    # PnL during blocked vs unblocked ticks
    print(f"  Δpnl during blocked ticks:    ${df2.loc[blocked, 'pnl_chg'].sum():+,.0f}")
    print(f"  Δpnl during unblocked ticks:  ${df2.loc[~blocked, 'pnl_chg'].sum():+,.0f}")

    # How many panic-cross fills happened? (filled at best_bid when long, best_ask when short)
    panic_fills = []
    for tr in _:
        side = +1 if tr["buyer"] == "SUBMISSION" else -1
        # Panic if quantity == 3 (the PANIC_SIZE from v2)
        if tr["quantity"] == 3:
            panic_fills.append(tr)
    print(f"\n=== Possible panic-cross fills (qty=3): {len(panic_fills)}")

    # How long did we sit pinned?
    pinned_runs = []
    cur = 0
    pin_state = False
    for p in df2["pos"]:
        if abs(p) >= 10:
            if pin_state:
                cur += 1
            else:
                pin_state = True; cur = 1
        else:
            if pin_state:
                pinned_runs.append(cur); cur = 0
            pin_state = False
    if pin_state: pinned_runs.append(cur)
    print(f"\n=== Pinning runs (v2 Day 4) ===")
    if pinned_runs:
        print(f"  count: {len(pinned_runs)}, max run: {max(pinned_runs)}, mean: {np.mean(pinned_runs):.1f}, total ticks pinned: {sum(pinned_runs)} ({sum(pinned_runs)/len(df2)*100:.1f}%)")
    else:
        print("  no pinning observed")

    # Compare to v1 baseline expectations: how often pinned?
    pinned_pct_v2 = (df2["pos"].abs() == 10).mean() * 100
    print(f"  pinned (== ±10) overall: {pinned_pct_v2:.1f}%  (v1 day 2 was 29.3%)")

    # Distribution of position
    print(f"\n=== Position distribution (v2 Day 4) ===")
    for q in [0.05, 0.25, 0.5, 0.75, 0.95]:
        print(f"  p{int(q*100)}: {df2['pos'].quantile(q):+.0f}")

    # Worst single-tick drops on v2 Day 4
    print(f"\n=== Worst single-tick PnL drops on v2 Day 4 ===")
    df2["mid_chg"] = df2["mid_price"].diff()
    worst = df2.nsmallest(10, "pnl_chg")
    print(f"  {'ts':>7}  {'pnl':>9}  {'Δpnl':>8}  {'pos':>5}  {'mid':>9}  {'Δmid':>7}  {'spread':>7}")
    for _, r in worst.iterrows():
        sp = r["ask_price_1"] - r["bid_price_1"]
        print(f"  {int(r['timestamp']):>7}  {r['profit_and_loss']:>+9,.0f}  {r['pnl_chg']:>+8,.0f}  {int(r['pos']):>5}  {r['mid_price']:>9,.1f}  {r['mid_chg']:>+7,.1f}  {sp:>7.0f}")


if __name__ == "__main__":
    main()
