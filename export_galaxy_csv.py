"""Export GALAXY_SOUNDS prices CSVs (no orderbook) to /GALAXY_SOUNDS folder,
one prices file per product, stitched across R5 days 2/3/4.

Files written:
  GALAXY_SOUNDS/<NAME>_prices.csv  day, timestamp, mid_price, profit_and_loss
"""
import csv
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT_DIR = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/GALAXY_SOUNDS")
DAYS = [2, 3, 4]
GALAXY = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
GALAXY_SET = set(GALAXY)


def short(p: str) -> str:
    return p.replace("GALAXY_SOUNDS_", "")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    writers = {}
    files = {}
    for p in GALAXY:
        sp = short(p)
        files[p] = (OUT_DIR / f"{sp}_prices.csv").open("w", newline="")
        writers[p] = csv.writer(files[p])
        writers[p].writerow(["day", "timestamp", "mid_price", "profit_and_loss"])

    counts = {p: 0 for p in GALAXY}
    for d in DAYS:
        path = ROOT / f"prices_round_5_day_{d}.csv"
        with path.open() as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                p = row["product"]
                if p not in GALAXY_SET:
                    continue
                ts = int(row["timestamp"])
                writers[p].writerow([d, ts, row["mid_price"], row["profit_and_loss"]])
                counts[p] += 1

    for p in GALAXY:
        files[p].close()

    print(f"Wrote 5 files to {OUT_DIR}/:")
    for p in GALAXY:
        sp = short(p)
        pf = OUT_DIR / f"{sp}_prices.csv"
        print(f"  {sp:<16}  {counts[p]:>6} rows   {pf.name} ({pf.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
