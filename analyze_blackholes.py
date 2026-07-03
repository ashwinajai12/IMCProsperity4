"""Microstructure deep-dive on BLACK_HOLES order book (R5 days 2/3/4).

Answers:
  1. True spread: distribution of (ask_1 - bid_1).
  2. Top-of-book thickness: bid_v1 / ask_v1 distributions and imbalance.
  3. Depth & spoofing: distance of L2/L3 from mid, persistence of large quotes.
  4. Flicker: rolling Σ|Δmid| over short windows; tick-change frequency.
"""
import csv
from pathlib import Path
import numpy as np
import pandas as pd

CSV_PATH = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_orderbooks/orderbook_BLACK_HOLES.csv")


def load():
    df = pd.read_csv(CSV_PATH, sep=";")
    for c in df.columns:
        if c == "day": continue
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def hdr(s): print(f"\n{'='*82}\n{s}\n{'='*82}")


def pct_table(values, bins, labels=None):
    n = len(values)
    out = []
    for lo, hi in bins:
        if hi is None:
            mask = values >= lo
            label = f">={lo}"
        else:
            mask = (values >= lo) & (values < hi)
            label = f"{lo}–{hi-0.0001:g}" if isinstance(lo, float) else f"{lo}–{hi-1}"
        cnt = int(mask.sum()); pct = 100.0 * cnt / n if n else 0.0
        out.append((label, cnt, pct))
    return out


