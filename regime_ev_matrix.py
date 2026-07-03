"""Regime EV matrix: hypothetical-fill markout × imbalance bucket × product.

For every tick t in every day:
  1. Compute imbalance at t-1 (lagged — the signal you'd HAVE before the fill)
       imbalance = bid_vol / (bid_vol + ask_vol)
  2. Hypothetical passive fills at tick t:
       buy_fill at bid_t, sell_fill at ask_t
  3. Markout at t+10, t+50, t+100 ticks:
       buy_markout(H) = mid_{t+H} - bid_t   (positive = favorable)
       sell_markout(H) = ask_t - mid_{t+H}  (positive = favorable)
  4. Bucket by imbalance into 5 quintiles (0–0.2, 0.2–0.4, 0.4–0.6, 0.6–0.8, 0.8–1.0)
  5. For each (product, side, horizon, bucket): mean markout + count

Output: per-product matrix showing where MM is profitable vs toxic.
"""
import pandas as pd
import numpy as np
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
DATA = ROOT / "imc-prosperity-4/data/round5"
HORIZONS = [10, 50, 100]
BUCKETS = [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.001)]
BUCKET_LABELS = ["0.0-0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0"]


def load_concat():
    """Concat all 3 days, keeping per-product time series intact."""
    parts = []
    for d in [2, 3, 4]:
        df = pd.read_csv(DATA / f"prices_round_5_day_{d}.csv", sep=";")
        df["day"] = d
        parts.append(df)
    return pd.concat(parts, ignore_index=True)


def analyze_product(sub):
    """Produce regime EV table for one product.

    sub: DataFrame for ONE product, sorted by (day, timestamp).
    """
    sub = sub.sort_values(["day", "timestamp"]).reset_index(drop=True)
    bid = sub["bid_price_1"].astype(float).to_numpy()
    ask = sub["ask_price_1"].astype(float).to_numpy()
    bv = sub["bid_volume_1"].astype(float).to_numpy()
    av = sub["ask_volume_1"].astype(float).to_numpy()
    mid = sub["mid_price"].astype(float).to_numpy()
    n = len(sub)
    if n < max(HORIZONS) + 2:
        return None

    # Imbalance at t-1 (lagged — what we'd see before the fill)
    bv_lag = np.concatenate([[np.nan], bv[:-1]])
    av_lag = np.concatenate([[np.nan], av[:-1]])
    imb = bv_lag / (bv_lag + av_lag)

    rows = []
    for (lo, hi), lbl in zip(BUCKETS, BUCKET_LABELS):
        mask = (imb >= lo) & (imb < hi)
        n_obs = int(np.sum(mask))
        row = {"bucket": lbl, "n": n_obs}
        for H in HORIZONS:
            future_mid = np.concatenate([mid[H:], np.full(H, np.nan)])
            buy_mk = future_mid - bid
            sell_mk = ask - future_mid
            valid = mask & ~np.isnan(buy_mk)
            if np.sum(valid) < 5:
                row[f"buy_h{H}"] = np.nan
                row[f"sell_h{H}"] = np.nan
                continue
            row[f"buy_h{H}"] = float(np.nanmean(buy_mk[valid]))
            row[f"sell_h{H}"] = float(np.nanmean(sell_mk[valid]))
        rows.append(row)
    return pd.DataFrame(rows)


def print_matrix(prod, table):
    print(f"\n--- {prod} ---")
    print(f"  {'bucket':<8}  {'n':>6}  | {'buy h10':>8}  {'buy h50':>8}  {'buy h100':>9} | {'sell h10':>9}  {'sell h50':>9}  {'sell h100':>10}")
    print("  " + "-" * 90)
    for _, r in table.iterrows():
        def fmt(v):
            if pd.isna(v): return "    n/a "
            mark = "*" if v < 0 else " "
            return f"{v:>+8.2f}{mark}"
        print(f"  {r['bucket']:<8}  {int(r['n']):>6}  | {fmt(r['buy_h10'])}  {fmt(r['buy_h50'])}  {fmt(r['buy_h100']):>9} | {fmt(r['sell_h10']):>9}  {fmt(r['sell_h50']):>9}  {fmt(r['sell_h100']):>10}")


