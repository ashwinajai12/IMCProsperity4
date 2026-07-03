"""Targeted test: does OBI evaporate in the 50 ticks BEFORE the largest HYD drops?

User's claim: 'when a massive drift is about to happen, OBI goes from 0 to -0.8'.
Q1 showed balanced books DURING drops. This tests the 50 ticks LEADING UP TO drops.
"""
import csv
from collections import defaultdict
from pathlib import Path

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")


def load_l1(day, sym):
    out = []
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] != sym: continue
            try:
                bv1 = int(row["bid_volume_1"]) if row["bid_volume_1"] else None
                av1 = int(row["ask_volume_1"]) if row["ask_volume_1"] else None
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except (ValueError, KeyError):
                continue
            if bv1 is None or av1 is None or mid is None: continue
            out.append((int(row["timestamp"]), bv1, av1, mid))
    out.sort()
    return out


def find_drops(rows, threshold=-30, lookback_ticks=50):
    """Return list of (start_idx, end_idx) for moves that drop >= threshold."""
    drops = []
    n = len(rows)
    for i in range(lookback_ticks, n):
        delta = rows[i][3] - rows[i - lookback_ticks][3]
        if delta <= threshold:
            drops.append((i - lookback_ticks, i, delta))
    # Dedupe overlapping windows: keep largest in each cluster
    deduped = []
    for d in drops:
        if not deduped or d[0] > deduped[-1][1]:
            deduped.append(d)
        elif d[2] < deduped[-1][2]:  # bigger drop
            deduped[-1] = d
    return deduped


def analyze(day, sym):
    rows = load_l1(day, sym)
    drops = find_drops(rows, threshold=-30, lookback_ticks=50)
    print(f"\n  Day {day}, {sym}: {len(drops)} drops >= 30 ticks over 50-tick windows")
    if not drops: return
    for start, end, delta in drops[:5]:
        ts0 = rows[start][0]
        ts1 = rows[end][0]
        # Sample 5 OBI points: start-30, start-20, start-10, start, start+25, end
        sample_offsets = [-30, -20, -10, 0, 25, 50]
        print(f"    Drop {rows[start][3]:.0f} -> {rows[end][3]:.0f} ({delta:+.0f}) ts {ts0}->{ts1}")
        print(f"      {'offset':>8}  {'bv1':>4}/{'av1':<4}  {'OBI':>7}  {'mid':>7}")
        for off in sample_offsets:
            idx = start + off
            if not (0 <= idx < len(rows)): continue
            ts, bv, av, mid = rows[idx]
            obi = (bv - av) / (bv + av) if (bv + av) > 0 else 0
            print(f"      {off:>+8}  {bv:>4}/{av:<4}  {obi:>+7.3f}  {mid:>7.0f}")


def main():
    for day in (1, 2):
        for sym in ("HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"):
            analyze(day, sym)


if __name__ == "__main__":
    main()
