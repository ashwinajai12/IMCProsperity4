"""Sweep TRADE_STRIKES and OPTION_OBI_STRIKES to find which previously-disabled strikes have alpha."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_addstrikes.py").read_text()
OUTDIR = ROOT / "grid_tmp_addstrikes"
OUTDIR.mkdir(exist_ok=True)

VARIANTS = {
    "baseline":              ([5000, 5100, 5200, 5300, 5400, 5500], (5000,)),
    "add_4500_no_obi":       ([4500, 5000, 5100, 5200, 5300, 5400, 5500], (5000,)),
    "add_4500_with_obi":     ([4500, 5000, 5100, 5200, 5300, 5400, 5500], (4500, 5000)),
    "add_6000_no_obi":       ([5000, 5100, 5200, 5300, 5400, 5500, 6000], (5000,)),
    "add_6500_no_obi":       ([5000, 5100, 5200, 5300, 5400, 5500, 6500], (5000,)),
    "add_4500_6000":         ([4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000], (4500, 5000)),
    "all_strikes":           ([4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500], (4500, 5000)),
    "all_strikes_obi_otm":   ([4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500], (4500, 5000, 6000, 6500)),
}


def patch_list(src, name, value):
    new_body = "[" + ", ".join(str(v) for v in value) + "]"
    pat = rf"^({re.escape(name)}\s*=\s*)\[[^\]]*\]"
    rep = rf"\g<1>{new_body}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def patch_tuple(src, name, value):
    if len(value) == 1:
        new_body = f"({value[0]},)"
    else:
        new_body = "(" + ", ".join(str(v) for v in value) + ")"
    pat = rf"^({re.escape(name)}\s*=\s*)\([^\)]*\)"
    rep = rf"\g<1>{new_body}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(name_args):
    name, (strikes, obi_strikes) = name_args
    src = patch_list(SRC, "TRADE_STRIKES", strikes)
    src = patch_tuple(src, "OPTION_OBI_STRIKES", obi_strikes)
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
    for K in (4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500):
        strike_pnls[K] = sum(int(m.replace(",", "")) for m in re.findall(rf"VEV_{K}:\s*(-?[\d,]+)", r.stdout))
    return name, total, per_day, strike_pnls


def main():
    print(f"Testing {len(VARIANTS)} TRADE_STRIKES variants...")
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
    threshold_5pct = base * 0.05
    print(f"5% threshold = ${threshold_5pct:,.0f}\n")
    print(f"{'variant':>22}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'4500':>7} {'6000':>7} {'6500':>7}  {'vs_base':>9}  {'pct':>5}  {'dom?':>5}  {'5pct?':>5}")
    for name, total, per_day, strike_pnls in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - base if total is not None else 0
        delta_s = f"{delta:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta / base if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        s_s = "  ".join(f"{strike_pnls[K]:>+7,}" for K in (4500, 6000, 6500))
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        five = "YES" if delta > threshold_5pct else "no"
        print(f"{name:>22}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {s_s}  {delta_s}  {pct:>+4.1f}%  {dom:>5}  {five:>5}")

    print(f"\nBaseline zsize: $246,477 per-day [81138, 82310, 83030]")


if __name__ == "__main__":
    main()
