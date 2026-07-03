"""
Deep-wing bypass variants. Buy at 0 (free), AND optionally offer to sell.
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "eda_round4_hydrogel" / "514793.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
OUTDIR = ROOT / "grid_tmp_deep_wing2"
OUTDIR.mkdir(exist_ok=True)
src0 = SRC_FILE.read_text()


def expand_strikes(src):
    return re.sub(
        r"^TRADE_STRIKES\s*=\s*\[5200,\s*5300,\s*5400,\s*5500\][^\n]*$",
        "TRADE_STRIKES  = [5200, 5300, 5400, 5500, 6000, 6500]  # +deep wings",
        src, count=1, flags=re.M)


ANCHOR = "        bb, ba = _best_bid_ask(depth)\n        if bb is None or ba is None:\n            return orders\n"


def insert_bypass(src, body):
    new = (
        "        bb, ba = _best_bid_ask(depth)\n"
        "        if bb is None or ba is None:\n"
        "            return orders\n"
        "\n"
        "        # Deep-wing bypass (K >= 6000)\n"
        "        if K >= 6000:\n"
        + body +
        "            return orders\n"
    )
    return src.replace(ANCHOR, new, 1)


# Variant A: buy-only (the user's original)
BODY_BUY_ONLY = (
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 0, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
)

# Variant B: buy + static offer at 1 (capture any tail-event taker at +1)
BODY_BUY_OFFER1 = (
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 0, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
    "            if sell_cap > 0 and pos > 0:\n"
    "                orders.append(Order(sym, 1, -min(sell_cap, pos)))\n"
)

# Variant C: buy + dynamic offer (BS-priced exit)
BODY_BUY_DYNAMIC = (
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 0, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
    "            if sell_cap > 0 and pos > 0:\n"
    "                sigma_k = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)\n"
    "                fair_p_k = bs_call(S, K, T, sigma_k)\n"
    "                sell_px = max(1, int(fair_p_k) + 1)\n"
    "                orders.append(Order(sym, sell_px, -min(sell_cap, pos)))\n"
)

# Variant D: buy + AGGRESSIVE take if fair > ba (real tail capture)
BODY_BUY_TAKE = (
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 0, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
    "            sigma_k = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)\n"
    "            fair_p_k = bs_call(S, K, T, sigma_k)\n"
    "            # Take any ask below fair (tail-event arbitrage)\n"
    "            if buy_cap > 0 and ba is not None and ba < fair_p_k:\n"
    "                vol = -depth.sell_orders.get(ba, 0)\n"
    "                qty = min(vol, buy_cap, OPTION_TAKE_CAP * 5)\n"
    "                if qty > 0:\n"
    "                    orders.append(Order(sym, ba, qty))\n"
    "            # Sell at BS-priced exit if we have inventory\n"
    "            if sell_cap > 0 and pos > 0:\n"
    "                sell_px = max(1, int(fair_p_k) + 1)\n"
    "                orders.append(Order(sym, sell_px, -min(sell_cap, pos)))\n"
)


def make(tag, body):
    src = src0
    if body is not None:
        src = expand_strikes(src)
        src = insert_bypass(src, body)
    fp = OUTDIR / f"{tag}.py"
    fp.write_text(src)
    return fp


def run(tag, fp):
    cmd = [str(BT), str(fp), "4-1", "4-2", "4-3", "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout
    DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > 3: days = days[:-1]
    products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_6000","VEV_6500"]
    per = {}
    for p in products:
        rgx = re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)
        per[p] = sum(int(x.replace(",", "")) for x in rgx.findall(out))
    return tag, days, per


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    variants = [
        ("v0_baseline",    None),
        ("vA_buy_only",    BODY_BUY_ONLY),
        ("vB_buy_offer1",  BODY_BUY_OFFER1),
        ("vC_buy_dynamic", BODY_BUY_DYNAMIC),
        ("vD_buy_take",    BODY_BUY_TAKE),
    ]
    paths = [(tag, make(tag, body)) for tag, body in variants]
    print(f"{'tag':>16} | {'GRAND':>10} | {'V6000':>7} {'V6500':>7} | {'HG':>9} {'VEF':>9}")
    print("-" * 70)
    base = None
    for tag, fp in paths:
        t, days, per = run(tag, fp)
        grand = sum(days)
        if t == "v0_baseline": base = grand
        delta = f" ({grand - base:+,})" if t != "v0_baseline" else ""
        print(f"{t:>16s} | {grand:>10,}{delta:>10} | "
              f"{per['VEV_6000']:>7,} {per['VEV_6500']:>7,} | "
              f"{per['HYDROGEL_PACK']:>9,} {per['VELVETFRUIT_EXTRACT']:>9,}")


if __name__ == "__main__":
    main()
