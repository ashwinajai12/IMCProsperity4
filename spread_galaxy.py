"""Spread Z-score test — does (FLAMES vs WINDS) and other pairs mean-revert?

Two spread definitions tested per pair (X, Y):
  A) PRICE spread:    s_t = log(X_t) - beta * log(Y_t)             (Engle-Granger residual)
  B) RETURN spread:   d_t = log_ret_X(t) - beta_r * log_ret_Y(t)   (zero-mean stationary noise)

For each:
  - ADF p-value
  - Hurst (variance-aggregation)
  - Rolling Z-score with W=100, 200, 500 on the spread series itself
  - Empirical reversion: at each |Z|>=thr point, what does the spread do K ticks ahead?
    rev_ratio = fraction of spikes whose next K-tick spread move is in the reverting direction.

Reports all 10 pairs sorted by best rev_ratio. Special focus on SOLAR_FLAMES vs SOLAR_WINDS.
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
SHORT = [p.replace("GALAXY_SOUNDS_", "") for p in PRODUCTS]
DAYS = [2, 3, 4]


def load_day(day):
    by_prod = {p: {} for p in PRODUCTS}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            prod = row["product"]
            if prod not in by_prod or not row["mid_price"]:
                continue
            by_prod[prod][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by_prod.values()]))
    df = pd.DataFrame({p: [by_prod[p][t] for t in common] for p in PRODUCTS}, index=common)
    df.columns = SHORT
    return df


def hurst_var_agg(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if len(x) < 200: return np.nan
    ks = np.unique(np.round(np.logspace(0.3, np.log10(len(x) // 10), 20)).astype(int))
    ks = ks[ks >= 2]
    log_k, log_var = [], []
    for k in ks:
        nb = len(x) // k
        if nb < 5: continue
        sums = x[:nb * k].reshape(nb, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v <= 0: continue
        log_k.append(np.log(k)); log_var.append(np.log(v))
    if len(log_k) < 4: return np.nan
    slope, _ = np.polyfit(log_k, log_var, 1)
    return slope / 2.0


def half_life(s):
    s = s - np.nanmean(s)
    s_lag = s[:-1]; s_diff = np.diff(s)
    if np.nanstd(s_lag) == 0: return np.nan
    beta = np.nansum(s_lag * s_diff) / np.nansum(s_lag * s_lag)
    if beta >= 0: return np.inf
    return -np.log(2) / beta


def rolling_z(arr, W):
    a = np.asarray(arr, dtype=float)
    z = np.full_like(a, np.nan)
    for i in range(len(a)):
        lo = max(0, i - W + 1)
        seg = a[lo:i + 1]
        seg = seg[np.isfinite(seg)]
        if len(seg) < 5: continue
        mu = seg.mean(); sd = seg.std(ddof=0)
        if sd > 1e-12:
            z[i] = (a[i] - mu) / sd
    return z


def reversion_test(spread, z, thr=2.0, K=1):
    """For each i where |z[i]| >= thr and i+K valid, check if spread[i+K] reverts toward mean.
    Reversion direction: if z>0 (spread above its rolling mean), expect spread to fall -> spread[i+K]-spread[i] < 0.
    Returns (n_pos, n_neg, rev_ratio, mean_move_pos, mean_move_neg).
    """
    n = len(spread)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0:
        return 0, 0, np.nan, np.nan, np.nan
    z_in = z[idx]
    move = spread[idx + K] - spread[idx]
    pos = z_in >= thr; neg = z_in <= -thr
    n_pos = int(pos.sum()); n_neg = int(neg.sum())
    rev_pos = (move[pos] < 0).mean() if n_pos else np.nan
    rev_neg = (move[neg] > 0).mean() if n_neg else np.nan
    if n_pos and n_neg:
        rev = (rev_pos * n_pos + rev_neg * n_neg) / (n_pos + n_neg)
    elif n_pos:
        rev = rev_pos
    elif n_neg:
        rev = rev_neg
    else:
        rev = np.nan
    mp = np.nanmean(move[pos]) if n_pos else np.nan
    mn = np.nanmean(move[neg]) if n_neg else np.nan
    return n_pos, n_neg, rev, mp, mn


def hdr(s):
    print(f"\n{'='*84}\n{s}\n{'='*84}")


def main():
    levels = pd.concat([load_day(d) for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)
    log_ret = log_lvl.diff().dropna()

    # === Special focus: SOLAR_FLAMES vs SOLAR_WINDS ===
    hdr("FOCUS: SOLAR_FLAMES vs SOLAR_WINDS")
    X_name, Y_name = "SOLAR_FLAMES", "SOLAR_WINDS"
    Lx, Ly = log_lvl[X_name].values, log_lvl[Y_name].values
    Rx, Ry = log_ret[X_name].values, log_ret[Y_name].values

    # Hedge ratios
    Xc = sm.add_constant(Ly)
    ols_lvl = sm.OLS(Lx, Xc).fit()
    alpha_lvl, beta_lvl = ols_lvl.params
    spread_lvl = Lx - beta_lvl * Ly - alpha_lvl
    print(f"price-spread:   log({X_name}) = {alpha_lvl:+.4f} + {beta_lvl:+.4f} * log({Y_name})")
    print(f"  also testing 1:1 spread (beta=1) for sanity.")

    spread_unit = Lx - Ly  # 1:1
    Xrc = sm.add_constant(Ry)
    ols_ret = sm.OLS(Rx, Xrc).fit()
    alpha_r, beta_r = ols_ret.params
    diff_ret = Rx - beta_r * Ry - alpha_r
    diff_ret_unit = Rx - Ry  # 1:1

    series = {
        "price-spread (OLS)": spread_lvl,
        "price-spread (1:1)": spread_unit,
        "ret-diff (OLS)": diff_ret,
        "ret-diff (1:1)": diff_ret_unit,
    }
    print(f"\n{'series':<22}  {'ADF':>8}  {'p':>8}  {'Hurst':>7}  {'half_life':>10}")
    for name, s in series.items():
        s = s[np.isfinite(s)]
        adf_stat, p, *_ = adfuller(s, autolag="AIC")
        H = hurst_var_agg(s)
        hl = half_life(s)
        hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
        print(f"  {name:<22}  {adf_stat:>8.2f}  {p:>8.4f}  {H:>7.3f}  {hl_s:>10}")

    # Reversion analysis on price-spread (OLS) at multiple thresholds and horizons
    hdr("Reversion: price-spread (OLS), W=100, varying threshold and look-ahead K")
    z = rolling_z(spread_lvl, W=100)
    print(f"{'thr':>5}  {'K=1':>6}  {'K=5':>6}  {'K=10':>6}  {'K=50':>6}  {'K=100':>6}  (n_pos,n_neg)")
    for thr in [1.0, 1.5, 2.0, 2.5, 3.0]:
        row = [f"{thr:>5.1f} "]
        n_p_total = n_n_total = 0
        for K in [1, 5, 10, 50, 100]:
            n_p, n_n, rev, _, _ = reversion_test(spread_lvl, z, thr=thr, K=K)
            row.append(f" {rev:>6.3f}" if not np.isnan(rev) else "    nan")
            if K == 1:
                n_p_total, n_n_total = n_p, n_n
        row.append(f"  ({n_p_total}, {n_n_total})")
        print("".join(row))

    # Same for ret-diff (OLS)
    hdr("Reversion: ret-diff (OLS), W=100, signal=Z(diff_t), check NEXT spread move")
    print("(here 'spread' for K-ahead move = cumulative ret-diff over K next ticks)")
    cum_diff = np.cumsum(np.where(np.isfinite(diff_ret), diff_ret, 0.0))  # treat as integrated series
    z_d = rolling_z(diff_ret, W=100)
    print(f"{'thr':>5}  {'K=1':>6}  {'K=5':>6}  {'K=10':>6}  {'K=50':>6}  (n_pos,n_neg)")
    for thr in [1.0, 1.5, 2.0, 2.5, 3.0]:
        row = [f"{thr:>5.1f} "]
        n_p_total = n_n_total = 0
        # We re-define reversion as: after a positive return-diff Z spike, expect the cumulative diff to *fall* over next K ticks.
        for K in [1, 5, 10, 50]:
            n_p, n_n, rev, _, _ = reversion_test(cum_diff, z_d, thr=thr, K=K)
            row.append(f" {rev:>6.3f}" if not np.isnan(rev) else "    nan")
            if K == 1:
                n_p_total, n_n_total = n_p, n_n
        row.append(f"  ({n_p_total}, {n_n_total})")
        print("".join(row))

    # === Leaderboard for all 10 pairs ===
    hdr("Leaderboard: price-spread (OLS) reversion across all 10 pairs (|Z|>=2, K=10)")
    print(f"{'X':<18} {'Y':<18}  {'beta':>7}  {'ADF p':>7}  {'H':>5}  {'hl':>7}  {'rev@K=10':>9}  {'(n+,n-)':<14}")
    rows = []
    for i, j in itertools.combinations(range(len(SHORT)), 2):
        Xn, Yn = SHORT[i], SHORT[j]
        Lx, Ly = log_lvl[Xn].values, log_lvl[Yn].values
        Xc = sm.add_constant(Ly)
        ols = sm.OLS(Lx, Xc).fit()
        a, b = ols.params
        s = Lx - b * Ly - a
        s = s[np.isfinite(s)]
        adf_stat, p, *_ = adfuller(s, autolag="AIC")
        H = hurst_var_agg(s)
        hl = half_life(s); hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
        z = rolling_z(s, W=100)
        n_p, n_n, rev, _, _ = reversion_test(s, z, thr=2.0, K=10)
        rows.append((Xn, Yn, b, p, H, hl_s, rev, n_p, n_n))
    rows.sort(key=lambda r: -(r[6] if not np.isnan(r[6]) else 0))
    for Xn, Yn, b, p, H, hl_s, rev, n_p, n_n in rows:
        print(f"  {Xn:<18} {Yn:<18}  {b:+7.3f}  {p:7.4f}  {H:5.2f}  {hl_s:>7}  {rev:9.3f}  ({n_p},{n_n})")

    # Per-day reversion stability for FLAMES/WINDS
    hdr("Per-day reversion stability: SOLAR_FLAMES vs SOLAR_WINDS price-spread (1:1)")
    print(f"{'day':>4}  {'ADF p':>7}  {'H':>5}  {'rev@K=10 (|Z|>=2)':>20}  {'(n+,n-)':<14}")
    for d in DAYS:
        df_d = load_day(d)
        s_d = np.log(df_d["SOLAR_FLAMES"]).values - np.log(df_d["SOLAR_WINDS"]).values
        s_d = s_d - s_d.mean()
        adf_stat, p, *_ = adfuller(s_d, autolag="AIC")
        H = hurst_var_agg(s_d)
        z = rolling_z(s_d, W=100)
        n_p, n_n, rev, _, _ = reversion_test(s_d, z, thr=2.0, K=10)
        print(f"  {d:>4}  {p:7.4f}  {H:5.2f}  {rev:>20.3f}  ({n_p},{n_n})")


if __name__ == "__main__":
    main()
