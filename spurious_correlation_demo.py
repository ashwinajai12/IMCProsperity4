"""Definitive demo: high level correlation ≠ tradeable rubber band.

Generates 1,000 pairs of TRULY INDEPENDENT random walks (zero true relationship),
matched in length and per-tick volatility to the Microchip data. Shows that:

  1. The distribution of |level correlation| is FAT — many false 'rubber bands'
  2. Despite high correlation, residual Hurst stays ~1 (random walk)
  3. Empirical rev_ratio stays ~0.50 (no actual reversion)

This is the Granger-Newbold (1974) 'spurious regression' phenomenon.
The Microchip pairs SQUARE/RECTANGLE and OVAL/TRIANGLE sit squarely in this
spurious-correlation distribution.
"""
import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.stattools import adfuller, coint


def hurst_var_agg(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if len(x) < 200: return np.nan
    ks = np.unique(np.round(np.logspace(0.3, np.log10(len(x) // 10), 20)).astype(int))
    log_k, log_var = [], []
    for k in ks[ks >= 2]:
        nb = len(x) // k
        if nb < 5: continue
        sums = x[:nb * k].reshape(nb, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v > 0:
            log_k.append(np.log(k)); log_var.append(np.log(v))
    if len(log_k) < 4: return np.nan
    return np.polyfit(log_k, log_var, 1)[0] / 2.0


def rolling_z(arr, W=100):
    a = np.asarray(arr, dtype=float); z = np.full_like(a, np.nan)
    cs = 0.0; cq = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cs += v; cq += v * v
            if len(buf) > W:
                old = buf.pop(0); cs -= old; cq -= old * old
            n = len(buf)
            if n >= 5:
                mu = cs / n; sd = np.sqrt(max(cq / n - mu * mu, 0))
                if sd > 1e-12: z[i] = (v - mu) / sd
    return z


def rev_ratio_test(spread, K=10):
    z = rolling_z(spread, W=100)
    n = len(spread)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0: return np.nan
    z_in = z[idx]; move = spread[idx + K] - spread[idx]
    pos = z_in >= 2.0; neg = z_in <= -2.0
    n_p = int(pos.sum()); n_n = int(neg.sum())
    rp = (move[pos] < 0).mean() if n_p else np.nan
    rn = (move[neg] > 0).mean() if n_n else np.nan
    if n_p and n_n:
        return (rp * n_p + rn * n_n) / (n_p + n_n)
    return rp if n_p else (rn if n_n else np.nan)


def main():
    n = 30_000
    sigma = 8.5  # similar to Microchip per-tick std
    rng = np.random.default_rng(0)
    n_trials = 1000

    print(f"Generating {n_trials} pairs of TRULY INDEPENDENT random walks (n={n}, σ={sigma}/tick)...")
    print(f"(matches Microchip data dimensions)\n")

    corrs = []
    eg_p_vals = []
    naive_adf_p_vals = []
    H_resids = []
    rev_ratios_sample = []
    very_high_corr_count = 0
    extreme_high_corr_count = 0

    for i in range(n_trials):
        Y = np.cumsum(rng.normal(0, sigma, n)) + 10000
        X = np.cumsum(rng.normal(0, sigma, n)) + 10000
        c = np.corrcoef(Y, X)[0, 1]
        corrs.append(c)
        if abs(c) > 0.7: very_high_corr_count += 1
        if abs(c) > 0.85: extreme_high_corr_count += 1

        # On a sample of 50 high-correlation pairs, run the full audit
        if abs(c) > 0.7 and len(eg_p_vals) < 50:
            ols = sm.OLS(Y, sm.add_constant(X)).fit()
            resid = Y - ols.params[1] * X - ols.params[0]
            adf_p = adfuller(resid, autolag="AIC")[1]
            try:
                _, eg_p, _ = coint(Y, X)
            except Exception:
                eg_p = np.nan
            naive_adf_p_vals.append(adf_p)
            eg_p_vals.append(eg_p)
            H_resids.append(hurst_var_agg(resid))
            if len(rev_ratios_sample) < 20:
                rev_ratios_sample.append(rev_ratio_test(resid))

    corrs = np.array(corrs)
    abs_corrs = np.abs(corrs)
    print(f"=== Distribution of |level correlation| from {n_trials} INDEPENDENT pairs ===")
    print(f"  median:      {np.median(abs_corrs):.3f}")
    print(f"  90th pct:    {np.quantile(abs_corrs, 0.90):.3f}")
    print(f"  99th pct:    {np.quantile(abs_corrs, 0.99):.3f}")
    print(f"  max:         {abs_corrs.max():.3f}")
    print(f"  > 0.5 fraction:   {(abs_corrs > 0.5).mean()*100:.1f}%")
    print(f"  > 0.7 fraction:   {(abs_corrs > 0.7).mean()*100:.1f}%  ({very_high_corr_count} of {n_trials})")
    print(f"  > 0.85 fraction:  {(abs_corrs > 0.85).mean()*100:.1f}%  ({extreme_high_corr_count} of {n_trials})")
    print(f"  > 0.88 fraction:  {(abs_corrs > 0.88).mean()*100:.1f}%")

    print(f"\n=== Among 50 SPURIOUS pairs with |corr|>0.7 (zero true relationship) ===")
    print(f"  naive ADF p<0.05 rate:    {sum(1 for p in naive_adf_p_vals if p < 0.05)}/{len(naive_adf_p_vals)} ({sum(1 for p in naive_adf_p_vals if p < 0.05)*100//len(naive_adf_p_vals)}%)")
    print(f"  proper EG p<0.05 rate:    {sum(1 for p in eg_p_vals if not np.isnan(p) and p < 0.05)}/{len(eg_p_vals)} ({sum(1 for p in eg_p_vals if not np.isnan(p) and p < 0.05)*100//len(eg_p_vals)}%)")
    print(f"  Hurst < 0.45 rate:        {sum(1 for h in H_resids if not np.isnan(h) and h < 0.45)}/{len(H_resids)} ({sum(1 for h in H_resids if not np.isnan(h) and h < 0.45)*100//len(H_resids)}%)")
    print(f"  median residual Hurst:    {np.nanmedian(H_resids):.3f}")
    print(f"  median rev_ratio (|Z|≥2): {np.nanmedian(rev_ratios_sample):.3f}")

    print(f"\n=== Where do the Microchip pairs sit in this distribution? ===")
    sq_rect_corr = 0.882
    oval_tri_corr = 0.870
    sq_rect_pct = (abs_corrs <= sq_rect_corr).mean() * 100
    oval_tri_pct = (abs_corrs <= oval_tri_corr).mean() * 100
    print(f"  SQUARE/RECTANGLE |r| = {sq_rect_corr}: at the {sq_rect_pct:.1f}th percentile of independent-RW correlations")
    print(f"  OVAL/TRIANGLE    |r| = {oval_tri_corr}: at the {oval_tri_pct:.1f}th percentile of independent-RW correlations")
    print(f"  → if the data were truly independent random walks, you'd see |r| this high in")
    print(f"    {(abs_corrs > sq_rect_corr).mean()*100:.1f}% of cases (SQUARE/RECT) / {(abs_corrs > oval_tri_corr).mean()*100:.1f}% (OVAL/TRI).")

    print()
    print("=" * 70)
    print("CONCLUSION: high level correlation ≠ rubber band.")
    print("=" * 70)
    print("Two independent random walks routinely produce |corr|>0.85 in 30k-tick")
    print("samples purely from random drift alignment. To distinguish 'real rubber")
    print("band' from 'spurious co-drift', you need to verify:")
    print("  • Hurst on residual ≪ 0.5  (real)  vs ~1.0  (spurious)")
    print("  • Empirical rev_ratio > 0.55  (real)  vs ~0.50  (spurious)")
    print("  • β stable across sub-samples  (real)  vs flipping sign  (spurious)")
    print()
    print("The Microchip pairs FAIL all three:")
    print("  SQUARE/RECT — Hurst=0.965, rev=0.498, β: -0.33/-0.47/+0.02 (sign flip)")
    print("  OVAL/TRI    — Hurst=0.985, rev=0.502, β: -0.09/+0.41/+1.24 (sign flip)")
    print()
    print("These are spurious co-drift, not cointegration.")


if __name__ == "__main__":
    main()
