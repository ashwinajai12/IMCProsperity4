"""Deep dive on geometric / shape-formula relationships in Microchip prices.

If price encodes a 1D dimension (radius, side, etc.) and shapes all have a fixed
relationship (same area, same perimeter, etc.), specific RATIOS should be constant.

Tests:
  1. Print actual price ratios between every pair (means and CVs).
  2. Compare to geometric predictions under "constant area" and "constant perimeter".
  3. Test if any ratio Y/X is stationary (ADF + Hurst) — would imply geometric peg.
  4. Test multiplicative baskets: Π price^w = constant for various w combinations.
  5. Test if price IS the shape area (1D × 1D = price), so Σ price = total area constant.
"""
import csv
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
SHORT = [p.replace("MICROCHIP_", "") for p in PRODUCTS]


def load():
    by = {p: {} for p in PRODUCTS}
    for d in [2, 3, 4]:
        with (ROOT / f"prices_round_5_day_{d}.csv").open() as f:
            r = csv.DictReader(f, delimiter=";")
            for row in r:
                if row["product"] in by and row["mid_price"]:
                    by[row["product"]][(d, int(row["timestamp"]))] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by.values()]))
    df = pd.DataFrame({p: [by[p][k] for k in common] for p in PRODUCTS})
    df.columns = SHORT
    return df


