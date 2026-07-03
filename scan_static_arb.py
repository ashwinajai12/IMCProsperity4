"""Scan Round 3 data for static cross-strike arbitrage opportunities.

Checks three structural bounds on call options (no vol model required):

  1. Call-spread bound (includes monotonicity):
     For K_low < K_high:  bid(K_low) - ask(K_high) ≤ K_high - K_low
     Violation = sell K_low / buy K_high yields more cash than the max loss
     of that spread at expiry. Risk-free profit = (bid_low - ask_high) - (K_h - K_l).

  2. Butterfly convexity:
     For K_low < K_mid < K_high with K_mid = (K_low+K_high)/2:
        ask(K_low) - 2*bid(K_mid) + ask(K_high) ≥ 0
     Violation = we BUY a guaranteed-non-negative payoff for negative cost.
     Risk-free profit = -(ask_low - 2*bid_mid + ask_high).

  3. Intrinsic floor:
     C(K) ≥ max(S - K, 0). For deep ITM, ask(K) ≥ S - K means we can buy
     the option for less than S - K, giving free PnL.

For each tick we use best bid/ask (level 1). Skip ticks where any required
level is missing.

Outputs per-day and total: violation count, total $ profit, mean violation $.
"""
import csv
from collections import defaultdict

STRIKES = [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]
DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"


