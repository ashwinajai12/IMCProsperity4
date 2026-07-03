"""Refined tape-signal scan:
  1. Cumulative signed flow over rolling windows (5, 10, 20 ticks) -> next-tick VEV move
  2. Compare with current-tick book-OBI predictor (redundancy check)
  3. Combined regression: does flow add explanatory power beyond OBI?
"""
import csv
from collections import defaultdict, deque

DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"
TICK_SPACING = 100


def load_data(day: int):
    """Returns (mids[ts], obis[ts], trades_signed[ts])."""
    p_path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    t_path = f"{DATA_DIR}/trades_round_3_day_{day}.csv"
    mids = {}
    obis = {}  # book OBI = (b1*bv1 - a1*av1) / (b1*bv1 + a1*av1) using just qty
    with open(p_path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            if row["product"] != "VELVETFRUIT_EXTRACT":
                continue
            ts = int(row["timestamp"])
            try:
                mid = float(row["mid_price"]) if row["mid_price"] else None
                bv = float(row["bid_volume_1"]) if row["bid_volume_1"] else 0
                av = float(row["ask_volume_1"]) if row["ask_volume_1"] else 0
            except ValueError:
                continue
            if mid is not None:
                mids[ts] = mid
                if bv + av > 0:
                    obis[ts] = (bv - av) / (bv + av)

    trades_signed = defaultdict(int)
    with open(t_path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            if row["symbol"] != "VELVETFRUIT_EXTRACT":
                continue
            ts = int(row["timestamp"])
            try:
                price = float(row["price"])
                qty = int(row["quantity"])
            except ValueError:
                continue
            mid = mids.get(ts)
            if mid is None:
                continue
            if price > mid:
                trades_signed[ts] += qty
            elif price < mid:
                trades_signed[ts] -= qty
    return mids, obis, trades_signed


def linreg(xs, ys):
    n = len(xs)
    if n < 10:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    sxx = sum((xs[i] - mx) ** 2 for i in range(n))
    syy = sum((ys[i] - my) ** 2 for i in range(n))
    if sxx <= 0 or syy <= 0:
        return None
    beta = sxy / sxx
    r2 = (sxy * sxy) / (sxx * syy)
    return beta, r2, n


def lin2reg(x1s, x2s, ys):
    """Multiple linear regression: y = a + b1 x1 + b2 x2.
    Returns (b1, b2, r2)."""
    n = len(ys)
    if n < 10:
        return None
    m1 = sum(x1s) / n
    m2 = sum(x2s) / n
    my = sum(ys) / n
    s11 = sum((x1s[i] - m1) ** 2 for i in range(n))
    s22 = sum((x2s[i] - m2) ** 2 for i in range(n))
    s12 = sum((x1s[i] - m1) * (x2s[i] - m2) for i in range(n))
    s1y = sum((x1s[i] - m1) * (ys[i] - my) for i in range(n))
    s2y = sum((x2s[i] - m2) * (ys[i] - my) for i in range(n))
    syy = sum((ys[i] - my) ** 2 for i in range(n))
    det = s11 * s22 - s12 * s12
    if det <= 1e-9:
        return None
    b1 = (s22 * s1y - s12 * s2y) / det
    b2 = (s11 * s2y - s12 * s1y) / det
    # R² for the multiple regression
    ssr = b1 * s1y + b2 * s2y
    r2 = ssr / syy if syy > 0 else 0
    return b1, b2, r2, n


def analyze_day(day: int):
    print(f"\n=== Day {day} ===")
    mids, obis, trades_signed = load_data(day)
    sorted_ts = sorted(mids.keys())
    n = len(sorted_ts)
    print(f"  Snapshots: {n}, ticks-with-trade: {sum(1 for ts in sorted_ts if trades_signed[ts] != 0)}")

    windows = [1, 5, 10, 20, 50]
    horizons = [1, 5, 10]

    # Pre-compute rolling cumulative flow at each tick
    flow_window = {w: [0.0] * n for w in windows}
    flow_buf = {w: deque(maxlen=w) for w in windows}
    for i, ts in enumerate(sorted_ts):
        sf = trades_signed.get(ts, 0)
        for w in windows:
            flow_buf[w].append(sf)
            flow_window[w][i] = sum(flow_buf[w])

    # Build feature/target matrices for each (window, horizon)
    print(f"\n  Univariate: ret_{{t+h}} = beta * cum_flow_w (last w ticks)")
    print(f"  {'window':>8} | {'h=1 beta (R²)':>20} {'h=5 beta (R²)':>20} {'h=10 beta (R²)':>20}")
    for w in windows:
        line = f"  {w:>8}"
        for h in horizons:
            xs, ys = [], []
            for i in range(n - h):
                ts = sorted_ts[i]
                ts_future = ts + h * TICK_SPACING
                fmid = mids.get(ts_future)
                if fmid is None:
                    continue
                cur_mid = mids[ts]
                xs.append(flow_window[w][i])
                ys.append(fmid - cur_mid)
            r = linreg(xs, ys)
            if r:
                beta, r2, nn = r
                line += f" {beta:>+8.4f} ({r2:>5.3f})  "
            else:
                line += " " * 22
        print(line)

    # OBI univariate
    print(f"\n  Book OBI standalone: ret_{{t+h}} = beta * obi_t")
    for h in horizons:
        xs, ys = [], []
        for i in range(n - h):
            ts = sorted_ts[i]
            ts_future = ts + h * TICK_SPACING
            fmid = mids.get(ts_future)
            obi = obis.get(ts)
            if fmid is None or obi is None:
                continue
            xs.append(obi)
            ys.append(fmid - mids[ts])
        r = linreg(xs, ys)
        if r:
            beta, r2, nn = r
            print(f"    h={h:>3}: beta={beta:>+8.4f}  R²={r2:>5.3f}  n={nn}")

    # Combined: ret_{t+h} = b1 * obi + b2 * cum_flow_5
    print(f"\n  Combined (OBI + 5-tick flow): does flow add to OBI?")
    for h in horizons:
        x1s, x2s, ys = [], [], []
        for i in range(n - h):
            ts = sorted_ts[i]
            ts_future = ts + h * TICK_SPACING
            fmid = mids.get(ts_future)
            obi = obis.get(ts)
            if fmid is None or obi is None:
                continue
            x1s.append(obi)
            x2s.append(flow_window[5][i])
            ys.append(fmid - mids[ts])
        r = lin2reg(x1s, x2s, ys)
        if r:
            b1, b2, r2, nn = r
            # Compare to OBI-only R² we just printed; if combined R² > OBI-only R², flow adds
            print(f"    h={h:>3}: obi_beta={b1:>+8.4f}  flow_beta={b2:>+8.4f}  combined R²={r2:>5.3f}  n={nn}")


if __name__ == "__main__":
    for day in [0, 1, 2]:
        analyze_day(day)
