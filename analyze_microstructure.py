"""Microstructure interrogation:
Q1: Order book depth during the largest down-moves on D1 and D2 (HYD and VEV).
Q2: Trade quantity distribution during ts=75k-90k (all 3 days).
Q3: Lagged correlation VEV(t) vs HYD(t+k) for k in {-5..+5}.
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")


def load_prices(day: int):
    """Returns dict[product] -> list of dicts (one per tick)."""
    out = defaultdict(list)
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            ts = int(row["timestamp"])
            prod = row["product"]
            def i(k):
                v = row.get(k, "")
                return int(v) if v not in ("", None) else None
            def fl(k):
                v = row.get(k, "")
                return float(v) if v not in ("", None) else None
            out[prod].append({
                "ts": ts,
                "bid1": i("bid_price_1"), "bv1": i("bid_volume_1"),
                "bid2": i("bid_price_2"), "bv2": i("bid_volume_2"),
                "bid3": i("bid_price_3"), "bv3": i("bid_volume_3"),
                "ask1": i("ask_price_1"), "av1": i("ask_volume_1"),
                "ask2": i("ask_price_2"), "av2": i("ask_volume_2"),
                "ask3": i("ask_price_3"), "av3": i("ask_volume_3"),
                "mid": fl("mid_price"),
            })
    return out


def load_trades(day: int):
    out = []
    with open(DATA / f"trades_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            out.append({
                "ts": int(row["timestamp"]),
                "sym": row["symbol"],
                "price": float(row["price"]),
                "qty": int(row["quantity"]),
            })
    return out


# ─── Q1: largest down-moves and the bid book around them ──────────────────

def find_biggest_down_moves(rows, sym, top_n=5, lookback_ticks=50):
    """Find the biggest mid-price drops over `lookback_ticks` ticks."""
    mids = [(r["ts"], r["mid"]) for r in rows if r["mid"] is not None]
    moves = []
    # ticks are spaced 100 apart in this data
    step = lookback_ticks
    for i in range(step, len(mids)):
        delta = mids[i][1] - mids[i - step][1]
        moves.append((delta, mids[i - step][0], mids[i][0], mids[i - step][1], mids[i][1]))
    moves.sort()  # most negative first
    return moves[:top_n]


def book_snapshot(rows, ts):
    """Find row at ts, return dict of L1/L2/L3 bid+ask volumes."""
    for r in rows:
        if r["ts"] == ts:
            return r
    return None


def q1_book_depth():
    print("=" * 78)
    print("Q1: Order book depth during largest down-moves")
    print("=" * 78)
    for day in (1, 2):
        prices = load_prices(day)
        for sym in ("HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"):
            rows = prices[sym]
            print(f"\n--- Day {day}, {sym} ---")
            big = find_biggest_down_moves(rows, sym, top_n=3, lookback_ticks=50)
            if not big:
                print("  no data")
                continue
            for delta, ts0, ts1, p0, p1 in big:
                print(f"\n  Move: {p0:.0f} -> {p1:.0f} ({delta:+.1f}) over ts {ts0:,} -> {ts1:,} ({(ts1-ts0)/100:.0f} ticks)")
                # Sample the book at 6 points: ts0, ts0+10, ts0+20, ts0+30, ts0+40, ts1
                sample_ts = [ts0 + 100 * k for k in (0, 10, 20, 30, 40, 50)]
                if sample_ts[-1] != ts1:
                    sample_ts[-1] = ts1
                print(f"    {'ts':>8}  {'bid1':>6}/{'bv1':<3} {'bid2':>6}/{'bv2':<3} {'bid3':>6}/{'bv3':<3}  {'ask1':>6}/{'av1':<3}  {'mid':>7}")
                for ts in sample_ts:
                    snap = book_snapshot(rows, ts)
                    if snap is None:
                        continue
                    def fmt(p, v):
                        if p is None: return f"{'--':>6}/{'--':<3}"
                        vv = v if v is not None else 0
                        return f"{p:>6}/{vv:<3}"
                    print(f"    {ts:>8}  {fmt(snap['bid1'], snap['bv1'])} {fmt(snap['bid2'], snap['bv2'])} {fmt(snap['bid3'], snap['bv3'])}  {fmt(snap['ask1'], snap['av1'])}  {snap['mid']:>7.1f}")


# ─── Q2: tape footprint in ts 75k-90k ─────────────────────────────────────

def q2_tape_footprint():
    print("\n" + "=" * 78)
    print("Q2: Trade quantity distribution during ts=75k-90k")
    print("=" * 78)
    for day in (0, 1, 2):
        trades = load_trades(day)
        for sym in ("HYDROGEL_PACK", "VELVETFRUIT_EXTRACT"):
            window = [t for t in trades if t["sym"] == sym and 75_000 <= t["ts"] <= 90_000]
            if not window:
                print(f"\n  Day {day}, {sym}: no trades in window")
                continue
            qtys = [t["qty"] for t in window]
            buckets = defaultdict(int)
            bucket_size = defaultdict(int)
            for q in qtys:
                if q <= 3:
                    bk = "1-3"
                elif q <= 9:
                    bk = "4-9"
                elif q <= 19:
                    bk = "10-19"
                else:
                    bk = "20+"
                buckets[bk] += 1
                bucket_size[bk] += q
            total = len(qtys)
            tot_size = sum(qtys)
            print(f"\n  Day {day}, {sym}: {total} trades, total volume {tot_size}, "
                  f"avg qty {tot_size/total:.1f}, max {max(qtys)}, median {sorted(qtys)[total//2]}")
            print(f"    {'bucket':>6}  {'#trades':>7} ({'pct':>5})  {'volume':>7} ({'pct':>5})")
            for bk in ("1-3", "4-9", "10-19", "20+"):
                cnt = buckets[bk]
                vol = bucket_size[bk]
                if cnt:
                    print(f"    {bk:>6}  {cnt:>7} ({100*cnt/total:>4.1f}%)  {vol:>7} ({100*vol/tot_size:>4.1f}%)")


# ─── Q3: cross-asset lagged correlation VEV vs HYD ────────────────────────

def returns_aligned(prices, sym1, sym2):
    """Return aligned 1-tick mid returns for two products on common ts."""
    map1 = {r["ts"]: r["mid"] for r in prices[sym1] if r["mid"] is not None}
    map2 = {r["ts"]: r["mid"] for r in prices[sym2] if r["mid"] is not None}
    common = sorted(set(map1) & set(map2))
    p1 = [map1[t] for t in common]
    p2 = [map2[t] for t in common]
    r1 = [p1[i + 1] - p1[i] for i in range(len(p1) - 1)]
    r2 = [p2[i + 1] - p2[i] for i in range(len(p2) - 1)]
    return r1, r2


def correlate(x, y):
    n = len(x)
    if n < 5: return float("nan")
    mx = sum(x) / n; my = sum(y) / n
    num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    den = math.sqrt(sum((xi - mx) ** 2 for xi in x) * sum((yi - my) ** 2 for yi in y))
    return num / den if den > 0 else float("nan")


def q3_lagged_corr():
    print("\n" + "=" * 78)
    print("Q3: Lagged correlation VEV(t) vs HYD(t+k)")
    print("=" * 78)
    print("    Positive k: VEV leads HYD (we expect this if VEV moves first).")
    print("    Negative k: HYD leads VEV.")
    print("    Significance bar: |r| > 1.96/sqrt(N) is p<0.05 two-tailed.")
    for day in (0, 1, 2):
        prices = load_prices(day)
        rv, rh = returns_aligned(prices, "VELVETFRUIT_EXTRACT", "HYDROGEL_PACK")
        n = len(rv)
        if n == 0:
            print(f"\n  Day {day}: no aligned data")
            continue
        sig_threshold = 1.96 / math.sqrt(n)
        print(f"\n  Day {day}: N = {n} aligned 1-tick returns, |r| > {sig_threshold:.4f} significant @ p=0.05")
        print(f"    {'lag k':>6}  {'corr(VEV(t), HYD(t+k))':>24}  {'sig?':>6}")
        for k in (-5, -3, -1, 0, 1, 3, 5):
            if k >= 0:
                x = rv[:n - k] if k > 0 else rv[:]
                y = rh[k:] if k > 0 else rh[:]
            else:
                x = rv[-k:]
                y = rh[: n + k]
            r = correlate(x, y)
            sig = "*" if abs(r) > sig_threshold else ""
            print(f"    {k:>6}  {r:>24.4f}  {sig:>6}")


if __name__ == "__main__":
    q1_book_depth()
    q2_tape_footprint()
    q3_lagged_corr()
