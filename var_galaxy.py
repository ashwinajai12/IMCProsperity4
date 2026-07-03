"""VAR(p) on Galaxy Sounds log returns (R5 days 2/3/4).

Levels are I(1) random walks (per ADF), so we model first-differences-of-log-mid.
- Align timestamps across all 5 products and 3 days.
- Lag selection via AIC/BIC/HQIC.
- Pairwise Granger causality (does X_t-k help predict Y_t?).
- 10-step impulse response functions (orthogonalized) — who leads whom.
- Forecast error variance decomposition at horizon 10.
- Per-day stability check (fit each day separately, compare lag-1 coefficients).
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.api import VAR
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


def log_returns(levels):
    return np.log(levels).diff().dropna()


def section(title):
    print(f"\n{'='*78}\n{title}\n{'='*78}")


def main():
    daily_levels = {d: load_day(d) for d in DAYS}
    levels_all = pd.concat([daily_levels[d].assign(day=d) for d in DAYS], ignore_index=True)
    levels_all_clean = levels_all.drop(columns="day")

    rets_by_day = {d: log_returns(daily_levels[d]) for d in DAYS}
    rets_all = pd.concat([rets_by_day[d] for d in DAYS], ignore_index=True)

    section("Stationarity check on log returns (combined)")
    for c in SHORT:
        stat, p, *_ = adfuller(rets_all[c].values, autolag="AIC")
        print(f"  {c:<18} ADF={stat:8.2f}  p={p:.2e}  {'OK' if p<0.01 else 'FAIL'}")

    section("Contemporaneous correlation of log returns (combined)")
    print(rets_all.corr().round(3).to_string())

    section("VAR lag-order selection (combined log returns, maxlags=10)")
    model_all = VAR(rets_all)
    sel = model_all.select_order(maxlags=10)
    print(sel.summary())
    p_aic = sel.aic
    p_bic = sel.bic
    print(f"\nAIC chooses p={p_aic}, BIC chooses p={p_bic}")

    p_use = max(1, int(p_bic) if p_bic else 1)
    section(f"VAR({p_use}) fit on combined returns")
    res = model_all.fit(p_use)
    print(f"AIC={res.aic:.2f}  BIC={res.bic:.2f}  log-lik={res.llf:.1f}")
    print(f"\nCoefficient matrix at lag 1 (rows = equation Y, cols = regressor X_{{t-1}}):")
    A1 = res.coefs[0]
    print(pd.DataFrame(A1, index=SHORT, columns=SHORT).round(4).to_string())

    print("\nLag-1 coefficient t-stats (|t|>=2 in bold-ish marked with *):")
    tvals = res.tvalues
    lag1_t = tvals.iloc[1:1 + len(SHORT)]
    lag1_t.index = [f"L1.{c}" for c in SHORT]
    df_t = lag1_t.copy().round(2)
    print(df_t.to_string())
    sig = (lag1_t.abs() >= 2)
    sig_pairs = [(c_to, c_from, lag1_t.iloc[i, j]) for j, c_from in enumerate(SHORT) for i, c_to in enumerate(SHORT) if sig.iloc[i, j]]
    print(f"\n{len(sig_pairs)} significant lag-1 directed effects (|t|>=2):")
    for to, frm, t in sorted(sig_pairs, key=lambda x: -abs(x[2])):
        print(f"  {frm} --> {to}    t={t:+.2f}")

    section("Pairwise Granger causality (does X help predict Y, given Y's own lags?)")
    print(f"{'Y (effect)':<18} {'X (cause)':<18}  {'F-stat':>8}  {'p-value':>10}")
    pairs_sig = []
    for y, x in itertools.permutations(SHORT, 2):
        try:
            gc = res.test_causality(caused=y, causing=x, kind="f")
            f_stat, pv = gc.test_statistic, gc.pvalue
        except Exception as e:
            f_stat, pv = np.nan, np.nan
        marker = " *" if pv < 0.05 else ""
        print(f"{y:<18} {x:<18}  {f_stat:8.2f}  {pv:10.4f}{marker}")
        if pv < 0.05:
            pairs_sig.append((x, y, f_stat, pv))
    if pairs_sig:
        print("\nGranger-significant edges (X --> Y, p<0.05):")
        for x, y, f, p in sorted(pairs_sig, key=lambda r: r[3]):
            print(f"  {x} --> {y}    F={f:.2f}  p={p:.4f}")
    else:
        print("\nNo significant Granger edges at 5%.")

    section(f"Forecast error variance decomposition @ horizon 10 (orthogonalized, ordering={SHORT})")
    fevd = res.fevd(10)
    for i, name in enumerate(SHORT):
        row = fevd.decomp[i, -1, :]
        parts = ", ".join(f"{SHORT[j]}={row[j]*100:.1f}%" for j in range(len(SHORT)))
        print(f"  {name}:  {parts}")

    section("Per-day stability: lag-1 coefficient consistency across days")
    A1_by_day = {}
    for d in DAYS:
        m = VAR(rets_by_day[d]).fit(p_use)
        A1_by_day[d] = m.coefs[0]
    print("\nFor each (Y, X), lag-1 coefs across days [d2, d3, d4] and combined:")
    for i, y in enumerate(SHORT):
        for j, x in enumerate(SHORT):
            vals = [A1_by_day[d][i, j] for d in DAYS]
            same_sign = (np.sign(vals[0]) == np.sign(vals[1]) == np.sign(vals[2]))
            mark = " stable" if same_sign and min(abs(v) for v in vals) > 0.01 else ""
            print(f"  {y:<18} <- {x:<18}  d2={vals[0]:+.4f}  d3={vals[1]:+.4f}  d4={vals[2]:+.4f}  | combined={A1[i,j]:+.4f}{mark}")

    section("Lead-lag at lag 1: top |coef| with sign-stable across days")
    rows = []
    for i, y in enumerate(SHORT):
        for j, x in enumerate(SHORT):
            if i == j: continue
            vals = [A1_by_day[d][i, j] for d in DAYS]
            same_sign = (np.sign(vals[0]) == np.sign(vals[1]) == np.sign(vals[2])) and (np.sign(vals[0]) == np.sign(A1[i,j]))
            rows.append((y, x, A1[i, j], same_sign))
    rows.sort(key=lambda r: -abs(r[2]))
    print(f"{'Y':<18} {'X':<18}  {'coef':>8}  stable_across_days")
    for y, x, c, st in rows[:10]:
        print(f"  {y:<18} {x:<18}  {c:+.4f}  {'YES' if st else 'no'}")


if __name__ == "__main__":
    main()
