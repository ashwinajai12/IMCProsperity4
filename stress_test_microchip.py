"""Monte Carlo stress test on MICROCHIP products to assess overfit risk
from the SQUARE/RECTANGLE/TRIANGLE/CIRCLE per-product MS/TT tuning.

For each scenario, inject ±50 ticks linear over 100-tick (10s) windows into
the Microchip books. Random direction across 5 seeds + 1 all-up + 1 all-down.
Compares to the $109,462 baseline.

The 4 tuned Microchips have specific MS/TT values picked from a 24-cell sweep
on real Day 2/3/4 data. If those picks were overfit, a synthetic Day-N with
slightly different drift profile will surface it.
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

# Stress all 5 Microchip products (the tuned ones + OVAL + CIRCLE).
PRODUCTS_TO_STRESS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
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
                else:
                    direction = -1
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

    products = {}
    for prod in ["BLACK_HOLES", "DARK_MATTER", "PLANETARY_RINGS", "SOLAR_WINDS"]:
        vals = [int(x.replace(",", "")) for x in re.findall(rf"GALAXY_SOUNDS_{prod}: (-?[\d,]+)", out)]
        products[prod] = sum(vals)
    for prod in ["CIRCLE", "OVAL", "RECTANGLE", "SQUARE", "TRIANGLE"]:
        vals = [int(x.replace(",", "")) for x in re.findall(rf"MICROCHIP_{prod}: (-?[\d,]+)", out)]
        products[prod] = sum(vals)

    return {"by_day": days, "final_total": final_total, "products": products}


def main():
    print(f"Microchip stress: {N_INJECTIONS_PER_DAY} injections × 5 products × 3 days = 150 trends per run")
    print(f"Each: ±{TREND_TICKS} ticks linear over {WINDOW} ticks (10s)\n")

    print("=== BASELINE ===")
    base = run_v3(SRC_DATA.parent)
    print(f"  total = ${base['final_total']:+,}")
    micro_total = sum(base['products'][p] for p in ['CIRCLE', 'OVAL', 'RECTANGLE', 'SQUARE', 'TRIANGLE'])
    galaxy_total = sum(base['products'][p] for p in ['BLACK_HOLES', 'DARK_MATTER', 'PLANETARY_RINGS', 'SOLAR_WINDS'])
    print(f"  Galaxy   = ${galaxy_total:+,}")
    print(f"  Microchip = ${micro_total:+,}")
    print(f"  By day: " + "  ".join(f"5-{d}=${p:+,}" for d, p in base["by_day"].items()))

    print(f"\n=== RANDOM-DIRECTION (5 seeds) — overfit risk check ===")
    print(f"{'seed':>5}  {'total':>9}  {'Δ vs base':>10}  {'Galaxy':>9}  {'Microchip':>9}  {'5-2':>8}  {'5-3':>8}  {'5-4':>8}")
    seeds = [42, 7, 101, 1337, 2024]
    rand_results = []
    for s in seeds:
        build_stressed_data(direction_mode="random", seed=s)
        r = run_v3(STRESS_PARENT)
        d = r["by_day"]
        delta = r["final_total"] - base["final_total"]
        gx = sum(r['products'][p] for p in ['BLACK_HOLES', 'DARK_MATTER', 'PLANETARY_RINGS', 'SOLAR_WINDS'])
        mx = sum(r['products'][p] for p in ['CIRCLE', 'OVAL', 'RECTANGLE', 'SQUARE', 'TRIANGLE'])
        rand_results.append({"total": r['final_total'], "galaxy": gx, "micro": mx, "by_day": d, "products": r['products']})
        print(f"  {s:>5}  ${r['final_total']:>+8,}  ${delta:>+8,}  ${gx:>+7,}  ${mx:>+7,}  ${d.get(2,0):>+6,}  ${d.get(3,0):>+6,}  ${d.get(4,0):>+6,}")

    rand_totals = [r["total"] for r in rand_results]
    rand_micros = [r["micro"] for r in rand_results]
    rand_mean = sum(rand_totals) / len(rand_totals)
    rand_std = (sum((t - rand_mean) ** 2 for t in rand_totals) / len(rand_totals)) ** 0.5
    micro_mean = sum(rand_micros) / len(rand_micros)
    micro_std = (sum((m - micro_mean) ** 2 for m in rand_micros) / len(rand_micros)) ** 0.5

    print(f"\n  Random total  : mean ${rand_mean:+,.0f}  σ=${rand_std:,.0f}  min=${min(rand_totals):+,}  max=${max(rand_totals):+,}")
    print(f"  Random micro  : mean ${micro_mean:+,.0f}  σ=${micro_std:,.0f}  min=${min(rand_micros):+,}  max=${max(rand_micros):+,}")

    print("\n=== ALL-UP (every injection +50 ticks) ===")
    build_stressed_data(direction_mode="all_up", seed=42)
    up_r = run_v3(STRESS_PARENT)
    d = up_r["by_day"]
    delta = up_r["final_total"] - base["final_total"]
    print(f"  total=${up_r['final_total']:+,}  Δ=${delta:+,}")
    print(f"  by day: 5-2=${d.get(2,0):+,}  5-3=${d.get(3,0):+,}  5-4=${d.get(4,0):+,}")
    for p in ['CIRCLE', 'OVAL', 'RECTANGLE', 'SQUARE', 'TRIANGLE']:
        delta_p = up_r['products'][p] - base['products'][p]
        print(f"    {p:<10} ${up_r['products'][p]:+,}  (Δ ${delta_p:+,})")

    print("\n=== ALL-DOWN (every injection −50 ticks) ===")
    build_stressed_data(direction_mode="all_down", seed=42)
    dn_r = run_v3(STRESS_PARENT)
    d = dn_r["by_day"]
    delta = dn_r["final_total"] - base["final_total"]
    print(f"  total=${dn_r['final_total']:+,}  Δ=${delta:+,}")
    print(f"  by day: 5-2=${d.get(2,0):+,}  5-3=${d.get(3,0):+,}  5-4=${d.get(4,0):+,}")
    for p in ['CIRCLE', 'OVAL', 'RECTANGLE', 'SQUARE', 'TRIANGLE']:
        delta_p = dn_r['products'][p] - base['products'][p]
        print(f"    {p:<10} ${dn_r['products'][p]:+,}  (Δ ${delta_p:+,})")

    print("\n" + "=" * 70)
    print("OVERFIT-RISK SUMMARY")
    print("=" * 70)
    print(f"  Baseline:               ${base['final_total']:+,}")
    print(f"  Baseline Microchip:     ${micro_total:+,}")
    print(f"  Random total mean ± σ:  ${rand_mean:+,.0f} ± ${rand_std:,.0f}")
    print(f"  Random micro mean ± σ:  ${micro_mean:+,.0f} ± ${micro_std:,.0f}")
    print(f"  Random total min:       ${min(rand_totals):+,}")
    print(f"  All-UP total:           ${up_r['final_total']:+,}")
    print(f"  All-DOWN total:         ${dn_r['final_total']:+,}")

    n_neg = sum(1 for t in rand_totals if t <= 0)
    n_neg += int(up_r["final_total"] <= 0) + int(dn_r["final_total"] <= 0)
    print(f"\n  Bankrupt scenarios (total ≤ 0): {n_neg} / 7")
    if n_neg == 0:
        print("  ✓ Strategy survived all stress scenarios.")

    micro_loss = sum(1 for m in rand_micros if m < 0)
    micro_loss += int(sum(up_r['products'][p] for p in ['CIRCLE','OVAL','RECTANGLE','SQUARE','TRIANGLE']) < 0)
    micro_loss += int(sum(dn_r['products'][p] for p in ['CIRCLE','OVAL','RECTANGLE','SQUARE','TRIANGLE']) < 0)
    print(f"  Microchip-negative scenarios: {micro_loss} / 7")
    if micro_loss > 0:
        print(f"  ⚠ Microchip flips negative under stress — possible overfit on tuning.")


if __name__ == "__main__":
    main()
