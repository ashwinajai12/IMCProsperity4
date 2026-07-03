"""Sweep per-strike EWMA_TAKE_MIN_THRESH variants."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_perthresh.py").read_text()
OUTDIR = ROOT / "grid_tmp_perthresh"
OUTDIR.mkdir(exist_ok=True)

VARIANTS = {
    "baseline_1.0":          {5000: 1.0, 5100: 1.0, 5200: 1.0, 5300: 1.0, 5400: 1.0, 5500: 1.0},
    "raise_5400_5500":       {5000: 1.0, 5100: 1.0, 5200: 1.0, 5300: 1.0, 5400: 2.0, 5500: 2.0},
    "raise_5300_4_5":        {5000: 1.0, 5100: 1.0, 5200: 1.0, 5300: 1.5, 5400: 2.0, 5500: 2.0},
    "lower_atm":             {5000: 1.0, 5100: 0.5, 5200: 0.5, 5300: 1.0, 5400: 1.0, 5500: 1.0},
    "lower_atm_raise_otm":   {5000: 1.0, 5100: 0.5, 5200: 0.5, 5300: 1.5, 5400: 2.0, 5500: 2.0},
    "all_0.5":               {5000: 0.5, 5100: 0.5, 5200: 0.5, 5300: 0.5, 5400: 0.5, 5500: 0.5},
    "all_2.0":               {5000: 2.0, 5100: 2.0, 5200: 2.0, 5300: 2.0, 5400: 2.0, 5500: 2.0},
    "5100_lower":            {5000: 1.0, 5100: 0.5, 5200: 1.0, 5300: 1.0, 5400: 1.0, 5500: 1.0},
    "5200_lower":            {5000: 1.0, 5100: 1.0, 5200: 0.5, 5300: 1.0, 5400: 1.0, 5500: 1.0},
    "5400_raise_only":       {5000: 1.0, 5100: 1.0, 5200: 1.0, 5300: 1.0, 5400: 2.0, 5500: 1.0},
    "5400_raise_3":          {5000: 1.0, 5100: 1.0, 5200: 1.0, 5300: 1.0, 5400: 3.0, 5500: 1.0},
}


def patch_dict(src, name, value_dict):
    new_body = "{" + ", ".join(f"{k}: {v}" for k, v in value_dict.items()) + "}"
    pat = rf"^({re.escape(name)}\s*=\s*)\{{[^}}]*\}}"
    rep = rf"\g<1>{new_body}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(name_dict):
    name, d = name_dict
    src = patch_dict(SRC, "EWMA_TAKE_MIN_THRESH_BY_K", d)
    subdir = OUTDIR / name
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run(
        [str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"],
        capture_output=True, text=True,
    )
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    strike_pnls = {}
    for K in (5000, 5100, 5200, 5300, 5400, 5500):
        strike_pnls[K] = sum(int(m.replace(",", "")) for m in re.findall(rf"VEV_{K}:\s*(-?[\d,]+)", r.stdout))
    return name, total, per_day, strike_pnls


def main():
    print(f"Testing {len(VARIANTS)} per-strike thresh variants...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, item): item for item in VARIANTS.items()}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    order = list(VARIANTS.keys())
    results.sort(key=lambda r: order.index(r[0]))
    base = 246477
    bd = [81138, 82310, 83030]
    print(f"{'variant':>22}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  "
          f"{'5100':>7} {'5200':>7} {'5300':>7} {'5400':>7} {'5500':>7}  {'vs_base':>9}  {'dom?':>5}")
    for name, total, per_day, strike_pnls in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        s_s = "  ".join(f"{strike_pnls[K]:>+7,}" for K in (5100, 5200, 5300, 5400, 5500))
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{name:>22}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {s_s}  {delta_s}  {dom:>5}")

    print(f"\nBaseline zsize: $246,477 per-day [81138, 82310, 83030]")
    dominant = [r for r in results if r[2] and all(r[2][i] >= bd[i] for i in range(3))]
    if dominant:
        best_dom = max(dominant, key=lambda r: r[1])
        print(f"Best DOMINANT: {best_dom[0]} -> {best_dom[1]:,} (delta {best_dom[1]-base:+,})")


if __name__ == "__main__":
    main()
