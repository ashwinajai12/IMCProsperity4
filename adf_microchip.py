"""ADF (Augmented Dickey-Fuller) on log returns of MICROCHIP mid prices.

For each chip, runs ADF per day and pooled across days 2/3/4. Reports test statistic,
p-value, lags chosen by AIC, n obs used, and the 5% critical value.

Null H0: series has a unit root (non-stationary).
Reject H0 (small p-value) -> log returns look stationary.
"""
import csv
import math
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
DAYS = [2, 3, 4]


def load_mid(day: int):
    out = {p: [] for p in PRODUCTS}
    path = ROOT / f"prices_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            p = row["product"]
            if p not in out:
                continue
            mid = float(row["mid_price"]) if row["mid_price"] else math.nan
            out[p].append(mid)
    return {p: np.asarray(v, dtype=float) for p, v in out.items()}


def log_returns(mid: np.ndarray) -> np.ndarray:
    mid = mid[np.isfinite(mid) & (mid > 0)]
    return np.diff(np.log(mid))


def adf_row(label: str, x: np.ndarray):
    if x.size < 50:
        print(f"{label:<30} n={x.size}  (too few obs, skipped)")
        return
    # regression='c' = constant only (returns have ~zero mean, no trend)
    # autolag='AIC' lets ADF pick lag length
    res = adfuller(x, regression="c", autolag="AIC")
    stat, pval, used_lag, nobs, crit, _ = res
    flag = "stationary" if pval < 0.05 else "NON-stationary"
    print(
        f"{label:<30} n={nobs:>6}  lag={used_lag:>2}  "
        f"stat={stat:>9.3f}  p={pval:>8.2e}  crit5%={crit['5%']:>7.3f}  -> {flag}"
    )


def main():
    print(f"ADF test on 1-tick log returns of mid_price")
    print(f"H0: unit root present (non-stationary). Reject (p<0.05) => stationary.\n")

    by_day = {d: load_mid(d) for d in DAYS}

    for prod in PRODUCTS:
        print(f"=== {prod} ===")
        pooled = []
        for d in DAYS:
            r = log_returns(by_day[d][prod])
            adf_row(f"  day {d}", r)
            pooled.append(r)
        pooled_r = np.concatenate(pooled)
        adf_row("  pooled (days 2+3+4)", pooled_r)
        print()


if __name__ == "__main__":
    main()
