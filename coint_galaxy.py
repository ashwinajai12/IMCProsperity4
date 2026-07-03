"""Cointegration sweep across the 5 Galaxy Sounds products (R5 days 2/3/4).

For each pair (Y, X):
  - Engle-Granger coint test (statsmodels.coint) per day + combined
  - For combined, fit OLS hedge ratio beta, compute spread = Y - beta*X - alpha
  - ADF on spread + AR(1) half-life of mean reversion
Sorted by combined coint p-value.
"""
import csv
import itertools
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import coint, adfuller
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
DAYS = [2, 3, 4]


def load_day(day):
    """Return dict prod -> aligned mid array indexed by timestamp order."""
    path = ROOT / f"prices_round_5_day_{day}.csv"
    by_prod = {p: {} for p in PRODUCTS}
    with path.open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            prod = row["product"]
            if prod not in by_prod or not row["mid_price"]:
                continue
            by_prod[prod][int(row["timestamp"])] = float(row["mid_price"])

    common_ts = sorted(set.intersection(*[set(d.keys()) for d in by_prod.values()]))
    return common_ts, {p: np.array([by_prod[p][t] for t in common_ts]) for p in PRODUCTS}


def half_life(spread):
    s = spread - spread.mean()
    s_lag = s[:-1]
    s_diff = np.diff(s)
    if len(s_lag) < 2 or s_lag.std() == 0:
        return np.nan
    beta = np.sum(s_lag * s_diff) / np.sum(s_lag * s_lag)
    if beta >= 0:
        return np.inf
    return -np.log(2) / beta


def short(p):
    return p.replace("GALAXY_SOUNDS_", "")


def main():
    daily = {}
    for d in DAYS:
        ts, mids = load_day(d)
        print(f"day {d}: aligned ticks = {len(ts)}")
        daily[d] = mids

    combined = {p: np.concatenate([daily[d][p] for d in DAYS]) for p in PRODUCTS}

    pairs = list(itertools.combinations(PRODUCTS, 2))
    rows = []
    for y_p, x_p in pairs:
        per_day_p = []
        for d in DAYS:
            y = daily[d][y_p]; x = daily[d][x_p]
            try:
                _, pv, _ = coint(y, x)
            except Exception:
                pv = np.nan
            per_day_p.append(pv)

        Y = combined[y_p]; X = combined[x_p]
        try:
            tstat, pv_combined, _ = coint(Y, X)
        except Exception:
            tstat, pv_combined = np.nan, np.nan

        Xc = sm.add_constant(X)
        ols = sm.OLS(Y, Xc).fit()
        alpha, beta = ols.params
        spread = Y - beta * X - alpha
        adf_stat, adf_p = adfuller(spread, autolag="AIC")[:2]
        hl = half_life(spread)
        spread_std = spread.std()

        rows.append({
            "Y": short(y_p), "X": short(x_p),
            "p_d2": per_day_p[0], "p_d3": per_day_p[1], "p_d4": per_day_p[2],
            "p_all": pv_combined, "coint_t": tstat,
            "beta": beta, "alpha": alpha,
            "adf_p": adf_p, "spread_std": spread_std, "hl": hl,
        })

    rows.sort(key=lambda r: (r["p_all"] if not np.isnan(r["p_all"]) else 1.0))

    print("\n=== Engle-Granger cointegration p-values per pair ===")
    print(f"{'Y':<18} {'X':<18}  {'d2':>7} {'d3':>7} {'d4':>7} {'all':>7}  {'coint_t':>8}  {'beta':>7}  {'adf_p':>7}  {'sprd_sd':>8}  {'half_life':>10}")
    for r in rows:
        hl_str = f"{r['hl']:.0f}" if np.isfinite(r['hl']) else "  inf"
        print(f"{r['Y']:<18} {r['X']:<18}  {r['p_d2']:7.4f} {r['p_d3']:7.4f} {r['p_d4']:7.4f} {r['p_all']:7.4f}  {r['coint_t']:8.3f}  {r['beta']:7.3f}  {r['adf_p']:7.4f}  {r['spread_std']:8.2f}  {hl_str:>10}")

    print("\n=== Pairs cointegrated at p<0.05 on combined data AND all 3 days ===")
    for r in rows:
        ok_all = max(r["p_d2"], r["p_d3"], r["p_d4"], r["p_all"]) < 0.05
        if ok_all:
            hl_str = f"{r['hl']:.0f}" if np.isfinite(r['hl']) else "inf"
            print(f"  {r['Y']} ~ {r['beta']:+.3f}*{r['X']}  | adf_p={r['adf_p']:.4f}  spread_sd={r['spread_std']:.2f}  half_life={hl_str} ticks")

    print("\n=== Pairs cointegrated at p<0.05 on combined only ===")
    for r in rows:
        if r["p_all"] < 0.05 and not (max(r["p_d2"], r["p_d3"], r["p_d4"]) < 0.05):
            hl_str = f"{r['hl']:.0f}" if np.isfinite(r['hl']) else "inf"
            print(f"  {r['Y']} ~ {r['beta']:+.3f}*{r['X']}  | combined p={r['p_all']:.4f}  per-day p=[{r['p_d2']:.3f},{r['p_d3']:.3f},{r['p_d4']:.3f}]  hl={hl_str}")

    # Johansen on full basket (all 5)
    try:
        from statsmodels.tsa.vector_ar.vecm import coint_johansen
        M = np.column_stack([combined[p] for p in PRODUCTS])
        jo = coint_johansen(M, det_order=0, k_ar_diff=1)
        print("\n=== Johansen on 5-product basket (combined) ===")
        print(f"trace stats: {np.round(jo.lr1, 2)}")
        print(f"crit (5%):   {np.round(jo.cvt[:,1], 2)}")
        n_coint = int((jo.lr1 > jo.cvt[:,1]).sum())
        print(f"=> {n_coint} cointegrating relation(s) at 5%")
        if n_coint >= 1:
            v = jo.evec[:, 0]
            v = v / v[np.argmax(np.abs(v))]
            print("first cointegrating vector (normalized to max |coef|=1):")
            for p, c in zip(PRODUCTS, v):
                print(f"  {short(p):<18} {c:+.4f}")
    except Exception as e:
        print(f"\nJohansen failed: {e}")


if __name__ == "__main__":
    main()
