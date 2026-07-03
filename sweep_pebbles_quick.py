"""Quick sweep on pebbles_submission to find configs near $117k."""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "pebbles_submission.py").read_text()
TMP = ROOT / "_pb_sweep.py"

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD = '''    PEBBLES_PADDING = {
        "PEBBLES_XS": -1,  # Sit at L1
        "PEBBLES_S":  -1,  # Sit at L1
        "PEBBLES_M":  2,  # Armor +2 — survive adverse selection on the tight leg
        "PEBBLES_L":  2,  # Armor +2 — addresses the −$29k bleeder
        "PEBBLES_XL": 0,  # Sit at L1 (wide-σ winner, full half-spread)
    }'''


def make(xs, s, m, l, xl, clip):
    new = f'''    PEBBLES_PADDING = {{
        "PEBBLES_XS": {xs},
        "PEBBLES_S":  {s},
        "PEBBLES_M":  {m},
        "PEBBLES_L":  {l},
        "PEBBLES_XL": {xl},
    }}'''
    src = TEMPLATE.replace(OLD, new)
    src = src.replace("CLIP_SIZE = 3", f"CLIP_SIZE = {clip}", 2)
    return src


def run(xs, s, m, l, xl, clip):
    TMP.write_text(make(xs, s, m, l, xl, clip))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    r = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    out = r.stdout + r.stderr
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    return int(totals[-1].replace(",", "")) if totals else None


configs = [
    # current (baseline check)
    (-1, -1,  2,  2,   0,  3, "current submission"),
    # bigger clip
    (-1, -1,  2,  2,   0, 10, "current + CLIP=10"),
    (-1, -1,  2,  2,   0,  5, "current + CLIP=5"),
    # skip M
    (-1, -1,  999, 2,  0,  3, "skip M"),
    (-1, -1,  999, 2,  0, 10, "skip M, CLIP=10"),
    # skip L
    (-1, -1,  2,  999, 0,  3, "skip L"),
    (-1, -1,  2,  999, 0, 10, "skip L, CLIP=10"),
    # skip both M, L
    (-1, -1,  999, 999, 0, 3, "skip M+L"),
    (-1, -1,  999, 999, 0, 10, "skip M+L, CLIP=10"),
    # bigger armor
    (-1, -1,  3,  3,   0,  3, "M=3, L=3"),
    (-1, -1,  4,  4,   0,  3, "M=4, L=4"),
    (-1, -1,  5,  5,   0,  3, "M=5, L=5"),
    # asymmetric
    (-1, -1,  3,  2,   0,  3, "M=3, L=2"),
    (-1, -1,  2,  3,   0,  3, "M=2, L=3"),
    # all zero (sit at L1)
    (0, 0, 0, 0, 0, 3, "all zero CLIP=3"),
    (0, 0, 0, 0, 0, 10, "all zero CLIP=10"),
    # all penny
    (-1, -1, -1, -1, -1, 3, "all penny"),
    (-1, -1, -1, -1, -1, 10, "all penny CLIP=10"),
]

print(f"{'config':<28}  {'XS':>3} {'S':>3} {'M':>4} {'L':>4} {'XL':>3} {'CL':>3}  {'total':>10}")
results = []
for xs, s, m, l, xl, clip, label in configs:
    pnl = run(xs, s, m, l, xl, clip)
    results.append((label, pnl))
    print(f"  {label:<28}  {xs:>3} {s:>3} {m:>4} {l:>4} {xl:>3} {clip:>3}  ${pnl:>+9,}")

if TMP.exists():
    TMP.unlink()

print("\nSorted by PnL (best to worst):")
for label, pnl in sorted(results, key=lambda x: -x[1]):
    print(f"  ${pnl:>+9,}  {label}")
