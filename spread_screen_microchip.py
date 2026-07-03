"""Pair-spread + basket-residual mean-reversion screen for MICROCHIP chips.

Pipeline
--------
For each candidate spread series s_t we compute:
  - Hurst (variance of lagged differences)
  - ADF p-value (regression='c', autolag='AIC') on the level
  - AR(1) half-life: -ln 2 / ln phi, where phi is OLS slope of s_t on s_{t-1}
  - in-sample stdev (z-score scale)

A pair / basket "passes" both lights iff
  ADF p < 0.05  AND  Hurst < 0.45

Spread construction uses log mid prices (Engle-Granger residuals from in-sample OLS).

(1) PAIR SCREEN: for every i<j, regress log_mid_i = a + b * log_mid_j; spread = residual.
(2) BASKET SCREEN: for each chip i, regress log_mid_i on the other four chips' log mids;
    residual = chip_i deviation from its peer-implied fair value.

Both screens run pooled-across-days first (the cointegrating beta is stable across
sessions only if it's real — pooled is the harder test), then we report per-day Hurst+ADF
for the surviving candidates so you can see if mean reversion is consistent.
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


def stack_log_mid(by_day):
    """Returns a dict prod -> 1D pooled log-mid across days, plus day boundaries."""
    pooled = {p: [] for p in PRODUCTS}
    boundaries = []
    cumulative = 0
    for d in DAYS:
        L = len(by_day[d][PRODUCTS[0]])
        boundaries.append((d, cumulative, cumulative + L))
        cumulative += L
        for p in PRODUCTS:
            pooled[p].append(np.log(by_day[d][p]))
    return {p: np.concatenate(pooled[p]) for p in PRODUCTS}, boundaries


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


def adf_p(x: np.ndarray):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan")
    return adfuller(x, regression="c", autolag="AIC")[1]


def ar1_halflife(x: np.ndarray):
    """Half-life of AR(1): -ln 2 / ln(phi). Returns NaN if phi >= 1 or invalid."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan")
    y = x[1:]
    yL = x[:-1]
    # OLS y = c + phi * yL
    A = np.column_stack([np.ones_like(yL), yL])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    phi = coef[1]
    if phi <= 0 or phi >= 1:
        return float("nan")
    return -math.log(2) / math.log(phi)


def ols_with_intercept(y: np.ndarray, X: np.ndarray):
    """Fit y = a + X b; returns (a, b vector, residuals, R^2)."""
    n = len(y)
    Xc = np.column_stack([np.ones(n), X])
    coef, *_ = np.linalg.lstsq(Xc, y, rcond=None)
    a = coef[0]
    b = coef[1:]
    yhat = Xc @ coef
    resid = y - yhat
    ss_res = float(np.sum(resid * resid))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return a, b, resid, r2


def fmt_h(h):
    if not math.isfinite(h):
        return "  n/a"
    return f"{h:>5.3f}"


def fmt_p(p):
    if not math.isfinite(p):
        return "  n/a"
    if p < 1e-3:
        return "<1e-3"
    return f"{p:>5.3f}"


def fmt_hl(hl):
    if not math.isfinite(hl):
        return "    -"
    return f"{hl:>5.0f}"


def passes(h, p):
    return math.isfinite(h) and math.isfinite(p) and (h < 0.45) and (p < 0.05)


def per_day_resid(by_day, target, regressors, a, b):
    """Apply the pooled-fit (a, b) to each day separately and return per-day residuals."""
    out = {}
    for d in DAYS:
        y = np.log(by_day[d][target])
        X = np.column_stack([np.log(by_day[d][r]) for r in regressors])
        out[d] = y - (a + X @ b)
    return out


