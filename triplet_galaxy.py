"""3-product cointegration sweep across Galaxy Sounds (R5 days 2/3/4).

For each of the C(5,3)=10 triplets:
  A) Johansen test on log levels (rank, trace stat, first cointegrating vector).
  B) OLS Engle-Granger residual: pick each of the 3 as Y in turn, regress on the other 2.
     For each (Y, X1, X2) of which there are 30 total: report alpha, beta1, beta2,
     ADF p (with EG critical values), Hurst on residual, half-life, rev_ratio at |Z|>=2.
  C) Per-day stability of the best fit's coefficients.

Output sorted by spread quality (low Hurst, low EG p, short half-life).
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller
from statsmodels.tsa.vector_ar.vecm import coint_johansen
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
# Approximate MacKinnon critical values for Engle-Granger residual ADF test
# with no trend and constant. For 1, 2, 3 explanatory variables.
EG_CRIT_5pct = {1: -3.34, 2: -3.78, 3: -4.11}
EG_CRIT_1pct = {1: -3.90, 2: -4.32, 3: -4.66}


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
    a = np.asarray(arr, dtype=float)
    z = np.full_like(a, np.nan)
    cumsum = 0.0; cumsq = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cumsum += v; cumsq += v * v
            if len(buf) > W:
                old = buf.pop(0); cumsum -= old; cumsq -= old * old
            n = len(buf)
            if n >= 5:
                mu = cumsum / n
                var = max(cumsq / n - mu * mu, 0)
                sd = np.sqrt(var)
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
    n_pos = int(pos.sum()); n_neg = int(neg.sum())
    rev_p = (move[pos] < 0).mean() if n_pos else np.nan
    rev_n = (move[neg] > 0).mean() if n_neg else np.nan
    if n_pos and n_neg:
        rev = (rev_p * n_pos + rev_n * n_neg) / (n_pos + n_neg)
    elif n_pos: rev = rev_p
    elif n_neg: rev = rev_n
    else: rev = np.nan
    return rev, n_pos + n_neg


def hdr(s): print(f"\n{'='*100}\n{s}\n{'='*100}")


def main():
    daily = {d: load_day(d) for d in DAYS}
    log_lvl = pd.concat([np.log(daily[d]) for d in DAYS], ignore_index=True)

    # === A) Johansen on each of the 10 triplets ===
    hdr("A) Johansen test on each triplet (combined, log levels) — looking for rank >= 1")
    print(f"{'triplet':<55}  {'trace[0]':>9}  {'crit5%':>7}  {'rank':>4}  {'first vec (norm to max|c|=1)':<50}")
    triplet_jo = []
    for combo in itertools.combinations(range(5), 3):
        names = [SHORT[i] for i in combo]
        M = log_lvl[names].values
        try:
            jo = coint_johansen(M, det_order=0, k_ar_diff=1)
            trace = jo.lr1
            crit = jo.cvt[:, 1]
            rank = int((trace > crit).sum())
            v = jo.evec[:, 0]
            v = v / v[np.argmax(np.abs(v))]
            vec_str = " ".join(f"{n}={c:+.3f}" for n, c in zip(names, v))
        except Exception as e:
            trace = np.array([np.nan, np.nan, np.nan]); crit = np.array([np.nan, np.nan, np.nan])
            rank = -1; vec_str = f"err: {e}"; v = None
        marker = " *" if rank >= 1 else ""
        print(f"  ({', '.join(names):<48})  {trace[0]:>9.2f}  {crit[0]:>7.2f}  {rank:>4}{marker}  {vec_str}")
        triplet_jo.append((names, trace[0], crit[0], rank, v))

    # === B) OLS regression Y = a + b1*X1 + b2*X2 on log levels (30 fits) ===
    hdr("B) OLS Engle-Granger on log levels for all 30 (Y, X1, X2) choices")
    print(f"{'Y':<18} {'X1':<18} {'X2':<18}  {'b1':>7}  {'b2':>7}  {'ADF':>7}  {'EG p<5%':>8}  {'Hurst':>6}  {'hl':>7}  {'rev@2':>6}")
    rows = []
    for combo in itertools.combinations(range(5), 3):
        names = [SHORT[i] for i in combo]
        for y_idx in range(3):
            y_name = names[y_idx]
            x_names = [n for k, n in enumerate(names) if k != y_idx]
            Y = log_lvl[y_name].values
            X = log_lvl[x_names].values
            Xc = sm.add_constant(X)
            ols = sm.OLS(Y, Xc).fit()
            a = ols.params[0]; b1, b2 = ols.params[1], ols.params[2]
            resid = Y - b1 * X[:, 0] - b2 * X[:, 1] - a
            adf_stat, _, *_ = adfuller(resid, autolag="AIC")
            # MacKinnon EG critical values for 2 X's (k=2)
            sig5 = adf_stat < EG_CRIT_5pct[2]
            H = hurst_var_agg(resid)
            hl = half_life(resid); hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
            rev, n_sig = rev_ratio(resid, W=100, thr=2.0, K=10)
            rows.append({
                "Y": y_name, "X1": x_names[0], "X2": x_names[1],
                "alpha": a, "b1": b1, "b2": b2,
                "adf": adf_stat, "sig5": sig5, "H": H, "hl": hl, "rev": rev, "n_sig": n_sig,
            })
            mark = " *" if sig5 else ""
            print(f"  {y_name:<18} {x_names[0]:<18} {x_names[1]:<18}  {b1:>+7.3f}  {b2:>+7.3f}  {adf_stat:>7.2f}  {('YES' if sig5 else 'no'):>8}  {H:>6.2f}  {hl_s:>7}  {rev:>6.3f}{mark}")

    # === C) Top fits ranked by combined-spread quality (low Hurst + EG-significant) ===
    hdr("C) Top 5 OLS fits ranked by Hurst (cointegration only meaningful at H<<0.5)")
    rows_sorted = sorted(rows, key=lambda r: (r["H"] if np.isfinite(r["H"]) else 1.0))
    for r in rows_sorted[:5]:
        hl_s = f"{r['hl']:.0f}" if np.isfinite(r['hl']) else "inf"
        print(f"  {r['Y']:<18} = {r['alpha']:+.3f} + {r['b1']:+.3f}*{r['X1']} + {r['b2']:+.3f}*{r['X2']}")
        print(f"    ADF={r['adf']:.2f}  EG5%={'YES' if r['sig5'] else 'no'}  H={r['H']:.3f}  half-life={hl_s}  rev@2={r['rev']:.3f}")

    # === D) Per-day β stability for top fit ===
    if rows_sorted:
        best = rows_sorted[0]
        hdr(f"D) Per-day β stability for best fit: {best['Y']} = a + b1*{best['X1']} + b2*{best['X2']}")
        print(f"{'sample':<12}  {'alpha':>10}  {'b1':>10}  {'b2':>10}  {'ADF':>8}  {'EG p<5%':>8}  {'Hurst':>6}  {'hl':>7}")
        for d in DAYS:
            df_d = np.log(daily[d])
            Y = df_d[best['Y']].values
            X = df_d[[best['X1'], best['X2']]].values
            ols_d = sm.OLS(Y, sm.add_constant(X)).fit()
            a_d, b1_d, b2_d = ols_d.params
            resid_d = Y - b1_d * X[:, 0] - b2_d * X[:, 1] - a_d
            adf_d, _, *_ = adfuller(resid_d, autolag="AIC")
            sig_d = adf_d < EG_CRIT_5pct[2]
            H_d = hurst_var_agg(resid_d); hl_d = half_life(resid_d)
            hl_d_s = f"{hl_d:.0f}" if np.isfinite(hl_d) else "inf"
            print(f"  day {d:<8}  {a_d:>+10.3f}  {b1_d:>+10.3f}  {b2_d:>+10.3f}  {adf_d:>8.2f}  {('YES' if sig_d else 'no'):>8}  {H_d:>6.3f}  {hl_d_s:>7}")
        # Combined for reference
        print(f"  combined    {best['alpha']:>+10.3f}  {best['b1']:>+10.3f}  {best['b2']:>+10.3f}  {best['adf']:>8.2f}  {('YES' if best['sig5'] else 'no'):>8}  {best['H']:>6.3f}  {('inf' if not np.isfinite(best['hl']) else f'{best['hl']:.0f}'):>7}")

        print("\n  -> beta stability check: do b1 and b2 keep the same sign and similar magnitude?")
        print("  -> if any flip sign across days, the 'cointegration' is a pooled-sample artifact.")

    # === E) Sanity: synthetic 3 independent random walks ===
    hdr("E) Sanity: 20 synthetic triplets of INDEPENDENT random walks — do tests give false positives?")
    rng = np.random.default_rng(11)
    n = len(log_lvl)
    sigmas = np.diff(log_lvl.values, axis=0).std(axis=0).mean()
    eg_hits = 0; jo_hits = 0; lowH_hits = 0
    for trial in range(20):
        rw = np.cumsum(rng.normal(0, sigmas, (n, 3)), axis=0)
        try:
            jo = coint_johansen(rw, det_order=0, k_ar_diff=1)
            if jo.lr1[0] > jo.cvt[0, 1]: jo_hits += 1
        except Exception: pass
        ols_s = sm.OLS(rw[:, 0], sm.add_constant(rw[:, 1:])).fit()
        resid_s = rw[:, 0] - ols_s.params[1] * rw[:, 1] - ols_s.params[2] * rw[:, 2] - ols_s.params[0]
        adf_s, _, *_ = adfuller(resid_s, autolag="AIC")
        if adf_s < EG_CRIT_5pct[2]: eg_hits += 1
        H_s = hurst_var_agg(resid_s)
        if np.isfinite(H_s) and H_s < 0.45: lowH_hits += 1
    print(f"  Johansen rank>=1 at 5%:        {jo_hits}/20  (proper rate ~1/20)")
    print(f"  EG ADF significant at 5%:      {eg_hits}/20  (proper rate ~1/20)")
    print(f"  Hurst < 0.45 on residual:      {lowH_hits}/20  (should be ~0/20 if H is reliable)")


if __name__ == "__main__":
    main()
