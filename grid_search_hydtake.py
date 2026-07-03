"""Sweep HYDROGEL_TAKE_EDGE — aggressiveness of HYD take threshold."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_hydtake.py").read_text()
OUTDIR = ROOT / "grid_tmp_hydtake"
OUTDIR.mkdir(exist_ok=True)

EDGES = [-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(edge):
    src = patch_value(SRC, "HYDROGEL_TAKE_EDGE", f"{edge}")
    tag = f"e{edge}".replace(".", "").replace("-", "m")
    subdir = OUTDIR / tag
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
    hyd = sum(int(m.replace(",", "")) for m in re.findall(r"HYDROGEL_PACK:\s*(-?[\d,]+)", r.stdout))
    return edge, total, per_day, hyd


def main():
    print(f"Sweeping HYDROGEL_TAKE_EDGE = {EDGES}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, e): e for e in EDGES}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 246477
    bd = [81138, 82310, 83030]
    threshold_5pct = base * 0.05
    print(f"5% threshold = ${threshold_5pct:,.0f}\n")
    print(f"{'edge':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD':>10}  {'vs_base':>9}  {'pct':>6}  {'dom?':>5}  {'5pct?':>5}")
    for edge, total, per_day, hyd in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - base if total is not None else 0
        delta_s = f"{delta:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta / base if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        five = "YES" if delta > threshold_5pct else "no"
        print(f"{edge:>+5.1f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {hyd:>+10,}  {delta_s}  {pct:>+5.1f}%  {dom:>5}  {five:>5}")

    print(f"\nBaseline zsize (edge=1.0): $246,477")


if __name__ == "__main__":
    main()
