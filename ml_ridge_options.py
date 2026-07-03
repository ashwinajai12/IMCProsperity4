"""Ridge regression per strike (5100, 5200, 5300, 5400) on ml_options.csv.

For each strike:
  - 3-fold cross-day CV (held out: D0, D1, D2)
  - Standardize features (RidgeCV needs comparable scales)
  - Choose alpha via internal CV on training fold
  - Report mean coefficient ± std across folds, and out-of-fold R² + corr
  - Flag features with stable sign across all 3 folds (robust)

Output highlights: which features have stable, large-magnitude coefficients on
which strikes — those are the candidate signals worth converting into rules.
"""
import numpy as np
import pandas as pd
from pathlib import Path

from sklearn.linear_model import RidgeCV
from sklearn.preprocessing import StandardScaler

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DATA = ROOT / "ml_options.csv"

FEATURES = [
    "own_spread", "own_obi",
    "own_ret1", "own_ret5", "own_ret10", "own_ret50",
    "own_z_500", "own_z_3000",
    "own_rv_50",
    "vev_ret1", "vev_ret5", "vev_ret10", "vev_z_3000",
    "hyd_dist",
    "surface_tight",
    "skew_lower", "skew_upper",
    "moneyness",
    "tod",
]
TARGET = "own_fwd10"


def cv_ridge(df: pd.DataFrame, strike: int, alphas=(0.01, 0.1, 1.0, 10.0, 100.0)):
    sub = df[df["strike"] == strike].copy()
    if len(sub) == 0:
        return None
    fold_results = []
    coefs = []
    sigmas = []  # standardization stds (for converting back to raw scale)

    for held_out_day in (0, 1, 2):
        train = sub[sub["day"] != held_out_day]
        test  = sub[sub["day"] == held_out_day]
        if len(train) == 0 or len(test) == 0:
            continue
        X_tr = train[FEATURES].to_numpy()
        y_tr = train[TARGET].to_numpy()
        X_te = test[FEATURES].to_numpy()
        y_te = test[TARGET].to_numpy()

        scaler = StandardScaler()
        X_tr_s = scaler.fit_transform(X_tr)
        X_te_s = scaler.transform(X_te)

        model = RidgeCV(alphas=alphas)
        model.fit(X_tr_s, y_tr)
        pred = model.predict(X_te_s)

        ss_res = ((y_te - pred) ** 2).sum()
        ss_tot = ((y_te - y_te.mean()) ** 2).sum()
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
        corr = np.corrcoef(pred, y_te)[0, 1] if pred.std() > 0 and y_te.std() > 0 else float("nan")

        fold_results.append({
            "held_out": held_out_day, "alpha": model.alpha_,
            "r2": r2, "corr": corr, "n_te": len(test),
        })
        coefs.append(model.coef_)  # standardized scale
        sigmas.append(scaler.scale_)

    if not coefs:
        return None
    coefs_arr = np.array(coefs)         # (3 folds, n_features) — standardized
    sigmas_arr = np.array(sigmas)       # (3 folds, n_features) — feature stds
    # Mean coefficient on standardized scale (across folds)
    coef_mean_std = coefs_arr.mean(axis=0)
    coef_std_std  = coefs_arr.std(axis=0)
    # Per-fold sign array → 1 if positive, -1 if negative, 0 if zero
    signs = np.sign(coefs_arr)
    sign_stable = np.all(signs == signs[0], axis=0) & (signs[0] != 0)

    return {
        "strike": strike,
        "fold_results": fold_results,
        "coef_mean_std": coef_mean_std,    # standardized scale
        "coef_std_std":  coef_std_std,
        "sign_stable":   sign_stable,
        "n_total": len(sub),
    }


def main():
    df = pd.read_csv(DATA)
    print(f"Loaded {len(df)} rows, strikes {sorted(df['strike'].unique())}")

    summary = {}
    for K in sorted(df["strike"].unique()):
        print("\n" + "=" * 78)
        print(f"Strike VEV_{K}  (n={len(df[df['strike']==K])} rows total)")
        print("=" * 78)
        res = cv_ridge(df, K)
        if res is None:
            print("  no data")
            continue
        # Per-fold metrics
        for fr in res["fold_results"]:
            print(f"  Held-out D{fr['held_out']} (n={fr['n_te']}, alpha={fr['alpha']:>6.2f}):  "
                  f"R²={fr['r2']:>+7.4f}   corr={fr['corr']:>+7.4f}")
        mean_r2   = np.mean([fr["r2"]   for fr in res["fold_results"]])
        mean_corr = np.mean([fr["corr"] for fr in res["fold_results"]])
        print(f"  Mean across 3 folds:                              R²={mean_r2:>+7.4f}   corr={mean_corr:>+7.4f}")

        # Top features by |mean coefficient| (standardized)
        order = np.argsort(-np.abs(res["coef_mean_std"]))
        print(f"\n  Top features (standardized coefficients, sign-stable across folds marked *):")
        print(f"    {'feature':>16}  {'coef_mean':>10}  {'coef_std':>10}  {'sig?':>5}")
        for i in order[:10]:
            stable = "*" if res["sign_stable"][i] else " "
            print(f"    {FEATURES[i]:>16}  {res['coef_mean_std'][i]:>+10.5f}  {res['coef_std_std'][i]:>10.5f}  {stable:>5}")

        summary[K] = res

    # ── Comparison: which features are universally stable across all strikes? ────
    print("\n" + "=" * 78)
    print("Cross-strike summary: features with stable signs on ALL strikes tested")
    print("=" * 78)
    stable_per_feature = np.array([summary[K]["sign_stable"] for K in sorted(summary)])
    coef_per_feature   = np.array([summary[K]["coef_mean_std"] for K in sorted(summary)])
    # A feature is "globally stable" if its sign is consistent across all strikes AND all folds
    global_stable = stable_per_feature.all(axis=0)
    cross_strike_sign_match = np.all(np.sign(coef_per_feature) == np.sign(coef_per_feature[0]), axis=0)
    universally_robust = global_stable & cross_strike_sign_match

    print(f"  {'feature':>16}  " + "  ".join(f"K={K}".rjust(11) for K in sorted(summary)) + "  univ?")
    for i, fname in enumerate(FEATURES):
        coef_str = "  ".join(f"{coef_per_feature[j, i]:>+11.5f}" for j in range(len(summary)))
        univ = "***" if universally_robust[i] else ("*" if global_stable[i] else " ")
        print(f"  {fname:>16}  {coef_str}  {univ:>5}")


if __name__ == "__main__":
    main()
