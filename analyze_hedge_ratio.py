"""Test the β-hedged spread hypothesis: HYD - β*VEV.

Per day and pooled:
  - β_OLS = cov(HYD, VEV) / var(VEV)
  - Compare three series:
      raw HYD              (current anchored MM target)
      HYD - VEV   (β=1)    (memory: tested as spread MR, failed)
      HYD - β*VEV          (the user's hypothesis)
  - Stats: ADF t-stat (manual), half-life, σ, corr with HYD itself
  - Drift quantification: max-min range, end-vs-start drift
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")


def load_day(day: int):
    """Returns aligned numpy arrays of (ts, hyd_mid, vev_mid)."""
    by_ts = defaultdict(dict)
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            try:
                ts = int(row["timestamp"])
                prod = row["product"]
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except (ValueError, KeyError):
                continue
            if mid is None: continue
            by_ts[ts][prod] = mid
    aligned = []
    for ts in sorted(by_ts):
        row = by_ts[ts]
        if "HYDROGEL_PACK" in row and "VELVETFRUIT_EXTRACT" in row:
            aligned.append((ts, row["HYDROGEL_PACK"], row["VELVETFRUIT_EXTRACT"]))
    arr = np.array(aligned)
    return arr[:, 0].astype(np.int64), arr[:, 1], arr[:, 2]


def ols_beta(y: np.ndarray, x: np.ndarray):
    mx = x.mean(); my = y.mean()
    cov = ((x - mx) * (y - my)).sum() / len(x)
    var_x = ((x - mx) ** 2).sum() / len(x)
    if var_x == 0: return float("nan"), float("nan")
    beta = cov / var_x
    alpha = my - beta * mx
    return beta, alpha


def adf_t(s: np.ndarray):
    """ADF via AR(1) regression of d_x on x_{t-1}: d_x = α + β x_{t-1} + ε. β<0 = stationary."""
    n = len(s) - 1
    if n < 30: return float("nan"), float("nan")
    x = s[:-1]
    dx = s[1:] - s[:-1]
    mx = x.mean(); mdx = dx.mean()
    sxx = ((x - mx) ** 2).sum()
    sxdx = ((x - mx) * (dx - mdx)).sum()
    if sxx <= 0: return float("nan"), float("nan")
    beta = sxdx / sxx
    alpha = mdx - beta * mx
    resids = dx - alpha - beta * x
    rss = (resids ** 2).sum()
    sigma_e = math.sqrt(rss / (n - 2))
    se_beta = sigma_e / math.sqrt(sxx)
    t = beta / se_beta if se_beta > 0 else float("nan")
    half_life = -math.log(2) / math.log(1 + beta) if beta < 0 and beta > -1 else float("nan")
    return t, half_life


def stats(s: np.ndarray, label: str):
    n = len(s)
    mu = s.mean(); sd = s.std(); rng = s.max() - s.min()
    drift = s[-1] - s[0]
    t, hl = adf_t(s)
    print(f"  {label:>22}  N={n:>5}  mean={mu:>+9.2f}  σ={sd:>6.2f}  range={rng:>5.0f}  drift_eod={drift:>+5.0f}  ADF={t:>+6.2f}  hl={hl:>6.0f}")


def main():
    print("=" * 100)
    print("Hedge-ratio test: HYD vs HYD-VEV vs HYD-β*VEV")
    print("=" * 100)

    all_hyd = []
    all_vev = []
    all_betas = []

    for day in (0, 1, 2):
        ts, hyd, vev = load_day(day)
        beta, alpha = ols_beta(hyd, vev)
        corr = np.corrcoef(hyd, vev)[0, 1]
        spread1 = hyd - vev   # β=1
        residual = hyd - (alpha + beta * vev)  # OLS residual

        print(f"\nDay {day}:  β_OLS = {beta:>+.4f}  corr(HYD,VEV) = {corr:>+.4f}  α = {alpha:>+.2f}")
        stats(hyd,      "HYD raw")
        stats(spread1,  "HYD - VEV  (β=1)")
        stats(residual, "HYD - β*VEV (OLS)")

        all_hyd.append(hyd)
        all_vev.append(vev)
        all_betas.append(beta)

    # Pooled across 3 days
    print(f"\n{'=' * 100}\nPOOLED across 3 days:")
    h_all = np.concatenate(all_hyd)
    v_all = np.concatenate(all_vev)
    beta_p, alpha_p = ols_beta(h_all, v_all)
    corr_p = np.corrcoef(h_all, v_all)[0, 1]
    spread1_p = h_all - v_all
    residual_p = h_all - (alpha_p + beta_p * v_all)
    print(f"  β_OLS pooled = {beta_p:>+.4f}  corr = {corr_p:>+.4f}  α = {alpha_p:>+.2f}")
    stats(h_all,      "HYD raw")
    stats(spread1_p,  "HYD - VEV  (β=1)")
    stats(residual_p, "HYD - β*VEV (OLS)")

    print(f"\nPer-day βs: {[f'{b:+.4f}' for b in all_betas]}")
    print(f"β stability: σ(β) = {np.std(all_betas):.4f}")

    # Verdict
    print("\n" + "=" * 100)
    print("VERDICT:")
    print("=" * 100)
    print(f"\nIf β is unstable across days OR corr(HYD,VEV) is small, hedge-ratio approach won't help.")
    print(f"If residual σ < HYD σ AND ADF stronger AND drift smaller, hedge-ratio CAN improve MR.")
    # Per-day comparison
    for day in (0, 1, 2):
        ts, hyd, vev = load_day(day)
        beta, alpha = ols_beta(hyd, vev)
        residual = hyd - (alpha + beta * vev)
        sigma_h = hyd.std()
        sigma_r = residual.std()
        improvement = 100 * (sigma_h - sigma_r) / sigma_h
        print(f"  Day {day}:  σ(HYD)={sigma_h:.2f}  σ(residual)={sigma_r:.2f}  variance reduction: {improvement:.1f}%")


if __name__ == "__main__":
    main()
