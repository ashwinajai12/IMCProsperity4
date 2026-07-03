"""Bot identification via quote-pattern analysis.

For each product we look for signatures of deterministic NPC strategies:

  1. Quote-level persistence: how often does each absolute price appear in the
     book? A bot-driven level repeats; a stochastic market has shifting prices.

  2. Bid/ask offset stability: is (best_ask - best_bid) constant or shifting?
     Constant spread = single MM bot. Multi-modal = multiple bots in regimes.

  3. (Bid, ask) pair frequency: which (bid, ask) tuples appear most often?
     A dominant pair is a bot's "default" quote.

  4. Level-2 / Level-3 stability: deeper levels often expose stationary bots
     that price off a fixed model (e.g. a wall_mid ± offset bot).

  5. Quote→trade reactivity: when our hypothetical fair crosses the level,
     does the level disappear (we get filled) or stay? Disappearing = active
     bot adjusting; staying = passive bot waiting to be hit.

  6. Volume signatures: if a level always quotes the same volume (e.g. always
     30 lots), that's a fixed-size bot. Variable volume = different bot type.
"""
import csv
from collections import Counter, defaultdict

DATA_DIR = "/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3"

PRODUCTS = [
    "HYDROGEL_PACK", "VELVETFRUIT_EXTRACT",
    "VEV_4000", "VEV_4500", "VEV_5000", "VEV_5100",
    "VEV_5200", "VEV_5300", "VEV_5400", "VEV_5500",
    "VEV_6000", "VEV_6500",
]


def load_day(day: int):
    """ts -> prod -> {bids, asks, mid}"""
    path = f"{DATA_DIR}/prices_round_3_day_{day}.csv"
    snap = defaultdict(dict)
    with open(path) as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            ts = int(row["timestamp"])
            prod = row["product"]
            bids = []
            asks = []
            try:
                for i in [1, 2, 3]:
                    bp = row[f"bid_price_{i}"]
                    bv = row[f"bid_volume_{i}"]
                    ap = row[f"ask_price_{i}"]
                    av = row[f"ask_volume_{i}"]
                    bids.append((int(float(bp)), int(float(bv))) if bp else None)
                    asks.append((int(float(ap)), int(float(av))) if ap else None)
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except (ValueError, TypeError):
                continue
            snap[ts][prod] = {"bids": bids, "asks": asks, "mid": mid}
    return snap


def analyze_product(snaps: dict, prod: str):
    """Returns analysis dict for one product."""
    out = {
        "n_ticks": 0,
        "spread_dist": Counter(),       # spread distribution
        "bid_ask_pair": Counter(),      # (bid, ask) frequency
        "bid_l1_count": Counter(),      # absolute bid price counts
        "ask_l1_count": Counter(),
        "bid_l2_count": Counter(),
        "ask_l2_count": Counter(),
        "bid_vol_at_l1": defaultdict(Counter),  # price -> volume distribution
        "ask_vol_at_l1": defaultdict(Counter),
        "bid_offset_from_mid": Counter(),
        "ask_offset_from_mid": Counter(),
        "bid_offset_from_round": Counter(),  # for HYDROGEL the structural mean is 10000
    }
    structural = {"HYDROGEL_PACK": 10000, "VELVETFRUIT_EXTRACT": 5250}.get(prod, None)

    for ts, day_book in snaps.items():
        if prod not in day_book:
            continue
        b = day_book[prod]
        bids = b["bids"]
        asks = b["asks"]
        mid = b["mid"]
        if mid is None:
            continue
        out["n_ticks"] += 1

        # Level 1
        if bids[0] is not None and asks[0] is not None:
            bp, bv = bids[0]
            ap, av = asks[0]
            out["bid_l1_count"][bp] += 1
            out["ask_l1_count"][ap] += 1
            out["spread_dist"][ap - bp] += 1
            out["bid_ask_pair"][(bp, ap)] += 1
            out["bid_vol_at_l1"][bp][bv] += 1
            out["ask_vol_at_l1"][ap][av] += 1
            # offsets from mid (rounded to nearest int for histogram)
            out["bid_offset_from_mid"][int(round(mid - bp))] += 1
            out["ask_offset_from_mid"][int(round(ap - mid))] += 1
            if structural is not None:
                out["bid_offset_from_round"][bp - structural] += 1

        # Level 2
        if bids[1] is not None and asks[1] is not None:
            out["bid_l2_count"][bids[1][0]] += 1
            out["ask_l2_count"][asks[1][0]] += 1

    return out


