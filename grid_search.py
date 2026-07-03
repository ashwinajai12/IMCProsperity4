import itertools
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "trader_1.py").read_text()
OUTDIR = ROOT / "grid_tmp"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "VEV_MR_ENTRY":  [1.0, 1.5, 2.0],
    "SPREAD_ENTRY":  [1.5, 2.0, 2.5],
    "IV_ENTRY":      [1.0, 1.5, 2.0],
    "IV_WINDOW":     [100, 150, 200],
    "SPREAD_WINDOW": [300, 500, 750],
}

def patch(src: str, name: str, value) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    mr, se, iv, iw, sw = combo
    src = SRC
    src = patch(src, "VEV_MR_ENTRY",  mr)
    src = patch(src, "SPREAD_ENTRY",  se)
    src = patch(src, "IV_ENTRY",      iv)
    src = patch(src, "IV_WINDOW",     iw)
    src = patch(src, "SPREAD_WINDOW", sw)
    tag  = f"mr{mr}_se{se}_iv{iv}_ivw{iw}_sw{sw}".replace(".", "p")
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
    return combo, total, per_day, r.returncode, r.stderr[-300:] if r.returncode else ""

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Running {len(combos)} combos across 3 days each...", flush=True)
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        futures = {ex.submit(run_combo, c): c for c in combos}
        done = 0
        for fut in as_completed(futures):
            combo, total, per_day, rc, err = fut.result()
            results.append((combo, total, per_day, rc, err))
            done += 1
            if done % 20 == 0 or done == len(combos):
                elapsed = time.time() - t0
                eta = elapsed / done * (len(combos) - done)
                print(f"  {done}/{len(combos)} done  elapsed={elapsed:.0f}s  eta={eta:.0f}s", flush=True)

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print()
    print("=== Top 15 ===")
    print(f"{'MR':>4} {'SE':>4} {'IV':>4} {'IVW':>4} {'SW':>4}   {'Total':>10}   {'D0':>8} {'D1':>8} {'D2':>8}")
    for combo, total, per_day, rc, err in results[:15]:
        mr, se, iv, iw, sw = combo
        d = per_day + [None] * (3 - len(per_day))
        print(f"{mr:>4} {se:>4} {iv:>4} {iw:>4} {sw:>4}   {total:>10,}   "
              f"{d[0]:>8,}" if d[0] is not None else f"{mr:>4} {se:>4} {iv:>4} {iw:>4} {sw:>4}   {total:>10,}   {'--':>8}",
              end="")
        if d[0] is not None:
            print(f" {d[1]:>8,} {d[2]:>8,}")
        else:
            print()

    print()
    print("=== Bottom 5 ===")
    for combo, total, per_day, rc, err in results[-5:]:
        mr, se, iv, iw, sw = combo
        print(f"{mr:>4} {se:>4} {iv:>4} {iw:>4} {sw:>4}   {total:>10,}")

    fails = [r for r in results if r[3] != 0]
    if fails:
        print(f"\n{len(fails)} runs errored (first stderr):")
        print(fails[0][4])

    # CSV
    csv_path = ROOT / "grid_results.csv"
    with csv_path.open("w") as f:
        f.write("VEV_MR_ENTRY,SPREAD_ENTRY,IV_ENTRY,IV_WINDOW,SPREAD_WINDOW,total,day0,day1,day2\n")
        for combo, total, per_day, rc, err in sorted(results, key=lambda r: tuple(r[0])):
            mr, se, iv, iw, sw = combo
            d = per_day + [""] * (3 - len(per_day))
            f.write(f"{mr},{se},{iv},{iw},{sw},{total if total is not None else ''},{d[0]},{d[1]},{d[2]}\n")
    print(f"\nFull results written to {csv_path}")

if __name__ == "__main__":
    main()
