"""For each product, partition ticks into NARROW (spread tight, suggesting
informed trader present) vs WIDE (default bot regime). Compare:
  - distribution of next-N-tick |return|
  - probability of any trade printing in next 5 ticks
  - mean signed return | recent return direction
"""
import csv
from collections import defaultdict

DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"
TICK_SPACING = 100

# Per product: (default_spread, narrow_threshold). Spreads ≤ narrow_threshold
# go in the NARROW bucket; ≥ default go in WIDE; in-between go in MID.
PRODUCT_REGIMES = {
    "HYDROGEL_PACK":      (16, 9),
    "VELVETFRUIT_EXTRACT": (5, 3),
    "VEV_4000":           (21, 12),
    "VEV_4500":           (16, 9),
    "VEV_5000":           (16, 9),
    "VEV_5100":           (16, 9),
    "VEV_5200":           (16, 9),
    "VEV_5300":           (16, 9),
}


def load_day(day: int):
    path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    snap = defaultdict(dict)
    with open(path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            ts = int(row["timestamp"])
            prod = row["product"]
            try:
                bp = float(row["bid_price_1"]) if row["bid_price_1"] else None
                ap = float(row["ask_price_1"]) if row["ask_price_1"] else None
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except ValueError:
                continue
            if bp is not None and ap is not None and mid is not None:
                snap[ts][prod] = (bp, ap, mid)
    return snap


def analyze(prod: str, narrow_thresh: int, wide_thresh: int):
    print(f"\n=== {prod} (narrow≤{narrow_thresh}, wide≥{wide_thresh}) ===")

    horizons = [1, 5, 10]
    buckets = {"NARROW": [], "MID": [], "WIDE": []}  # store (mid, regime, future_mids)

    # Load all 3 days, accumulate
    all_data = []  # list of (mid, regime) tuples in order
    for day in [0, 1, 2]:
        snaps = load_day(day)
        sorted_ts = sorted(snaps.keys())
        for ts in sorted_ts:
            if prod not in snaps[ts]:
                continue
            bp, ap, mid = snaps[ts][prod]
            spread = ap - bp
            if spread <= narrow_thresh:
                regime = "NARROW"
            elif spread >= wide_thresh:
                regime = "WIDE"
            else:
                regime = "MID"
            all_data.append((ts, day, mid, regime, spread))

    n = len(all_data)
    n_narrow = sum(1 for x in all_data if x[3] == "NARROW")
    n_wide = sum(1 for x in all_data if x[3] == "WIDE")
    n_mid = n - n_narrow - n_wide
    print(f"  ticks: {n}  narrow: {n_narrow} ({100*n_narrow/n:.1f}%)  "
          f"mid: {n_mid} ({100*n_mid/n:.1f}%)  wide: {n_wide} ({100*n_wide/n:.1f}%)")

    # For each tick, look up future mid by stepping forward in same day
    # Build day-keyed index by ts
    by_day = defaultdict(dict)
    for ts, day, mid, regime, spread in all_data:
        by_day[day][ts] = (mid, regime, spread)

    # Compute h-step returns conditioned on regime
    print(f"\n  Mean |return| over next h ticks, by regime:")
    print(f"  {'horizon':>8} {'NARROW |ret|':>15} {'MID |ret|':>15} {'WIDE |ret|':>15}")
    for h in horizons:
        per_regime = {"NARROW": [], "MID": [], "WIDE": []}
        for ts, day, mid, regime, spread in all_data:
            future_ts = ts + h * TICK_SPACING
            future = by_day[day].get(future_ts)
            if future is None:
                continue
            ret = future[0] - mid
            per_regime[regime].append(abs(ret))
        line = f"  {h:>8}"
        for r in ["NARROW", "MID", "WIDE"]:
            d = per_regime[r]
            if d:
                line += f"   {sum(d)/len(d):>+8.3f} (n={len(d):>5})"
            else:
                line += " " * 18
        print(line)

    # Mean SIGNED return + autocorr signs across regimes
    print(f"\n  Mean SIGNED return over next h ticks (close to 0 = no drift):")
    print(f"  {'horizon':>8} {'NARROW ret':>15} {'MID ret':>15} {'WIDE ret':>15}")
    for h in horizons:
        per_regime = {"NARROW": [], "MID": [], "WIDE": []}
        for ts, day, mid, regime, spread in all_data:
            future_ts = ts + h * TICK_SPACING
            future = by_day[day].get(future_ts)
            if future is None:
                continue
            ret = future[0] - mid
            per_regime[regime].append(ret)
        line = f"  {h:>8}"
        for r in ["NARROW", "MID", "WIDE"]:
            d = per_regime[r]
            if d:
                line += f"   {sum(d)/len(d):>+8.4f} (n={len(d):>5})"
            else:
                line += " " * 18
        print(line)


if __name__ == "__main__":
    for prod, (default_spread, narrow_thresh) in PRODUCT_REGIMES.items():
        analyze(prod, narrow_thresh, default_spread)
