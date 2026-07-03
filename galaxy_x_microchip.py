"""Cross-family cointegration: Galaxy Sounds against Microchip family.

Tests:
  A) Bivariate Engle-Granger for all 25 (Galaxy, Microchip) pairs.
  B) Multivariate regression: each Galaxy product on the full Microchip basket
     (5 fits). Test residual ADF + Hurst + half-life.
  C) Johansen on each (Galaxy + 5 Microchips) system - looking for rank >= 1.
  D) Per-day stability of the best multivariate fit.
  E) Sanity check on 6 independent random walks.
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
GALAXY = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
CHIP = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
ALL_PROD = GALAXY + CHIP
GS = [p.replace("GALAXY_SOUNDS_", "G_") for p in GALAXY]
CS = [p.replace("MICROCHIP_", "C_") for p in CHIP]
SHORT_MAP = dict(zip(ALL_PROD, GS + CS))
DAYS = [2, 3, 4]
EG_CRIT_5 = {1: -3.34, 2: -3.78, 3: -4.11, 4: -4.39, 5: -4.66}


def load_day(day):
    by_prod = {p: {} for p in ALL_PROD}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            prod = row["product"]
            if prod not in by_prod or not row["mid_price"]:
                continue
            by_prod[prod][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by_prod.values()]))
    df = pd.DataFrame({p: [by_prod[p][t] for t in common] for p in ALL_PROD}, index=common)
    df.columns = [SHORT_MAP[p] for p in ALL_PROD]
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
        if v > 0:
            log_k.append(np.log(k)); log_var.append(np.log(v))
    if len(log_k) < 4: return np.nan
    slope, _ = np.polyfit(log_k, log_var, 1)
    return slope / 2.0


def half_life(s):
    s = np.asarray(s, dtype=float)
    s = s - np.nanmean(s)
    s_lag = s[:-1]; s_diff = np.diff(s)
    if np.nanstd(s_lag) == 0: return np.nan
    beta = np.nansum(s_lag * s_diff) / np.nansum(s_lag * s_lag)
    if beta >= 0: return np.inf
    return -np.log(2) / beta


def rolling_z(arr, W):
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


def rev_ratio(spread, W=100, thr=2.0, K=10):
    z = rolling_z(spread, W=W)
    n = len(spread)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0: return np.nan, 0
    z_in = z[idx]; move = spread[idx + K] - spread[idx]
    pos = z_in >= thr; neg = z_in <= -thr
    n_p = int(pos.sum()); n_n = int(neg.sum())
    rp = (move[pos] < 0).mean() if n_p else np.nan
    rn = (move[neg] > 0).mean() if n_n else np.nan
    if n_p and n_n: rev = (rp * n_p + rn * n_n) / (n_p + n_n)
    elif n_p: rev = rp
    elif n_n: rev = rn
    else: rev = np.nan
    return rev, n_p + n_n


def hdr(s): print(f"\n{'='*100}\n{s}\n{'='*100}")


def main():
    daily = {d: load_day(d) for d in DAYS}
    log_lvl = pd.concat([np.log(daily[d]) for d in DAYS], ignore_index=True)
    print(f"loaded {len(log_lvl)} aligned ticks across days {DAYS}")

    # === A) bivariate Galaxy x Microchip ===
    hdr("A) Bivariate Engle-Granger: each Galaxy vs each Microchip (25 pairs, log levels)")
    print(f"{'Galaxy':<22} {'Chip':<22}  {'beta':>7}  {'EG t':>7}  {'EG p':>8}  {'Hurst':>6}  {'hl':>7}  {'rev@2':>6}")
    rows_pair = []
    for g in GS:
        for c in CS:
            Y = log_lvl[g].values; X = log_lvl[c].values
            try:
                tstat, pv, _ = coint(Y, X)
            except Exception:
                tstat, pv = np.nan, np.nan
            ols = sm.OLS(Y, sm.add_constant(X)).fit()
            a, b = ols.params
            resid = Y - b * X - a
            H = hurst_var_agg(resid); hl = half_life(resid)
            hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
            rev, n_sig = rev_ratio(resid, W=100, thr=2.0, K=10)
            rows_pair.append((g, c, b, tstat, pv, H, hl, rev, n_sig))
            mark = " *" if pv < 0.05 else ""
            print(f"  {g:<22} {c:<22}  {b:>+7.3f}  {tstat:>7.2f}  {pv:>8.4f}  {H:>6.2f}  {hl_s:>7}  {rev:>6.3f}{mark}")
    sig_pairs = [r for r in rows_pair if r[4] < 0.05]
    print(f"\n  -> bivariate cointegrated at 5% (proper EG): {len(sig_pairs)} of 25 pairs")
    if sig_pairs:
        for g, c, b, t, p, H, hl, rev, _ in sorted(sig_pairs, key=lambda x: x[4]):
            hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
            print(f"     {g} ~ {b:+.3f}*{c}  (EG p={p:.4f}, H={H:.2f}, hl={hl_s}, rev={rev:.3f})")

    # === B) multivariate: each Galaxy on full Microchip basket ===
    hdr("B) Multivariate OLS: each Galaxy product on ALL 5 Microchip products (log levels)")
    rows_mv = []
    print(f"{'Galaxy (Y)':<22}  {'EG ADF':>7}  {'EG p<5%':>8}  {'Hurst':>6}  {'hl':>8}  {'rev@2':>6}  {'(n_sig)':>8}")
    for g in GS:
        Y = log_lvl[g].values
        X = log_lvl[CS].values
        ols = sm.OLS(Y, sm.add_constant(X)).fit()
        params = ols.params
        a = params[0]; betas = params[1:]
        resid = Y - X @ betas - a
        adf_stat, _, *_ = adfuller(resid, autolag="AIC")
        sig5 = adf_stat < EG_CRIT_5[5]
        H = hurst_var_agg(resid); hl = half_life(resid)
        hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
        rev, n_sig = rev_ratio(resid, W=100, thr=2.0, K=10)
        rows_mv.append((g, a, betas, adf_stat, sig5, H, hl, rev, n_sig))
        print(f"  {g:<22}  {adf_stat:>7.2f}  {('YES' if sig5 else 'no'):>8}  {H:>6.3f}  {hl_s:>8}  {rev:>6.3f}  {n_sig:>8}")
    print()
    print("Coefficient details:")
    print(f"{'Y':<22}  {'alpha':>10}  " + "  ".join(f"{c:>10}" for c in CS))
    for g, a, betas, *_ in rows_mv:
        print(f"  {g:<22}  {a:>+10.3f}  " + "  ".join(f"{b:>+10.3f}" for b in betas))

    # === C) Johansen on each (Galaxy + 5 Microchip) system ===
    hdr("C) Johansen test on each (Galaxy + 5 Microchip) system - 6-dim, looking for rank>=1")
    print(f"{'Y galaxy':<22}  {'trace[0]':>9}  {'crit5%':>7}  {'rank':>4}")
    for g in GS:
        names = [g] + CS
        M = log_lvl[names].values
        try:
            jo = coint_johansen(M, det_order=0, k_ar_diff=1)
            trace = jo.lr1
            crit = jo.cvt[:, 1]
            rank = int((trace > crit).sum())
        except Exception as e:
            trace = [np.nan]; crit = [np.nan]; rank = -1
        marker = " *" if rank >= 1 else ""
        print(f"  {g:<22}  {trace[0]:>9.2f}  {crit[0]:>7.2f}  {rank:>4}{marker}")

    # === D) per-day stability of the best multivariate fit (lowest Hurst) ===
    rows_mv_sorted = sorted(rows_mv, key=lambda r: r[5] if np.isfinite(r[5]) else 1.0)
    best = rows_mv_sorted[0]
    g_best, a_best, betas_best, adf_best, sig5_best, H_best, hl_best, rev_best, n_best = best
    hdr(f"D) Per-day β stability for best multivariate fit: Y = {g_best}")
    print(f"{'sample':<10}  {'alpha':>10}  " + "  ".join(f"{c:>10}" for c in CS) + f"  {'EG ADF':>7}  {'Hurst':>6}  {'hl':>7}")
    for d in DAYS:
        df_d = np.log(daily[d])
        Yd = df_d[g_best].values
        Xd = df_d[CS].values
        ols_d = sm.OLS(Yd, sm.add_constant(Xd)).fit()
        a_d = ols_d.params[0]; b_d = ols_d.params[1:]
        resid_d = Yd - Xd @ b_d - a_d
        adf_d, _, *_ = adfuller(resid_d, autolag="AIC")
        H_d = hurst_var_agg(resid_d); hl_d = half_life(resid_d)
        hl_s = f"{hl_d:.0f}" if np.isfinite(hl_d) else "inf"
        print(f"  day {d:<6}  {a_d:>+10.3f}  " + "  ".join(f"{b:>+10.3f}" for b in b_d) + f"  {adf_d:>7.2f}  {H_d:>6.3f}  {hl_s:>7}")
    hl_s = f"{hl_best:.0f}" if np.isfinite(hl_best) else "inf"
    print(f"  combined  {a_best:>+10.3f}  " + "  ".join(f"{b:>+10.3f}" for b in betas_best) + f"  {adf_best:>7.2f}  {H_best:>6.3f}  {hl_s:>7}")

    # === Sign-stability summary across days for all 5 multivariate fits ===
    hdr("D2) Sign-stability of all 5 multivariate fits across days (does coefficient sign hold?)")
    print(f"{'Y galaxy':<22}  " + "  ".join(f"{c:<14}" for c in CS))
    for g in GS:
        signs_per_chip = []
        per_day_betas = []
        for d in DAYS:
            df_d = np.log(daily[d])
            ols_d = sm.OLS(df_d[g].values, sm.add_constant(df_d[CS].values)).fit()
            per_day_betas.append(ols_d.params[1:])
        per_day_betas = np.array(per_day_betas)
        cells = []
        for j in range(5):
            v = per_day_betas[:, j]
            same_sign = (np.sign(v[0]) == np.sign(v[1]) == np.sign(v[2]))
            tag = "stable" if same_sign and np.min(np.abs(v)) > 0.05 else "FLIPS" if not same_sign else "noisy"
            cells.append(f"{tag:<14}")
        print(f"  {g:<22}  " + "  ".join(cells))

    # === E) Sanity: 6-dim synthetic independent random walks ===
    hdr("E) Sanity: 30 trials of 6 INDEPENDENT random walks - false-positive rates")
    rng = np.random.default_rng(13)
    n = len(log_lvl)
    sigma = np.diff(log_lvl.values, axis=0).std(axis=0).mean()
    eg_hits = 0; jo_hits = 0; lowH_hits = 0
    for trial in range(30):
        rw = np.cumsum(rng.normal(0, sigma, (n, 6)), axis=0)
        try:
            jo = coint_johansen(rw, det_order=0, k_ar_diff=1)
            if jo.lr1[0] > jo.cvt[0, 1]: jo_hits += 1
        except Exception: pass
        ols_s = sm.OLS(rw[:, 0], sm.add_constant(rw[:, 1:])).fit()
        resid_s = rw[:, 0] - rw[:, 1:] @ ols_s.params[1:] - ols_s.params[0]
        adf_s, _, *_ = adfuller(resid_s, autolag="AIC")
        if adf_s < EG_CRIT_5[5]: eg_hits += 1
        H_s = hurst_var_agg(resid_s)
        if np.isfinite(H_s) and H_s < 0.45: lowH_hits += 1
    print(f"  Johansen rank>=1 at 5%:    {jo_hits}/30")
    print(f"  EG ADF significant at 5%:  {eg_hits}/30")
    print(f"  Hurst < 0.45 on residual:  {lowH_hits}/30")


if __name__ == "__main__":
    main()
