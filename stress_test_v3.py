"""Stress-test v3 with synthetic ±50-tick / 100-tick (10s) trend injections.

Three modes:
  1. RANDOM      — ±50 ticks per injection (5 seeds, mean & σ across seeds)
  2. ALL UP      — every injection is +50 ticks (worst case for short bias)
  3. ALL DOWN    — every injection is −50 ticks (worst case for long-bias MM)

Stresses BLACK_HOLES, DARK_MATTER, and PLANETARY_RINGS (the three live products).
"""
import shutil
import subprocess
import os
import re
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_DATA = ROOT / "imc-prosperity-4/data/round5"
STRESS_PARENT = ROOT / "imc-prosperity-4/data_stress"
STRESS_DATA = STRESS_PARENT / "round5"
STRESS_DATA.mkdir(parents=True, exist_ok=True)

PRODUCTS_TO_STRESS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
]
TREND_TICKS = 50
WINDOW = 100
N_INJECTIONS_PER_DAY = 10

PRICE_COLS = [
    "bid_price_1", "bid_price_2", "bid_price_3",
    "ask_price_1", "ask_price_2", "ask_price_3",
    "mid_price",
]

INT_COLS = [
    "bid_price_1", "bid_volume_1", "bid_price_2", "bid_volume_2",
    "bid_price_3", "bid_volume_3", "ask_price_1", "ask_volume_1",
    "ask_price_2", "ask_volume_2", "ask_price_3", "ask_volume_3",
]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"


def build_stressed_data(direction_mode="random", seed=42):
    """direction_mode: 'random', 'all_up', 'all_down'."""
    rng = np.random.default_rng(seed)

    for day in [2, 3, 4]:
        df = pd.read_csv(SRC_DATA / f"prices_round_5_day_{day}.csv", sep=";")

        for prod in PRODUCTS_TO_STRESS:
            prod_rows = df[df["product"] == prod].sort_values("timestamp").index.tolist()
            n = len(prod_rows)
            if n < WINDOW:
                continue
            candidates = list(range(n - WINDOW))
            injections = rng.choice(candidates, N_INJECTIONS_PER_DAY, replace=False)

            for start_pos in sorted(injections):
                if direction_mode == "random":
                    direction = int(rng.choice([-1, +1]))
                elif direction_mode == "all_up":
                    direction = +1
                elif direction_mode == "all_down":
                    direction = -1
                else:
                    raise ValueError(direction_mode)

                for k in range(WINDOW):
                    offset = round(direction * TREND_TICKS * (k + 1) / WINDOW)
                    if offset == 0:
                        continue
                    gi = prod_rows[start_pos + k]
                    for col in PRICE_COLS:
                        v = df.at[gi, col]
                        if pd.notna(v):
                            df.at[gi, col] = v + offset

        for col in INT_COLS:
            if col in df.columns:
                df[col] = df[col].astype("Int64")
        df.to_csv(STRESS_DATA / f"prices_round_5_day_{day}.csv", sep=";", index=False)

        trades_src = SRC_DATA / f"trades_round_5_day_{day}.csv"
        if trades_src.exists():
            shutil.copy(trades_src, STRESS_DATA / trades_src.name)


def run_v3(data_dir):
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run(
        [BACKTESTER, "galaxy_trader_v3.py", "5", "--data", str(data_dir), "--no-out"],
        capture_output=True, text=True, cwd=ROOT, env=env,
    )
    out = res.stdout + res.stderr
    days = {}
    for m in re.finditer(r"Round 5 day (\d+): (-?[\d,]+)", out):
        days[int(m.group(1))] = int(m.group(2).replace(",", ""))
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    final_total = int(totals[-1].replace(",", "")) if totals else None
    bh = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)]
    dm = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)]
    pr = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_PLANETARY_RINGS: (-?[\d,]+)", out)]
    return {
        "by_day": days, "final_total": final_total,
        "bh_total": sum(bh), "dm_total": sum(dm), "pr_total": sum(pr),
    }


