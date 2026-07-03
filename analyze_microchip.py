"""Comprehensive Microchip family analysis — same battery used on Galaxy.

Steps:
  1. Per-product daily drift, basic stats, ADF on log prices (expect non-stationary)
  2. ADF on log returns (expect stationary)
  3. Hurst exponent of log returns (var-agg + R/S)
  4. Empirical Z-score reversion at |Z|≥2 (rev_ratio per product)
  5. Pairwise log-PRICE correlation matrix
  6. Pairwise log-RETURN correlation at horizons k=1, 5, 10, 50, 100
  7. Pairwise OLS Engle-Granger cointegration (proper EG crit values)
  8. Per-day β stability for the top 3 pairs
  9. Lead-lag CCF for k=1 returns (lags −20..+20)
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
SHORT = [p.replace("MICROCHIP_", "") for p in PRODUCTS]
DAYS = [2, 3, 4]


def load_day(day):
    by = {p: {} for p in PRODUCTS}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] in by and row["mid_price"]:
                by[row["product"]][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by.values()]))
    df = pd.DataFrame({p: [by[p][t] for t in common] for p in PRODUCTS}, index=common)
    df.columns = SHORT
    return df


def hurst_var_agg(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 200:
        return np.nan
    ks = np.unique(np.round(np.logspace(0.3, np.log10(len(x) // 10), 20)).astype(int))
    ks = ks[ks >= 2]
    log_k, log_var = [], []
    for k in ks:
        nb = len(x) // k
        if nb < 5:
            continue
        sums = x[:nb * k].reshape(nb, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v > 0:
            log_k.append(np.log(k))
            log_var.append(np.log(v))
    if len(log_k) < 4:
        return np.nan
    slope, _ = np.polyfit(log_k, log_var, 1)
    return slope / 2.0


def hurst_rs(returns):
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    ks = np.unique(np.round(np.logspace(1.0, np.log10(n // 4), 20)).astype(int))
    ks = ks[(ks >= 8) & (ks <= n // 2)]
    log_k, log_rs = [], []
    for k in ks:
        n_blocks = n // k
        if n_blocks < 4:
            continue
        rs_vals = []
        for b in range(n_blocks):
            seg = r[b * k:(b + 1) * k]
            mean = seg.mean()
            dev = np.cumsum(seg - mean)
            R = dev.max() - dev.min()
            S = seg.std(ddof=1)
            if S > 0 and R > 0:
                rs_vals.append(R / S)
        if len(rs_vals) < 3:
            continue
        log_k.append(np.log(k))
        log_rs.append(np.log(np.mean(rs_vals)))
    if len(log_k) < 4:
        return np.nan
    slope, _ = np.polyfit(log_k, log_rs, 1)
    return slope


def half_life(s):
    s = np.asarray(s, dtype=float)
    s = s - np.nanmean(s)
    s_lag = s[:-1]; s_diff = np.diff(s)
    if np.nanstd(s_lag) == 0:
        return np.nan
    beta = np.nansum(s_lag * s_diff) / np.nansum(s_lag * s_lag)
    if beta >= 0:
        return np.inf
    return -np.log(2) / beta


def rolling_z(arr, W):
    a = np.asarray(arr, dtype=float)
    z = np.full_like(a, np.nan)
    cs = 0.0; cq = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cs += v; cq += v * v
            if len(buf) > W:
                old = buf.pop(0); cs -= old; cq -= old * old
            n = len(buf)
            if n >= 5:
                mu = cs / n
                sd = np.sqrt(max(cq / n - mu * mu, 0))
                if sd > 1e-12:
                    z[i] = (v - mu) / sd
    return z


def rev_ratio(arr, W=100, thr=2.0, K=10):
    z = rolling_z(arr, W=W)
    n = len(arr)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0:
        return np.nan, 0
    z_in = z[idx]; move = arr[idx + K] - arr[idx]
    pos = z_in >= thr; neg = z_in <= -thr
    n_p = int(pos.sum()); n_n = int(neg.sum())
    rp = (move[pos] < 0).mean() if n_p else np.nan
    rn = (move[neg] > 0).mean() if n_n else np.nan
    if n_p and n_n:
        rev = (rp * n_p + rn * n_n) / (n_p + n_n)
    elif n_p: rev = rp
    elif n_n: rev = rn
    else: rev = np.nan
    return rev, n_p + n_n


def cross_corr(x, y, max_lag=20):
    x = np.asarray(x, dtype=float); y = np.asarray(y, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x = x[mask]; y = y[mask]
    lags = np.arange(-max_lag, max_lag + 1)
    out = np.full(len(lags), np.nan)
    n = len(x)
    for i, lag in enumerate(lags):
        if lag >= 0:
            a = x[:n - lag]; b = y[lag:]
        else:
            a = x[-lag:]; b = y[:n + lag]
        if len(a) < 100: continue
        if a.std() > 0 and b.std() > 0:
            out[i] = np.corrcoef(a, b)[0, 1]
    return out, lags


def hdr(s): print(f"\n{'='*84}\n{s}\n{'='*84}")


def main():
    daily_levels = {d: load_day(d) for d in DAYS}
    levels = pd.concat([daily_levels[d] for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)
    log_ret = log_lvl.diff().dropna()

    # ============================================================
    hdr("0) Per-day drift profile")
    print(f"{'product':<12}  " + "  ".join(f"d{d}".rjust(10) for d in DAYS))
    for c in SHORT:
        parts = []
        for d in DAYS:
            m = daily_levels[d][c]
            parts.append(f"{m.iloc[-1] - m.iloc[0]:+10.0f}")
        print(f"  {c:<12}  " + "  ".join(parts))

    # ============================================================
    hdr("1) ADF on log PRICES (expect NON-stationary, p > 0.05)")
    print(f"{'product':<12}  {'ADF':>8}  {'p':>8}  verdict")
    for c in SHORT:
        s, p, *_ = adfuller(log_lvl[c].values, autolag="AIC")
        verdict = "non-stationary (as expected)" if p > 0.05 else "STATIONARY (unexpected)"
        print(f"  {c:<12}  {s:>8.3f}  {p:>8.4f}  {verdict}")

    # ============================================================
    hdr("2) ADF on log RETURNS (expect STATIONARY, p < 0.05)")
    print(f"{'product':<12}  {'ADF':>8}  {'p':>8}  verdict")
    for c in SHORT:
        s, p, *_ = adfuller(log_ret[c].values, autolag="AIC")
        verdict = "stationary (as expected)" if p < 0.01 else "NON-stationary (unexpected)"
        print(f"  {c:<12}  {s:>8.2f}  {p:.2e}  {verdict}")

    # ============================================================
    hdr("3) Hurst exponent of log RETURNS (var-agg & R/S)")
    print(f"{'product':<12}  {'H_var-agg':>10}  {'H_R/S':>8}  light")
    for c in SHORT:
        H_va = hurst_var_agg(log_ret[c].values)
        H_rs = hurst_rs(log_ret[c].values)
        avg = (H_va + H_rs) / 2
        if avg < 0.45:
            light = "GREEN  (mean-reverting → Z-score OK)"
        elif avg > 0.55:
            light = "RED    (trending)"
        else:
            light = "AMBER  (random walk)"
        print(f"  {c:<12}  {H_va:>10.3f}  {H_rs:>8.3f}  {light}")

    # ============================================================
    hdr("4) Empirical reversion of LOG-PRICE LEVELS (W=100, |Z|≥2, K=10)")
    print("(rev_ratio≈0.50 = random walk; >0.55 = exploitable mean-reversion)")
    print(f"{'product':<12}  {'rev_ratio':>10}  {'n_signals':>10}")
    for c in SHORT:
        rev, n = rev_ratio(log_lvl[c].values, W=100, thr=2.0, K=10)
        print(f"  {c:<12}  {rev:>10.3f}  {n:>10}")

    # ============================================================
    hdr("5) Log-PRICE correlation (levels) — high here is spurious")
    print(log_lvl.corr().round(3).to_string())

    hdr("6) Log-RETURN correlation at multiple horizons k")
    for k in [1, 5, 10, 50, 100]:
        ret_k = log_lvl.diff(k).dropna()
        print(f"\nk = {k}")
        print(ret_k.corr().round(3).to_string())

    # ============================================================
    hdr("7) Pairwise OLS / Engle-Granger cointegration (combined data)")
    pairs = list(itertools.combinations(range(len(SHORT)), 2))
    rows = []
    for i, j in pairs:
        Y_name, X_name = SHORT[i], SHORT[j]
        Y = log_lvl[Y_name].values; X = log_lvl[X_name].values
        try:
            tstat, pv, _ = coint(Y, X)
        except Exception:
            tstat, pv = np.nan, np.nan
        ols = sm.OLS(Y, sm.add_constant(X)).fit()
        a, b = ols.params
        resid = Y - b * X - a
        H = hurst_var_agg(resid)
        hl = half_life(resid)
        rev, n_sig = rev_ratio(resid, W=100, thr=2.0, K=10)
        rows.append({"Y": Y_name, "X": X_name, "beta": b, "alpha": a,
                     "EG_t": tstat, "EG_p": pv, "H": H, "hl": hl, "rev@2": rev, "n_sig": n_sig})

    rows.sort(key=lambda r: r["EG_p"] if not np.isnan(r["EG_p"]) else 1.0)
    print(f"  {'Y':<12} {'X':<12}  {'beta':>7}  {'EG_t':>6}  {'EG_p':>6}  {'H_resid':>8}  {'hl':>7}  {'rev@2':>6}  sig?")
    for r in rows:
        hl_s = f"{r['hl']:.0f}" if np.isfinite(r['hl']) else "inf"
        sig = "YES" if r["EG_p"] < 0.05 else " no"
        print(f"  {r['Y']:<12} {r['X']:<12}  {r['beta']:>+7.3f}  {r['EG_t']:>6.2f}  {r['EG_p']:>6.4f}  {r['H']:>8.3f}  {hl_s:>7}  {r['rev@2']:>6.3f}  {sig}")

    # ============================================================
    hdr("8) Per-day β stability for the top-3 pairs by EG p-value")
    for r in rows[:3]:
        print(f"\n  Pair: {r['Y']} ~ a + b*{r['X']}  (combined β={r['beta']:+.3f})")
        print(f"  {'sample':<12}  {'alpha':>10}  {'beta':>8}  {'EG_p':>7}  {'H_resid':>8}")
        for d in DAYS:
            df_d = np.log(daily_levels[d])
            ols_d = sm.OLS(df_d[r["Y"]].values, sm.add_constant(df_d[r["X"]].values)).fit()
            a_d, b_d = ols_d.params
            resid_d = df_d[r["Y"]].values - b_d * df_d[r["X"]].values - a_d
            try:
                _, p_d, _ = coint(df_d[r["Y"]].values, df_d[r["X"]].values)
            except Exception:
                p_d = np.nan
            H_d = hurst_var_agg(resid_d)
            print(f"    day {d:<8}  {a_d:>+10.3f}  {b_d:>+8.3f}  {p_d:>7.4f}  {H_d:>8.3f}")
        print(f"    combined    {r['alpha']:>+10.3f}  {r['beta']:>+8.3f}  {r['EG_p']:>7.4f}  {r['H']:>8.3f}")

    # ============================================================
    hdr("9) Lead-lag CCF on log RETURNS (lags -20..+20, peak |r| per pair)")
    print(f"{'X':<12} {'Y':<12}  {'peak |r|':>9}  {'at lag':>7}  {'r@lag0':>7}  interpretation")
    for i, j in pairs:
        Xn, Yn = SHORT[i], SHORT[j]
        ccf, lags = cross_corr(log_ret[Xn].values, log_ret[Yn].values, max_lag=20)
        ai = int(np.nanargmax(np.abs(ccf)))
        peak_lag = int(lags[ai]); peak = float(ccf[ai])
        r0 = float(ccf[20])
        if abs(peak) < 0.02:
            interp = "noise"
        elif peak_lag > 0:
            interp = f"{Xn} leads {Yn} by {peak_lag} ticks"
        elif peak_lag < 0:
            interp = f"{Yn} leads {Xn} by {-peak_lag} ticks"
        else:
            interp = "contemporaneous"
        print(f"  {Xn:<12} {Yn:<12}  {peak:>+9.3f}  {peak_lag:>7d}  {r0:>+7.3f}  {interp}")


if __name__ == "__main__":
    main()
