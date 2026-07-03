"""Sweep SKEW_ENTRY × keep-or-kill EWMA on skew legs."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_skew.py").read_text()
OUTDIR = ROOT / "grid_tmp_skew"
OUTDIR.mkdir(exist_ok=True)

ENTRIES = [2.0, 2.5, 3.0, 4.0]
VARIANTS = ["solo", "coexist"]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def patch_coexist(src):
    return src.replace(
        "skew_owned = {SKEW_LEG_LONG, SKEW_LEG_SHORT} if ENABLE_SKEW else set()",
        "skew_owned = set()",
    )


def run_one(combo):
    entry, variant = combo
    src = patch_value(SRC, "SKEW_ENTRY", f"{entry:.1f}")
    if variant == "coexist":
        src = patch_coexist(src)
    tag = f"e{entry}_{variant}"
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
    p52 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_5200:\s*(-?[\d,]+)", r.stdout))
    p53 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_5300:\s*(-?[\d,]+)", r.stdout))
    return combo, total, per_day, p52, p53


def main():
    combos = [(e, v) for e in ENTRIES for v in VARIANTS]
    print(f"Sweeping {len(combos)} (ENTRY x variant) combos on skew strategy...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in combos}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: (r[0][0], r[0][1]))
    base = 223227
    print(f"{'ENTRY':>6} {'mode':>9}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'5200':>9} {'5300':>9}  {'vs_base':>9}")
    for combo, total, per_day, p52, p53 in results:
        e, v = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        p52_s = f"{p52:>+9,}"
        p53_s = f"{p53:>+9,}"
        print(f"{e:>6.1f} {v:>9}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {p52_s} {p53_s}  {delta_s}")

    print(f"\nBaseline (surfgate.py): $223,227  per-day [73390, 76296, 73542]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best: ENTRY={best[0][0]} mode={best[0][1]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        bd = [73390, 76296, 73542]
        dom = all(best[2][i] > bd[i] for i in range(3))
        print(f"Dominates baseline on all 3 days? {'YES' if dom else 'NO'}")


if __name__ == "__main__":
    main()