def screen_pairs(by_day, log_mids):
    print("=" * 100)
    print("(1) PAIR SCREEN  —  Engle-Granger residual: log_mid_i = a + b * log_mid_j + spread")
    print("=" * 100)
    print(f"{'pair (i / j)':<28} {'beta':>7} {'R^2':>6} {'Hurst':>7} {'ADF p':>6} "
          f"{'half-life':>9} {'pass':>6}")
    print("-" * 100)

    rows = []
    for i in range(len(PRODUCTS)):
        for j in range(len(PRODUCTS)):
            if i == j:
                continue
            pi, pj = PRODUCTS[i], PRODUCTS[j]
            y = log_mids[pi]
            X = log_mids[pj].reshape(-1, 1)
            a, b, resid, r2 = ols_with_intercept(y, X)
            beta = float(b[0])
            h = hurst_var(resid)
            p = adf_p(resid)
            hl = ar1_halflife(resid)
            ok = passes(h, p)
            rows.append((pi, pj, a, beta, r2, h, p, hl, resid, ok))

    # de-dupe directional pairs by keeping the one with larger R^2 (or lower Hurst on tie)
    seen = {}
    for row in rows:
        pi, pj = row[0], row[1]
        key = tuple(sorted([pi, pj]))
        if key not in seen or row[4] > seen[key][4]:
            seen[key] = row
    uniq = list(seen.values())
    uniq.sort(key=lambda r: (not r[9], r[5], r[6]))

    for pi, pj, a, beta, r2, h, p, hl, resid, ok in uniq:
        tag = "PASS" if ok else "fail"
        label = f"{SHORT[pi]:>9} / {SHORT[pj]:<9}"
        print(f"{label:<28} {beta:>7.3f} {r2:>6.3f} {fmt_h(h):>7} {fmt_p(p):>6} "
              f"{fmt_hl(hl):>9} {tag:>6}")

    survivors = [r for r in uniq if r[9]]
    if survivors:
        print()
        print("-- per-day breakdown for surviving pairs (Hurst / ADF p / half-life) --")
        print(f"{'pair':<24} | " + " | ".join(f"day {d}: {'H':>5} {'p':>5} {'HL':>5}" for d in DAYS))
        for pi, pj, a, beta, r2, h, p, hl, resid, ok in survivors:
            per_day = per_day_resid(by_day, pi, [pj], a, np.array([beta]))
            cells = []
            for d in DAYS:
                rr = per_day[d]
                cells.append(f"{fmt_h(hurst_var(rr)):>5} {fmt_p(adf_p(rr)):>5} {fmt_hl(ar1_halflife(rr)):>5}")
            print(f"{SHORT[pi]:>9} / {SHORT[pj]:<9} | " + " | ".join(cells))
    print()
    return survivors


def screen_basket(by_day, log_mids):
    print("=" * 100)
    print("(2) BASKET SCREEN  —  log_mid_i = a + sum_k b_k * log_mid_k (k != i); spread = residual")
    print("=" * 100)
    print(f"{'target':<14} {'R^2':>6} {'Hurst':>7} {'ADF p':>6} {'half-life':>9} {'pass':>6}  betas")
    print("-" * 100)

    survivors = []
    rows = []
    for i, target in enumerate(PRODUCTS):
        regressors = [p for p in PRODUCTS if p != target]
        y = log_mids[target]
        X = np.column_stack([log_mids[r] for r in regressors])
        a, b, resid, r2 = ols_with_intercept(y, X)
        h = hurst_var(resid)
        pval = adf_p(resid)
        hl = ar1_halflife(resid)
        ok = passes(h, pval)
        if ok:
            survivors.append((target, regressors, a, b, resid))
        beta_str = "  ".join(f"{SHORT[r]}={bk:+.3f}" for r, bk in zip(regressors, b))
        tag = "PASS" if ok else "fail"
        print(f"{SHORT[target]:<14} {r2:>6.3f} {fmt_h(h):>7} {fmt_p(pval):>6} "
              f"{fmt_hl(hl):>9} {tag:>6}  {beta_str}")
        rows.append((target, regressors, a, b, resid, h, pval, hl, ok))

    if survivors:
        print()
        print("-- per-day breakdown for surviving baskets (Hurst / ADF p / half-life) --")
        print(f"{'target':<14} | " + " | ".join(f"day {d}: {'H':>5} {'p':>5} {'HL':>5}" for d in DAYS))
        for target, regressors, a, b, _ in survivors:
            per_day = per_day_resid(by_day, target, regressors, a, b)
            cells = []
            for d in DAYS:
                rr = per_day[d]
                cells.append(f"{fmt_h(hurst_var(rr)):>5} {fmt_p(adf_p(rr)):>5} {fmt_hl(ar1_halflife(rr)):>5}")
            print(f"{SHORT[target]:<14} | " + " | ".join(cells))
    print()


def main():
    by_day = {d: load_mid(d) for d in DAYS}
    log_mids, boundaries = stack_log_mid(by_day)
    n = len(log_mids[PRODUCTS[0]])
    print(f"Pooled sample size: {n} ticks across days {DAYS}")
    print("Pass criterion (both lights green): ADF p < 0.05  AND  Hurst < 0.45")
    print()
    screen_pairs(by_day, log_mids)
    screen_basket(by_day, log_mids)


if __name__ == "__main__":
    main()
