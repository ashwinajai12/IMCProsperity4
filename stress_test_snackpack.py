"""Monte Carlo overfit-risk stress test on SNACKPACK products.

Each SNACKPACK leg now uses standard-hybrid MM (microprice anchor, dynamic
half-spread). Only RASPBERRY has CLIP=5/PIN=5; the other 4 are bare hybrid.
Per-leg lifts vs static-spread were +$472 / +$5,413 / +$4,653 / +$7,281 / +$2,200.
We need to confirm those wins survive on synthetic Day-N paths with random
directional drift, not just the actual day 2/3/4 paths we tuned on.

Random-direction only (per user request — assume up/down already vetted).
For each scenario, inject ±TREND_TICKS linear over WINDOW-tick (10s) windows
into the SNACKPACK books. 5 seeds.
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
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_VANILLA",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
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
    for prod in ["CHOCOLATE", "VANILLA", "PISTACHIO", "RASPBERRY", "STRAWBERRY"]:
        vals = [int(x.replace(",", "")) for x in re.findall(rf"SNACKPACK_{prod}: (-?[\d,]+)", out)]
        products[prod] = sum(vals)

    return {"by_day": days, "final_total": final_total, "products": products}


def main():
    print(f"SNACKPACK stress: {N_INJECTIONS_PER_DAY} injections × 5 products × 3 days = 150 trends per run")
    print(f"Each: ±{TREND_TICKS} ticks linear over {WINDOW} ticks (10s)\n")

    print("=== BASELINE ===")
    base = run_v3(SRC_DATA.parent)
    snk_total = sum(base['products'].values())
    print(f"  total      = ${base['final_total']:+,}")
    print(f"  SNACKPACK  = ${snk_total:+,}")
    for p in ["CHOCOLATE", "VANILLA", "PISTACHIO", "RASPBERRY", "STRAWBERRY"]:
        print(f"    {p:<10} ${base['products'][p]:+,}")
    print(f"  By day: " + "  ".join(f"5-{d}=${p:+,}" for d, p in base["by_day"].items()))

    print(f"\n=== RANDOM-DIRECTION (5 seeds) — overfit risk check ===")
    print(f"{'seed':>5}  {'total':>9}  {'Δ vs base':>10}  {'SNACK':>9}  {'ΔSNACK':>9}  {'5-2':>8}  {'5-3':>8}  {'5-4':>8}")
    seeds = [42, 7, 101, 1337, 2024]
    rand_results = []
    for s in seeds:
        build_stressed_data(direction_mode="random", seed=s)
        r = run_v3(STRESS_PARENT)
        d = r["by_day"]
        delta = r["final_total"] - base["final_total"]
        snk = sum(r['products'].values())
        delta_snk = snk - snk_total
        rand_results.append({"total": r['final_total'], "snk": snk, "by_day": d, "products": r['products']})
        print(f"  {s:>5}  ${r['final_total']:>+8,}  ${delta:>+8,}  ${snk:>+7,}  ${delta_snk:>+7,}  ${d.get(2,0):>+6,}  ${d.get(3,0):>+6,}  ${d.get(4,0):>+6,}")

    rand_totals = [r["total"] for r in rand_results]
    rand_snk = [r["snk"] for r in rand_results]
    rand_mean = sum(rand_totals) / len(rand_totals)
    rand_std = (sum((t - rand_mean) ** 2 for t in rand_totals) / len(rand_totals)) ** 0.5
    snk_mean = sum(rand_snk) / len(rand_snk)
    snk_std = (sum((s - snk_mean) ** 2 for s in rand_snk) / len(rand_snk)) ** 0.5

    print(f"\n  Random total  : mean ${rand_mean:+,.0f}  σ=${rand_std:,.0f}  min=${min(rand_totals):+,}  max=${max(rand_totals):+,}")
    print(f"  Random SNACK  : mean ${snk_mean:+,.0f}  σ=${snk_std:,.0f}  min=${min(rand_snk):+,}  max=${max(rand_snk):+,}")

    # Per-product across seeds
    print(f"\n  Per-product across {len(seeds)} seeds (mean ± σ):")
    for p in ["CHOCOLATE", "VANILLA", "PISTACHIO", "RASPBERRY", "STRAWBERRY"]:
        vals = [r['products'][p] for r in rand_results]
        m = sum(vals) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        b = base['products'][p]
        print(f"    {p:<10} mean ${m:+8,.0f} ± ${sd:5,.0f}   baseline ${b:+,}   Δ ${m - b:+,.0f}   min=${min(vals):+,}")

    print("\n" + "=" * 70)
    print("OVERFIT-RISK SUMMARY")
    print("=" * 70)
    print(f"  Baseline total:       ${base['final_total']:+,}")
    print(f"  Baseline SNACKPACK:   ${snk_total:+,}")
    print(f"  Random total mean ± σ: ${rand_mean:+,.0f} ± ${rand_std:,.0f}")
    print(f"  Random SNACK mean ± σ: ${snk_mean:+,.0f} ± ${snk_std:,.0f}")
    print(f"  Random total min:      ${min(rand_totals):+,}")
    print(f"  Random SNACK min:      ${min(rand_snk):+,}")

    n_neg = sum(1 for t in rand_totals if t <= 0)
    print(f"\n  Bankrupt scenarios (total ≤ 0): {n_neg} / 5")
    snk_loss = sum(1 for s in rand_snk if s < 0)
    print(f"  SNACKPACK-negative scenarios:   {snk_loss} / 5")
    if snk_loss == 0 and n_neg == 0:
        print("  ✓ Strategy survived all random stress scenarios.")
    if snk_mean >= snk_total * 0.7:
        print("  ✓ SNACKPACK retains ≥70% of baseline edge under stress (low overfit risk).")
    else:
        print(f"  ⚠ SNACKPACK retains only {snk_mean/snk_total*100:.0f}% of baseline edge.")


if __name__ == "__main__":
    main()
