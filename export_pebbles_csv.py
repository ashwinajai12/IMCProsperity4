"""Filter R5 prices CSVs to PEBBLES-only and emit two CSV files:

  pebbles_prices.csv     long format with day, timestamp, product, mid_price, pnl
  pebbles_orderbook.csv  long format with the full L3 book (bid_1/2/3, ask_1/2/3, vols)

Plus wide-format companions for analysis:
  pebbles_prices_wide.csv     one row per (day, timestamp), 5 mid columns
  pebbles_orderbook_wide.csv  one row per (day, timestamp), 30 L3 columns

Stitched across days 2/3/4. Day numbers are preserved in a 'day' column so you can
filter or concatenate trivially.
"""
import csv
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT_DIR = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DAYS = [2, 3, 4]
PEBBLES = [
    "PEBBLES_XS",
    "PEBBLES_S",
    "PEBBLES_M",
    "PEBBLES_L",
    "PEBBLES_XL",
]
PEBBLES_SET = set(PEBBLES)


def short(p: str) -> str:
    return p.replace("PEBBLES_", "")


def main():
    prices_long = OUT_DIR / "pebbles_prices.csv"
    ob_long = OUT_DIR / "pebbles_orderbook.csv"
    prices_wide = OUT_DIR / "pebbles_prices_wide.csv"
    ob_wide = OUT_DIR / "pebbles_orderbook_wide.csv"

    # ---- long format outputs ----
    with prices_long.open("w", newline="") as f_p, ob_long.open("w", newline="") as f_o:
        wp = csv.writer(f_p)
        wp.writerow(["day", "timestamp", "product", "mid_price", "profit_and_loss"])
        wo = csv.writer(f_o)
        wo.writerow([
            "day", "timestamp", "product",
            "bid_price_1", "bid_volume_1",
            "bid_price_2", "bid_volume_2",
            "bid_price_3", "bid_volume_3",
            "ask_price_1", "ask_volume_1",
            "ask_price_2", "ask_volume_2",
            "ask_price_3", "ask_volume_3",
            "mid_price",
        ])

        # Buffer wide rows in memory: keyed by (day, timestamp).
        wide_prices = {}
        wide_ob = {}

        n_rows = 0
        for d in DAYS:
            path = ROOT / f"prices_round_5_day_{d}.csv"
            with path.open() as f:
                reader = csv.DictReader(f, delimiter=";")
                for row in reader:
                    if row["product"] not in PEBBLES_SET:
                        continue
                    n_rows += 1
                    ts = int(row["timestamp"])
                    prod = row["product"]

                    wp.writerow([d, ts, prod, row["mid_price"], row["profit_and_loss"]])
                    wo.writerow([
                        d, ts, prod,
                        row["bid_price_1"], row["bid_volume_1"],
                        row["bid_price_2"], row["bid_volume_2"],
                        row["bid_price_3"], row["bid_volume_3"],
                        row["ask_price_1"], row["ask_volume_1"],
                        row["ask_price_2"], row["ask_volume_2"],
                        row["ask_price_3"], row["ask_volume_3"],
                        row["mid_price"],
                    ])

                    key = (d, ts)
                    if key not in wide_prices:
                        wide_prices[key] = {p: "" for p in PEBBLES}
                        wide_ob[key] = {}
                    wide_prices[key][prod] = row["mid_price"]
                    for k in (1, 2, 3):
                        wide_ob[key][f"{short(prod)}_b{k}"] = row[f"bid_price_{k}"]
                        wide_ob[key][f"{short(prod)}_bv{k}"] = row[f"bid_volume_{k}"]
                        wide_ob[key][f"{short(prod)}_a{k}"] = row[f"ask_price_{k}"]
                        wide_ob[key][f"{short(prod)}_av{k}"] = row[f"ask_volume_{k}"]
                    wide_ob[key][f"{short(prod)}_mid"] = row["mid_price"]

    # ---- wide format outputs ----
    with prices_wide.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["day", "timestamp"] + [f"mid_{short(p)}" for p in PEBBLES])
        for (d, ts), mids in sorted(wide_prices.items()):
            w.writerow([d, ts] + [mids.get(p, "") for p in PEBBLES])

    with ob_wide.open("w", newline="") as f:
        cols_per_product = []
        for p in PEBBLES:
            sp = short(p)
            for k in (1, 2, 3):
                cols_per_product.extend([f"{sp}_b{k}", f"{sp}_bv{k}"])
            for k in (1, 2, 3):
                cols_per_product.extend([f"{sp}_a{k}", f"{sp}_av{k}"])
            cols_per_product.append(f"{sp}_mid")
        w = csv.writer(f)
        w.writerow(["day", "timestamp"] + cols_per_product)
        for (d, ts), book in sorted(wide_ob.items()):
            w.writerow([d, ts] + [book.get(c, "") for c in cols_per_product])

    print(f"Wrote {n_rows:,} long-format rows total (across {len(DAYS)} days × {len(PEBBLES)} products):")
    for fp in (prices_long, ob_long, prices_wide, ob_wide):
        print(f"  {fp}  ({fp.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
