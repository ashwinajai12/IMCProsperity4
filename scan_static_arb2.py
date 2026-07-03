"""Deeper static-arb scan:
  - Mid-price near-violations (no actual arb, but show how tight chain is)
  - Level 2/3 book violations (dumb deeper quotes)
  - Synthetic forward implied vs market: VEV_4000 ≈ S - 4000.
    If C(4000) is sometimes substantially above intrinsic, what's the time-decay we're losing?
"""
import csv
from collections import defaultdict

STRIKES = [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]
DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"


def load_day_full(day: int):
    """Returns dict[ts][prod] = ((bid1, vol1, bid2, vol2, bid3, vol3), (ask1, av1, ask2, av2, ask3, av3), mid)."""
    path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    snapshot = defaultdict(dict)
    with open(path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            ts = int(row["timestamp"])
            prod = row["product"]
            try:
                bids = []
                asks = []
                for i in [1, 2, 3]:
                    b = float(row[f"bid_price_{i}"]) if row[f"bid_price_{i}"] else None
                    bv = float(row[f"bid_volume_{i}"]) if row[f"bid_volume_{i}"] else 0
                    a = float(row[f"ask_price_{i}"]) if row[f"ask_price_{i}"] else None
                    av = float(row[f"ask_volume_{i}"]) if row[f"ask_volume_{i}"] else 0
                    bids.append((b, bv))
                    asks.append((a, av))
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except ValueError:
                continue
            snapshot[ts][prod] = (bids, asks, mid)
    return snapshot


def mid_violations(book: dict):
    """Theoretical (mid-price) arb violations. Indicates chain pricing tightness."""
    spread_viols = []
    bfly_viols = []
    monotone_viols = []

    # Get mids for each strike
    mids = {}
    for K in STRIKES:
        sym = f"VEV_{K}"
        if sym in book and book[sym][2] is not None:
            mids[K] = book[sym][2]

    for i in range(len(STRIKES)):
        for j in range(i + 1, len(STRIKES)):
            K_lo, K_hi = STRIKES[i], STRIKES[j]
            if K_lo not in mids or K_hi not in mids:
                continue
            spread = mids[K_lo] - mids[K_hi]
            # Monotonicity: spread ≥ 0
            if spread < 0:
                monotone_viols.append((K_lo, K_hi, -spread))
            # Spread bound: spread ≤ K_hi - K_lo
            if spread > K_hi - K_lo:
                spread_viols.append((K_lo, K_hi, spread - (K_hi - K_lo)))

    for i in range(len(STRIKES)):
        for k in range(i + 2, len(STRIKES)):
            K_lo, K_hi = STRIKES[i], STRIKES[k]
            K_mid_target = (K_lo + K_hi) / 2
            if K_mid_target != int(K_mid_target):
                continue
            K_mid = int(K_mid_target)
            if K_mid not in STRIKES or K_mid not in mids or K_lo not in mids or K_hi not in mids:
                continue
            cost = mids[K_lo] + mids[K_hi] - 2 * mids[K_mid]
            if cost < 0:
                bfly_viols.append((K_lo, K_mid, K_hi, -cost))

    return spread_viols, bfly_viols, monotone_viols


def level2_arbs(book: dict):
    """Same arb checks but using level-2 prices instead of level 1."""
    out_spread = []
    out_bfly = []
    for i in range(len(STRIKES)):
        for j in range(i + 1, len(STRIKES)):
            K_lo, K_hi = STRIKES[i], STRIKES[j]
            sym_lo, sym_hi = f"VEV_{K_lo}", f"VEV_{K_hi}"
            if sym_lo not in book or sym_hi not in book:
                continue
            bids_lo, _, _ = book[sym_lo]
            _, asks_hi, _ = book[sym_hi]
            # Use level 2 if available
            bid_lo_l2 = bids_lo[1][0] if bids_lo[1][0] is not None else None
            ask_hi_l2 = asks_hi[1][0] if asks_hi[1][0] is not None else None
            if bid_lo_l2 is None or ask_hi_l2 is None:
                continue
            spread_value = bid_lo_l2 - ask_hi_l2
            max_loss = K_hi - K_lo
            profit = spread_value - max_loss
            if profit > 0:
                out_spread.append((K_lo, K_hi, profit))
    return out_spread


def synthetic_forward_premium(book: dict):
    """For VEV_4000: market price - intrinsic. The premium represents
    optionality value (time value of being able to cap at 0)."""
    if "VEV_4000" not in book or "VELVETFRUIT_EXTRACT" not in book:
        return None
    bids_4k, asks_4k, mid_4k = book["VEV_4000"]
    bids_s, asks_s, mid_s = book["VELVETFRUIT_EXTRACT"]
    if mid_4k is None or mid_s is None:
        return None
    intrinsic = max(mid_s - 4000, 0)
    return mid_4k - intrinsic


def scan_day_v2(day: int):
    print(f"\n=== Day {day} ===")
    snaps = load_day_full(day)
    n_ticks = len(snaps)

    mid_spread_count, mid_spread_total = 0, 0.0
    mid_bfly_count, mid_bfly_total = 0, 0.0
    mid_mono_count = 0

    bfly_by_triple_mid = defaultdict(lambda: [0, 0.0])
    spread_by_pair_mid = defaultdict(lambda: [0, 0.0])

    l2_spread_count, l2_spread_total = 0, 0.0

    syn_forward_premiums = []

    for ts in sorted(snaps.keys()):
        book = snaps[ts]
        s_v, b_v, m_v = mid_violations(book)
        for K_lo, K_hi, p in s_v:
            mid_spread_count += 1
            mid_spread_total += p
            spread_by_pair_mid[f"{K_lo}/{K_hi}"][0] += 1
            spread_by_pair_mid[f"{K_lo}/{K_hi}"][1] += p
        for K_lo, K_mid, K_hi, p in b_v:
            mid_bfly_count += 1
            mid_bfly_total += p
            bfly_by_triple_mid[f"{K_lo}/{K_mid}/{K_hi}"][0] += 1
            bfly_by_triple_mid[f"{K_lo}/{K_mid}/{K_hi}"][1] += p
        mid_mono_count += len(m_v)

        for K_lo, K_hi, p in level2_arbs(book):
            l2_spread_count += 1
            l2_spread_total += p

        sfp = synthetic_forward_premium(book)
        if sfp is not None:
            syn_forward_premiums.append(sfp)

    print(f"  Ticks: {n_ticks}")
    print(f"  MID-PRICE violations (theoretical, not tradeable):")
    print(f"    Monotonicity (mid_lo < mid_hi): {mid_mono_count}")
    print(f"    Call-spread > max payoff: {mid_spread_count}, total ${mid_spread_total:,.2f}")
    if spread_by_pair_mid:
        for pair, (cnt, tot) in sorted(spread_by_pair_mid.items(), key=lambda x: -x[1][1])[:5]:
            print(f"      {pair}: {cnt} times, ${tot:,.2f}")
    print(f"    Butterfly < 0: {mid_bfly_count}, total ${mid_bfly_total:,.2f}")
    if bfly_by_triple_mid:
        for trip, (cnt, tot) in sorted(bfly_by_triple_mid.items(), key=lambda x: -x[1][1])[:5]:
            print(f"      {trip}: {cnt} times, ${tot:,.2f}")
    print(f"  LEVEL-2 spread arbs (tradeable but lower priority): {l2_spread_count}, total ${l2_spread_total:,.2f}")
    print(f"  VEV_4000 premium-over-intrinsic stats:")
    if syn_forward_premiums:
        sp = syn_forward_premiums
        sp.sort()
        n = len(sp)
        print(f"    n={n}  min={sp[0]:.2f}  med={sp[n//2]:.2f}  mean={sum(sp)/n:.2f}  max={sp[-1]:.2f}")
        # premium quantiles
        q05 = sp[int(0.05*n)]
        q95 = sp[int(0.95*n)]
        print(f"    p05={q05:.2f}  p95={q95:.2f}")


if __name__ == "__main__":
    for day in [0, 1, 2]:
        scan_day_v2(day)
