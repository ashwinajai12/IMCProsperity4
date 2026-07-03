"""Monte Carlo stress test on PEBBLES products.

Critical: PEBBLES strategy depends on the basket constraint XS+S+M+L+XL ≈ 50,000.
The stress test injects per-product independent ±50-tick trends, which BREAKS the
basket peg. This tests how fragile the basket-arb is when the constraint wavers
(real overfit risk: if the simulator ever has noise in the peg, does our strategy
collapse?).

5 random seeds + 1 all-up + 1 all-down. Compares to baseline ($220,720).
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
    "PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL",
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
            if n < WINDOW: continue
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
                    if offset == 0: continue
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
    pebbles = {}
    for prod in ["XS", "S", "M", "L", "XL"]:
        vals = [int(x.replace(",", "")) for x in re.findall(rf"PEBBLES_{prod}: (-?[\d,]+)", out)]
        pebbles[prod] = sum(vals)
    return {"by_day": days, "final_total": final_total, "pebbles": pebbles}


def main():
    print(f"PEBBLES stress: 10 injections × 5 products × 3 days = 150 trends per run\n")

    print("=== BASELINE ===")
    base = run_v3(SRC_DATA.parent)
    pb_total = sum(base['pebbles'].values())
    print(f"  total = ${base['final_total']:+,}  (PEBBLES = ${pb_total:+,})")
    print(f"  By product: " + "  ".join(f"{k}=${v:+,}" for k, v in base['pebbles'].items()))
    print(f"  By day: " + "  ".join(f"5-{d}=${p:+,}" for d, p in base["by_day"].items()))

    print(f"\n=== RANDOM-DIRECTION (5 seeds) ===")
    print(f"{'seed':>5}  {'total':>10}  {'Δ vs base':>10}  {'PEBBLES':>9}  {'5-2':>8}  {'5-3':>8}  {'5-4':>8}")
    seeds = [42, 7, 101, 1337, 2024]
    rand_results = []
    for s in seeds:
        build_stressed_data(direction_mode="random", seed=s)
        r = run_v3(STRESS_PARENT)
        d = r["by_day"]
        delta = r["final_total"] - base["final_total"]
        pb = sum(r['pebbles'].values())
        rand_results.append({"total": r['final_total'], "pebbles": pb, "by_day": d, "products": r['pebbles']})
        print(f"  {s:>5}  ${r['final_total']:>+9,}  ${delta:>+9,}  ${pb:>+8,}  ${d.get(2,0):>+6,}  ${d.get(3,0):>+6,}  ${d.get(4,0):>+6,}")

    rand_totals = [r["total"] for r in rand_results]
    rand_pb = [r["pebbles"] for r in rand_results]
    rand_mean = sum(rand_totals) / len(rand_totals)
    rand_std = (sum((t - rand_mean) ** 2 for t in rand_totals) / len(rand_totals)) ** 0.5
    pb_mean = sum(rand_pb) / len(rand_pb)
    pb_std = (sum((m - pb_mean) ** 2 for m in rand_pb) / len(rand_pb)) ** 0.5
    print(f"\n  Random total : mean ${rand_mean:+,.0f}  σ=${rand_std:,.0f}  min=${min(rand_totals):+,}  max=${max(rand_totals):+,}")
    print(f"  Random PEBBLES: mean ${pb_mean:+,.0f}  σ=${pb_std:,.0f}  min=${min(rand_pb):+,}  max=${max(rand_pb):+,}")

    print("\n=== ALL-UP (every injection +50 ticks) ===")
    build_stressed_data(direction_mode="all_up", seed=42)
    up_r = run_v3(STRESS_PARENT)
    delta = up_r["final_total"] - base["final_total"]
    pb_up = sum(up_r['pebbles'].values())
    print(f"  total=${up_r['final_total']:+,}  Δ=${delta:+,}  (PEBBLES=${pb_up:+,})")
    for k, v in up_r['pebbles'].items():
        d_p = v - base['pebbles'][k]
        print(f"    PEBBLES_{k:<3}  ${v:+,}  (Δ ${d_p:+,})")

    print("\n=== ALL-DOWN (every injection −50 ticks) ===")
    build_stressed_data(direction_mode="all_down", seed=42)
    dn_r = run_v3(STRESS_PARENT)
    delta = dn_r["final_total"] - base["final_total"]
    pb_dn = sum(dn_r['pebbles'].values())
    print(f"  total=${dn_r['final_total']:+,}  Δ=${delta:+,}  (PEBBLES=${pb_dn:+,})")
    for k, v in dn_r['pebbles'].items():
        d_p = v - base['pebbles'][k]
        print(f"    PEBBLES_{k:<3}  ${v:+,}  (Δ ${d_p:+,})")

    print("\n" + "=" * 70)
    print("OVERFIT-RISK SUMMARY (PEBBLES basket-arb)")
    print("=" * 70)
    print(f"  Baseline total:       ${base['final_total']:+,}")
    print(f"  Baseline PEBBLES:     ${pb_total:+,}")
    print(f"  Random total mean ± σ: ${rand_mean:+,.0f} ± ${rand_std:,.0f}")
    print(f"  Random PEBBLES mean ± σ: ${pb_mean:+,.0f} ± ${pb_std:,.0f}")
    print(f"  All-UP total: ${up_r['final_total']:+,} (PEBBLES ${pb_up:+,})")
    print(f"  All-DOWN total: ${dn_r['final_total']:+,} (PEBBLES ${pb_dn:+,})")
    n_neg = sum(1 for t in rand_totals if t <= 0)
    n_neg += int(up_r["final_total"] <= 0) + int(dn_r["final_total"] <= 0)
    print(f"  Bankrupt scenarios: {n_neg} / 7")
    pb_neg = sum(1 for p in rand_pb if p < 0) + int(pb_up < 0) + int(pb_dn < 0)
    print(f"  PEBBLES-negative scenarios: {pb_neg} / 7")


if __name__ == "__main__":
    main()
