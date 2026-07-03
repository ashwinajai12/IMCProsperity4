"""Scan VEV trade tape for predictive power on next-N-tick VEV mid returns.

For each VEV trade we sign it:
  - price > mid_at_ts  → buyer-initiated  (+1)
  - price < mid_at_ts  → seller-initiated (-1)
  - price == mid       → unsigned        (0)

Then we measure:
  1. Conditional mean: E[ret_{t+h} | sign_t]  for h in {1,5,10,50,100}
  2. Regression: ret_{t+h} ~ signed_volume over window W
  3. Per-horizon hit rate

The key question: does buy-flow predict price moves up (and vice versa)?
If the conditional means are tight to zero, no signal. If they're directional
and survive across horizons, we have a real microstructure signal.
"""
import csv
from collections import defaultdict

DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"
TICK_SPACING = 100  # IMC timestamps per tick


def load_mids(day: int):
    """ts -> VEV mid"""
    path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    out = {}
    with open(path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            if row["product"] != "VELVETFRUIT_EXTRACT":
                continue
            ts = int(row["timestamp"])
            try:
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except ValueError:
                mid = None
            if mid is not None:
                out[ts] = mid
    return out


def load_trades(day: int):
    """ts -> list of (price, qty) for VELVETFRUIT_EXTRACT only."""
    path = f"{DATA_DIR}/trades_round_3_day_{day}.csv"
    out = defaultdict(list)
    with open(path) as f:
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
            out[ts].append((price, qty))
    return out


def sign_trades(trades_at_ts: list, mid: float):
    """Returns (signed_qty_total, n_trades). Each trade signed -1/0/+1 by mid comparison."""
    signed = 0
    n = 0
    for price, qty in trades_at_ts:
        if price > mid:
            signed += qty
        elif price < mid:
            signed -= qty
        n += 1
    return signed, n


def horizon_returns(mids: dict, ts: int, horizons: list):
    """Returns dict h -> (mid_{t+h*tick_spacing} - mid_t)."""
    cur = mids.get(ts)
    if cur is None:
        return None
    out = {}
    for h in horizons:
        future_ts = ts + h * TICK_SPACING
        f_mid = mids.get(future_ts)
        out[h] = f_mid - cur if f_mid is not None else None
    return out


def analyze_day(day: int, horizons: list):
    print(f"\n=== Day {day} ===")
    mids = load_mids(day)
    trades = load_trades(day)
    n_trade_ticks = len(trades)
    n_total_ticks = len(mids)
    print(f"  Total VEV mid snapshots: {n_total_ticks}")
    print(f"  Ticks with VEV trades:   {n_trade_ticks} ({100*n_trade_ticks/n_total_ticks:.1f}%)")

    # Bucket per signed-volume bucket
    buckets = defaultdict(list)  # signed_qty_bucket -> [returns at h]
    for h in horizons:
        buckets[h] = defaultdict(list)

    # Continuous regression data
    reg_data_per_h = {h: [] for h in horizons}  # list of (signed_qty, ret)

    for ts, tlist in trades.items():
        mid_now = mids.get(ts)
        if mid_now is None:
            continue
        signed, n = sign_trades(tlist, mid_now)
        rets = horizon_returns(mids, ts, horizons)
        if rets is None:
            continue
        for h in horizons:
            r = rets.get(h)
            if r is None:
                continue
            # Bucketize signed
            if signed > 0:
                bucket = "BUY"
            elif signed < 0:
                bucket = "SELL"
            else:
                bucket = "FLAT"
            buckets[h][bucket].append(r)
            reg_data_per_h[h].append((signed, r))

    # Print per-bucket per-horizon stats
    print(f"\n  Conditional E[ret_{{t+h}} | trade_sign_t]:")
    print(f"  {'Horizon':>8} {'BUY mean (n)':>20} {'SELL mean (n)':>20} {'FLAT mean (n)':>20}")
    for h in horizons:
        line = f"  {h:>8}"
        for bucket in ["BUY", "SELL", "FLAT"]:
            data = buckets[h][bucket]
            if data:
                mean = sum(data) / len(data)
                line += f"   {mean:>+8.3f} (n={len(data):>4})"
            else:
                line += f"   {'--':>16}"
        print(line)

    # Regression: ret = beta * signed_qty
    print(f"\n  Linear regression: ret_{{t+h}} = beta * signed_volume")
    print(f"  {'Horizon':>8} {'beta':>10} {'R²':>8} {'n':>6}")
    for h in horizons:
        data = reg_data_per_h[h]
        if len(data) < 10:
            continue
        xs = [d[0] for d in data]
        ys = [d[1] for d in data]
        n = len(xs)
        mx = sum(xs) / n
        my = sum(ys) / n
        sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        sxx = sum((xs[i] - mx) ** 2 for i in range(n))
        syy = sum((ys[i] - my) ** 2 for i in range(n))
        if sxx > 0:
            beta = sxy / sxx
            r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 0
            print(f"  {h:>8} {beta:>+10.4f} {r2:>8.4f} {n:>6}")

    # Hit rate: how often does sign(ret) match sign(signed_qty)?
    print(f"\n  Directional hit rate (sign of ret matches sign of trade flow):")
    print(f"  {'Horizon':>8} {'hit_rate':>10} {'n':>6}")
    for h in horizons:
        data = reg_data_per_h[h]
        signed_data = [(s, r) for s, r in data if s != 0 and r != 0]
        if not signed_data:
            continue
        hits = sum(1 for s, r in signed_data if (s > 0) == (r > 0))
        rate = hits / len(signed_data)
        print(f"  {h:>8} {rate:>10.4f} {len(signed_data):>6}")


if __name__ == "__main__":
    horizons = [1, 5, 10, 50, 100]
    for day in [0, 1, 2]:
        analyze_day(day, horizons)
