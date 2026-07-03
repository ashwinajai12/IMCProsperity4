"""Verify the Discord claims about the option pricing model:
  1. σ ≈ 0.01216 per √day
  2. Expiry day ≈ 8.495 (TTE at round start)
  3. Total variance decays linearly over time
  4. Strike-specific residuals (5400: -2.28 cheap, 5300: +1.05 rich, etc.)
  5. Stability of residuals across time

Method:
  - Solve for IV per (strike, day, sample of timestamps) with several TTE assumptions
  - Compare market_mid - BS(σ√τ) at the claimed params
  - Report median residual per strike
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")
TRADE_STRIKES = [5000, 5100, 5200, 5300, 5400, 5500]
SQRT2 = math.sqrt(2.0)
SQRT2PI = math.sqrt(2.0 * math.pi)


def N(x): return 0.5 * (1.0 + math.erf(x / SQRT2))
def n(x): return math.exp(-0.5 * x * x) / SQRT2PI


def bs_call(S, K, w):
    """Black-Scholes call with total vol w = σ√τ (instead of separate σ and τ)."""
    if w <= 1e-9:
        return max(S - K, 0)
    d1 = (math.log(S / K) + 0.5 * w * w) / w
    d2 = d1 - w
    return S * N(d1) - K * N(d2)


def implied_total_vol(C, S, K):
    """Solve for w = σ√τ from market call price."""
    intrinsic = max(S - K, 0.0)
    if C <= intrinsic + 0.05:
        return None
    w = 0.05  # initial guess
    for _ in range(80):
        price = bs_call(S, K, w)
        # vega_w = ∂price/∂w = S * n(d1)
        if w <= 0: w = 1e-6
        d1 = (math.log(S / K) + 0.5 * w * w) / w
        vega = S * n(d1)
        diff = price - C
        if abs(diff) < 1e-6:
            return w if 1e-4 < w < 5.0 else None
        if vega < 1e-12: break
        w -= diff / vega
        if w <= 0: w = 1e-6
    return w if 1e-4 < w < 5.0 else None


def load_day(day: int):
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
    return dict(by_ts)


def main():
    # Load all 3 days
    days_data = {d: load_day(d) for d in (0, 1, 2)}

    # ─── 1. Implied total vol w(t) per (strike, day) ─────────────────────────
    # Sample every 1000 ticks per day. Compute w for each strike.
    print("=" * 90)
    print("1. Implied total vol w = σ√τ across strikes and time")
    print("=" * 90)

    # Map of (day, ts) -> {strike: w}
    w_by_strike = defaultdict(list)  # strike -> list of (day, ts, w, S, mid)
    for day in (0, 1, 2):
        d = days_data[day]
        for ts in sorted(d.keys())[::1000]:  # sample every 1000 ticks
            row = d[ts]
            if "VELVETFRUIT_EXTRACT" not in row: continue
            S = row["VELVETFRUIT_EXTRACT"]
            for K in TRADE_STRIKES:
                sym = f"VEV_{K}"
                if sym not in row: continue
                C = row[sym]
                w = implied_total_vol(C, S, K)
                if w is not None:
                    w_by_strike[K].append((day, ts, w, S, C))

    # Print per-strike summary
    print(f"  {'K':>6}  {'N':>5}  {'w_med':>8}  {'w_min':>8}  {'w_max':>8}  {'σ_eq if τ=2':>11}")
    for K in TRADE_STRIKES:
        ws = [r[2] for r in w_by_strike[K]]
        if not ws:
            print(f"  {K:>6}  no IVs solved")
            continue
        med = sorted(ws)[len(ws) // 2]
        # If TTE is ~2 days at end of day 2 (close), σ_eq = w/√τ
        # Or if TTE is ~6.5 days at end of day 2 (per Discord), σ_eq = w/√6.5
        sigma_eq_tau2 = med / math.sqrt(2.0)
        print(f"  {K:>6}  {len(ws):>5}  {med:>8.5f}  {min(ws):>8.5f}  {max(ws):>8.5f}  {sigma_eq_tau2:>11.5f}")

    # ─── 2. Time decay of total variance ─────────────────────────────────────
    print("\n" + "=" * 90)
    print("2. Time decay of total variance w² over (day, ts)")
    print("=" * 90)
    print(f"  Discord claim: w² decays linearly. Test with σ=0.01216, expiry=8.495 (relative day index)")
    print(f"  At day 0 ts=0: τ=8.495, w_pred = 0.01216*sqrt(8.495) = {0.01216*math.sqrt(8.495):.5f}")
    print(f"  At day 2 ts=999900: τ=8.495-2.9999, w_pred = 0.01216*sqrt(5.495) = {0.01216*math.sqrt(5.495):.5f}")
    print(f"  At day 2 ts=999900: τ=2-0.9999=1.0001 (currentcode), w_pred at σ=.01216 = {0.01216*math.sqrt(1.0001):.5f}")

    print(f"\n  Empirical w over time (ATM strikes 5200-5300, mean across both):")
    for day in (0, 1, 2):
        # Get all (ts, w) at ATM
        atm = [(r[1], r[2]) for K in (5200, 5300) for r in w_by_strike[K] if r[0] == day]
        atm.sort()
        if not atm: continue
        ts_arr = [t for t, _ in atm]
        w_arr  = [w for _, w in atm]
        n_pts = len(ts_arr)
        first_w = w_arr[0]; mid_w = w_arr[n_pts // 2]; last_w = w_arr[-1]
        # If σ √τ then σ²τ should decay linearly. Slope of w² vs t.
        # x = day + ts/1e6, y = w².
        x = np.array([day + t / 1e6 for t in ts_arr])
        y = np.array([w*w for w in w_arr])
        # Linear regression
        b, a = np.polyfit(x, y, 1)
        print(f"  Day {day}: N={n_pts}  first_w={first_w:.5f} mid_w={mid_w:.5f} last_w={last_w:.5f}  "
              f"slope(w²)/d_day = {b:.6f}, intercept = {a:.5f}")

    # If model is σ√τ with τ = expiry - t, then w² = σ²(expiry - t).
    # Slope = -σ² → σ = sqrt(-slope). Intercept = σ²·expiry → expiry = -intercept/slope.
    # Pool all 3 days
    all_x = []
    all_y = []
    for K in (5200, 5300):
        for day, ts, w, S, C in w_by_strike[K]:
            all_x.append(day + ts / 1e6)
            all_y.append(w * w)
    if all_x:
        b, a = np.polyfit(np.array(all_x), np.array(all_y), 1)
        sigma_pooled = math.sqrt(max(-b, 0))
        expiry_pooled = -a / b if b < 0 else float("nan")
        print(f"\n  POOLED fit (5200+5300, all 3 days): w² = {a:.5f} + {b:.6f}*t")
        print(f"  Inferred σ per √day = {sigma_pooled:.5f}  (Discord: 0.01216)")
        print(f"  Inferred expiry day = {expiry_pooled:.3f}  (Discord: 8.495)")

    # ─── 3. Strike residuals: market_mid - BS_fair at Discord's params ───────
    print("\n" + "=" * 90)
    print("3. Strike residuals: market_mid - BS_fair (using σ=0.01216, expiry=8.495)")
    print("=" * 90)
    SIG = 0.01216
    EXP = 8.495
    print(f"  Discord claims:  5000:+0.10  5100:-0.40  5200:+0.35  5300:+1.05  5400:-2.28  5500:+0.80")
    print()
    print(f"  {'K':>6}  {'med_res':>9}  {'p10':>9}  {'p90':>9}  {'σ(res)':>9}  {'N':>5}")
    residuals_by_strike = {}
    for K in TRADE_STRIKES:
        residuals = []
        for (day, ts, w_emp, S, C) in w_by_strike[K]:
            t = day + ts / 1e6
            tau = max(EXP - t, 1e-9)
            w_model = SIG * math.sqrt(tau)
            fair = bs_call(S, K, w_model)
            residuals.append(C - fair)
        if not residuals:
            print(f"  {K:>6}  no data")
            continue
        residuals.sort()
        med = residuals[len(residuals) // 2]
        p10 = residuals[len(residuals) * 10 // 100]
        p90 = residuals[len(residuals) * 90 // 100]
        sd = float(np.std(residuals))
        print(f"  {K:>6}  {med:>+9.3f}  {p10:>+9.3f}  {p90:>+9.3f}  {sd:>9.3f}  {len(residuals):>5}")
        residuals_by_strike[K] = residuals

    # ─── 4. Stability: do residuals revert toward median, or drift? ─────────
    print("\n" + "=" * 90)
    print("4. Stability: ADF on residual time series per strike")
    print("=" * 90)
    print(f"  If |ADF t| > 3.43, residuals are stationary (mean-reverting). Otherwise random walk.")
    for K in TRADE_STRIKES:
        if K not in residuals_by_strike: continue
        # Re-extract in time order (not sorted)
        seq = []
        for (day, ts, w_emp, S, C) in sorted(w_by_strike[K], key=lambda r: (r[0], r[1])):
            t = day + ts / 1e6
            tau = max(EXP - t, 1e-9)
            w_model = SIG * math.sqrt(tau)
            fair = bs_call(S, K, w_model)
            seq.append(C - fair)
        s = np.array(seq)
        n_pts = len(s) - 1
        if n_pts < 30: continue
        x = s[:-1]
        dx = s[1:] - s[:-1]
        mx = x.mean(); mdx = dx.mean()
        sxx = ((x - mx) ** 2).sum()
        sxdx = ((x - mx) * (dx - mdx)).sum()
        beta = sxdx / sxx if sxx > 0 else 0
        alpha = mdx - beta * mx
        rss = ((dx - alpha - beta * x) ** 2).sum()
        sigma_e = math.sqrt(rss / (n_pts - 2)) if n_pts > 2 else 0
        se_beta = sigma_e / math.sqrt(sxx) if sxx > 0 else 0
        t_stat = beta / se_beta if se_beta > 0 else float("nan")
        hl = -math.log(2) / math.log(1 + beta) if -1 < beta < 0 else float("nan")
        print(f"  {K:>6}  ADF t = {t_stat:>+6.2f}  half_life = {hl:>6.0f}  σ(res) = {s.std():>5.2f}")


if __name__ == "__main__":
    main()
