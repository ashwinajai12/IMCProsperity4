"""OBI predictive-power test for HYDROGEL_PACK and VELVETFRUIT_EXTRACT.

Tests the user's claim: OBI = (V_bid - V_ask)/(V_bid + V_ask) at L1 leads
1-20 tick forward returns. If OBI < -0.5 → bid is evaporating → drop incoming.

Three measurements per (day, sym):
  1. Pearson correlation OBI(t) -> ret(t+k) for k in {1,5,10,20} ticks
  2. Mean forward return conditional on OBI bucket
  3. Distribution of OBI: how often does it cross |OBI| > 0.5?
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")


def load_l1(day: int, sym: str):
    """Returns sorted list of (ts, bv1, av1, mid) for `sym`."""
    out = []
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] != sym: continue
            ts = int(row["timestamp"])
            try:
                bv1 = int(row["bid_volume_1"]) if row["bid_volume_1"] else None
                av1 = int(row["ask_volume_1"]) if row["ask_volume_1"] else None
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except (ValueError, KeyError):
                continue
            if bv1 is None or av1 is None or mid is None: continue
            out.append((ts, bv1, av1, mid))
    out.sort()
    return out


def correlate(xs, ys):
    n = len(xs)
    if n < 5: return float("nan")
    mx = sum(xs)/n; my = sum(ys)/n
    num = sum((xi-mx)*(yi-my) for xi,yi in zip(xs,ys))
    den = math.sqrt(sum((xi-mx)**2 for xi in xs) * sum((yi-my)**2 for yi in ys))
    return num/den if den > 0 else float("nan")


def analyze(day: int, sym: str):
    rows = load_l1(day, sym)
    n = len(rows)
    if n < 100:
        print(f"  Day {day} {sym}: insufficient data")
        return
    obi = [(b - a) / (b + a) for _, b, a, _ in rows]
    mids = [m for _, _, _, m in rows]

    # 1. Predictive correlation OBI(t) -> ret(t+k)
    sig_ref = 1.96 / math.sqrt(n)
    print(f"\n  Day {day}, {sym}: N={n}, |r|>{sig_ref:.4f} sig @ p=0.05")
    print(f"    {'horizon k':>10}  {'corr(OBI(t), ret(t+k))':>24}  {'sig?':>5}")
    for k in (1, 3, 5, 10, 20):
        if n - k < 100: continue
        x = obi[:n-k]
        rets = [mids[i+k] - mids[i] for i in range(n-k)]
        r = correlate(x, rets)
        sig = "*" if abs(r) > sig_ref else ""
        print(f"    {k:>10}  {r:>24.4f}  {sig:>5}")

    # 2. Conditional mean forward return by OBI bucket (k=10 horizon)
    print(f"    Conditional mean ret(t+10) by OBI bucket:")
    print(f"    {'bucket':>14}  {'#obs':>6}  {'mean ret':>9}  {'std ret':>9}")
    bk_def = [
        ("OBI < -0.5",  lambda o: o < -0.5),
        ("-0.5 to -0.2",lambda o: -0.5 <= o < -0.2),
        ("-0.2 to +0.2",lambda o: -0.2 <= o <= 0.2),
        ("+0.2 to +0.5",lambda o: 0.2 < o <= 0.5),
        ("OBI > +0.5",  lambda o: o > 0.5),
    ]
    k = 10
    rets10 = [mids[i+k] - mids[i] for i in range(n-k)]
    obi10  = obi[:n-k]
    for name, pred in bk_def:
        bucket_rets = [r for o, r in zip(obi10, rets10) if pred(o)]
        m = len(bucket_rets)
        if m == 0:
            print(f"    {name:>14}  {0:>6}  {'--':>9}  {'--':>9}")
            continue
        mean = sum(bucket_rets)/m
        var = sum((r-mean)**2 for r in bucket_rets)/m
        sd = math.sqrt(var)
        print(f"    {name:>14}  {m:>6}  {mean:>+9.3f}  {sd:>9.3f}")

    # 3. Distribution
    n_extreme_neg = sum(1 for o in obi if o < -0.5)
    n_extreme_pos = sum(1 for o in obi if o > 0.5)
    n_balanced    = sum(1 for o in obi if -0.2 <= o <= 0.2)
    print(f"    OBI distribution:  <-0.5: {100*n_extreme_neg/n:.1f}%  |  -0.2..+0.2: {100*n_balanced/n:.1f}%  |  >+0.5: {100*n_extreme_pos/n:.1f}%")


def main():
    print("="*78)
    print("OBI predictive power: corr(OBI(t), ret(t+k))")
    print("="*78)
    for sym in ("HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"):
        print(f"\n--- {sym} ---")
        for day in (0, 1, 2):
            analyze(day, sym)


if __name__ == "__main__":
    main()
