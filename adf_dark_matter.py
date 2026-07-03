"""ADF stationarity test on GALAXY_SOUNDS_DARK_MATTER mid prices for R5 days 2/3/4."""
import csv
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PROD = "GALAXY_SOUNDS_DARK_MATTER"
DAYS = [2, 3, 4]


def load_mid(day):
    path = ROOT / f"prices_round_5_day_{day}.csv"
    ts, mid = [], []
    with path.open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] != PROD:
                continue
            if not row["mid_price"]:
                continue
            ts.append(int(row["timestamp"]))
            mid.append(float(row["mid_price"]))
    order = np.argsort(ts)
    return np.array(ts)[order], np.array(mid)[order]


def fmt_adf(label, x):
    res = adfuller(x, autolag="AIC")
    stat, pval, lag, nobs, crit, _ = res
    crit_str = " ".join(f"{k}:{v:.3f}" for k, v in crit.items())
    decision = "STATIONARY (reject H0)" if pval < 0.05 else "NON-STATIONARY (fail to reject)"
    print(f"\n{label}  n={nobs}")
    print(f"  ADF stat = {stat:.4f}    p = {pval:.5f}    lag = {lag}")
    print(f"  crit: {crit_str}")
    print(f"  -> {decision}")
    return res


def main():
    all_mid = []
    for day in DAYS:
        ts, mid = load_mid(day)
        print(f"\n=== Day {day} ===  ticks={len(mid)}  range=[{mid.min():.0f}, {mid.max():.0f}]  mean={mid.mean():.2f}  std={mid.std():.2f}")
        fmt_adf(f"  Day {day} levels", mid)
        fmt_adf(f"  Day {day} 1st diff", np.diff(mid))
        all_mid.append(mid)

    full = np.concatenate(all_mid)
    print(f"\n=== Combined Day 2+3+4 ===  ticks={len(full)}")
    fmt_adf("  Combined levels", full)
    fmt_adf("  Combined 1st diff", np.diff(full))


if __name__ == "__main__":
    main()
