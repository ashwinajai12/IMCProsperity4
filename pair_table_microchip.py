"""Per-pair table for MICROCHIP price spreads (A - beta * B).

For each of the 10 unique unordered pairs:
  - beta_d for d in {2, 3, 4}: per-day OLS slope of A on B (with intercept) on raw mid prices
  - pooled beta: OLS slope of A on B on the pooled-day mid prices
  - spread_pool = A_pooled - beta_pool * B_pooled
  - ADF p-value and Hurst on spread_pool

Output: one row per pair with columns
  Pair | ADF p | Hurst | beta D2 | beta D3 | beta D4

Pair name uses the convention "<A>_vs_<B>" with A,B in alphabetical order.
"""
import csv
import math
from itertools import combinations
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = sorted([
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
])
SHORT = {p: p.replace("MICROCHIP_", "") for p in PRODUCTS}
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
    n = min(len(out[p]) for p in PRODUCTS)
    return {p: np.asarray(out[p][:n], dtype=float) for p in PRODUCTS}


def ols_slope(y: np.ndarray, x: np.ndarray) -> float:
    """OLS slope of y on x WITH intercept; returns beta only."""
    A = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    return float(coef[1])


def hurst_var(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 200:
        return float("nan")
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


def adf_p(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan")
    return adfuller(x, regression="c", autolag="AIC")[1]


def fmt_p(p: float) -> str:
    if not math.isfinite(p):
        return "n/a"
    if p < 1e-3:
        return "<1e-3"
    return f"{p:.4f}"


def fmt_h(h: float) -> str:
    return "n/a" if not math.isfinite(h) else f"{h:.3f}"


def fmt_b(b: float) -> str:
    return "n/a" if not math.isfinite(b) else f"{b:+.4f}"


def main():
    by_day = {d: load_mid(d) for d in DAYS}
    pooled = {p: np.concatenate([by_day[d][p] for d in DAYS]) for p in PRODUCTS}

    rows = []
    for A, B in combinations(PRODUCTS, 2):
        # per-day betas (raw prices, A regressed on B with intercept)
        betas_d = {d: ols_slope(by_day[d][A], by_day[d][B]) for d in DAYS}
        # pooled beta + spread (literal A - beta * B)
        beta_pool = ols_slope(pooled[A], pooled[B])
        spread = pooled[A] - beta_pool * pooled[B]
        p = adf_p(spread)
        h = hurst_var(spread)
        rows.append({
            "pair": f"{SHORT[A]}_vs_{SHORT[B]}",
            "adf_p": p,
            "hurst": h,
            "beta_d2": betas_d[2],
            "beta_d3": betas_d[3],
            "beta_d4": betas_d[4],
            "pass": math.isfinite(p) and math.isfinite(h) and p < 0.05 and h < 0.45,
        })

    # sort by best (pass first, then lowest hurst, then lowest p)
    rows.sort(key=lambda r: (not r["pass"], r["hurst"], r["adf_p"]))

    # header
    cols = [
        ("Pair", 28),
        ("ADF p (pooled)", 16),
        ("Hurst (pooled)", 16),
        ("beta Day 2", 12),
        ("beta Day 3", 12),
        ("beta Day 4", 12),
        ("pass", 6),
    ]
    line = " | ".join(name.ljust(w) for name, w in cols)
    print(line)
    print("-" * len(line))
    for r in rows:
        cells = [
            r["pair"].ljust(cols[0][1]),
            fmt_p(r["adf_p"]).ljust(cols[1][1]),
            fmt_h(r["hurst"]).ljust(cols[2][1]),
            fmt_b(r["beta_d2"]).ljust(cols[3][1]),
            fmt_b(r["beta_d3"]).ljust(cols[4][1]),
            fmt_b(r["beta_d4"]).ljust(cols[5][1]),
            ("PASS" if r["pass"] else "fail").ljust(cols[6][1]),
        ]
        print(" | ".join(cells))

    # also write CSV alongside
    out_csv = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/pair_table_microchip.csv")
    with out_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pair", "adf_p_pooled", "hurst_pooled", "beta_day_2", "beta_day_3", "beta_day_4", "pass"])
        for r in rows:
            w.writerow([
                r["pair"],
                f"{r['adf_p']:.6g}" if math.isfinite(r["adf_p"]) else "",
                f"{r['hurst']:.6g}" if math.isfinite(r["hurst"]) else "",
                f"{r['beta_d2']:.6g}" if math.isfinite(r["beta_d2"]) else "",
                f"{r['beta_d3']:.6g}" if math.isfinite(r["beta_d3"]) else "",
                f"{r['beta_d4']:.6g}" if math.isfinite(r["beta_d4"]) else "",
                int(r["pass"]),
            ])
    print(f"\nWrote {out_csv}")


if __name__ == "__main__":
    main()
