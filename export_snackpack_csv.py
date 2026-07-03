"""Export SNACKPACK CSVs to /SNACKPACK folder, one prices file + one orderbook
file per product, stitched across R5 days 2/3/4.

For each product we write:
  SNACKPACK/<NAME>_prices.csv     day, timestamp, mid_price, profit_and_loss
  SNACKPACK/<NAME>_orderbook.csv  day, timestamp, bid_price_1/2/3, bid_volume_1/2/3,
                                   ask_price_1/2/3, ask_volume_1/2/3, mid_price
"""
import csv
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT_DIR = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/SNACKPACK")
DAYS = [2, 3, 4]
SNACKPACK = [
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
    "SNACKPACK_VANILLA",
]
SNACKPACK_SET = set(SNACKPACK)


def short(p: str) -> str:
    return p.replace("SNACKPACK_", "")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Open one writer pair per product
    price_writers = {}
    ob_writers = {}
    price_files = {}
    ob_files = {}

    for p in SNACKPACK:
        sp = short(p)
        price_files[p] = (OUT_DIR / f"{sp}_prices.csv").open("w", newline="")
        ob_files[p] = (OUT_DIR / f"{sp}_orderbook.csv").open("w", newline="")
        price_writers[p] = csv.writer(price_files[p])
        ob_writers[p] = csv.writer(ob_files[p])

        price_writers[p].writerow(["day", "timestamp", "mid_price", "profit_and_loss"])
        ob_writers[p].writerow([
            "day", "timestamp",
            "bid_price_1", "bid_volume_1",
            "bid_price_2", "bid_volume_2",
            "bid_price_3", "bid_volume_3",
            "ask_price_1", "ask_volume_1",
            "ask_price_2", "ask_volume_2",
            "ask_price_3", "ask_volume_3",
            "mid_price",
        ])

    counts = {p: 0 for p in SNACKPACK}
    for d in DAYS:
        path = ROOT / f"prices_round_5_day_{d}.csv"
        with path.open() as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                p = row["product"]
                if p not in SNACKPACK_SET:
                    continue
                ts = int(row["timestamp"])
                price_writers[p].writerow([d, ts, row["mid_price"], row["profit_and_loss"]])
                ob_writers[p].writerow([
                    d, ts,
                    row["bid_price_1"], row["bid_volume_1"],
                    row["bid_price_2"], row["bid_volume_2"],
                    row["bid_price_3"], row["bid_volume_3"],
                    row["ask_price_1"], row["ask_volume_1"],
                    row["ask_price_2"], row["ask_volume_2"],
                    row["ask_price_3"], row["ask_volume_3"],
                    row["mid_price"],
                ])
                counts[p] += 1

    for p in SNACKPACK:
        price_files[p].close()
        ob_files[p].close()

    print(f"Wrote 10 files to {OUT_DIR}/:")
    for p in SNACKPACK:
        sp = short(p)
        pf = OUT_DIR / f"{sp}_prices.csv"
        of = OUT_DIR / f"{sp}_orderbook.csv"
        print(f"  {sp:<12}  {counts[p]:>6} rows   "
              f"{pf.name} ({pf.stat().st_size/1024:.0f} KB)   "
              f"{of.name} ({of.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
