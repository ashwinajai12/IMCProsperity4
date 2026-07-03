"""Test the slope-filtered momentum strategy on the FLAMES/WINDS raw-price spread.

Vanilla momentum strategy:
  - At Z >= +thr  -> go long  -> win if spread[t+K] > spread[t]
  - At Z <= -thr  -> go short -> win if spread[t+K] < spread[t]

Slope-filtered momentum strategy:
  - long signal only fires if slope(rolling_mean) > 0  (trend up)
  - short signal only fires if slope(rolling_mean) < 0  (trend down)

We compute:
  - n_signals : count of fires
  - win_ratio : fraction of fires whose next K-tick move is in trade direction
  - avg_pnl   : mean (signed) K-tick move per fire (proxy for per-trade PnL, in spread units)
  - total_pnl : sum (signed) K-tick move (proxy for total PnL ignoring costs)

Signal in vanilla mom:
  pnl_long  = + (spread[t+K] - spread[t])
  pnl_short = - (spread[t+K] - spread[t])

Filtered: same but only when slope sign matches Z sign.
Also tests reversion (opposite of momentum) for comparison.
"""
import csv
from pathlib import Path
import numpy as np

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
DAYS = [2, 3, 4]
BETA = 0.258


def load_pair(day):
    keep = {"GALAXY_SOUNDS_SOLAR_FLAMES", "GALAXY_SOUNDS_SOLAR_WINDS"}
    by_prod = {p: {} for p in keep}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] in keep and row["mid_price"]:
                by_prod[row["product"]][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set(by_prod["GALAXY_SOUNDS_SOLAR_FLAMES"]) & set(by_prod["GALAXY_SOUNDS_SOLAR_WINDS"]))
    F = np.array([by_prod["GALAXY_SOUNDS_SOLAR_FLAMES"][t] for t in common])
    W = np.array([by_prod["GALAXY_SOUNDS_SOLAR_WINDS"][t] for t in common])
    return common, F, W


def rolling_z(arr, W):
    a = np.asarray(arr, dtype=float)
    z = np.full_like(a, np.nan)
    cumsum = 0.0; cumsq = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cumsum += v; cumsq += v * v
            if len(buf) > W:
                old = buf.pop(0); cumsum -= old; cumsq -= old * old
            n = len(buf)
            if n >= 5:
                mu = cumsum / n
                var = max(cumsq / n - mu * mu, 0)
                sd = np.sqrt(var)
                if sd > 1e-12: z[i] = (v - mu) / sd
    return z


def rolling_mean(arr, W):
    a = np.asarray(arr, dtype=float)
    out = np.full_like(a, np.nan)
    cumsum = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cumsum += v
            if len(buf) > W:
                cumsum -= buf.pop(0)
            if len(buf) >= 5:
                out[i] = cumsum / len(buf)
    return out


def slope_of(arr, lookback):
    """slope at i = (arr[i] - arr[i - lookback]) / lookback. NaN until both ends valid."""
    a = np.asarray(arr, dtype=float)
    s = np.full_like(a, np.nan)
    for i in range(lookback, len(a)):
        if np.isfinite(a[i]) and np.isfinite(a[i - lookback]):
            s[i] = (a[i] - a[i - lookback]) / lookback
    return s


def evaluate(spread, z, slope, thr, K, mode="momentum", filter_slope=False):
    """
    mode='momentum': long when Z>=+thr, short when Z<=-thr.
    mode='reversion': long when Z<=-thr, short when Z>=+thr.
    filter_slope=True means only fire when slope sign matches the trade direction.
    Returns dict with stats.
    """
    n = len(spread)
    pnls = []
    for i in range(n - K):
        if not np.isfinite(z[i]): continue
        s_i = spread[i]; s_next = spread[i + K]
        if not np.isfinite(s_i) or not np.isfinite(s_next): continue
        sl = slope[i]
        if filter_slope and not np.isfinite(sl): continue

        if mode == "momentum":
            if z[i] >= thr:
                if filter_slope and sl <= 0: continue
                pnls.append(s_next - s_i)              # long PnL
            elif z[i] <= -thr:
                if filter_slope and sl >= 0: continue
                pnls.append(-(s_next - s_i))           # short PnL
        else:  # reversion
            if z[i] <= -thr:
                if filter_slope and sl <= 0: continue  # long-revert needs uptrend? optional
                pnls.append(s_next - s_i)              # long
            elif z[i] >= thr:
                if filter_slope and sl >= 0: continue  # short-revert needs downtrend?
                pnls.append(-(s_next - s_i))           # short

    pnls = np.array(pnls, dtype=float)
    if len(pnls) == 0:
        return {"n": 0, "win_ratio": np.nan, "avg_pnl": np.nan, "total_pnl": np.nan}
    return {
        "n": len(pnls),
        "win_ratio": float((pnls > 0).mean()),
        "avg_pnl": float(pnls.mean()),
        "total_pnl": float(pnls.sum()),
    }


def hdr(s): print(f"\n{'='*92}\n{s}\n{'='*92}")


