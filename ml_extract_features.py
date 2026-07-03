"""Extract VEV-centric features and forward-return targets across 3 days.

Features (per tick):
  Price/return: mid, ret_lag1, ret_lag5, ret_lag10, ret_lag50
  Z-scores:     z_500, z_1000, z_3000  (vs rolling mean)
  Realized vol: rv_50, rv_500
  Order book:   obi_vev, spread_vev
  Cross-strike: spread_5200, spread_5300, surface_tight, skew_5200_5300
  Cross-asset:  hyd_dist (mid - 10000), hyd_ret_5
  Smile:        ratio_5400_5200 (basic smile slope proxy in price)
  Time:         tod (timestamp / 1e6, fraction of day)

Targets (forward returns):
  ret_fwd_10, ret_fwd_50, ret_fwd_100  (mid(t+k) - mid(t))

Output: ml_dataset.parquet (one row per VEV tick where all features are defined).
"""
import csv
from collections import defaultdict
from pathlib import Path
import math

import numpy as np
import pandas as pd

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ml_dataset.csv")


def load_day(day: int):
    """Returns dict: ts -> {product: (bb, ba, mid)}."""
    by_ts = defaultdict(dict)
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            try:
                ts = int(row["timestamp"])
                prod = row["product"]
                bb = int(row["bid_price_1"]) if row["bid_price_1"] else None
                ba = int(row["ask_price_1"]) if row["ask_price_1"] else None
                mid = float(row["mid_price"]) if row["mid_price"] else None
                bv1 = int(row["bid_volume_1"]) if row["bid_volume_1"] else 0
                av1 = int(row["ask_volume_1"]) if row["ask_volume_1"] else 0
            except (ValueError, KeyError):
                continue
            if mid is None or bb is None or ba is None:
                continue
            by_ts[ts][prod] = (bb, ba, mid, bv1, av1)
    return dict(by_ts)


def rolling_mean_std(arr: np.ndarray, w: int):
    """O(n) rolling mean+std using cumsum trick."""
    n = len(arr)
    cs  = np.concatenate([[0.0], np.cumsum(arr)])
    cs2 = np.concatenate([[0.0], np.cumsum(arr * arr)])
    out_m  = np.full(n, np.nan)
    out_sd = np.full(n, np.nan)
    for i in range(w - 1, n):
        s  = cs[i + 1]  - cs[i + 1 - w]
        s2 = cs2[i + 1] - cs2[i + 1 - w]
        m  = s / w
        var = max(s2 / w - m * m, 0.0)
        out_m[i]  = m
        out_sd[i] = math.sqrt(var)
    return out_m, out_sd


def build_day(day: int) -> pd.DataFrame:
    raw = load_day(day)
    ts_sorted = sorted(raw.keys())
    needed = ["VELVETFRUIT_EXTRACT", "HYDROGEL_PACK", "VEV_5200", "VEV_5300", "VEV_5400"]

    rows = []
    for ts in ts_sorted:
        prods = raw[ts]
        if not all(p in prods for p in needed):
            continue
        vev_bb, vev_ba, vev_mid, vev_bv, vev_av = prods["VELVETFRUIT_EXTRACT"]
        hyd_bb, hyd_ba, hyd_mid, _, _ = prods["HYDROGEL_PACK"]
        b52, a52, m52, _, _ = prods["VEV_5200"]
        b53, a53, m53, _, _ = prods["VEV_5300"]
        b54, a54, m54, _, _ = prods["VEV_5400"]
        rows.append({
            "ts": ts,
            "day": day,
            "vev_mid": vev_mid,
            "vev_spread": vev_ba - vev_bb,
            "vev_obi": (vev_bv - vev_av) / max(vev_bv + vev_av, 1),
            "hyd_mid": hyd_mid,
            "hyd_dist": hyd_mid - 10000,
            "spread_5200": a52 - b52,
            "spread_5300": a53 - b53,
            "skew_5200_5300": m52 - m53,
            "skew_5200_5400": m52 - m54,
        })
    df = pd.DataFrame(rows).sort_values("ts").reset_index(drop=True)

    # Returns at various lags
    mid = df["vev_mid"].to_numpy()
    df["ret_lag1"]  = df["vev_mid"].diff(1)
    df["ret_lag5"]  = df["vev_mid"].diff(5)
    df["ret_lag10"] = df["vev_mid"].diff(10)
    df["ret_lag50"] = df["vev_mid"].diff(50)

    # Rolling mean/std → z-score
    for w in (500, 1000, 3000):
        m, sd = rolling_mean_std(mid, w)
        df[f"z_{w}"] = (mid - m) / np.where(sd > 0, sd, np.nan)

    # Realized vol (std of 1-tick returns)
    rets = np.concatenate([[np.nan], np.diff(mid)])
    for w in (50, 500):
        # rolling std of rets
        cs  = np.concatenate([[0.0], np.cumsum(np.where(np.isnan(rets), 0, rets))])
        cs2 = np.concatenate([[0.0], np.cumsum(np.where(np.isnan(rets), 0, rets * rets))])
        rv = np.full(len(mid), np.nan)
        for i in range(w, len(mid)):
            s  = cs[i + 1]  - cs[i + 1 - w]
            s2 = cs2[i + 1] - cs2[i + 1 - w]
            m_ = s / w
            var = max(s2 / w - m_ * m_, 0.0)
            rv[i] = math.sqrt(var)
        df[f"rv_{w}"] = rv

    # Cross-asset HYD return at lag 5
    df["hyd_ret_5"] = df["hyd_mid"].diff(5)

    # Surface tight binary
    df["surface_tight"] = ((df["spread_5200"] <= 2) & (df["spread_5300"] <= 2)).astype(int)

    # Time of day (fractional)
    df["tod"] = df["ts"] / 1_000_000.0

    # Targets — forward returns
    df["ret_fwd_10"]  = df["vev_mid"].shift(-10)  - df["vev_mid"]
    df["ret_fwd_50"]  = df["vev_mid"].shift(-50)  - df["vev_mid"]
    df["ret_fwd_100"] = df["vev_mid"].shift(-100) - df["vev_mid"]

    return df


def main():
    parts = []
    for day in (0, 1, 2):
        d = build_day(day)
        parts.append(d)
        print(f"  Day {day}: {len(d)} rows, {d.dropna().shape[0]} after dropna")
    df = pd.concat(parts, ignore_index=True)
    # Drop rows with any NaN in features or targets
    n_before = len(df)
    df = df.dropna().reset_index(drop=True)
    print(f"\nTotal: {len(df)} clean rows (dropped {n_before - len(df)} with NaN)")
    df.to_csv(OUT, index=False)
    print(f"Saved {OUT}")
    print(f"\nFeature columns: {[c for c in df.columns if c not in ('ts', 'day', 'ret_fwd_10', 'ret_fwd_50', 'ret_fwd_100')]}")
    print(f"Targets: ret_fwd_10, ret_fwd_50, ret_fwd_100")


if __name__ == "__main__":
    main()