def main():
    print(f"Stress: {N_INJECTIONS_PER_DAY} injections × {len(PRODUCTS_TO_STRESS)} products × 3 days = 90 trends per run")
    print(f"Each: ±{TREND_TICKS} ticks linear over {WINDOW} ticks (10s)\n")

    print("=== BASELINE ===")
    base = run_v3(SRC_DATA.parent)
    print(f"  total = ${base['final_total']:+,}  (BH=${base['bh_total']:+,}  DM=${base['dm_total']:+,}  PR=${base['pr_total']:+,})")

    # ----------- RANDOM (5 seeds) -----------
    print("\n=== RANDOM-DIRECTION (5 seeds) ===")
    print(f"{'seed':>5}  {'total':>10}  {'Δ vs base':>10}  {'BH':>9}  {'DM':>8}  {'PR':>9}  {'5-2':>8}  {'5-3':>8}  {'5-4':>8}")
    seeds = [42, 7, 101, 1337, 2024]
    rand_results = []
    for s in seeds:
        build_stressed_data(direction_mode="random", seed=s)
        r = run_v3(STRESS_PARENT)
        d = r["by_day"]
        delta = r["final_total"] - base["final_total"]
        rand_results.append(r)
        print(f"  {s:>5}  ${r['final_total']:>+8,}  ${delta:>+8,}  ${r['bh_total']:>+7,}  ${r['dm_total']:>+6,}  ${r['pr_total']:>+7,}  ${d.get(2,0):>+6,}  ${d.get(3,0):>+6,}  ${d.get(4,0):>+6,}")

    rand_totals = [r["final_total"] for r in rand_results]
    rand_mean = sum(rand_totals) / len(rand_totals)
    rand_std = (sum((t - rand_mean) ** 2 for t in rand_totals) / len(rand_totals)) ** 0.5
    print(f"\n  Random mean: ${rand_mean:+,.0f}  σ=${rand_std:,.0f}  min=${min(rand_totals):+,}  max=${max(rand_totals):+,}")

    # ----------- ALL UP -----------
    print("\n=== ALL-UP (every injection +50 ticks) ===")
    build_stressed_data(direction_mode="all_up", seed=42)
    up_r = run_v3(STRESS_PARENT)
    d = up_r["by_day"]
    delta = up_r["final_total"] - base["final_total"]
    print(f"  total=${up_r['final_total']:+,}  Δ=${delta:+,}  (BH=${up_r['bh_total']:+,}  DM=${up_r['dm_total']:+,}  PR=${up_r['pr_total']:+,})")
    print(f"  by day: 5-2=${d.get(2,0):+,}  5-3=${d.get(3,0):+,}  5-4=${d.get(4,0):+,}")

    # ----------- ALL DOWN -----------
    print("\n=== ALL-DOWN (every injection −50 ticks) ===")
    build_stressed_data(direction_mode="all_down", seed=42)
    dn_r = run_v3(STRESS_PARENT)
    d = dn_r["by_day"]
    delta = dn_r["final_total"] - base["final_total"]
    print(f"  total=${dn_r['final_total']:+,}  Δ=${delta:+,}  (BH=${dn_r['bh_total']:+,}  DM=${dn_r['dm_total']:+,}  PR=${dn_r['pr_total']:+,})")
    print(f"  by day: 5-2=${d.get(2,0):+,}  5-3=${d.get(3,0):+,}  5-4=${d.get(4,0):+,}")

    # ----------- SUMMARY -----------
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"  Baseline:               ${base['final_total']:+,}")
    print(f"  Random (mean ± σ):      ${rand_mean:+,.0f}  ±  ${rand_std:,.0f}")
    print(f"  Random (min):           ${min(rand_totals):+,}")
    print(f"  All-UP scenario:        ${up_r['final_total']:+,}")
    print(f"  All-DOWN scenario:      ${dn_r['final_total']:+,}")
    n_neg = sum(1 for t in rand_totals if t <= 0) + (1 if up_r["final_total"] <= 0 else 0) + (1 if dn_r["final_total"] <= 0 else 0)
    print(f"\n  Bankrupt scenarios (total ≤ 0): {n_neg} / 7")
    if n_neg == 0:
        print("  ✓ Strategy survived all stress scenarios.")
    else:
        print(f"  ✗ {n_neg} bankrupt scenarios.")


if __name__ == "__main__":
    main()
