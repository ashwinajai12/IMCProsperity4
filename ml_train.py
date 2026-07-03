"""Train HistGradientBoostingRegressor with 3-fold cross-day validation.

For each target horizon (10, 50, 100):
  - 3 folds: train on 2 days, test on the 3rd
  - Report R² + correlation
  - Permutation importance averaged across folds
  - Top single-feature partial dependence

Then identify top 2-feature interactions via partial dependence on holdout.
"""
import numpy as np
import pandas as pd
from pathlib import Path

from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance, partial_dependence

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DATA = ROOT / "ml_dataset.csv"

FEATURES = [
    "vev_spread", "vev_obi",
    "hyd_dist", "hyd_ret_5",
    "spread_5200", "spread_5300", "surface_tight",
    "skew_5200_5300", "skew_5200_5400",
    "ret_lag1", "ret_lag5", "ret_lag10", "ret_lag50",
    "z_500", "z_1000", "z_3000",
    "rv_50", "rv_500",
    "tod",
]
TARGETS = ["ret_fwd_10", "ret_fwd_50", "ret_fwd_100"]


def cv_train(df: pd.DataFrame, target: str, seed: int = 0):
    fold_results = []
    importances = []
    for held_out_day in (0, 1, 2):
        train_df = df[df["day"] != held_out_day]
        test_df  = df[df["day"] == held_out_day]
        X_tr, y_tr = train_df[FEATURES].to_numpy(), train_df[target].to_numpy()
        X_te, y_te = test_df[FEATURES].to_numpy(), test_df[target].to_numpy()

        model = HistGradientBoostingRegressor(
            max_iter=200, max_depth=6, learning_rate=0.05,
            min_samples_leaf=50, l2_regularization=1.0,
            random_state=seed,
        )
        model.fit(X_tr, y_tr)

        # Test metrics
        pred = model.predict(X_te)
        ss_res = ((y_te - pred) ** 2).sum()
        ss_tot = ((y_te - y_te.mean()) ** 2).sum()
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
        # Correlation
        if pred.std() > 0 and y_te.std() > 0:
            corr = np.corrcoef(pred, y_te)[0, 1]
        else:
            corr = float("nan")

        # Permutation importance on test set
        # Use n_repeats=3 for speed; sample 3000 rows to keep runtime down
        n_sample = min(3000, len(X_te))
        idx = np.random.RandomState(seed).choice(len(X_te), n_sample, replace=False)
        perm = permutation_importance(
            model, X_te[idx], y_te[idx],
            n_repeats=3, random_state=seed, n_jobs=-1,
        )
        importances.append(perm.importances_mean)

        fold_results.append({"held_out": held_out_day, "r2": r2, "corr": corr, "model": model, "n_te": len(y_te)})

    avg_imp = np.mean(importances, axis=0)
    std_imp = np.std(importances, axis=0)
    return fold_results, avg_imp, std_imp


def main():
    df = pd.read_csv(DATA)
    print(f"Loaded {len(df)} rows, days {sorted(df['day'].unique())}")
    np.random.seed(0)

    for target in TARGETS:
        print("\n" + "=" * 78)
        print(f"Target: {target}  (forward return horizon = {target.split('_')[-1]} ticks)")
        print("=" * 78)

        fold_results, avg_imp, std_imp = cv_train(df, target)
        for fr in fold_results:
            print(f"  Held-out day {fr['held_out']}  (n={fr['n_te']}):  R²={fr['r2']:>+6.4f}   corr={fr['corr']:>+6.4f}")
        mean_r2 = np.mean([fr["r2"] for fr in fold_results])
        mean_corr = np.mean([fr["corr"] for fr in fold_results])
        print(f"  Mean (across 3 folds):           R²={mean_r2:>+6.4f}   corr={mean_corr:>+6.4f}")

        # Top features by mean importance across folds
        order = np.argsort(-avg_imp)
        print(f"\n  Top features (permutation importance, mean ± std across folds):")
        print(f"    {'feature':>16}  {'mean_imp':>10}  {'std_imp':>10}")
        for i in order[:10]:
            print(f"    {FEATURES[i]:>16}  {avg_imp[i]:>+10.6f}  {std_imp[i]:>10.6f}")

    # ── Strongest model: 2-feature partial dependence interactions ────────
    print("\n" + "=" * 78)
    print("2-feature interactions for ret_fwd_10 (strongest signal target)")
    print("=" * 78)
    target = "ret_fwd_10"
    # Train one model on all data for interactions
    X = df[FEATURES].to_numpy()
    y = df[target].to_numpy()
    model = HistGradientBoostingRegressor(
        max_iter=200, max_depth=6, learning_rate=0.05,
        min_samples_leaf=50, l2_regularization=1.0,
        random_state=0,
    )
    model.fit(X, y)
    # Pick top 4 features and look at all pairs
    fold_results, avg_imp, _ = cv_train(df, target)
    top = list(np.argsort(-avg_imp)[:4])
    top_names = [FEATURES[i] for i in top]
    print(f"  Examining pairs of top 4 features: {top_names}")

    # For each pair, get a 2D partial dependence and report its dynamic range
    # (max - min). Larger range = stronger interaction effect.
    print(f"\n  {'feature_a':>16}  {'feature_b':>16}  {'pd_range':>10}  {'description':>50}")
    pair_results = []
    for i in range(len(top)):
        for j in range(i + 1, len(top)):
            ix, jx = top[i], top[j]
            try:
                pd_result = partial_dependence(
                    model, X, features=[(ix, jx)],
                    grid_resolution=20, kind="average",
                )
                grid = pd_result["average"][0]  # 2D array
                rng = float(grid.max() - grid.min())
                pair_results.append((rng, top_names[i], top_names[j], grid, pd_result["grid_values"]))
            except Exception as e:
                print(f"    pair ({top_names[i]}, {top_names[j]}) skipped: {e}")
    pair_results.sort(reverse=True, key=lambda x: x[0])
    for rng, a, b, grid, gv in pair_results:
        # Find the corner with the strongest predicted move
        idx = np.unravel_index(np.abs(grid).argmax(), grid.shape)
        a_val = gv[0][idx[0]]
        b_val = gv[1][idx[1]]
        peak  = grid[idx]
        desc = f"strongest at ({a}={a_val:+.3f}, {b}={b_val:+.3f}) → {peak:+.3f}"
        print(f"  {a:>16}  {b:>16}  {rng:>10.3f}  {desc:>50}")


if __name__ == "__main__":
    main()
