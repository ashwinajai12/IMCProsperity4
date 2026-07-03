"""
Test the "strike walker" hypothesis for the V5200..V6500 gradient cluster.

Hypothesis: Clock D doesn't fire all strikes simultaneously. It walks the chain
sequentially with a time delay. The +0.34 → +1.00 correlation gradient is
because adjacent strikes are temporally close while distant strikes are not.

Tests:
  T1. Pairwise lead-lag: for each pair (Ki, Kj), compute the median signed
      time delta from a Ki trade to the nearest Kj trade. If Kj systematically
      LEADS or LAGS Ki, we have directional walker.

  T2. Cluster-event ordering: group trades within 1000 ts as one cluster.
      Within each cluster, list strike-fire order. Are 5200 trades
      systematically the FIRST to fire?

  T3. Inter-strike fire-distance distribution: histogram of (ts_Kj - ts_Ki)
      conditional on both fired in same cluster. Direction of mode reveals
      walker direction.

  T4. Pre-vs-post ask-price drift: for V5400 specifically, what's the inside
      ask price at lag {-100, 0, +100, +500, +1000} ts relative to a V5200
      trade? If ask drifts UP across the cluster, strike-walker is real and
      exploitable as front-run.
"""
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "eda_round4_genmodel"
OUT.mkdir(exist_ok=True)
DAYS = [1, 2, 3]
DAY_LEN = 1_000_000

trades = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/trades_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
prices = pd.concat([
    pd.read_csv(ROOT / f"ROUND_4/prices_round_4_day_{d}.csv", sep=";").assign(day=d)
    for d in DAYS
], ignore_index=True)
trades["t"] = trades["day"].sub(1).mul(DAY_LEN) + trades["timestamp"]
prices["t"] = prices["day"].sub(1).mul(DAY_LEN) + prices["timestamp"]

STRIKES = [5200, 5300, 5400, 5500, 6000, 6500]


# ── T1: pairwise lead-lag ────────────────────────────────────────────────
print("="*78)
print("T1: PAIRWISE LEAD-LAG (median signed Δt from Ki trade to nearest Kj trade)")
print("="*78)
print("Negative = Kj leads Ki (Kj fires before Ki on average)")
print("Positive = Kj lags Ki (Kj fires after Ki)\n")

ts_by_strike = {}
for K in STRIKES:
    ts_by_strike[K] = np.sort(trades[trades.symbol == f"VEV_{K}"]["t"].values)

# For each pair (Ki, Kj), nearest Kj to each Ki trade → signed Δt
print(f"{'Ki\\Kj':>7}" + "".join(f"{Kj:>10}" for Kj in STRIKES))
for Ki in STRIKES:
    row = f"{Ki:>7}"
    for Kj in STRIKES:
        if Ki == Kj: row += f"{'—':>10}"; continue
        ti = ts_by_strike[Ki]; tj = ts_by_strike[Kj]
        if len(tj) == 0:
            row += f"{'na':>10}"; continue
        # nearest Kj for each Ki
        deltas = []
        for t in ti:
            idx = np.searchsorted(tj, t)
            if idx == 0:                      d = tj[0] - t
            elif idx == len(tj):              d = tj[-1] - t
            else:
                d_after = tj[idx] - t; d_before = tj[idx-1] - t
                d = d_after if abs(d_after) < abs(d_before) else d_before
            deltas.append(d)
        med = int(np.median(deltas))
        row += f"{med:>10}"
    print(row)

print("\nInterpretation: each cell is median ts gap from Ki to nearest Kj.")
print("  Negative number in cell (Ki, Kj) = Kj typically fires earlier.")
print("  Numbers near 0 = co-firing.  Large = unrelated timing.\n")


# ── T2: cluster-event ordering ───────────────────────────────────────────
print("="*78)
print("T2: CLUSTER-EVENT ORDERING — within ±500 ts windows, what fires first?")
print("="*78)

# Build clusters: greedy grouping of all option-strike trades within 500 ts
all_t = []
for K in STRIKES:
    for t in ts_by_strike[K]:
        all_t.append((t, K))
all_t.sort()
CLUSTER_GAP = 500

clusters = []
cur = []
for t, K in all_t:
    if not cur or t - cur[-1][0] <= CLUSTER_GAP:
        cur.append((t, K))
    else:
        if len(cur) >= 2: clusters.append(cur)
        cur = [(t, K)]
if len(cur) >= 2: clusters.append(cur)

print(f"Identified {len(clusters)} multi-strike clusters (gap <= {CLUSTER_GAP} ts).")

# For each cluster, count: which strike fired FIRST?
first_strike_count = {K: 0 for K in STRIKES}
for cluster in clusters:
    first_K = cluster[0][1]
    first_strike_count[first_K] += 1

print(f"\nWho is the cluster *initiator* (first strike to fire)?")
for K, c in sorted(first_strike_count.items(), key=lambda x: -x[1]):
    pct = c / max(1, len(clusters)) * 100
    print(f"  K={K}: {c:>4} clusters initiated ({pct:5.1f}%)")

# Within multi-strike clusters, ordering frequencies
print("\nWho appears LAST in clusters?")
last_strike_count = {K: 0 for K in STRIKES}
for cluster in clusters:
    last_K = cluster[-1][1]
    last_strike_count[last_K] += 1
