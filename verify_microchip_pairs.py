"""Verify the claimed Microchip 'StatArb pairs':
   1. SQUARE/RECTANGLE: corr=-0.882, EG p=0.0045, RECTANGLE = 13660 - 0.36*SQUARE
   2. OVAL/TRIANGLE:    corr=+0.870, EG p=0.0170, OVAL = -7521 + 1.62*TRIANGLE

For each, audit:
  A) Raw Pearson correlation
  B) OLS β/α (raw prices, matching the claim)
  C) Naive ADF on residual (the misleading number)
  D) Proper Engle-Granger (statsmodels.coint, MacKinnon CV)
  E) Hurst on residual — true mean-reversion signal
  F) Per-day β stability — sign flip = pooled artifact
  G) Empirical rev_ratio at |Z|>=2 — does the spread actually mean-revert?
  H) Synthetic 2-RW false-positive comparison
"""
import csv
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
DAYS = [2, 3, 4]


def load_pair(a, b):
    keep = {f"MICROCHIP_{a}", f"MICROCHIP_{b}"}
    by = {p: {} for p in keep}
    for d in DAYS:
        with (ROOT / f"prices_round_5_day_{d}.csv").open() as f:
            r = csv.DictReader(f, delimiter=";")
            for row in r:
                if row["product"] in by and row["mid_price"]:
                    by[row["product"]][(d, int(row["timestamp"]))] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by.values()]))
    A = np.array([by[f"MICROCHIP_{a}"][k] for k in common])
    B = np.array([by[f"MICROCHIP_{b}"][k] for k in common])
    days = np.array([k[0] for k in common])
    return A, B, days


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


def half_life(s):
    s = np.asarray(s, dtype=float); s = s - np.nanmean(s)
    s_lag = s[:-1]; s_diff = np.diff(s)
    if np.nanstd(s_lag) == 0: return np.nan
    beta = np.nansum(s_lag * s_diff) / np.nansum(s_lag * s_lag)
    if beta >= 0: return np.inf
    return -np.log(2) / beta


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


def rev_ratio(spread, thr=2.0, K=10):
    z = rolling_z(spread, W=100)
    n = len(spread)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0: return np.nan, 0
    z_in = z[idx]; move = spread[idx + K] - spread[idx]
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


def hdr(s): print(f"\n{'='*88}\n{s}\n{'='*88}")


