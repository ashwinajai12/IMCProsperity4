"""Hurst exponent + ADF on MICROCHIP mid prices and log returns.

Hurst (variance-of-lagged-differences method): for self-similar series X,
  Var(X_t - X_{t-tau}) ~ tau^{2H}
so H = slope of log(Var) on log(tau) / 2, fit over a range of lags.

Interpretation of H on a *level* (mid price):
  H < 0.45  -> mean-reverting   (good for pairs / spread trading)
  H ~ 0.50  -> random walk       (no edge from mean reversion)
  H > 0.55  -> trending / persistent

ADF on the *level*:
  p < 0.05  -> stationary / has a finite long-run mean (mean-reverting)
  p > 0.05  -> unit root (drifts; not mean-reverting on its own)

A series passing both ADF (p<0.05) and Hurst (H<0.45) is a credible
mean-reversion candidate. For pairs trading, you usually run these on the
SPREAD between two cointegrated legs, not on a single price series.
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


def hurst_var(x: np.ndarray, lags=None) -> float:
    """Hurst via variance of lagged differences. Returns NaN if too short."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 200:
        return float("nan")
    if lags is None:
        # geometric range so log spacing is even
        max_lag = max(20, min(x.size // 4, 200))
        lags = np.unique(np.round(np.geomspace(2, max_lag, num=20)).astype(int))
    log_lags, log_var = [], []
    for tau in lags:
        if tau >= x.size:
            continue
        d = x[tau:] - x[:-tau]
        v = np.var(d, ddof=1)
        if v > 0:
            log_lags.append(math.log(tau))
            log_var.append(math.log(v))
    if len(log_lags) < 4:
        return float("nan")
    slope, _ = np.polyfit(log_lags, log_var, 1)
    return slope / 2.0


def adf_pval(x: np.ndarray) -> tuple:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan"), float("nan"), -1, 0
    res = adfuller(x, regression="c", autolag="AIC")
    stat, p, lag, nobs = res[0], res[1], res[2], res[3]
    return stat, p, lag, nobs


def fmt_h(h: float) -> str:
    if not math.isfinite(h):
        return "  n/a"
    if h < 0.45:
        tag = "MR"
    elif h > 0.55:
        tag = "TR"
    else:
        tag = "RW"
    return f"{h:>5.3f} [{tag}]"


def fmt_p(p: float) -> str:
    if not math.isfinite(p):
        return "n/a"
    if p < 1e-3:
        return f"<1e-3"
    return f"{p:.3f}"


def run_panel(label: str, get_series):
    """get_series(day, prod) -> 1D array. Prints a per-chip / per-day grid."""
    print(f"### {label}")
    header = f"{'chip':<22} | " + " | ".join(
        f"day {d:>1}: {'H':>5} {'tag':>4}  ADF p" for d in DAYS
    ) + " | pooled: H, ADF p"
    print(header)
    print("-" * len(header))

    cache = {d: {p: get_series(d, p) for p in PRODUCTS} for d in DAYS}

    for prod in PRODUCTS:
        cells = []
        pooled_parts = []
        for d in DAYS:
            x = cache[d][prod]
            h = hurst_var(x)
            _, p, _, _ = adf_pval(x)
            cells.append(f"{fmt_h(h):>14}  {fmt_p(p):>5}")
            pooled_parts.append(x)
        pooled = np.concatenate(pooled_parts)
        h_pool = hurst_var(pooled)
        _, p_pool, _, _ = adf_pval(pooled)
        print(f"{prod:<22} | " + " | ".join(cells) + f" | {fmt_h(h_pool):>14}  {fmt_p(p_pool):>5}")
    print()


def main():
    by_day = {d: load_mid(d) for d in DAYS}
    print("Hurst legend: MR = H<0.45 mean-reverting, RW = 0.45..0.55 random walk, TR = >0.55 trending")
    print("ADF: p<0.05 -> reject unit root (stationary)\n")

    # Series 1: mid-price level
    run_panel(
        "Mid-price LEVEL  (this is what tells you if the price itself mean-reverts)",
        lambda d, p: by_day[d][p],
    )

    # Series 2: 1-tick log returns (parallel to the ADF you saw earlier)
    def log_ret(d, p):
        x = by_day[d][p]
        x = x[np.isfinite(x) & (x > 0)]
        return np.diff(np.log(x))

    run_panel(
        "1-tick LOG RETURNS  (sanity check; for a sane series these are ~RW with H~0.5)",
        log_ret,
    )


if __name__ == "__main__":
    main()
