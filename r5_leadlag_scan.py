import csv
import math
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent / "ROUND_5"
DAYS = [2, 3, 4]
LOOKBACK = 50
VAR_ALPHA = 0.02
Z_ENTRY = 2.0
HORIZONS = [50, 100, 150, 200]
EOD_TICK = 9500
OUT = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"

CURRENT_TAKES = {
    ("GALAXY_SOUNDS_BLACK_HOLES", "SLEEP_POD_POLYESTER", 100, -1),
    ("ROBOT_IRONING", "UV_VISOR_RED", 100, +1),
    ("TRANSLATOR_ASTRO_BLACK", "SLEEP_POD_NYLON", 100, -1),
}


def family(product: str) -> str:
    for prefix in (
        "GALAXY_SOUNDS_",
        "MICROCHIP_",
        "SNACKPACK_",
        "OXYGEN_SHAKE_",
        "PANEL_",
        "PEBBLES_",
        "ROBOT_",
        "SLEEP_POD_",
        "TRANSLATOR_",
        "UV_VISOR_",
    ):
        if product.startswith(prefix):
            return prefix.rstrip("_")
    return product.split("_", 1)[0]


def load_day(day: int):
    rows = defaultdict(dict)
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        for row in csv.DictReader(f, delimiter=";"):
            if not row["mid_price"]:
                continue
            p = row["product"]
            ts = int(row["timestamp"])
            rows[p][ts] = {
                "mid": float(row["mid_price"]),
                "bid": int(row["bid_price_1"]) if row["bid_price_1"] else None,
                "ask": int(row["ask_price_1"]) if row["ask_price_1"] else None,
            }

    ticks = sorted(next(iter(rows.values())).keys())
    by_product = {}
    for p, by_ts in rows.items():
        by_product[p] = {
            "mid": [by_ts[ts]["mid"] for ts in ticks],
            "bid": [by_ts[ts]["bid"] for ts in ticks],
            "ask": [by_ts[ts]["ask"] for ts in ticks],
        }
    return ticks, by_product


def leader_events(mids: list[float]) -> list[tuple[int, int]]:
    events = []
    var = None
    for i in range(LOOKBACK, len(mids)):
        ret = mids[i] - mids[i - LOOKBACK]
        if var is None:
            var = max(ret * ret, 1.0)
            continue
        var = (1 - VAR_ALPHA) * var + VAR_ALPHA * ret * ret
        sigma = max(var, 1.0) ** 0.5
        z = ret / sigma
        if z > Z_ENTRY:
            events.append((i, +1))
        elif z < -Z_ENTRY:
            events.append((i, -1))
    return events


def trade_pnl(follower, entry_i: int, exit_i: int, direction: int) -> float | None:
    bid0 = follower["bid"][entry_i]
    ask0 = follower["ask"][entry_i]
    bid1 = follower["bid"][exit_i]
    ask1 = follower["ask"][exit_i]
    if bid0 is None or ask0 is None or bid1 is None or ask1 is None:
        return None
    if direction > 0:
        return bid1 - ask0
    return bid0 - ask1


def simulate(day_data, events_by_leader, leader: str, follower: str, horizon: int, eff_sign: int):
    day_pnl = {}
    day_trades = {}
    trade_pnls = []
    for day, (_, products) in day_data.items():
        follower_book = products[follower]
        last_event = -10 ** 9
        pnl = 0.0
        n = 0
        for event_i, event_dir in events_by_leader[day][leader]:
            if event_i - last_event < horizon:
                continue
            if event_i + horizon >= EOD_TICK:
                continue
            direction = event_dir * eff_sign
            p = trade_pnl(follower_book, event_i, event_i + horizon, direction)
            if p is None:
                continue
            pnl += p
            trade_pnls.append(p)
            n += 1
            last_event = event_i
        day_pnl[day] = pnl
        day_trades[day] = n
    return day_pnl, day_trades, trade_pnls


def main():
    day_data = {day: load_day(day) for day in DAYS}
    products = sorted(day_data[DAYS[0]][1])
    events_by_leader = {day: {} for day in DAYS}
    for day, (_, by_product) in day_data.items():
        for leader in products:
            events_by_leader[day][leader] = leader_events(by_product[leader]["mid"])

    rows = []
    for leader in products:
        for follower in products:
            if leader == follower:
                continue
            for horizon in HORIZONS:
                for eff_sign in (-1, +1):
                    day_pnl, day_trades, trade_pnls = simulate(
                        day_data, events_by_leader, leader, follower, horizon, eff_sign
                    )
                    total_n = sum(day_trades.values())
                    if total_n < 8:
                        continue
                    total = sum(day_pnl.values())
                    mean = total / total_n if total_n else 0.0
                    sd = 0.0
                    if len(trade_pnls) > 1:
                        m = mean
                        sd = (sum((x - m) ** 2 for x in trade_pnls) / (len(trade_pnls) - 1)) ** 0.5
                    win = sum(1 for x in trade_pnls if x > 0) / len(trade_pnls)
                    min_day = min(day_pnl.values())
                    pos_days = sum(1 for x in day_pnl.values() if x > 0)
                    score = total + 2 * min_day
                    rows.append({
                        "leader": leader,
                        "follower": follower,
                        "horizon": horizon,
                        "eff_sign": eff_sign,
                        "total": total,
                        "score": score,
                        "min_day": min_day,
                        "pos_days": pos_days,
                        "trades": total_n,
                        "mean": mean,
                        "sd": sd,
                        "win": win,
                        "cross_family": family(leader) != family(follower),
                        "current": (leader, follower, horizon, eff_sign) in CURRENT_TAKES,
                        **{f"d{day}_pnl": day_pnl[day] for day in DAYS},
                        **{f"d{day}_n": day_trades[day] for day in DAYS},
                    })

    rows.sort(key=lambda r: (r["score"], r["total"]), reverse=True)
    fields = [
        "leader", "follower", "horizon", "eff_sign", "total", "score",
        "min_day", "pos_days", "trades", "mean", "sd", "win",
        "cross_family", "current",
        "d2_pnl", "d2_n", "d3_pnl", "d3_n", "d4_pnl", "d4_n",
    ]
    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    def show(title, filtered):
        print(f"\n{title}")
        for r in filtered[:25]:
            print(
                f"{r['total']:>8.0f} score={r['score']:>8.0f} min={r['min_day']:>7.0f} "
                f"pos={r['pos_days']}/3 n={r['trades']:>3} mean={r['mean']:>6.1f} "
                f"h={r['horizon']:<3} sign={r['eff_sign']:+d} "
                f"{r['leader']} -> {r['follower']} "
                f"days=({r['d2_pnl']:.0f},{r['d3_pnl']:.0f},{r['d4_pnl']:.0f})"
            )

    stable = [r for r in rows if r["pos_days"] == 3 and r["min_day"] > 0]
    cross_stable = [r for r in stable if r["cross_family"]]
    unseen_cross = [r for r in cross_stable if not r["current"]]
    show("Top stable cross-family candidates not already enabled:", unseen_cross)
    show("Top stable candidates including same-family:", stable)
    show("Current enabled takes as measured by scan:", [r for r in rows if r["current"]])
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