for K, c in sorted(last_strike_count.items(), key=lambda x: -x[1]):
    pct = c / max(1, len(clusters)) * 100
    print(f"  K={K}: {c:>4} clusters end on this ({pct:5.1f}%)")


# ── T3: inter-strike Δt distribution within a cluster ────────────────────
print("\n" + "="*78)
print("T3: WITHIN-CLUSTER Δt DISTRIBUTION (signed) — directional walker?")
print("="*78)

print("\nFor each ordered pair (Ki, Kj), median Δt = ts_Kj - ts_Ki within same cluster.")
print(f"{'Ki\\Kj':>7}" + "".join(f"{Kj:>10}" for Kj in STRIKES))
intra_gap = {(Ki, Kj): [] for Ki in STRIKES for Kj in STRIKES}
for cluster in clusters:
    # Take FIRST occurrence of each strike in the cluster
    seen = {}
    for t, K in cluster:
        if K not in seen: seen[K] = t
    for Ki, ti in seen.items():
        for Kj, tj in seen.items():
            if Ki == Kj: continue
            intra_gap[(Ki, Kj)].append(tj - ti)

for Ki in STRIKES:
    row = f"{Ki:>7}"
    for Kj in STRIKES:
        if Ki == Kj: row += f"{'—':>10}"; continue
        v = intra_gap[(Ki, Kj)]
        if not v: row += f"{'na':>10}"; continue
        med = int(np.median(v))
        row += f"{med:>10}"
    print(row)

print("\nIf walker is real and walks LOW→HIGH strikes, expect:")
print("  (5200, 5500) > 0 (5500 lags 5200), (5500, 5200) < 0\n")


# ── T4: pre/post-trigger ask-price drift on V5400 ────────────────────────
print("="*78)
print("T4: PRE/POST V5200-TRIGGER ASK PRICE on V5400 (front-run feasibility)")
print("="*78)

v5400 = prices[prices["product"] == "VEV_5400"][["day","timestamp","ask_price_1","bid_price_1","mid_price"]].copy()
v5400["t"] = v5400["day"].sub(1).mul(DAY_LEN) + v5400["timestamp"]
v5400 = v5400.sort_values("t").reset_index(drop=True)
ts_5200 = ts_by_strike[5200]
ts_5400 = ts_by_strike[5400]

LAGS = [-1000, -500, -100, 0, 100, 500, 1000, 2000]
def ask_at_offset(trigger_t, offset):
    target = trigger_t + offset
    idx = np.searchsorted(v5400["t"].values, target, side="right") - 1
    if idx < 0: return np.nan
    return v5400.iloc[idx]["ask_price_1"]

rows = []
for trig in ts_5200:
    r = {"trigger_t": trig}
    for lag in LAGS:
        r[f"ask_lag{lag}"] = ask_at_offset(trig, lag)
    rows.append(r)
df = pd.DataFrame(rows)

print(f"\nV5400 ask price across V5200-trigger times (n={len(df)} triggers):")
for lag in LAGS:
    series = df[f"ask_lag{lag}"].dropna()
    print(f"  lag={lag:+5} ts: mean ask = {series.mean():.3f}  std = {series.std():.3f}  n={len(series)}")

# Δ relative to lag=0
ref = df["ask_lag0"]
print(f"\nΔ vs lag=0 (does ask rise across the cluster window?):")
for lag in LAGS:
    if lag == 0: continue
    delta = (df[f"ask_lag{lag}"] - ref).dropna()
    if len(delta) == 0: continue
    t_stat = delta.mean() / (delta.std() / np.sqrt(len(delta))) if delta.std() > 0 else 0
    print(f"  lag={lag:+5} ts: mean Δask = {delta.mean():+.3f}  std={delta.std():.3f}  t-stat={t_stat:+.2f}  n={len(delta)}")


# ── Same test on V5500 ────────────────────────────────────────────────────
print("\n" + "="*78)
print("T4b: same test on V5500 (further along the chain)")
print("="*78)
v5500 = prices[prices["product"] == "VEV_5500"][["day","timestamp","ask_price_1","bid_price_1"]].copy()
v5500["t"] = v5500["day"].sub(1).mul(DAY_LEN) + v5500["timestamp"]
v5500 = v5500.sort_values("t").reset_index(drop=True)
def ask_v5500(trigger_t, offset):
    target = trigger_t + offset
    idx = np.searchsorted(v5500["t"].values, target, side="right") - 1
    if idx < 0: return np.nan
    return v5500.iloc[idx]["ask_price_1"]
rows = []
for trig in ts_5200:
    r = {"trigger_t": trig}
    for lag in LAGS:
        r[f"ask_lag{lag}"] = ask_v5500(trig, lag)
    rows.append(r)
df5 = pd.DataFrame(rows)
ref5 = df5["ask_lag0"]
print(f"\nV5500 Δ vs lag=0:")
for lag in LAGS:
    if lag == 0: continue
    delta = (df5[f"ask_lag{lag}"] - ref5).dropna()
    if len(delta) == 0: continue
    t_stat = delta.mean() / (delta.std() / np.sqrt(len(delta))) if delta.std() > 0 else 0
    print(f"  lag={lag:+5} ts: mean Δask = {delta.mean():+.3f}  t={t_stat:+.2f}  n={len(delta)}")
