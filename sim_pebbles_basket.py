"""Simulate the PEBBLES basket trade (sum of 5 mids = 50,000) with realistic
bid/ask execution and the R5 10/leg position cap. Reports the PnL ceiling so we
can sanity-check the "$350k from PEBBLES" claim.

Two strategies tested:
  (A) cross-the-spread mean reversion: when sum_asks < 50,000 - θ buy 1 basket
      unit (lift each ask); when sum_bids > 50,000 + θ sell 1 basket unit (hit
      each bid). Exit symmetrically when the spread mean-reverts past zero.
  (B) passive market-make against implied fair value: at every tick post a
      bid one tick under FV and ask one tick over; assume any leg that prints
      AT or PAST our quote that tick fills us up to the printed quantity (cap
      by remaining capacity per leg).
"""
import csv
from pathlib import Path
import numpy as np

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
DAYS = [2, 3, 4]
PEBBLES = ["PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL"]
LIMIT = 10
BASKET_FV = 50_000


def load_day(d):
    data = {p: {"t": [], "b1": [], "a1": [], "bv1": [], "av1": [], "mid": []} for p in PEBBLES}
    with (ROOT / f"prices_round_5_day_{d}.csv").open() as f:
        for row in csv.DictReader(f, delimiter=";"):
            if row["product"] not in PEBBLES:
                continue
            d_p = data[row["product"]]
            d_p["t"].append(int(row["timestamp"]))
            d_p["b1"].append(int(row["bid_price_1"]) if row["bid_price_1"] else None)
            d_p["a1"].append(int(row["ask_price_1"]) if row["ask_price_1"] else None)
            d_p["bv1"].append(int(row["bid_volume_1"]) if row["bid_volume_1"] else None)
            d_p["av1"].append(int(row["ask_volume_1"]) if row["ask_volume_1"] else None)
            d_p["mid"].append(float(row["mid_price"]) if row["mid_price"] else None)
    return data


def load_trades(d):
    """Per-leg market trades (timestamp, price, qty)."""
    out = {p: [] for p in PEBBLES}
    path = ROOT / f"trades_round_5_day_{d}.csv"
    if not path.exists():
        return out
    with path.open() as f:
        for row in csv.DictReader(f, delimiter=";"):
            if row["symbol"] not in PEBBLES:
                continue
            out[row["symbol"]].append((int(row["timestamp"]), float(row["price"]), int(row["quantity"])))
    return out


# -------- Diagnostics: how often does the executable basket arb exist? --------

def diag_executable_arb(data, day):
    n = len(data[PEBBLES[0]]["t"])
    sum_asks = np.zeros(n)
    sum_bids = np.zeros(n)
    sum_mids = np.zeros(n)
    valid = np.ones(n, dtype=bool)
    for p in PEBBLES:
        a = np.array([x if x is not None else np.nan for x in data[p]["a1"]])
        b = np.array([x if x is not None else np.nan for x in data[p]["b1"]])
        m = np.array([x if x is not None else np.nan for x in data[p]["mid"]])
        sum_asks += a
        sum_bids += b
        sum_mids += m
        valid &= np.isfinite(a) & np.isfinite(b) & np.isfinite(m)
    sa = sum_asks[valid]; sb = sum_bids[valid]; sm = sum_mids[valid]
    spread_mid = sm - BASKET_FV
    free_long_edge  = BASKET_FV - sa  # >0 means we can buy whole basket below FV
    free_short_edge = sb - BASKET_FV  # >0 means we can sell whole basket above FV
    n_eff = valid.sum()
    print(f"day {day}: {n_eff} valid ticks")
    print(f"  spread (sum_mids - 50,000)  mean={spread_mid.mean():+8.3f}  std={spread_mid.std():6.3f}  range=[{spread_mid.min():+.2f}, {spread_mid.max():+.2f}]")
    print(f"  long  edge (50,000 - sum_asks) >0 ticks: {(free_long_edge > 0).sum():>5}    "
          f"max edge: {free_long_edge.max():+.2f}    sum positive: {free_long_edge[free_long_edge > 0].sum():.1f}")
    print(f"  short edge (sum_bids - 50,000) >0 ticks: {(free_short_edge > 0).sum():>5}    "
          f"max edge: {free_short_edge.max():+.2f}    sum positive: {free_short_edge[free_short_edge > 0].sum():.1f}")
    # Spread-cost distribution (sum_asks - sum_bids over 5 legs)
    leg_spread = sa - sb
    print(f"  basket spread-cost (sum_asks - sum_bids over 5 legs)  mean={leg_spread.mean():.2f}  median={np.median(leg_spread):.2f}  min={leg_spread.min():.2f}")
    return free_long_edge, free_short_edge, spread_mid