def load_day(day: int):
    """Returns dict[timestamp][product] = (bid1, ask1)."""
    path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    snapshot = defaultdict(dict)
    with open(path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            ts = int(row["timestamp"])
            prod = row["product"]
            try:
                bid = float(row["bid_price_1"]) if row["bid_price_1"] else None
                ask = float(row["ask_price_1"]) if row["ask_price_1"] else None
            except ValueError:
                continue
            snapshot[ts][prod] = (bid, ask)
    return snapshot


def call_spread_violations(book: dict):
    """Returns list of (K_low, K_high, profit) for tradeable spread arbs."""
    out = []
    for i in range(len(STRIKES)):
        for j in range(i + 1, len(STRIKES)):
            K_lo, K_hi = STRIKES[i], STRIKES[j]
            sym_lo, sym_hi = f"VEV_{K_lo}", f"VEV_{K_hi}"
            if sym_lo not in book or sym_hi not in book:
                continue
            bid_lo = book[sym_lo][0]
            ask_hi = book[sym_hi][1]
            if bid_lo is None or ask_hi is None:
                continue
            # arb if (bid_lo - ask_hi) > (K_hi - K_lo)
            spread_value = bid_lo - ask_hi
            max_loss = K_hi - K_lo
            profit = spread_value - max_loss
            if profit > 0:
                out.append((K_lo, K_hi, profit))
    return out


def butterfly_violations(book: dict):
    """Returns list of (K_lo, K_mid, K_hi, profit) for tradeable butterfly arbs.

    Long butterfly = buy K_lo + buy K_hi, sell 2 × K_mid.
    Cost = ask_lo + ask_hi - 2 * bid_mid.
    If cost < 0, we get paid to enter a non-negative payoff structure.
    """
    out = []
    # Equally-spaced strike triples
    for i in range(len(STRIKES)):
        for k in range(i + 2, len(STRIKES)):
            K_lo, K_hi = STRIKES[i], STRIKES[k]
            K_mid_target = (K_lo + K_hi) / 2
            if K_mid_target != int(K_mid_target):
                continue
            K_mid = int(K_mid_target)
            if K_mid not in STRIKES:
                continue
            sym_lo = f"VEV_{K_lo}"
            sym_mid = f"VEV_{K_mid}"
            sym_hi = f"VEV_{K_hi}"
            if sym_lo not in book or sym_mid not in book or sym_hi not in book:
                continue
            ask_lo = book[sym_lo][1]
            bid_mid = book[sym_mid][0]
            ask_hi = book[sym_hi][1]
            if ask_lo is None or bid_mid is None or ask_hi is None:
                continue
            cost = ask_lo + ask_hi - 2 * bid_mid
            if cost < 0:
                out.append((K_lo, K_mid, K_hi, -cost))
    return out


def intrinsic_violations(book: dict):
    """Returns list of (K, profit) where ask(K) < S - K (deep ITM mispriced).

    S = mid of VELVETFRUIT_EXTRACT.
    """
    out = []
    if "VELVETFRUIT_EXTRACT" not in book:
        return out
    bid_s, ask_s = book["VELVETFRUIT_EXTRACT"]
    if bid_s is None or ask_s is None:
        return out
    S_mid = (bid_s + ask_s) / 2
    # Use bid_s as conservative S (we'd sell underlying at bid)
    for K in STRIKES:
        sym = f"VEV_{K}"
        if sym not in book:
            continue
        ask = book[sym][1]
        if ask is None:
            continue
        # Buy call at ask, short underlying at bid. At expiry holding pays
        # max(S_T - K, 0) and short pays K - S_T (well S_T - S_now offset).
        # Pure intrinsic arb: ask(K) + K < bid(S). Then buy call, short S.
        # Min terminal value of position = K - S_now + max(S_T - K, 0) - (S_T - S_now)
        #                               = K + max(S_T - K, 0) - S_T
        #                               = K + max(-K, -S_T) ≥ 0 always.
        # So we collect: bid(S) - ask(K) - K ≥ 0 if violation.
        profit = bid_s - ask - K
        if profit > 0:
            out.append((K, profit))
    return out


def scan_day(day: int):
    print(f"\n=== Day {day} ===")
    snaps = load_day(day)
    n_ticks = len(snaps)

    spread_count = 0
    spread_total = 0.0
    spread_max = 0.0
    spread_by_pair = defaultdict(lambda: [0, 0.0])

    bfly_count = 0
    bfly_total = 0.0
    bfly_max = 0.0
    bfly_by_triple = defaultdict(lambda: [0, 0.0])

    intrinsic_count = 0
    intrinsic_total = 0.0
    intrinsic_by_strike = defaultdict(lambda: [0, 0.0])

    for ts in sorted(snaps.keys()):
        book = snaps[ts]
        for K_lo, K_hi, profit in call_spread_violations(book):
            spread_count += 1
            spread_total += profit
            spread_max = max(spread_max, profit)
            key = f"{K_lo}/{K_hi}"
            spread_by_pair[key][0] += 1
            spread_by_pair[key][1] += profit
        for K_lo, K_mid, K_hi, profit in butterfly_violations(book):
            bfly_count += 1
            bfly_total += profit
            bfly_max = max(bfly_max, profit)
            key = f"{K_lo}/{K_mid}/{K_hi}"
            bfly_by_triple[key][0] += 1
            bfly_by_triple[key][1] += profit
        for K, profit in intrinsic_violations(book):
            intrinsic_count += 1
            intrinsic_total += profit
            key = K
            intrinsic_by_strike[key][0] += 1
            intrinsic_by_strike[key][1] += profit

    print(f"  Ticks: {n_ticks}")
    print(f"  Call-spread arbs: {spread_count} / {n_ticks} ({100*spread_count/n_ticks:.2f}%)")
    print(f"    total profit if 1 lot: ${spread_total:,.0f}, max single arb: ${spread_max:.2f}")
    if spread_by_pair:
        print(f"    top pairs:")
        sorted_pairs = sorted(spread_by_pair.items(), key=lambda x: -x[1][1])[:8]
        for pair, (cnt, tot) in sorted_pairs:
            print(f"      {pair}: {cnt} times, ${tot:,.0f}")

    print(f"  Butterfly arbs: {bfly_count} / {n_ticks} ({100*bfly_count/n_ticks:.2f}%)")
    print(f"    total profit if 1 lot: ${bfly_total:,.0f}, max single arb: ${bfly_max:.2f}")
    if bfly_by_triple:
        print(f"    top triples:")
        sorted_triples = sorted(bfly_by_triple.items(), key=lambda x: -x[1][1])[:8]
        for trip, (cnt, tot) in sorted_triples:
            print(f"      {trip}: {cnt} times, ${tot:,.0f}")

    print(f"  Intrinsic arbs: {intrinsic_count} / {n_ticks} ({100*intrinsic_count/n_ticks:.2f}%)")
    print(f"    total profit if 1 lot: ${intrinsic_total:,.0f}")
    if intrinsic_by_strike:
        print(f"    by strike:")
        sorted_strikes = sorted(intrinsic_by_strike.items(), key=lambda x: -x[1][1])[:8]
        for K, (cnt, tot) in sorted_strikes:
            print(f"      VEV_{K}: {cnt} times, ${tot:,.0f}")

    return {
        "spread": (spread_count, spread_total),
        "butterfly": (bfly_count, bfly_total),
        "intrinsic": (intrinsic_count, intrinsic_total),
    }


if __name__ == "__main__":
    totals = {"spread": [0, 0.0], "butterfly": [0, 0.0], "intrinsic": [0, 0.0]}
    for day in [0, 1, 2]:
        r = scan_day(day)
        for k, (c, t) in r.items():
            totals[k][0] += c
            totals[k][1] += t

    print(f"\n=== TOTALS (3 days, 1-lot per arb) ===")
    print(f"  Call-spread:  {totals['spread'][0]:>6} arbs, ${totals['spread'][1]:>10,.0f}")
    print(f"  Butterfly:    {totals['butterfly'][0]:>6} arbs, ${totals['butterfly'][1]:>10,.0f}")
    print(f"  Intrinsic:    {totals['intrinsic'][0]:>6} arbs, ${totals['intrinsic'][1]:>10,.0f}")
    grand = sum(t[1] for t in totals.values())
    print(f"  GRAND TOTAL: ${grand:,.0f}")
