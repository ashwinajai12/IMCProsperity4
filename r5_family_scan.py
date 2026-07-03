import csv
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path


ROOT = Path(__file__).resolve().parent / "ROUND_5"
DAYS = [2, 3, 4]


def family(product: str) -> str:
    if product.startswith("GALAXY_SOUNDS_"):
        return "GALAXY_SOUNDS"
    if product.startswith("MICROCHIP_"):
        return "MICROCHIP"
    if product.startswith("SNACKPACK_"):
        return "SNACKPACK"
    if product.startswith("OXYGEN_SHAKE_"):
        return "OXYGEN_SHAKE"
    if product.startswith("PANEL_"):
        return "PANEL"
    if product.startswith("PEBBLES_"):
        return "PEBBLES"
    if product.startswith("ROBOT_"):
        return "ROBOT"
    if product.startswith("SLEEP_POD_"):
        return "SLEEP_POD"
    if product.startswith("TRANSLATOR_"):
        return "TRANSLATOR"
    if product.startswith("UV_VISOR_"):
        return "UV_VISOR"
    return product.split("_", 1)[0]


def load_day(day: int):
    rows = defaultdict(dict)
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        for row in csv.DictReader(f, delimiter=";"):
            if not row["mid_price"]:
                continue
            rows[row["product"]][int(row["timestamp"])] = (
                float(row["mid_price"]),
                int(row["bid_price_1"]) if row["bid_price_1"] else None,
                int(row["ask_price_1"]) if row["ask_price_1"] else None,
            )
    return rows


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def stdev(xs):
    if len(xs) < 2:
        return float("nan")
    m = mean(xs)
    return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5


def corr(a, b):
    ma = mean(a)
    mb = mean(b)
    sa = stdev(a)
    sb = stdev(b)
    if not math.isfinite(sa) or not math.isfinite(sb) or sa == 0 or sb == 0:
        return float("nan")
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / ((len(a) - 1) * sa * sb)


def main():
    pooled = defaultdict(list)
    spreads = defaultdict(list)
    aligned_by_day = {}

    for day in DAYS:
        day_rows = load_day(day)
        aligned_by_day[day] = day_rows
        for product, by_ts in day_rows.items():
            for mid, bid, ask in by_ts.values():
                pooled[product].append(mid)
                if bid is not None and ask is not None:
                    spreads[product].append(ask - bid)

    products = sorted(pooled)
    print("Product stats:")
    for p in products:
        xs = pooled[p]
        ws = spreads[p]
        print(f"{p:<34} fam={family(p):<14} mean={mean(xs):>9.1f} sd={stdev(xs):>7.1f} med_spread={sorted(ws)[len(ws)//2] if ws else 0:>4}")

    print("\nTop same-family correlations:")
    rows = []
    for a, b in combinations(products, 2):
        if family(a) != family(b):
            continue
        vals_a = []
        vals_b = []
        for day in DAYS:
            da = aligned_by_day[day].get(a, {})
            db = aligned_by_day[day].get(b, {})
            for ts in sorted(set(da) & set(db)):
                vals_a.append(da[ts][0])
                vals_b.append(db[ts][0])
        if len(vals_a) > 100:
            rows.append((corr(vals_a, vals_b), a, b))
    for c, a, b in sorted(rows, reverse=True)[:50]:
        print(f"{c:>7.4f}  {a:<34} {b}")


if __name__ == "__main__":
    main()