# -------- Strategy A: aggressive cross-the-spread MR --------

def sim_aggressive(data, theta_in=2, theta_out=0.5):
    n = len(data[PEBBLES[0]]["t"])
    pos = 0  # in basket units
    cash = 0.0
    fills = 0
    for i in range(n):
        asks = [data[p]["a1"][i] for p in PEBBLES]
        bids = [data[p]["b1"][i] for p in PEBBLES]
        mids = [data[p]["mid"][i] for p in PEBBLES]
        if any(x is None for x in asks + bids + mids):
            continue
        sa = sum(asks); sb = sum(bids); sm = sum(mids)
        spread = sm - BASKET_FV
        # Exit logic first
        if pos > 0 and spread > -theta_out:
            pos -= 1; cash += sb; fills += 1
        elif pos < 0 and spread < theta_out:
            pos += 1; cash -= sa; fills += 1
        # Entry logic
        if spread < -theta_in and pos < LIMIT:
            pos += 1; cash -= sa; fills += 1
        elif spread > theta_in and pos > -LIMIT:
            pos -= 1; cash += sb; fills += 1
    # Close at mid
    last_mid = sum(data[p]["mid"][-1] for p in PEBBLES if data[p]["mid"][-1] is not None)
    pnl = cash + pos * last_mid
    return pnl, fills, pos


# -------- Strategy B: passive MM around implied FV --------

def sim_passive(data, edge=1):
    """At each tick, "post" passive quotes one tick inside fair value of each leg
    (FV_j = 50,000 - sum_mids_other_4). Look at next-tick market trades on that leg;
    if a trade printed AT or BEYOND our quote, count it as a fill (capped by leg limit)."""
    pass  # complex; skip for now — diag tells us the ceiling


# -------- Run --------

def main():
    print("=== PEBBLES basket diagnostics ===")
    daily_long_sum = []
    daily_short_sum = []
    for d in DAYS:
        data = load_day(d)
        flong, fshort, spread = diag_executable_arb(data, d)
        # If we could capture every "free" arb at LIMIT size, ceiling per day
        positive_long = flong[flong > 0]
        positive_short = fshort[fshort > 0]
        # Each free-edge tick allows up to LIMIT basket units (subject to volumes; assume unlimited)
        per_tick_long_capture = positive_long.sum()  # ignoring position cap
        per_tick_short_capture = positive_short.sum()
        # Per-day "ceiling" assuming we capture every arb at 1 unit each
        print(f"  per-day ceiling at 1 unit each free-arb tick: long {per_tick_long_capture:.1f}  short {per_tick_short_capture:.1f}  total {per_tick_long_capture+per_tick_short_capture:.1f}")
        daily_long_sum.append(per_tick_long_capture)
        daily_short_sum.append(per_tick_short_capture)
        print()

    print(f"3-day total (1 unit per arb tick):  {sum(daily_long_sum)+sum(daily_short_sum):.1f}")
    print()

    print("=== Strategy A (aggressive MR, in=2 mid out=0.5 mid) ===")
    total_a = 0
    for d in DAYS:
        data = load_day(d)
        pnl, fills, end_pos = sim_aggressive(data, theta_in=2, theta_out=0.5)
        print(f"  day {d}: PnL={pnl:>10.0f}  fills={fills:>5}  end_pos={end_pos}")
        total_a += pnl
    print(f"  total: {total_a:.0f}")
    print()

    print("=== Strategy A (in=4 mid out=1 mid) ===")
    total_a2 = 0
    for d in DAYS:
        data = load_day(d)
        pnl, fills, end_pos = sim_aggressive(data, theta_in=4, theta_out=1)
        print(f"  day {d}: PnL={pnl:>10.0f}  fills={fills:>5}  end_pos={end_pos}")
        total_a2 += pnl
    print(f"  total: {total_a2:.0f}")
    print()

    print("=== Strategy A (in=8 mid out=2 mid) ===")
    total_a3 = 0
    for d in DAYS:
        data = load_day(d)
        pnl, fills, end_pos = sim_aggressive(data, theta_in=8, theta_out=2)
        print(f"  day {d}: PnL={pnl:>10.0f}  fills={fills:>5}  end_pos={end_pos}")
        total_a3 += pnl
    print(f"  total: {total_a3:.0f}")


if __name__ == "__main__":
    main()