def report_product(out: dict, prod: str):
    n = out["n_ticks"]
    if n == 0:
        return
    print(f"\n{'='*64}\n{prod}  (n={n} ticks)")
    print(f"{'='*64}")

    # Spread distribution
    print(f"\n  Spread distribution (top 8):")
    for spread, cnt in out["spread_dist"].most_common(8):
        pct = 100 * cnt / n
        print(f"    spread={spread:>3}  {cnt:>6} ticks ({pct:>5.1f}%)")

    # Most common (bid, ask) pairs
    print(f"\n  Top (bid, ask) pairs:")
    for (bp, ap), cnt in out["bid_ask_pair"].most_common(5):
        pct = 100 * cnt / n
        print(f"    ({bp:>5}, {ap:>5})  {cnt:>6} ticks ({pct:>5.1f}%)  spread={ap-bp}")

    # Top L1 bid/ask absolute prices
    print(f"\n  Most-quoted L1 bid prices (top 5):")
    for p, cnt in out["bid_l1_count"].most_common(5):
        print(f"    {p:>6}  {cnt:>6} ({100*cnt/n:>5.1f}%)")
    print(f"  Most-quoted L1 ask prices (top 5):")
    for p, cnt in out["ask_l1_count"].most_common(5):
        print(f"    {p:>6}  {cnt:>6} ({100*cnt/n:>5.1f}%)")

    # L2 most common
    print(f"\n  Most-quoted L2 bid prices (top 5):")
    for p, cnt in out["bid_l2_count"].most_common(5):
        if cnt >= 100:  # only meaningful if recurring
            print(f"    {p:>6}  {cnt:>6} ({100*cnt/n:>5.1f}%)")
    print(f"  Most-quoted L2 ask prices (top 5):")
    for p, cnt in out["ask_l2_count"].most_common(5):
        if cnt >= 100:
            print(f"    {p:>6}  {cnt:>6} ({100*cnt/n:>5.1f}%)")

    # Volume signatures at most-common L1 prices
    print(f"\n  Volume signature at most-quoted L1 BID:")
    top_bid_prices = [p for p, _ in out["bid_l1_count"].most_common(3)]
    for p in top_bid_prices:
        vols = out["bid_vol_at_l1"][p]
        n_p = sum(vols.values())
        top_v = vols.most_common(3)
        line = f"    bid={p}  total={n_p}  vols: " + " ".join(
            f"{v}:{c}({100*c/n_p:.0f}%)" for v, c in top_v
        )
        print(line)

    # Offset from mid distribution (top 5)
    print(f"\n  L1 bid offset from mid (mid - bid):")
    for off, cnt in out["bid_offset_from_mid"].most_common(5):
        print(f"    offset={off:>3}  {cnt:>6} ({100*cnt/n:>5.1f}%)")
    print(f"  L1 ask offset from mid (ask - mid):")
    for off, cnt in out["ask_offset_from_mid"].most_common(5):
        print(f"    offset={off:>3}  {cnt:>6} ({100*cnt/n:>5.1f}%)")

    # If applicable, bid offset from structural mean
    if out["bid_offset_from_round"]:
        print(f"\n  L1 bid offset from structural mean (top 5):")
        for off, cnt in out["bid_offset_from_round"].most_common(5):
            print(f"    offset={off:>+5}  {cnt:>6} ({100*cnt/n:>5.1f}%)")


if __name__ == "__main__":
    # Aggregate across all 3 days for max statistical power
    aggregated = {prod: {} for prod in PRODUCTS}

    for day in [0, 1, 2]:
        snaps = load_day(day)
        for prod in PRODUCTS:
            day_data = analyze_product(snaps, prod)
            # Merge into aggregated
            agg = aggregated[prod]
            if not agg:
                aggregated[prod] = day_data
            else:
                agg["n_ticks"] += day_data["n_ticks"]
                for key in ["spread_dist", "bid_ask_pair", "bid_l1_count",
                            "ask_l1_count", "bid_l2_count", "ask_l2_count",
                            "bid_offset_from_mid", "ask_offset_from_mid",
                            "bid_offset_from_round"]:
                    for k, v in day_data[key].items():
                        agg[key][k] = agg[key].get(k, 0) + v
                for key in ["bid_vol_at_l1", "ask_vol_at_l1"]:
                    for price, vols in day_data[key].items():
                        for v, c in vols.items():
                            agg[key][price][v] = agg[key][price].get(v, 0) + c

    for prod in PRODUCTS:
        report_product(aggregated[prod], prod)
