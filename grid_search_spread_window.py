"""
Sweep SPREAD_WINDOW × SPREAD_ENTRY for the HYDROGEL/VEV spread MR strategy.
Half-life ~272 ticks. Test small to large windows.
"""
import itertools, re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "trader_1_spread_test.py").read_text()
OUTDIR = ROOT / "grid_tmp_spread_window"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "SPREAD_WINDOW": [50, 100, 150, 200, 300, 500, 750, 1000, 1500],
    "SPREAD_ENTRY":  [1.5, 2.0, 2.5, 3.0],
}

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    win, entry = combo
    src = patch(SRC, "SPREAD_WINDOW", win)
    src = patch(src, "SPREAD_ENTRY",  entry)
    tag = f"w{win}_e{entry}".replace(".", "p")
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run([str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"], capture_output=True, text=True)
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    hyd = re.findall(r"HYDROGEL_PACK:\s*(-?[\d,]+)", r.stdout)
    hyd = [int(h.replace(",", "")) for h in hyd]
    return combo, total, per_day, hyd

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Sweeping {len(combos)} SPREAD combos (S2+S4, no stop)...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        for fut in as_completed({ex.submit(run_combo, c): c for c in combos}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))
    print("=" * 100)
    print(f"{'WIN':>5} {'ENTRY':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD_total':>10}")
    for combo, total, per_day, hyd in results:
        win, ent = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        h = sum(hyd) if hyd else 0
        print(f"{win:>5} {ent:>5}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {h:>+10,}")

    import pandas as pd
    rows = [{"WINDOW": c[0], "ENTRY": c[1], "total": t, "hyd": sum(h) if h else 0}
            for c, t, _, h in results if t is not None]
    df = pd.DataFrame(rows)
    print("\nWINDOW marginal:")
    print(df.groupby("WINDOW")["total"].agg(["mean","min","max"]).round(0).to_string())
    print("\nENTRY marginal:")
    print(df.groupby("ENTRY")["total"].agg(["mean","min","max"]).round(0).to_string())

if __name__ == "__main__":
    main()
