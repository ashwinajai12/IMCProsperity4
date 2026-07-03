"""Monte Carlo overfit-risk stress test on ALL traded products in v3.

Same pattern we've run before: ±50-tick linear trend injected over
100-tick (10s) windows, 10 injections per product per day. 5 seeds,
random direction per injection.

The new architecture ($792K baseline) added regime guards, lead-lag take,
OBI toxicity filters, AR1 shifts, vol-pause. We need to confirm those
features hold up on synthetic Day-N paths with random drift, not just
the actual day 2/3/4 paths we tuned on.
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

# All products in v3's universe (matches ALL_PRODUCTS in galaxy_trader_v3.py)
PRODUCTS_TO_STRESS = [
    "GALAXY_SOUNDS_BLACK_HOLES", "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS", "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
    "MICROCHIP_CIRCLE", "MICROCHIP_OVAL", "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE", "MICROCHIP_TRIANGLE",
    "OXYGEN_SHAKE_CHOCOLATE", "OXYGEN_SHAKE_EVENING_BREATH",
    "OXYGEN_SHAKE_GARLIC", "OXYGEN_SHAKE_MINT",
    "OXYGEN_SHAKE_MORNING_BREATH",
    "PANEL_1X2", "PANEL_1X4", "PANEL_2X2", "PANEL_2X4", "PANEL_4X4",
    "PEBBLES_L", "PEBBLES_M", "PEBBLES_S", "PEBBLES_XL", "PEBBLES_XS",
    "ROBOT_DISHES", "ROBOT_IRONING", "ROBOT_LAUNDRY", "ROBOT_MOPPING",
    "ROBOT_VACUUMING",
    "SLEEP_POD_COTTON", "SLEEP_POD_LAMB_WOOL", "SLEEP_POD_NYLON",
    "SLEEP_POD_POLYESTER", "SLEEP_POD_SUEDE",
    "SNACKPACK_CHOCOLATE", "SNACKPACK_PISTACHIO", "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY", "SNACKPACK_VANILLA",
    "TRANSLATOR_ASTRO_BLACK", "TRANSLATOR_ECLIPSE_CHARCOAL",
    "TRANSLATOR_GRAPHITE_MIST", "TRANSLATOR_SPACE_GRAY",
    "TRANSLATOR_VOID_BLUE",
    "UV_VISOR_AMBER", "UV_VISOR_MAGENTA", "UV_VISOR_ORANGE",
    "UV_VISOR_RED", "UV_VISOR_YELLOW",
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

SECTORS = {
    "GALAXY":     [p for p in PRODUCTS_TO_STRESS if p.startswith("GALAXY_SOUNDS_")],
    "MICROCHIP":  [p for p in PRODUCTS_TO_STRESS if p.startswith("MICROCHIP_")],
    "OXYGEN":     [p for p in PRODUCTS_TO_STRESS if p.startswith("OXYGEN_SHAKE_")],
    "PANEL":      [p for p in PRODUCTS_TO_STRESS if p.startswith("PANEL_")],
    "PEBBLES":    [p for p in PRODUCTS_TO_STRESS if p.startswith("PEBBLES_")],
    "ROBOT":      [p for p in PRODUCTS_TO_STRESS if p.startswith("ROBOT_")],
    "SLEEP_POD":  [p for p in PRODUCTS_TO_STRESS if p.startswith("SLEEP_POD_")],
    "SNACKPACK":  [p for p in PRODUCTS_TO_STRESS if p.startswith("SNACKPACK_")],
    "TRANSLATOR": [p for p in PRODUCTS_TO_STRESS if p.startswith("TRANSLATOR_")],
    "UV_VISOR":   [p for p in PRODUCTS_TO_STRESS if p.startswith("UV_VISOR_")],
}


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
    for prod in PRODUCTS_TO_STRESS:
        vals = [int(x.replace(",", "")) for x in re.findall(rf"{re.escape(prod)}: (-?[\d,]+)", out)]
        products[prod] = sum(vals)
    return {"by_day": days, "final_total": final_total, "products": products}


def sector_pnl(products):
    return {s: sum(products.get(p, 0) for p in plist) for s, plist in SECTORS.items()}


def main():
    print(f"Universe stress: {N_INJECTIONS_PER_DAY} injections × {len(PRODUCTS_TO_STRESS)} products × 3 days "
          f"= {N_INJECTIONS_PER_DAY * len(PRODUCTS_TO_STRESS) * 3} trends per run")
    print(f"Each: ±{TREND_TICKS} ticks linear over {WINDOW} ticks (10s)\n")

    print("=== BASELINE ===")
    base = run_v3(SRC_DATA.parent)
    base_sec = sector_pnl(base["products"])
    print(f"  total = ${base['final_total']:+,}")
    for s, v in base_sec.items():
        print(f"    {s:<12} ${v:+,}")
    print(f"  By day: " + "  ".join(f"5-{d}=${p:+,}" for d, p in base["by_day"].items()))

    print(f"\n=== RANDOM-DIRECTION (5 seeds) — overfit risk check ===")
    print(f"  {'seed':>5}  {'total':>10}  {'Δ vs base':>10}  {'5-2':>9}  {'5-3':>9}  {'5-4':>9}")
    seeds = [42, 7, 101, 1337, 2024]
    rand_results = []
    for s in seeds:
        build_stressed_data(direction_mode="random", seed=s)
        r = run_v3(STRESS_PARENT)
        d = r["by_day"]
        delta = r["final_total"] - base["final_total"]
        rand_results.append({
            "seed": s, "total": r['final_total'],
            "by_day": d, "products": r['products'],
            "sectors": sector_pnl(r['products']),
        })
        print(f"  {s:>5}  ${r['final_total']:>+9,}  ${delta:>+9,}  ${d.get(2,0):>+8,}  ${d.get(3,0):>+8,}  ${d.get(4,0):>+8,}")

    rand_totals = [r["total"] for r in rand_results]
    rand_mean = sum(rand_totals) / len(rand_totals)
    rand_std = (sum((t - rand_mean) ** 2 for t in rand_totals) / len(rand_totals)) ** 0.5

    print(f"\n  Random mean: ${rand_mean:+,.0f}  σ=${rand_std:,.0f}")
    print(f"  Random min:  ${min(rand_totals):+,}    max=${max(rand_totals):+,}")
    retention = rand_mean / base['final_total'] * 100
    print(f"  Retention:   {retention:.1f}% of baseline")

    # Per-sector retention
    print(f"\n  Per-sector retention across {len(seeds)} seeds (mean ± σ):")
    print(f"  {'sector':<12}  {'baseline':>10}  {'mean':>10}  {'σ':>8}  {'retain':>7}  {'min':>10}")
    for s in SECTORS:
        vals = [r['sectors'][s] for r in rand_results]
        m = sum(vals) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        b = base_sec[s]
        ret = m / b * 100 if b > 0 else 0
        print(f"  {s:<12}  ${b:>+9,}  ${m:>+9,.0f}  ${sd:>7,.0f}  {ret:>6.0f}%  ${min(vals):>+9,}")

    # Per-product worst-case
    print(f"\n  Top-10 most-hit products (largest mean PnL drop):")
    drops = []
    for prod in PRODUCTS_TO_STRESS:
        vals = [r['products'].get(prod, 0) for r in rand_results]
        m = sum(vals) / len(vals)
        b = base['products'].get(prod, 0)
        drops.append((prod, b, m, m - b, min(vals)))
    drops.sort(key=lambda x: x[3])
    print(f"  {'product':<35}  {'base':>10}  {'mean':>10}  {'drop':>10}  {'min':>10}")
    for prod, b, m, drop, mn in drops[:10]:
        print(f"  {prod:<35}  ${b:>+9,}  ${m:>+9,.0f}  ${drop:>+9,.0f}  ${mn:>+9,}")

    print("\n" + "=" * 80)
    print("OVERFIT-RISK SUMMARY")
    print("=" * 80)
    print(f"  Baseline:                 ${base['final_total']:+,}")
    print(f"  Random total mean ± σ:    ${rand_mean:+,.0f} ± ${rand_std:,.0f}")
    print(f"  Random total min:         ${min(rand_totals):+,}")
    print(f"  Worst single day across all seeds:")
    worst_day_val = min(min(r['by_day'].values()) for r in rand_results)
    print(f"    ${worst_day_val:+,}")

    n_neg = sum(1 for t in rand_totals if t <= 0)
    print(f"\n  Bankrupt scenarios (total ≤ 0): {n_neg} / 5")
    if n_neg == 0:
        print("  ✓ Strategy survived all random stress scenarios.")
    if retention >= 70:
        print(f"  ✓ Retains {retention:.0f}% of baseline edge under stress (low overfit risk).")
    else:
        print(f"  ⚠ Retains only {retention:.0f}% of baseline edge.")


if __name__ == "__main__":
    main()
