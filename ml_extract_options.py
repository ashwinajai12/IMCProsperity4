"""Extract per-(ts, strike) features for VEV options 5000-5500.

Output: ml_options.csv — long-format. One row per (ts, day, strike) with the
features for that strike at that timestamp, plus the target (own forward
return at horizon 10).

Features per row:
  Own:        own_mid, own_spread, own_obi,
              own_ret1, own_ret5, own_ret10, own_ret50,
              own_z_500, own_z_3000, own_rv_50
  Underlying: vev_ret1, vev_ret5, vev_ret10, vev_z_3000
  Cross:      hyd_dist, surface_tight, skew_lower, skew_upper, moneyness
  Time:       tod
Target:       own_fwd10 (own_mid(t+10) - own_mid(t))
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")
OUT  = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ml_options.csv")

STRIKES = [5000, 5100, 5200, 5300, 5400, 5500]
NEIGHBOR = {  # (lower, upper) — for skew features
    5000: (None, 5100),
    5100: (5000, 5200),
    5200: (5100, 5300),
    5300: (5200, 5400),
    5400: (5300, 5500),
    5500: (5400, None),
}


def load_day(day: int):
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
                bv = int(row["bid_volume_1"]) if row["bid_volume_1"] else 0
                av = int(row["ask_volume_1"]) if row["ask_volume_1"] else 0
            except (ValueError, KeyError):
                continue
            if mid is None or bb is None or ba is None:
                continue
            by_ts[ts][prod] = (bb, ba, mid, bv, av)
    return dict(by_ts)


def rolling_mean_std(arr, w):
    n = len(arr)
    cs  = np.concatenate([[0.0], np.cumsum(arr)])
    cs2 = np.concatenate([[0.0], np.cumsum(arr * arr)])
    m  = np.full(n, np.nan)
    sd = np.full(n, np.nan)
    for i in range(w - 1, n):
        s  = cs[i + 1]  - cs[i + 1 - w]
        s2 = cs2[i + 1] - cs2[i + 1 - w]
        mu = s / w
        var = max(s2 / w - mu * mu, 0.0)
        m[i]  = mu
        sd[i] = math.sqrt(var)
    return m, sd


def rolling_std_returns(rets, w):
    """Realized vol = std of 1-tick returns over rolling window."""
    n = len(rets)
    rets_clean = np.where(np.isnan(rets), 0, rets)
    cs  = np.concatenate([[0.0], np.cumsum(rets_clean)])
    cs2 = np.concatenate([[0.0], np.cumsum(rets_clean * rets_clean)])
    out = np.full(n, np.nan)
    for i in range(w, n):
        s  = cs[i + 1]  - cs[i + 1 - w]
        s2 = cs2[i + 1] - cs2[i + 1 - w]
        mu = s / w
        var = max(s2 / w - mu * mu, 0.0)
        out[i] = math.sqrt(var)
    return out


def build_day(day: int) -> pd.DataFrame:
    raw = load_day(day)
    ts_sorted = sorted(raw.keys())

    # Build aligned arrays: per strike, time-series of mid, spread, obi
    needed = ["VELVETFRUIT_EXTRACT", "HYDROGEL_PACK", "VEV_5200", "VEV_5300"] + [f"VEV_{k}" for k in STRIKES]
    valid_ts = [ts for ts in ts_sorted if all(p in raw[ts] for p in needed)]

    n = len(valid_ts)
    if n == 0:
        return pd.DataFrame()

    ts_arr = np.array(valid_ts, dtype=np.int64)
    vev_mid = np.array([raw[t]["VELVETFRUIT_EXTRACT"][2] for t in valid_ts])
    hyd_mid = np.array([raw[t]["HYDROGEL_PACK"][2] for t in valid_ts])
    sp_5200 = np.array([raw[t]["VEV_5200"][1] - raw[t]["VEV_5200"][0] for t in valid_ts])
    sp_5300 = np.array([raw[t]["VEV_5300"][1] - raw[t]["VEV_5300"][0] for t in valid_ts])
    surface_tight = ((sp_5200 <= 2) & (sp_5300 <= 2)).astype(int)

    strike_data = {}
    for K in STRIKES:
        sym = f"VEV_{K}"
        mid = np.array([raw[t][sym][2] for t in valid_ts])
        spr = np.array([raw[t][sym][1] - raw[t][sym][0] for t in valid_ts])
        bv  = np.array([raw[t][sym][3] for t in valid_ts])
        av  = np.array([raw[t][sym][4] for t in valid_ts])
        obi = (bv - av) / np.maximum(bv + av, 1)
        strike_data[K] = {"mid": mid, "spr": spr, "obi": obi}

    # VEV underlying features (shared)
    vev_ret1  = np.concatenate([[np.nan], np.diff(vev_mid)])
    vev_ret5  = np.concatenate([[np.nan]*5, vev_mid[5:] - vev_mid[:-5]])
    vev_ret10 = np.concatenate([[np.nan]*10, vev_mid[10:] - vev_mid[:-10]])
    vev_m3000, vev_sd3000 = rolling_mean_std(vev_mid, 3000)
    vev_z_3000 = (vev_mid - vev_m3000) / np.where(vev_sd3000 > 0, vev_sd3000, np.nan)

    # tod
    tod = ts_arr / 1_000_000.0

    rows = []
    for K in STRIKES:
        sd = strike_data[K]
        mid = sd["mid"]; spr = sd["spr"]; obi = sd["obi"]

        own_ret1  = np.concatenate([[np.nan], np.diff(mid)])
        own_ret5  = np.concatenate([[np.nan]*5, mid[5:] - mid[:-5]])
        own_ret10 = np.concatenate([[np.nan]*10, mid[10:] - mid[:-10]])
        own_ret50 = np.concatenate([[np.nan]*50, mid[50:] - mid[:-50]])
        m500, sd500   = rolling_mean_std(mid, 500)
        m3000, sd3000 = rolling_mean_std(mid, 3000)
        own_z_500  = (mid - m500)  / np.where(sd500  > 0, sd500,  np.nan)
        own_z_3000 = (mid - m3000) / np.where(sd3000 > 0, sd3000, np.nan)
        own_rv_50  = rolling_std_returns(own_ret1, 50)

        # Skew to neighbors
        lo_K, up_K = NEIGHBOR[K]
        skew_lower = mid - strike_data[lo_K]["mid"] if lo_K is not None else np.full(n, np.nan)
        skew_upper = strike_data[up_K]["mid"] - mid if up_K is not None else np.full(n, np.nan)

        # Forward target
        own_fwd10 = np.concatenate([mid[10:] - mid[:-10], [np.nan]*10])
        # Wait — we want mid(t+10) - mid(t), aligned to t. That's:
        own_fwd10 = np.concatenate([mid[10:], [np.nan]*10]) - mid

        moneyness = np.log(vev_mid / K)

        for i in range(n):
            rows.append({
                "ts": int(ts_arr[i]),
                "day": day,
                "strike": K,
                "own_mid": mid[i],
                "own_spread": spr[i],
                "own_obi": obi[i],
                "own_ret1": own_ret1[i],
                "own_ret5": own_ret5[i],
                "own_ret10": own_ret10[i],
                "own_ret50": own_ret50[i],
                "own_z_500": own_z_500[i],
                "own_z_3000": own_z_3000[i],
                "own_rv_50": own_rv_50[i],
                "vev_ret1": vev_ret1[i],
                "vev_ret5": vev_ret5[i],
                "vev_ret10": vev_ret10[i],
                "vev_z_3000": vev_z_3000[i],
                "hyd_dist": hyd_mid[i] - 10000,
                "surface_tight": surface_tight[i],
                "skew_lower": skew_lower[i],
                "skew_upper": skew_upper[i],
                "moneyness": moneyness[i],
                "tod": tod[i],
                "own_fwd10": own_fwd10[i],
            })
    return pd.DataFrame(rows)


def main():
    parts = []
    for day in (0, 1, 2):
        d = build_day(day)
        parts.append(d)
        print(f"  Day {day}: {len(d)} rows")
    df = pd.concat(parts, ignore_index=True)
    n_before = len(df)
    df = df.dropna().reset_index(drop=True)
    print(f"\nTotal: {len(df)} clean rows (dropped {n_before - len(df)} with NaN)")
    df.to_csv(OUT, index=False)
    print(f"Saved {OUT}")
    by_strike = df.groupby("strike").size()
    print("\nRows per strike:")
    print(by_strike.to_string())


if __name__ == "__main__":
    main()
