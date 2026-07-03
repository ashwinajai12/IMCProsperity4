"""Sweep OBI_GATE_THRESHOLD on the OBI-confirmation gate."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_obigate.py").read_text()
OUTDIR = ROOT / "grid_tmp_obigate"
OUTDIR.mkdir(exist_ok=True)

# -1.0 = gate disabled (always pass); 0.0 = require OBI to agree directionally;
# +0.2 = require strong OBI agreement.
THRESHOLDS = [-1.0, -0.2, 0.0, 0.1, 0.2, 0.3, 0.5]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(thr):
    src = patch_value(SRC, "OBI_GATE_THRESHOLD", f"{thr:.2f}")
    tag = f"obi{thr:+.2f}".replace("+", "p").replace("-", "m").replace(".", "")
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
    vev = sum(int(m.replace(",", "")) for m in re.findall(r"VELVETFRUIT_EXTRACT:\s*(-?[\d,]+)", r.stdout))
    return thr, total, per_day, vev


def main():
    print(f"Sweeping OBI gate thresholds = {THRESHOLDS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, t): t for t in THRESHOLDS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 223227
    bd = [73390, 76296, 73542]
    print(f"{'OBI thr':>8}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_base':>9}  {'dom?':>5}")
    for thr, total, per_day, vev in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{thr:>+8.2f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline (surfgate.py): $223,227  per-day [73390, 76296, 73542]")


if __name__ == "__main__":
    main()
