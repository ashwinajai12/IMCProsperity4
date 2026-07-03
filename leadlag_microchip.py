"""Fine-grained lead-lag analysis on Microchip log returns.

For each product pair (X, Y), compute corr(X_t, Y_{t+lag}) at lags -10..+10.
- lag > 0: X leads Y by `lag` ticks
- lag < 0: Y leads X
- lag = 0: contemporaneous

Outputs:
  1. Full CCF curve per pair (lag-by-lag table)
  2. Per-lag 5×5 correlation matrices for lags 1, 2, 3, 4, 5 (and the negatives)
  3. Significance test: how does the observed peak compare to random-walk noise?

For n=30,000 ticks, the 95% no-correlation noise band is roughly
±1.96/√n ≈ ±0.011. So |r| > 0.022 is ~3σ, > 0.030 is ~4σ.
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd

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


def ccf(x, y, max_lag=10):
    x = np.asarray(x, dtype=float); y = np.asarray(y, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x = x[mask]; y = y[mask]
    n = len(x)
    lags = np.arange(-max_lag, max_lag + 1)
    out = np.full(len(lags), np.nan)
    for i, lag in enumerate(lags):
        if lag >= 0:
            a = x[:n - lag]; b = y[lag:]
        else:
            a = x[-lag:]; b = y[:n + lag]
        if len(a) < 100: continue
        if a.std() > 0 and b.std() > 0:
            out[i] = np.corrcoef(a, b)[0, 1]
    return out, lags


def hdr(s): print(f"\n{'='*88}\n{s}\n{'='*88}")


def main():
    levels = pd.concat([load_day(d) for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)
    log_ret = log_lvl.diff().dropna()
    n = len(log_ret)
    sig_band = 1.96 / np.sqrt(n)

    print(f"n = {n} log-return observations")
    print(f"95% no-correlation noise band: ±{sig_band:.4f}")
    print(f"  |r| > {2 * sig_band:.4f} = ~3σ")
    print(f"  |r| > {3 * sig_band:.4f} = ~4σ")

    pairs = list(itertools.combinations(range(len(SHORT)), 2))

    # ===== Full CCF table per pair =====
    hdr("1) Full CCF per pair (X = row, Y = col): corr(X_t, Y_{t+lag})  for lag in -10..+10")
    print("    Lag>0: X leads Y by that many ticks. Lag<0: Y leads X.\n")
    for i, j in pairs:
        Xn, Yn = SHORT[i], SHORT[j]
        c, lags = ccf(log_ret[Xn].values, log_ret[Yn].values, max_lag=10)
        print(f"  {Xn} → {Yn}:")
        # Print as tag-and-value rows
        line1 = "    lag    " + "  ".join(f"{l:>+5}" for l in lags)
        line2 = "    r      " + "  ".join(f"{v:>+5.3f}" if np.isfinite(v) else "  nan" for v in c)
        # Mark significant
        line3 = "           " + "  ".join((" *" if (np.isfinite(v) and abs(v) >= 2 * sig_band) else "  ").rjust(5) for v in c)
        print(line1)
        print(line2)
        print(line3 + "  (* = |r| ≥ 3σ)")
        # Peak
        ai = int(np.nanargmax(np.abs(c)))
        peak_lag = int(lags[ai]); peak = float(c[ai])
        sigma_count = abs(peak) / sig_band
        print(f"    peak |r| = {peak:+.4f} at lag {peak_lag}  (~{sigma_count:.1f}σ)")
        print()

    # ===== Per-lag 5x5 matrices =====
    hdr("2) Full 5×5 cross-correlation matrix at each lag (lag ticks ahead)")
    for lag in [-5, -3, -1, 0, +1, +3, +5]:
        if lag == 0:
            label = "lag = 0 (contemporaneous)"
        elif lag > 0:
            label = f"lag = +{lag} (rows lead cols by {lag} ticks)"
        else:
            label = f"lag = {lag} (cols lead rows by {-lag} ticks)"
        print(f"\n  {label}:")
        # Build matrix
        M = np.zeros((len(SHORT), len(SHORT)))
        for i in range(len(SHORT)):
            for j in range(len(SHORT)):
                c, lags_arr = ccf(log_ret[SHORT[i]].values, log_ret[SHORT[j]].values, max_lag=max(abs(lag), 1))
                idx = int(np.where(lags_arr == lag)[0][0])
                M[i, j] = c[idx]
        df_m = pd.DataFrame(M, index=SHORT, columns=SHORT)
        print(df_m.round(4).to_string())

    # ===== Top significant lead-lag relationships =====
    hdr("3) Top lead-lag candidates (|r| ≥ 3σ) across pairs and lags")
    rows = []
    for i, j in pairs:
        Xn, Yn = SHORT[i], SHORT[j]
        c, lags = ccf(log_ret[Xn].values, log_ret[Yn].values, max_lag=10)
        for lag, r in zip(lags, c):
            if np.isfinite(r) and abs(r) >= 2 * sig_band and lag != 0:
                rows.append((Xn, Yn, lag, r))
    rows.sort(key=lambda x: -abs(x[3]))
    if not rows:
        print("  (none)")
    else:
        print(f"  {'X':<12} {'Y':<12}  {'lag':>4}  {'r':>+8}  {'σ':>4}  interpretation")
        for Xn, Yn, lag, r in rows[:20]:
            sigmas = abs(r) / sig_band
            if lag > 0:
                interp = f"{Xn} leads {Yn} by {lag} ticks"
            else:
                interp = f"{Yn} leads {Xn} by {-lag} ticks"
            print(f"  {Xn:<12} {Yn:<12}  {lag:>+4}  {r:>+8.4f}  {sigmas:>4.1f}  {interp}")

    # ===== Sanity: synthetic independent RW =====
    hdr("4) Sanity check — 5 independent synthetic random walks, same length & vol")
    rng = np.random.default_rng(42)
    sigmas = log_ret.std().values
    syn_returns = rng.normal(0, sigmas[:, None], (len(SHORT), n)).T
    syn_df = pd.DataFrame(syn_returns, columns=SHORT)
    print(f"  False positive count at |r|≥3σ across same {len(pairs) * 20} pair-lag tests:")
    fp = 0
    for i, j in pairs:
        c, lags = ccf(syn_df[SHORT[i]].values, syn_df[SHORT[j]].values, max_lag=10)
        for lag, r in zip(lags, c):
            if np.isfinite(r) and abs(r) >= 2 * sig_band and lag != 0:
                fp += 1
    print(f"    synthetic: {fp} hits (expected ≈ 0.05 × {len(pairs) * 20} = {0.05*len(pairs)*20:.0f})")
    print(f"    real Microchip: {len(rows)} hits")


if __name__ == "__main__":
    main()
