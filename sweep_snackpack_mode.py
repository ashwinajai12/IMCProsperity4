"""SNACKPACK mode comparison: static-spread (current) vs standard hybrid (Microchip-style).

Hypothesis: like Microchip, SNACKPACK products may be over-tuned. A lean
standard-hybrid config (no SPREAD_WIDTH, no clip, SKEW=0) might outperform
our static-spread + skew + clip configuration.

Tests, for each SNACKPACK product, replacing its config block with:
  M0: status quo (baseline reference)
  M1: standard hybrid, SK=0, no clip, no PIN
  M2: standard hybrid, SK=0.10, no clip, no PIN
  M3: standard hybrid, SK=0.25, no clip, no PIN
  M4: standard hybrid, SK=0, CLIP=5, PIN=5
  M5: hybrid + small PADDING=1, SK=0, no clip
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_snk_mode_sweep.py"
BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

PRODUCTS = ["CHOCOLATE", "VANILLA", "PISTACHIO", "RASPBERRY", "STRAWBERRY"]

# Pull the existing static-spread block for each product to replace.
def find_block(prod):
    m = re.search(
        rf'("SNACKPACK_{prod}":\s*\{{[^}}]*\}},)',
        TEMPLATE, re.DOTALL,
    )
    if not m:
        raise RuntimeError(f"could not find SNACKPACK_{prod} block")
    return m.group(1)


def make_block(prod, mode):
    # Standard hybrid: no SPREAD_WIDTH, no PADDING. With variants for SK / CLIP / PIN.
    if mode == "M1":
        return (f'"SNACKPACK_{prod}": {{\n'
                f'                "SKEW_FACTOR": 0.0,\n'
                f'                "MIN_DEALER_SPREAD": 0,\n'
                f'                "MAX_DEALER_SPREAD": 999,\n'
                f'                "PIN_TIMEOUT_TICKS": 999,\n'
                f'            }},')
    if mode == "M2":
        return (f'"SNACKPACK_{prod}": {{\n'
                f'                "SKEW_FACTOR": 0.10,\n'
                f'                "MIN_DEALER_SPREAD": 0,\n'
                f'                "MAX_DEALER_SPREAD": 999,\n'
                f'                "PIN_TIMEOUT_TICKS": 999,\n'
                f'            }},')
    if mode == "M3":
        return (f'"SNACKPACK_{prod}": {{\n'
                f'                "SKEW_FACTOR": 0.25,\n'
                f'                "MIN_DEALER_SPREAD": 0,\n'
                f'                "MAX_DEALER_SPREAD": 999,\n'
                f'                "PIN_TIMEOUT_TICKS": 999,\n'
                f'            }},')
    if mode == "M4":
        return (f'"SNACKPACK_{prod}": {{\n'
                f'                "SKEW_FACTOR": 0.0,\n'
                f'                "MIN_DEALER_SPREAD": 0,\n'
                f'                "MAX_DEALER_SPREAD": 999,\n'
                f'                "PIN_TIMEOUT_TICKS": 5,\n'
                f'                "CLIP_SIZE": 5,\n'
                f'            }},')
    if mode == "M5":
        return (f'"SNACKPACK_{prod}": {{\n'
                f'                "SKEW_FACTOR": 0.0,\n'
                f'                "MIN_DEALER_SPREAD": 0,\n'
                f'                "MAX_DEALER_SPREAD": 999,\n'
                f'                "PIN_TIMEOUT_TICKS": 999,\n'
                f'                "PADDING": 1,\n'
                f'            }},')
    raise ValueError(mode)


def run(src):
    TMP.write_text(src)
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    pnl = {}
    for prod in PRODUCTS:
        pd_list = [int(x.replace(",", "")) for x in re.findall(rf"SNACKPACK_{prod}: (-?[\d,]+)", out)]
        pnl[prod] = (sum(pd_list), pd_list)
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return pnl, fin


# Baseline
print("=" * 100)
print("BASELINE (current static-spread config)")
print("=" * 100)
base_pnl, base_fin = run(TEMPLATE)
for prod in PRODUCTS:
    t, pd_list = base_pnl[prod]
    print(f"  {prod:<12} ${t:>+8,}  d2/d3/d4={pd_list}")
base_snk = sum(t for t, _ in base_pnl.values())
print(f"  TOTAL SNACK: ${base_snk:+,}    combined: ${base_fin:+,}\n")

# Per-product, swap one product to each mode (others stay baseline)
for prod in PRODUCTS:
    block = find_block(prod)
    print("=" * 100)
    print(f"PRODUCT: SNACKPACK_{prod}")
    print("=" * 100)
    base_t, _ = base_pnl[prod]
    print(f"  baseline:    ${base_t:>+8,}")
    for mode in ["M1", "M2", "M3", "M4", "M5"]:
        new_block = make_block(prod, mode)
        src = TEMPLATE.replace(block, new_block)
        if src == TEMPLATE:
            print(f"  {mode}: REPLACE FAILED")
            continue
        pnl, fin = run(src)
        t, pd_list = pnl[prod]
        snk = sum(tt for tt, _ in pnl.values())
        delta_snk = snk - base_snk
        delta_fin = fin - base_fin
        print(f"  {mode}: prod=${t:>+8,}  d2/d3/d4={pd_list}  ΔSNACK=${delta_snk:+,}  Δcombined=${delta_fin:+,}")

if TMP.exists():
    TMP.unlink()
