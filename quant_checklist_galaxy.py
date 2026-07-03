"""Quant Checklist for Galaxy Sounds (R5 days 2/3/4):
  1. ADF on log prices  (expect non-stationary)
  2. ADF on log returns (expect stationary)
  3. Hurst exponent on log returns (H<0.5 mean-reverting, H>0.5 trending, H=0.5 random walk)

Hurst is estimated two ways for robustness:
  (a) Variance-of-aggregated-returns: log Var(sum of k returns) = log(c) + 2H * log(k); slope/2.
  (b) Rescaled-Range (R/S) on cumulative log returns; slope of log(R/S) vs log(window).

Also reports observational stats on Z-score "spikes": for |Z| > thr, what does the next-tick log return do?
"""
import csv
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller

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


def hurst_var_agg(returns, ks=None):
    """Variance-of-aggregated-returns Hurst.

    For mean-zero stationary returns r, the variance of the k-period sum scales as k^(2H).
    Slope of log(Var) vs log(k) is 2H.
    """
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if ks is None:
        ks = np.unique(np.round(np.logspace(0.3, np.log10(len(r) // 10), 25)).astype(int))
        ks = ks[ks >= 2]
    log_k = []
    log_var = []
    for k in ks:
        n_blocks = len(r) // k
        if n_blocks < 5: continue
        sums = r[:n_blocks * k].reshape(n_blocks, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v <= 0: continue
        log_k.append(np.log(k)); log_var.append(np.log(v))
    log_k = np.asarray(log_k); log_var = np.asarray(log_var)
    slope, intercept = np.polyfit(log_k, log_var, 1)
    return slope / 2.0, log_k, log_var


def hurst_rs(returns, ks=None):
    """Classic R/S Hurst on cumulative deviations of returns."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    if ks is None:
        ks = np.unique(np.round(np.logspace(1.0, np.log10(n // 4), 20)).astype(int))
        ks = ks[(ks >= 8) & (ks <= n // 2)]
    log_k, log_rs = [], []
    for k in ks:
        n_blocks = n // k
        if n_blocks < 4: continue
        rs_vals = []
        for b in range(n_blocks):
            seg = r[b * k:(b + 1) * k]
            mean = seg.mean()
            dev = np.cumsum(seg - mean)
            R = dev.max() - dev.min()
            S = seg.std(ddof=1)
            if S > 0 and R > 0:
                rs_vals.append(R / S)
        if len(rs_vals) < 3: continue
        log_k.append(np.log(k))
        log_rs.append(np.log(np.mean(rs_vals)))
    log_k = np.asarray(log_k); log_rs = np.asarray(log_rs)
    slope, intercept = np.polyfit(log_k, log_rs, 1)
    return slope, log_k, log_rs


def adf_short(x):
    res = adfuller(np.asarray(x, dtype=float), autolag="AIC")
    return res[0], res[1]


def rolling_z(returns, W=100):
    r = np.asarray(returns, dtype=float)
    z = np.full_like(r, np.nan)
    for i in range(len(r)):
        lo = max(0, i - W + 1)
        seg = r[lo:i + 1]
        seg = seg[np.isfinite(seg)]
        if len(seg) < 5: continue
        mu = seg.mean(); sd = seg.std(ddof=0)
        if sd > 1e-12:
            z[i] = (r[i] - mu) / sd
    return z


def hdr(s):
    print(f"\n{'='*78}\n{s}\n{'='*78}")


def main():
    levels = pd.concat([load_day(d) for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)
    log_ret = log_lvl.diff().dropna()

    hdr("Step 1: ADF on log PRICES (expect NON-stationary, p > 0.05)")
    print(f"{'product':<18} {'ADF':>10} {'p':>10}  verdict")
    for c in SHORT:
        s, p = adf_short(log_lvl[c].values)
        verdict = "non-stationary (as expected)" if p > 0.05 else "STATIONARY (unexpected)"
        print(f"  {c:<18} {s:>10.3f} {p:>10.4f}  {verdict}")

    hdr("Step 2: ADF on log RETURNS (expect STATIONARY, p < 0.05)")
    print(f"{'product':<18} {'ADF':>10} {'p':>10}  verdict")
    for c in SHORT:
        s, p = adf_short(log_ret[c].values)
        verdict = "stationary (as expected)" if p < 0.01 else "NON-stationary (unexpected)"
        print(f"  {c:<18} {s:>10.3f} {p:>.2e}  {verdict}")

    hdr("Step 3: Hurst exponent of log RETURNS")
    print(f"{'product':<18} {'H_var-agg':>10} {'H_R/S':>10}  light")
    rows = []
    for c in SHORT:
        H_va, _, _ = hurst_var_agg(log_ret[c].values)
        H_rs, _, _ = hurst_rs(log_ret[c].values)
        avg = (H_va + H_rs) / 2
        if avg < 0.45:
            light = "GREEN  (mean-reverting -> Z-score OK)"
        elif avg > 0.55:
            light = "RED    (trending -> Z-score loses)"
        else:
            light = "AMBER  (random walk -> Z-score = gambling)"
        print(f"  {c:<18} {H_va:>10.3f} {H_rs:>10.3f}  {light}")
        rows.append((c, H_va, H_rs, avg))

    # Per-day Hurst stability
    hdr("Hurst per-day stability (variance-aggregation H, log-returns)")
    print(f"{'product':<18}  {'d2':>7}  {'d3':>7}  {'d4':>7}")
    for c in SHORT:
        per = []
        for d in DAYS:
            df_d = load_day(d)
            ret_d = np.log(df_d[c]).diff().dropna().values
            H_d, _, _ = hurst_var_agg(ret_d)
            per.append(H_d)
        print(f"  {c:<18}  {per[0]:7.3f}  {per[1]:7.3f}  {per[2]:7.3f}")

    hdr("Empirical Z-score reversion check (W=100 on log_ret(k=1), threshold |Z|>=2)")
    print(f"{'product':<18}  {'n_pos':>6}  {'n_neg':>6}  {'mean_next_ret_pos':>18}  {'mean_next_ret_neg':>18}  {'rev_ratio':>10}")
    print("  rev_ratio = fraction of |Z|>=2 spikes whose next-tick return reverts in expected direction")
    for c in SHORT:
        r = log_ret[c].values
        z = rolling_z(r, W=100)
        # Look at next-tick return after a |Z|>=2 spike at i; require i+1 valid
        idx = np.where(np.isfinite(z))[0]
        idx = idx[idx + 1 < len(r)]
        z_in = z[idx]; r_next = r[idx + 1]
        pos = (z_in >= 2.0); neg = (z_in <= -2.0)
        n_pos = int(pos.sum()); n_neg = int(neg.sum())
        mean_next_pos = np.nanmean(r_next[pos]) if n_pos else np.nan
        mean_next_neg = np.nanmean(r_next[neg]) if n_neg else np.nan
        # Reversion: after positive Z spike we expect next ret < 0; after negative Z spike, next ret > 0
        rev_pos = (r_next[pos] < 0).mean() if n_pos else np.nan
        rev_neg = (r_next[neg] > 0).mean() if n_neg else np.nan
        if n_pos and n_neg:
            rev_ratio = (rev_pos * n_pos + rev_neg * n_neg) / (n_pos + n_neg)
        else:
            rev_ratio = np.nan
        print(f"  {c:<18}  {n_pos:>6}  {n_neg:>6}  {mean_next_pos:>18.2e}  {mean_next_neg:>18.2e}  {rev_ratio:>10.3f}")

    print("\nNotes:")
    print("  - rev_ratio of 0.50 = pure coin flip (random walk).")
    print("  - rev_ratio > 0.55 with consistent sign of mean_next_* would indicate exploitable mean reversion.")
    print("  - rev_ratio < 0.45 indicates momentum continuation (Z-score would lose).")


if __name__ == "__main__":
    main()