def audit_pair(y_name, x_name, claimed_alpha, claimed_beta, claimed_corr, claimed_eg_p):
    Y, X, days = load_pair(y_name, x_name)
    n = len(Y)

    # A. Raw Pearson correlation
    raw_corr = np.corrcoef(Y, X)[0, 1]

    # B. OLS β/α
    ols = sm.OLS(Y, sm.add_constant(X)).fit()
    a_fit, b_fit = ols.params

    # C. Naive ADF on residual (the misleading number)
    resid_fit = Y - b_fit * X - a_fit
    adf_naive_stat, adf_naive_p, *_ = adfuller(resid_fit, autolag="AIC")

    # D. Proper Engle-Granger
    eg_t, eg_p, _ = coint(Y, X)

    # E. Hurst on the residual
    H = hurst_var_agg(resid_fit)
    hl = half_life(resid_fit)

    # F. Per-day β stability
    per_day_betas = []
    per_day_p = []
    per_day_H = []
    for d in DAYS:
        mask = days == d
        Yd = Y[mask]; Xd = X[mask]
        ols_d = sm.OLS(Yd, sm.add_constant(Xd)).fit()
        per_day_betas.append(ols_d.params[1])
        try:
            _, p_d, _ = coint(Yd, Xd)
        except Exception:
            p_d = np.nan
        per_day_p.append(p_d)
        resid_d = Yd - ols_d.params[1] * Xd - ols_d.params[0]
        per_day_H.append(hurst_var_agg(resid_d))

    # G. Rev_ratio on residual (combined and per-day)
    rev_combined, n_sig = rev_ratio(resid_fit)

    # ---- Print audit ----
    print(f"\n  {y_name} ~ α + β · {x_name}    (n={n})")
    print(f"  ─" * 40)
    print(f"  CLAIMED:")
    print(f"    raw correlation = {claimed_corr}")
    print(f"    EG p-value      = {claimed_eg_p}")
    print(f"    {y_name} = {claimed_alpha} + ({claimed_beta}) × {x_name}")
    print(f"  OBSERVED:")
    print(f"    raw correlation = {raw_corr:+.4f}  ({'matches' if abs(raw_corr - claimed_corr) < 0.02 else 'differs from claim'})")
    print(f"    naive ADF on residual: stat={adf_naive_stat:+.3f}  p={adf_naive_p:.4f}   ← what user is citing")
    print(f"    proper EG (MacKinnon): t={eg_t:+.3f}  p={eg_p:.4f}   ← real test")
    print(f"    OLS fit:  α={a_fit:+.2f}  β={b_fit:+.4f}  (claim: α={claimed_alpha:+}, β={claimed_beta:+})")
    print(f"    residual Hurst = {H:.3f}  (cointegrated needs ≪ 0.5; ~1 = random walk)")
    hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
    print(f"    half-life = {hl_s} ticks  ({hl/100:.0f}s)" if np.isfinite(hl) else f"    half-life = inf (no MR)")

    print(f"\n  PER-DAY β STABILITY (the smoking gun):")
    print(f"    {'sample':<10}  {'β':>8}  {'EG p':>7}  {'Hurst':>6}")
    for d, b_d, p_d, H_d in zip(DAYS, per_day_betas, per_day_p, per_day_H):
        print(f"    day {d:<6}  {b_d:>+8.4f}  {p_d:>7.4f}  {H_d:>6.3f}")
    print(f"    combined  {b_fit:>+8.4f}  {eg_p:>7.4f}  {H:>6.3f}")
    sign_flip = not (np.sign(per_day_betas[0]) == np.sign(per_day_betas[1]) == np.sign(per_day_betas[2]))
    if sign_flip:
        print(f"    ✗ β SIGN FLIPS across days — pooled cointegration is an artifact")
    else:
        print(f"    ~ signs consistent")

    print(f"\n  EMPIRICAL REVERSION (|Z|≥2, K=10 ahead, W=100):")
    print(f"    rev_ratio = {rev_combined:.3f}  (n={n_sig} signals)")
    print(f"    {'∼ 0.50 = coin flip (no MR)' if 0.45 <= rev_combined <= 0.55 else 'signal present?'}")

    return {"raw_corr": raw_corr, "naive_p": adf_naive_p, "eg_p": eg_p, "H": H, "rev": rev_combined,
            "per_day_betas": per_day_betas}


def main():
    hdr("PAIR 1: SQUARE & RECTANGLE")
    audit_pair("RECTANGLE", "SQUARE", claimed_alpha=13660, claimed_beta=-0.36,
               claimed_corr=-0.882, claimed_eg_p=0.0045)

    hdr("PAIR 2: OVAL & TRIANGLE")
    audit_pair("OVAL", "TRIANGLE", claimed_alpha=-7521, claimed_beta=1.62,
               claimed_corr=+0.870, claimed_eg_p=0.0170)

    hdr("CONTROL: SYNTHETIC 2 INDEPENDENT RANDOM WALKS — false-positive baseline")
    rng = np.random.default_rng(42)
    n = 30000
    sigma = 8.5  # similar per-tick std
    fp_naive = 0; fp_eg = 0; lowH = 0
    for trial in range(20):
        Y = np.cumsum(rng.normal(0, sigma, n)) + 10000
        X = np.cumsum(rng.normal(0, sigma, n)) + 10000
        ols = sm.OLS(Y, sm.add_constant(X)).fit()
        resid = Y - ols.params[1] * X - ols.params[0]
        adf_p = adfuller(resid, autolag="AIC")[1]
        try:
            _, eg_p, _ = coint(Y, X)
        except Exception:
            eg_p = np.nan
        H_s = hurst_var_agg(resid)
        if adf_p < 0.05: fp_naive += 1
        if not np.isnan(eg_p) and eg_p < 0.05: fp_eg += 1
        if not np.isnan(H_s) and H_s < 0.45: lowH += 1
    print(f"  Across 20 trials of TRULY INDEPENDENT random walks (n={n}, σ={sigma}):")
    print(f"    naive ADF p<0.05 rate:  {fp_naive}/20  ({fp_naive*5}%)  — should be ~5% if test were valid")
    print(f"    proper EG p<0.05 rate:  {fp_eg}/20    ({fp_eg*5}%)   — proper rate ~5%")
    print(f"    Hurst < 0.45 rate:      {lowH}/20    ({lowH*5}%)   — Hurst is reliable (should be ~0)")


if __name__ == "__main__":
    main()
