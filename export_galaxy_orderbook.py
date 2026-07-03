"""Export per-product order-book CSVs for the 5 Galaxy Sounds products (R5 days 2/3/4).

One CSV per product, columns:
  day, timestamp,
  bid_price_1, bid_volume_1, bid_price_2, bid_volume_2, bid_price_3, bid_volume_3,
  ask_price_1, ask_volume_1, ask_price_2, ask_volume_2, ask_price_3, ask_volume_3,
  mid_price

Schema matches the IMC source CSVs so files are drop-in compatible.
"""
import csv
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT_DIR = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_orderbooks")
OUT_DIR.mkdir(exist_ok=True)

PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
DAYS = [2, 3, 4]

COLS = [
    "day", "timestamp",
    "bid_price_1", "bid_volume_1", "bid_price_2", "bid_volume_2", "bid_price_3", "bid_volume_3",
    "ask_price_1", "ask_volume_1", "ask_price_2", "ask_volume_2", "ask_price_3", "ask_volume_3",
    "mid_price",
]


def main():
    rows_by_prod = {p: [] for p in PRODUCTS}
    for day in DAYS:
        path = ROOT / f"prices_round_5_day_{day}.csv"
        with path.open() as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                prod = row["product"]
                if prod not in rows_by_prod:
                    continue
                rows_by_prod[prod].append({c: row.get(c, "") for c in COLS})

    for prod, rows in rows_by_prod.items():
        rows.sort(key=lambda r: (int(r["day"]) if r["day"] else 0, int(r["timestamp"]) if r["timestamp"] else 0))
        short = prod.replace("GALAXY_SOUNDS_", "")
        out_path = OUT_DIR / f"orderbook_{short}.csv"
        with out_path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, delimiter=";")
            w.writeheader()
            w.writerows(rows)
        print(f"  {short:<18}  {len(rows):>6} rows  ->  {out_path.name}")

    print(f"\nWrote {len(PRODUCTS)} CSVs to {OUT_DIR}/")


if __name__ == "__main__":
    main()