def main():
    daily = {d: load_pair(d) for d in DAYS}
    F = np.concatenate([daily[d][1] for d in DAYS])
    W = np.concatenate([daily[d][2] for d in DAYS])
    spread = F - BETA * W
    print(f"n={len(spread)}, beta={BETA}, spread mean={spread.mean():.2f} std={spread.std():.2f}")

    # Choose Z window for the signal and slope window for the trend filter
    W_Z = 100
    z = rolling_z(spread, W=W_Z)
    mu = rolling_mean(spread, W=W_Z)

    hdr(f"VANILLA momentum (no slope filter), Z window={W_Z}")
    print(f"{'thr':>4}  {'K':>4}  {'n':>6}  {'win_ratio':>10}  {'avg_pnl':>10}  {'total_pnl':>12}")
    for thr in [1.5, 2.0, 2.5, 3.0]:
        for K in [1, 5, 10, 50, 100]:
            r = evaluate(spread, z, slope=np.zeros_like(spread), thr=thr, K=K, mode="momentum", filter_slope=False)
            print(f"  {thr:>4.1f}  {K:>4}  {r['n']:>6}  {r['win_ratio']:>10.3f}  {r['avg_pnl']:>10.4f}  {r['total_pnl']:>12.2f}")

    hdr(f"SLOPE-FILTERED momentum: only fire when slope(rolling_mean) sign matches trade direction")
    print(f"slope_window in {{50,100,200,500}}, Z window={W_Z}, thr=2.0\n")
    print(f"{'slope_lb':>9}  {'K':>4}  {'n':>6}  {'win_ratio':>10}  {'avg_pnl':>10}  {'total_pnl':>12}  {'kept_frac':>9}")
    for slb in [50, 100, 200, 500]:
        slope = slope_of(mu, slb)
        for K in [1, 5, 10, 50, 100]:
            r_unf = evaluate(spread, z, slope, thr=2.0, K=K, mode="momentum", filter_slope=False)
            r = evaluate(spread, z, slope, thr=2.0, K=K, mode="momentum", filter_slope=True)
            kept = r["n"] / r_unf["n"] if r_unf["n"] else np.nan
            print(f"  {slb:>9}  {K:>4}  {r['n']:>6}  {r['win_ratio']:>10.3f}  {r['avg_pnl']:>10.4f}  {r['total_pnl']:>12.2f}  {kept:>9.2f}")

    hdr("Threshold sweep with slope_lb=200, K=10 (a typical 'trend follow on cointegration' setting)")
    slope = slope_of(mu, 200)
    print(f"{'thr':>4}  {'mode':<10}  {'filter':>7}  {'n':>6}  {'win_ratio':>10}  {'avg_pnl':>10}  {'total_pnl':>12}")
    for thr in [1.0, 1.5, 2.0, 2.5, 3.0]:
        for mode in ["momentum", "reversion"]:
            for f in [False, True]:
                r = evaluate(spread, z, slope, thr=thr, K=10, mode=mode, filter_slope=f)
                tag = "yes" if f else "no"
                print(f"  {thr:>4.1f}  {mode:<10}  {tag:>7}  {r['n']:>6}  {r['win_ratio']:>10.3f}  {r['avg_pnl']:>10.4f}  {r['total_pnl']:>12.2f}")

    hdr("Per-day breakdown: slope-filtered momentum, slope_lb=200, thr=2, K=10 (out-of-sample stability)")
    print(f"{'day':>4}  {'n':>6}  {'win_ratio':>10}  {'avg_pnl':>10}  {'total_pnl':>12}")
    for d in DAYS:
        ts, Fd, Wd = daily[d]
        sd = Fd - BETA * Wd
        zd = rolling_z(sd, W=W_Z)
        mud = rolling_mean(sd, W=W_Z)
        sld = slope_of(mud, 200)
        r = evaluate(sd, zd, sld, thr=2.0, K=10, mode="momentum", filter_slope=True)
        print(f"  {d:>4}  {r['n']:>6}  {r['win_ratio']:>10.3f}  {r['avg_pnl']:>10.4f}  {r['total_pnl']:>12.2f}")

    hdr("Sanity check: compare both directions on filtered set")
    slope = slope_of(mu, 200)
    print("Trend-aligned MOMENTUM (Z+ & slope+ -> long; Z- & slope- -> short):")
    r = evaluate(spread, z, slope, thr=2.0, K=10, mode="momentum", filter_slope=True)
    print(f"  n={r['n']}  win_ratio={r['win_ratio']:.3f}  avg_pnl={r['avg_pnl']:.4f}  total={r['total_pnl']:.2f}")
    print("Counter-trend REVERSION (Z+ & slope- -> short; Z- & slope+ -> long), the OPPOSITE filter:")
    # Counter-trend rev: long when Z<=-thr and slope > 0; short when Z>=thr and slope < 0
    pnls = []
    for i in range(len(spread) - 10):
        if not np.isfinite(z[i]) or not np.isfinite(slope[i]): continue
        s_i = spread[i]; s_n = spread[i + 10]
        if not np.isfinite(s_i) or not np.isfinite(s_n): continue
        if z[i] <= -2.0 and slope[i] > 0:
            pnls.append(s_n - s_i)
        elif z[i] >= 2.0 and slope[i] < 0:
            pnls.append(-(s_n - s_i))
    pnls = np.array(pnls)
    if len(pnls):
        print(f"  n={len(pnls)}  win_ratio={(pnls > 0).mean():.3f}  avg_pnl={pnls.mean():.4f}  total={pnls.sum():.2f}")
    else:
        print("  no fires")


if __name__ == "__main__":
    main()