# Main
df = load_concat()
all_results = {}
for product, sub in df.groupby("product", sort=True):
    res = analyze_product(sub)
    if res is not None:
        all_results[product] = res

# Show full matrix for high-volume products we trade
PRIORITY = [
    "GALAXY_SOUNDS_BLACK_HOLES", "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS", "GALAXY_SOUNDS_SOLAR_WINDS",
    "MICROCHIP_CIRCLE", "MICROCHIP_OVAL", "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE", "MICROCHIP_TRIANGLE",
    "PEBBLES_XL", "PEBBLES_S", "PEBBLES_XS",
    "SNACKPACK_CHOCOLATE", "SNACKPACK_VANILLA", "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY", "SNACKPACK_STRAWBERRY",
]

print("=" * 105)
print("REGIME EV MATRIX — markout (mid_{t+H} - fill_price) by imbalance bucket")
print("Imbalance = bid_vol / (bid_vol + ask_vol) at t-1 (lagged)")
print("Asterisk (*) marks negative-EV cells — quoting that side in that regime is toxic.")
print("=" * 105)

for p in PRIORITY:
    if p in all_results:
        print_matrix(p, all_results[p])

# Toxic-cell summary across ALL products
print("\n" + "=" * 105)
print("ACTIONABLE TOXIC CELLS (any negative buy or sell EV, across all products)")
print("=" * 105)
toxic_findings = []
for p, t in all_results.items():
    for _, r in t.iterrows():
        for H in HORIZONS:
            for side in ["buy", "sell"]:
                v = r[f"{side}_h{H}"]
                if pd.notna(v) and v < 0:
                    toxic_findings.append({
                        "product": p, "bucket": r["bucket"], "side": side,
                        "horizon": H, "ev": v, "n": int(r["n"]),
                    })
toxic_df = pd.DataFrame(toxic_findings).sort_values("ev").reset_index(drop=True)
print(f"\nTotal toxic cells found: {len(toxic_df)}")
if len(toxic_df) > 0:
    print(f"\n{'Product':<35} {'Imb':>9} {'Side':>5} {'h':>4} {'EV':>9} {'n':>6}")
    print("-" * 75)
    for _, r in toxic_df.head(40).iterrows():
        print(f"{r['product']:<35} {r['bucket']:>9} {r['side']:>5} {r['horizon']:>4} {r['ev']:>+9.2f} {r['n']:>6}")

# Most one-sided regimes
print("\n" + "=" * 105)
print("STRONGLY ONE-SIDED REGIMES (buy_h50 - sell_h50 > 5 in either direction)")
print("=" * 105)
asym = []
for p, t in all_results.items():
    for _, r in t.iterrows():
        diff = r["buy_h50"] - r["sell_h50"]
        if pd.notna(diff) and abs(diff) > 5 and r["n"] >= 200:
            asym.append({"product": p, "bucket": r["bucket"], "n": int(r["n"]),
                         "buy_h50": r["buy_h50"], "sell_h50": r["sell_h50"], "diff": diff})
asym_df = pd.DataFrame(asym).sort_values("diff", ascending=False).reset_index(drop=True)
if len(asym_df):
    print(f"\n{'Product':<35} {'Imb':>9} {'n':>6} {'buy_h50':>9} {'sell_h50':>10} {'diff':>8}")
    print("-" * 80)
    for _, r in asym_df.iterrows():
        skew_dir = "FAVORS BUY ←" if r["diff"] > 0 else "FAVORS SELL →"
        print(f"{r['product']:<35} {r['bucket']:>9} {int(r['n']):>6} {r['buy_h50']:>+9.2f} {r['sell_h50']:>+10.2f} {r['diff']:>+8.2f}  {skew_dir}")

# Save full table
all_long = []
for p, t in all_results.items():
    tt = t.copy(); tt["product"] = p
    all_long.append(tt)
out = ROOT / "regime_ev_matrix.csv"
pd.concat(all_long, ignore_index=True).to_csv(out, index=False)
print(f"\n\nFull matrix saved: {out}")
