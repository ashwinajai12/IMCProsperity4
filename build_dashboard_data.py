"""Build dashboard_data.js from R4 trade + price CSVs.

Reads round 4 days 1-3, emits window.RAW with:
  trades, prices (downsampled mid every 5k ts), mark_stats, products, marks.
"""
import csv, json
from collections import defaultdict
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round4")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/dashboard_data.js")

PRODUCTS = ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT",
            "VEV_4000", "VEV_4500", "VEV_5000", "VEV_5100",
            "VEV_5200", "VEV_5300", "VEV_5400", "VEV_5500",
            "VEV_6000", "VEV_6500"]

DAYS = [1, 2, 3]
DAY_OFFSET = 100_000  # gts = (day-1)*100k + ts (matches dashboard's day boundaries)

trades = []
mark_stats = defaultdict(lambda: defaultdict(lambda: {
    "buy_vol": 0, "sell_vol": 0, "buy_count": 0, "sell_count": 0,
    "buy_val": 0.0, "sell_val": 0.0,
}))
marks_set = set()
prices_by_product = defaultdict(list)

for day in DAYS:
    # trades
    with open(ROOT / f"trades_round_4_day_{day}.csv") as f:
        for row in csv.DictReader(f, delimiter=";"):
            ts = int(row["timestamp"])
            buyer = row["buyer"]; seller = row["seller"]; sym = row["symbol"]
            price = float(row["price"]); qty = int(row["quantity"])
            gts = (day - 1) * DAY_OFFSET + ts
            trades.append({
                "day": day, "ts": ts, "gts": gts,
                "buyer": buyer, "seller": seller, "sym": sym,
                "price": price, "qty": qty,
            })
            marks_set.update([buyer, seller])
            mb = mark_stats[buyer][sym]
            mb["buy_vol"] += qty; mb["buy_count"] += 1; mb["buy_val"] += price * qty
            ms = mark_stats[seller][sym]
            ms["sell_vol"] += qty; ms["sell_count"] += 1; ms["sell_val"] += price * qty

    # prices (downsample to every 5000 ts to keep file small + chart smooth)
    seen_buckets = defaultdict(set)
    with open(ROOT / f"prices_round_4_day_{day}.csv") as f:
        for row in csv.DictReader(f, delimiter=";"):
            try:
                ts = int(row["timestamp"]); prod = row["product"]
                mid = row["mid_price"]
                if not mid or prod not in PRODUCTS: continue
                bucket = ts // 5000
                if bucket in seen_buckets[prod]: continue
                seen_buckets[prod].add(bucket)
                gts = (day - 1) * DAY_OFFSET + ts
                prices_by_product[prod].append({"gts": gts, "mp": float(mid)})
            except (ValueError, KeyError):
                continue

# Ensure every product has an entry (even if empty so the dashboard renders)
for p in PRODUCTS:
    prices_by_product.setdefault(p, [])
    prices_by_product[p].sort(key=lambda x: x["gts"])

# Ensure all marks have entry for all products
marks = sorted(marks_set)
ms_clean = {}
for m in marks:
    ms_clean[m] = {}
    for p in PRODUCTS:
        ms_clean[m][p] = mark_stats[m].get(p, {
            "buy_vol": 0, "sell_vol": 0, "buy_count": 0, "sell_count": 0,
            "buy_val": 0, "sell_val": 0,
        })

raw = {
    "trades": trades,
    "prices": dict(prices_by_product),
    "mark_stats": ms_clean,
    "products": PRODUCTS,
    "marks": marks,
}

with open(OUT, "w") as f:
    f.write("window.RAW = ")
    json.dump(raw, f, separators=(",", ":"))
    f.write(";\n")

# Stats
n_trades = len(trades)
n_price_pts = sum(len(v) for v in prices_by_product.values())
size_kb = OUT.stat().st_size / 1024
print(f"trades:      {n_trades:>6}")
print(f"price pts:   {n_price_pts:>6}")
print(f"marks:       {len(marks)} ({', '.join(marks)})")
print(f"file size:   {size_kb:.1f} KB")
print(f"wrote:       {OUT}")