def adf_p(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if x.std() == 0: return np.nan, np.nan
    s, p, *_ = adfuller(x, autolag="AIC")
    return s, p


def hurst(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if len(x) < 200: return np.nan
    ks = np.unique(np.round(np.logspace(0.3, np.log10(len(x) // 10), 20)).astype(int))
    log_k, log_var = [], []
    for k in ks[ks >= 2]:
        nb = len(x) // k
        if nb < 5: continue
        sums = x[:nb * k].reshape(nb, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v > 0: log_k.append(np.log(k)); log_var.append(np.log(v))
    if len(log_k) < 4: return np.nan
    return np.polyfit(log_k, log_var, 1)[0] / 2.0


def hdr(s): print(f"\n{'='*84}\n{s}\n{'='*84}")


def main():
    df = load()
    print(f"Loaded {len(df)} ticks. Mean prices:")
    means = df.mean()
    for c in SHORT:
        print(f"  {c:<12}  {means[c]:>10.2f}  (std {df[c].std():.2f}, range [{df[c].min():.0f}, {df[c].max():.0f}])")

    # ============================================================
    hdr("1) Pairwise price ratios — means and stationarity test")
    print(f"  {'pair':<24}  {'mean ratio':>10}  {'CV %':>6}  {'ADF p':>7}  {'Hurst':>6}")
    rows = []
    for i, a in enumerate(SHORT):
        for j, b in enumerate(SHORT):
            if i >= j: continue
            r = df[a] / df[b]
            adfs, p = adf_p(r.values)
            H = hurst(r.values)
            cv = r.std() / r.mean() * 100
            rows.append((a, b, r.mean(), cv, p, H))
            sig = " *" if (p < 0.05 and H < 0.5) else ""
            print(f"  {a:<10} / {b:<11}  {r.mean():>10.4f}  {cv:>5.2f}%  {p:>7.4f}  {H:>6.3f}{sig}")

    # ============================================================
    hdr("2) Geometric predictions for ratios under 'constant area' hypothesis")
    print("  If all 5 shapes have THE SAME area A, with these area formulas:")
    print("    Circle:    A = π·CIRCLE²       → CIRCLE = √(A/π) ≈ 0.564·√A")
    print("    Square:    A = SQUARE²         → SQUARE = √A")
    print("    Rectangle: A = RECTANGLE² (if 1×1 ratio fixed) → RECTANGLE = √A")
    print("    Triangle:  A = (√3/4)·TRI²     → TRIANGLE = 2/3^(1/4)·√A ≈ 1.520·√A")
    print("    Oval:      A = π·OVAL² (a=b)   → OVAL = √(A/π) ≈ 0.564·√A")
    print()
    pi = np.pi
    sqrt3 = 3 ** 0.5
    expected_const_area = {
        "CIRCLE/SQUARE":     1.0 / np.sqrt(pi),       # 0.5642
        "OVAL/SQUARE":       1.0 / np.sqrt(pi),       # 0.5642
        "TRIANGLE/SQUARE":   2.0 / (3 ** 0.25),       # 1.5197
        "RECTANGLE/SQUARE":  1.0,                      # 1.0
        "CIRCLE/OVAL":       1.0,                      # 1.0
        "CIRCLE/TRIANGLE":   (3 ** 0.25) / (2 * np.sqrt(pi)),  # 0.371
        "OVAL/TRIANGLE":     (3 ** 0.25) / (2 * np.sqrt(pi)),
        "CIRCLE/RECTANGLE":  1.0 / np.sqrt(pi),
        "OVAL/RECTANGLE":    1.0 / np.sqrt(pi),
        "TRIANGLE/RECTANGLE":2.0 / (3 ** 0.25),
    }

    print(f"  {'pair':<22}  {'observed':>10}  {'predicted':>10}  {'ratio':>8}  match?")
    actual = {}
    for a, b in [("CIRCLE","OVAL"),("CIRCLE","RECTANGLE"),("CIRCLE","SQUARE"),("CIRCLE","TRIANGLE"),
                 ("OVAL","RECTANGLE"),("OVAL","SQUARE"),("OVAL","TRIANGLE"),
                 ("RECTANGLE","SQUARE"),("RECTANGLE","TRIANGLE"),("SQUARE","TRIANGLE")]:
        key = f"{a}/{b}"
        obs = (df[a] / df[b]).mean()
        actual[key] = obs
        pred = expected_const_area.get(key)
        if pred is None:
            # Try inverse
            inv_key = f"{b}/{a}"
            if inv_key in expected_const_area:
                pred = 1 / expected_const_area[inv_key]
        if pred is not None:
            ratio = obs / pred
            match = "MATCH" if 0.95 <= ratio <= 1.05 else "no"
            print(f"  {key:<22}  {obs:>10.4f}  {pred:>10.4f}  {ratio:>8.4f}  {match}")
        else:
            print(f"  {key:<22}  {obs:>10.4f}    (no prediction)")

    # ============================================================
    hdr("3) Constant-PERIMETER hypothesis ratios")
    print("  Under same perimeter P:")
    print("    Circle: P = 2π·CIRCLE       → CIRCLE = P/(2π)")
    print("    Square: P = 4·SQUARE        → SQUARE = P/4")
    print("    Triangle (equilateral): P = 3·TRI → TRIANGLE = P/3")
    print()
    expected_const_perim = {
        "CIRCLE/SQUARE":   4.0 / (2 * pi),       # 0.6366
        "TRIANGLE/SQUARE": 4.0 / 3,              # 1.3333
        "CIRCLE/TRIANGLE": 3.0 / (2 * pi),       # 0.4775
    }
    print(f"  {'pair':<22}  {'observed':>10}  {'predicted':>10}  {'ratio':>8}  match?")
    for key, pred in expected_const_perim.items():
        obs = actual.get(key)
        if obs is None: continue
        ratio = obs / pred
        match = "MATCH" if 0.95 <= ratio <= 1.05 else "no"
        print(f"  {key:<22}  {obs:>10.4f}  {pred:>10.4f}  {ratio:>8.4f}  {match}")

    # ============================================================
    hdr("4) Test if PRICE IS area, with shapes of standard unit dimension")
    print("  If price = area, and shapes have these areas relative to a unit square = 1:")
    print("    SQUARE (unit square)        = 1")
    print("    RECTANGLE (1×2)             = 2")
    print("    CIRCLE (diameter=1)         = π/4 ≈ 0.785")
    print("    TRIANGLE (equilateral side=1) = √3/4 ≈ 0.433")
    print("    OVAL (semi-axes 1, 0.5)     = π/2 ≈ 1.571")
    print()
    print("  Then Σ (price / area_per_unit) = total unit count = constant index?")
    areas = {
        "SQUARE": 1.0,
        "RECTANGLE": 2.0,
        "CIRCLE": pi / 4,
        "TRIANGLE": sqrt3 / 4,
        "OVAL": pi / 2,
    }
    norm_basket = sum(df[s] / a for s, a in areas.items())
    p = adf_p(norm_basket.values)[1]
    H = hurst(norm_basket.values)
    cv = norm_basket.std() / norm_basket.mean() * 100
    print(f"  Σ (price / unit_area): mean={norm_basket.mean():.2f}, std={norm_basket.std():.2f}, CV={cv:.2f}%, ADF p={p:.4f}, H={H:.3f}")

    # ============================================================
    hdr("5) Multiplicative basket: Π (price^w) — geometric mean type tests")
    # Geometric mean of all 5
    log_lvl = np.log(df)
    geom_mean = np.exp(log_lvl.mean(axis=1))
    p = adf_p(geom_mean.values)[1]
    H = hurst(geom_mean.values)
    print(f"  Geometric mean (= exp of mean log price): mean={geom_mean.mean():.2f}, std={geom_mean.std():.2f}, ADF p={p:.4f}, H={H:.3f}")

    # SQUARE * RECTANGLE (a "rectangle area" formula)
    sq_rect = df["SQUARE"] * df["RECTANGLE"]
    p = adf_p(sq_rect.values)[1]
    H = hurst(sq_rect.values)
    print(f"  SQUARE × RECTANGLE (rect-area): mean={sq_rect.mean():.0f}, std={sq_rect.std():.0f}, ADF p={p:.4f}, H={H:.3f}")

    # CIRCLE * OVAL (oval area-like with two axes)
    circ_oval = df["CIRCLE"] * df["OVAL"]
    p = adf_p(circ_oval.values)[1]
    H = hurst(circ_oval.values)
    print(f"  CIRCLE × OVAL (oval-area):     mean={circ_oval.mean():.0f}, std={circ_oval.std():.0f}, ADF p={p:.4f}, H={H:.3f}")

    # TRIANGLE * RECTANGLE (½ base height interpretation)
    tri_rect = df["TRIANGLE"] * df["RECTANGLE"]
    p = adf_p(tri_rect.values)[1]
    H = hurst(tri_rect.values)
    print(f"  TRIANGLE × RECTANGLE (½ b·h):   mean={tri_rect.mean():.0f}, std={tri_rect.std():.0f}, ADF p={p:.4f}, H={H:.3f}")

    # SQUARE² + π·CIRCLE² + (√3/4)·TRIANGLE² + RECTANGLE×?? (we don't have a second R dim)
    # Try total area = square_area + circle_area + tri_area + oval_area + rect_area where:
    #   rect_area = 2 × 1 (assume aspect ratio fixed)?  Use RECTANGLE × SQUARE as rect with one side = SQUARE
    # Better test: Σ price_i² = constant?
    sum_sq = (df ** 2).sum(axis=1)
    p = adf_p(sum_sq.values)[1]
    H = hurst(sum_sq.values)
    print(f"  Σ price²:                       mean={sum_sq.mean():.0f}, std={sum_sq.std():.0f}, ADF p={p:.4f}, H={H:.3f}")

    # ============================================================
    hdr("6) The CIRCLE = OVAL test (both should equal each other under any consistent rule)")
    diff = df["CIRCLE"] - df["OVAL"]
    p = adf_p(diff.values)[1]
    H = hurst(diff.values)
    print(f"  CIRCLE − OVAL: mean={diff.mean():.2f}, std={diff.std():.2f}, ADF p={p:.4f}, H={H:.3f}")
    ratio = df["CIRCLE"] / df["OVAL"]
    p = adf_p(ratio.values)[1]
    H = hurst(ratio.values)
    print(f"  CIRCLE / OVAL: mean={ratio.mean():.4f}, std={ratio.std():.4f}, ADF p={p:.4f}, H={H:.3f}")

    # ============================================================
    hdr("7) RECTANGLE-as-2D test: SQUARE / RECTANGLE meaningful?")
    sr_ratio = df["SQUARE"] / df["RECTANGLE"]
    p = adf_p(sr_ratio.values)[1]
    H = hurst(sr_ratio.values)
    print(f"  SQUARE / RECTANGLE: mean={sr_ratio.mean():.4f}, ADF p={p:.4f}, H={H:.3f}")
    sr_diff = df["SQUARE"] - df["RECTANGLE"]
    p = adf_p(sr_diff.values)[1]
    H = hurst(sr_diff.values)
    print(f"  SQUARE − RECTANGLE: mean={sr_diff.mean():.2f}, ADF p={p:.4f}, H={H:.3f}")


if __name__ == "__main__":
    main()