def main():
    df = load()
    print(f"loaded {len(df)} rows from {CSV_PATH.name}, days = {sorted(df['day'].unique())}")

    # Derived series
    df["spread"] = df["ask_price_1"] - df["bid_price_1"]
    df["mid_calc"] = (df["bid_price_1"] + df["ask_price_1"]) / 2  # touch-mid
    df["bv1"] = df["bid_volume_1"].fillna(0)
    df["av1"] = df["ask_volume_1"].fillna(0)
    df["bv2"] = df["bid_volume_2"].fillna(0)
    df["av2"] = df["ask_volume_2"].fillna(0)
    df["bv3"] = df["bid_volume_3"].fillna(0)
    df["av3"] = df["ask_volume_3"].fillna(0)
    df["obi1"] = (df["bv1"] - df["av1"]) / (df["bv1"] + df["av1"]).replace(0, np.nan)
    df["dmid"] = df["mid_price"].diff()

    # 1. SPREAD DISTRIBUTION
    hdr("1) TRUE SPREAD: distribution of (ask_1 − bid_1)")
    s = df["spread"].dropna()
    print(f"  n={len(s)}  mean={s.mean():.3f}  median={s.median():.0f}  std={s.std():.3f}  min={s.min():.0f}  max={s.max():.0f}")
    print("\n  Frequency by spread width:")
    bins = [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 11), (11, None)]
    print(f"  {'spread':>10}  {'count':>8}  {'pct':>7}")
    for lab, cnt, pct in pct_table(s.values, bins):
        bar = "█" * int(pct / 2)
        print(f"  {lab:>10}  {cnt:>8}  {pct:>6.2f}%  {bar}")

    print("\n  By day:")
    print(f"  {'day':>4}  {'mean':>6}  {'median':>7}  {'p90':>5}  {'p99':>5}  {'max':>4}  {'%≥3':>6}  {'%≥5':>6}")
    for day, g in df.groupby("day"):
        sd = g["spread"].dropna()
        p90 = sd.quantile(0.9); p99 = sd.quantile(0.99)
        pct_ge_3 = (sd >= 3).mean() * 100
        pct_ge_5 = (sd >= 5).mean() * 100
        print(f"  {int(day):>4}  {sd.mean():>6.3f}  {sd.median():>7.0f}  {p90:>5.0f}  {p99:>5.0f}  {sd.max():>4.0f}  {pct_ge_3:>5.2f}%  {pct_ge_5:>5.2f}%")

    # 2. TOP-OF-BOOK THICKNESS
    hdr("2) TOP-OF-BOOK THICKNESS: bid_v1 vs ask_v1")
    print(f"  bid_v1: mean={df['bv1'].mean():.2f}  median={df['bv1'].median():.0f}  std={df['bv1'].std():.2f}  p10={df['bv1'].quantile(.1):.0f}  p90={df['bv1'].quantile(.9):.0f}  max={df['bv1'].max():.0f}")
    print(f"  ask_v1: mean={df['av1'].mean():.2f}  median={df['av1'].median():.0f}  std={df['av1'].std():.2f}  p10={df['av1'].quantile(.1):.0f}  p90={df['av1'].quantile(.9):.0f}  max={df['av1'].max():.0f}")
    corr_bv_av = df[["bv1", "av1"]].corr().iloc[0, 1]
    print(f"  corr(bid_v1, ask_v1) = {corr_bv_av:+.3f}  (symmetric book if positive and close to ~0.3-0.7)")
    obi = df["obi1"].dropna()
    print(f"\n  OBI1 = (bv1-av1)/(bv1+av1): mean={obi.mean():+.3f}  std={obi.std():.3f}  median={obi.median():+.3f}")
    print(f"  OBI1 distribution: |OBI|≥0.5 in {(obi.abs() >= 0.5).mean() * 100:.1f}% of ticks; |OBI|≥0.8 in {(obi.abs() >= 0.8).mean() * 100:.1f}%")

    print("\n  Volume buckets at L1 (where bid_v1 lives):")
    print(f"  {'bucket':>10}  {'bid pct':>8}  {'ask pct':>8}")
    for lo, hi in [(0, 1), (1, 5), (5, 11), (11, 21), (21, 51), (51, None)]:
        if hi is None:
            bm = (df["bv1"] >= lo).mean() * 100; am = (df["av1"] >= lo).mean() * 100
            label = f">={lo}"
        else:
            bm = ((df["bv1"] >= lo) & (df["bv1"] < hi)).mean() * 100
            am = ((df["av1"] >= lo) & (df["av1"] < hi)).mean() * 100
            label = f"{lo}-{hi-1}"
        print(f"  {label:>10}  {bm:>7.2f}%  {am:>7.2f}%")

    # 3. DEPTH AND SPOOFING
    hdr("3) DEPTH & SPOOFING: L2/L3 distance from mid, persistence of large deep quotes")
    df["bd2"] = df["mid_calc"] - df["bid_price_2"]
    df["bd3"] = df["mid_calc"] - df["bid_price_3"]
    df["ad2"] = df["ask_price_2"] - df["mid_calc"]
    df["ad3"] = df["ask_price_3"] - df["mid_calc"]
    print(f"  L2 distance from mid (ticks):  bid: mean={df['bd2'].mean():.2f}  median={df['bd2'].median():.1f}  | ask: mean={df['ad2'].mean():.2f}  median={df['ad2'].median():.1f}")
    print(f"  L3 distance from mid (ticks):  bid: mean={df['bd3'].mean():.2f}  median={df['bd3'].median():.1f}  | ask: mean={df['ad3'].mean():.2f}  median={df['ad3'].median():.1f}")
    print(f"  Presence of L2:  bid populated {(df['bid_volume_2'].notna() & (df['bv2'] > 0)).mean() * 100:.1f}%  ask populated {(df['ask_volume_2'].notna() & (df['av2'] > 0)).mean() * 100:.1f}%")
    print(f"  Presence of L3:  bid populated {(df['bid_volume_3'].notna() & (df['bv3'] > 0)).mean() * 100:.1f}%  ask populated {(df['ask_volume_3'].notna() & (df['av3'] > 0)).mean() * 100:.1f}%")
    print(f"  L2 vol: bid mean={df['bv2'].mean():.2f}  ask mean={df['av2'].mean():.2f}  | L3 vol: bid={df['bv3'].mean():.2f}  ask={df['av3'].mean():.2f}")

    # Spoofing heuristic: large quotes (>= P95) sitting >= 10 ticks from mid that are present for >= 5 consecutive ticks
    print("\n  Spoof candidates (large + far + persistent):")
    big_thr = max(df["bv1"].quantile(.95), df["av1"].quantile(.95), 5)
    far_thr = 10
    print(f"  thresholds: vol >= {big_thr:.0f} (P95 of L1 vol) AND distance from mid >= {far_thr} ticks")
    # On the bid side: any (price, volume) at L2/L3 that is >= 10 ticks below mid and has vol >= big_thr
    bid_spoof_mask = (
        ((df["bd2"] >= far_thr) & (df["bv2"] >= big_thr)) |
        ((df["bd3"] >= far_thr) & (df["bv3"] >= big_thr))
    )
    ask_spoof_mask = (
        ((df["ad2"] >= far_thr) & (df["av2"] >= big_thr)) |
        ((df["ad3"] >= far_thr) & (df["av3"] >= big_thr))
    )
    print(f"  Ticks with bid-side candidate: {bid_spoof_mask.sum()} ({bid_spoof_mask.mean()*100:.2f}%)")
    print(f"  Ticks with ask-side candidate: {ask_spoof_mask.sum()} ({ask_spoof_mask.mean()*100:.2f}%)")

    # Persistence: longest run of consecutive ticks where the L3 bid price is unchanged AND volume large
    def longest_run(mask, vals):
        # Run = consecutive identical values where mask is True
        runs = []
        cur_len = 0; cur_val = None
        for m, v in zip(mask, vals):
            if m and v == cur_val and not pd.isna(v):
                cur_len += 1
            else:
                if cur_len > 0: runs.append(cur_len)
                cur_len = 1 if m else 0
                cur_val = v if m else None
        if cur_len > 0: runs.append(cur_len)
        return max(runs) if runs else 0, np.mean([r for r in runs if r >= 5]) if runs else 0

    big_bid_at_l3 = (df["bv3"] >= big_thr) & (df["bd3"] >= far_thr)
    big_ask_at_l3 = (df["av3"] >= big_thr) & (df["ad3"] >= far_thr)
    long_bid, avg_bid = longest_run(big_bid_at_l3.values, df["bid_price_3"].values)
    long_ask, avg_ask = longest_run(big_ask_at_l3.values, df["ask_price_3"].values)
    print(f"  Longest persistent large+far quote at L3 bid: {long_bid} consecutive ticks (mean run if >=5: {avg_bid:.1f})")
    print(f"  Longest persistent large+far quote at L3 ask: {long_ask} consecutive ticks (mean run if >=5: {avg_ask:.1f})")

    # 4. FLICKER
    hdr("4) FLICKER: rolling Σ|Δmid| over short windows; tick-change frequency")
    dmid = df["dmid"].abs()
    print(f"  |Δmid| per tick: mean={dmid.mean():.3f}  median={dmid.median():.1f}  std={dmid.std():.3f}  max={dmid.max():.0f}")
    nochange = (dmid == 0).mean() * 100
    print(f"  Mid stays constant: {nochange:.1f}% of ticks")
    print(f"  |Δmid| ∈ {{0.5}}: {((dmid > 0) & (dmid <= 0.5)).mean() * 100:.1f}%   "
          f"|Δmid| ∈ (0.5, 1]: {((dmid > 0.5) & (dmid <= 1)).mean() * 100:.1f}%   "
          f"|Δmid| > 1: {(dmid > 1).mean() * 100:.1f}%")

    print("\n  Rolling Σ|Δmid| over windows (combined):")
    print(f"  {'win':>4}  {'mean':>7}  {'median':>7}  {'p90':>6}  {'p99':>6}  {'max':>5}")
    for W in [10, 50, 100, 500, 1000]:
        roll = dmid.rolling(W, min_periods=W).sum().dropna()
        print(f"  {W:>4}  {roll.mean():>7.2f}  {roll.median():>7.1f}  {roll.quantile(.9):>6.1f}  {roll.quantile(.99):>6.1f}  {roll.max():>5.0f}")

    print("\n  Per-day flicker (W=100):")
    print(f"  {'day':>4}  {'mean Σ|Δmid|':>13}  {'p99':>5}  {'max':>5}  {'%no-change':>10}")
    for day, g in df.groupby("day"):
        gd = g["mid_price"].diff().abs()
        roll = gd.rolling(100, min_periods=100).sum().dropna()
        nc = (gd == 0).mean() * 100
        print(f"  {int(day):>4}  {roll.mean():>13.2f}  {roll.quantile(.99):>5.1f}  {roll.max():>5.0f}  {nc:>9.1f}%")


if __name__ == "__main__":
    main()
