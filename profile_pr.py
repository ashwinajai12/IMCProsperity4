"""Per-day microstructure profile for PLANETARY_RINGS.

Comparing days 5-2 / 5-3 / 5-4 across:
  - Spread distribution (mean / median / percentiles / how often spread is in v3's
    quoting regime [5, 17])
  - Flicker (rolling Σ|Δmid| over W=100, mean per-tick |Δmid|, single-tick max)
  - Top-of-book thickness (L1 bid/ask volume distribution)
  - Mid-price drift (start, end, range, total trip distance)
  - Big single-tick moves (count of |Δmid| ≥ 30)

Goal: explain why v3 made +$18k on Day 2 vs −$11k on Day 4.
"""
import csv
from pathlib import Path
import numpy as np
import pandas as pd

CSV = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_orderbooks/orderbook_PLANETARY_RINGS.csv")
MIN_DEALER_SPREAD = 5
MAX_DEALER_SPREAD = 17


def load():
    df = pd.read_csv(CSV, sep=";")
    for c in df.columns:
        if c == "day":
            continue
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def hdr(s): print(f"\n{'='*84}\n{s}\n{'='*84}")


def main():
    df = load()
    df["spread"] = df["ask_price_1"] - df["bid_price_1"]
    df["bv1"] = df["bid_volume_1"].fillna(0)
    df["av1"] = df["ask_volume_1"].fillna(0)
    df["dmid"] = df["mid_price"].diff()
    df["abs_dmid"] = df["dmid"].abs()

    print(f"Loaded {len(df)} ticks across days {sorted(df['day'].unique())}")

    # ------------------------------------------------------------------
    hdr("1) Spread distribution per day")
    print(f"{'day':>4}  {'mean':>6}  {'median':>7}  {'min':>4}  {'max':>4}  {'p10':>4}  {'p90':>4}  {'%≥5':>6}  {'%≤17':>6}  {'%in[5,17]':>10}  {'%>17':>6}  {'%<5':>6}")
    for day, g in df.groupby("day"):
        s = g["spread"].dropna()
        in_regime = ((s >= MIN_DEALER_SPREAD) & (s <= MAX_DEALER_SPREAD)).mean() * 100
        gt_max = (s > MAX_DEALER_SPREAD).mean() * 100
        lt_min = (s < MIN_DEALER_SPREAD).mean() * 100
        print(f"  {int(day):>3}  {s.mean():>6.2f}  {s.median():>7.0f}  {s.min():>4.0f}  {s.max():>4.0f}  {s.quantile(.1):>4.0f}  {s.quantile(.9):>4.0f}  {(s>=5).mean()*100:>5.1f}%  {(s<=17).mean()*100:>5.1f}%  {in_regime:>9.1f}%  {gt_max:>5.1f}%  {lt_min:>5.1f}%")

    # ------------------------------------------------------------------
    hdr("2) Flicker / volatility per day (mid_price)")
    print(f"{'day':>4}  {'mean |Δmid|':>11}  {'median':>7}  {'p99':>5}  {'max':>5}  {'no-change %':>11}  {'Σ|Δmid|/100t mean':>18}  {'p99':>5}  {'max':>5}")
    for day, g in df.groupby("day"):
        d = g["abs_dmid"].dropna()
        rolling = d.rolling(100, min_periods=100).sum().dropna()
        nc = (g["dmid"].dropna() == 0).mean() * 100
        print(f"  {int(day):>3}  {d.mean():>11.3f}  {d.median():>7.1f}  {d.quantile(.99):>5.1f}  {d.max():>5.0f}  {nc:>10.1f}%  {rolling.mean():>18.1f}  {rolling.quantile(.99):>5.0f}  {rolling.max():>5.0f}")

    # ------------------------------------------------------------------
    hdr("3) Top-of-book thickness per day (L1 volume)")
    print(f"{'day':>4}  {'bv1 mean':>9}  {'bv1 std':>8}  {'av1 mean':>9}  {'av1 std':>8}  {'corr(bv1,av1)':>14}  {'mean OBI':>9}")
    for day, g in df.groupby("day"):
        bv = g["bv1"]; av = g["av1"]
        obi = (bv - av) / (bv + av).replace(0, np.nan)
        cor = bv.corr(av)
        print(f"  {int(day):>3}  {bv.mean():>9.2f}  {bv.std():>8.2f}  {av.mean():>9.2f}  {av.std():>8.2f}  {cor:>+13.3f}  {obi.mean():>+9.3f}")

    # ------------------------------------------------------------------
    hdr("4) Mid-price level / drift per day")
    print(f"{'day':>4}  {'first':>8}  {'last':>8}  {'min':>8}  {'max':>8}  {'range':>6}  {'std':>6}  {'net drift':>10}  {'tot trip':>9}")
    for day, g in df.groupby("day"):
        m = g["mid_price"].dropna()
        first = m.iloc[0]; last = m.iloc[-1]
        trip = g["abs_dmid"].dropna().sum()
        print(f"  {int(day):>3}  {first:>8.1f}  {last:>8.1f}  {m.min():>8.1f}  {m.max():>8.1f}  {m.max()-m.min():>6.0f}  {m.std():>6.1f}  {last-first:>+10.1f}  {trip:>9.0f}")

    # ------------------------------------------------------------------
    hdr("5) Big single-tick moves per day (|Δmid| ≥ 30)")
    print(f"{'day':>4}  {'count':>5}  {'mean':>7}  {'max':>5}  {'count≥50':>9}")
    for day, g in df.groupby("day"):
        d = g["abs_dmid"].dropna()
        big = d[d >= 30]
        super_big = (d >= 50).sum()
        print(f"  {int(day):>3}  {len(big):>5}  {big.mean():>7.1f}  {big.max():>5.0f}  {super_big:>9}")

    # ------------------------------------------------------------------
    hdr("6) Regime guard hit-rate analysis (v3 quotes only when spread ∈ [5, 17])")
    print(f"{'day':>4}  {'in_regime ticks':>16}  {'too tight (<5)':>14}  {'too wide (>17)':>14}  {'mean spread (in_regime)':>22}")
    for day, g in df.groupby("day"):
        s = g["spread"].dropna()
        in_r = ((s >= 5) & (s <= 17))
        print(f"  {int(day):>3}  {in_r.sum():>16}  {(s<5).sum():>14}  {(s>17).sum():>14}  {s[in_r].mean():>21.2f}")

    # ------------------------------------------------------------------
    # Compare against BLACK_HOLES + DARK_MATTER on the same days
    hdr("7) PR vs BH vs DM — side-by-side day-of-day snapshot")
    print("(simple comparison on a few key metrics)")
    bh_df = pd.read_csv(CSV.parent / "orderbook_BLACK_HOLES.csv", sep=";")
    dm_df = pd.read_csv(CSV.parent / "orderbook_DARK_MATTER.csv", sep=";")
    for d in (bh_df, dm_df):
        d["spread"] = pd.to_numeric(d["ask_price_1"], errors="coerce") - pd.to_numeric(d["bid_price_1"], errors="coerce")
        d["dmid"] = pd.to_numeric(d["mid_price"], errors="coerce").diff()
        d["abs_dmid"] = d["dmid"].abs()
    print(f"{'day':>4}  {'product':<6}  {'spread_mean':>11}  {'spread_max':>10}  {'mean|Δmid|':>11}  {'tot_trip':>9}  {'>17 tk %':>8}")
    for day in [2, 3, 4]:
        for label, d in [("BH", bh_df), ("DM", dm_df), ("PR", df)]:
            g = d[d["day"] == day]
            s = g["spread"].dropna()
            dm_ = g["abs_dmid"].dropna() if "abs_dmid" in g.columns else g["mid_price"].diff().abs().dropna()
            pct_wide = (s > 17).mean() * 100
            print(f"  {day:>3}  {label:<6}  {s.mean():>11.2f}  {s.max():>10.0f}  {dm_.mean():>11.2f}  {dm_.sum():>9.0f}  {pct_wide:>7.1f}%")


if __name__ == "__main__":
    main()
