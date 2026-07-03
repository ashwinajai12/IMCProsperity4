import csv
from collections import defaultdict

from r5_candidate_sweep import (
    CLIP2_PRODUCTS,
    remove_default_product,
    remove_product_clip,
    set_product_clip,
    skip_pebbles_xs,
)
from r5_experiment import BASE, run_src


OLD_TOX = '''TOXICITY_FILTERS = {
    # regime_ev_matrix.csv: bid-heavy SQUARE fills are great on buys, toxic on sells.
    "MICROCHIP_SQUARE": {"PULL_SELL_ABOVE": 0.80},
}'''

OLD_FILTER_BLOCK = '''            # === Product-specific L1 OBI toxicity filters ===
            toxicity = TOXICITY_FILTERS.get(product)
            if (not timeout_active) and toxicity is not None:
                pull_sell_above = toxicity.get("PULL_SELL_ABOVE")
                if pull_sell_above is not None and imbalance > pull_sell_above:
                    max_sell_qty = 0
'''

NEW_FILTER_BLOCK = '''            # === Product-specific L1 OBI toxicity filters ===
            toxicity = TOXICITY_FILTERS.get(product)
            if (not timeout_active) and toxicity is not None:
                for low, high, side in toxicity:
                    if low <= imbalance < high:
                        if side == "BUY":
                            max_buy_qty = 0
                        elif side == "SELL":
                            max_sell_qty = 0
'''

SNACKPACK = {
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_VANILLA",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
}


def best_base() -> str:
    src = BASE.read_text()
    for product in CLIP2_PRODUCTS:
        if product != "GALAXY_SOUNDS_PLANETARY_RINGS":
            src = remove_product_clip(src, product)
    src = skip_pebbles_xs(src)
    src = remove_default_product(src, "PANEL_4X4")
    src = remove_default_product(src, "OXYGEN_SHAKE_MINT")
    return src


def render_rules(rules):
    grouped = defaultdict(list)
    for product, low, high, side in rules:
        if high >= 1.0:
            high = 1.01
        grouped[product].append((low, high, side))
    lines = ["TOXICITY_FILTERS = {"]
    for product in sorted(grouped):
        entries = ", ".join(f"({low:.2f}, {high:.2f}, \"{side}\")" for low, high, side in grouped[product])
        lines.append(f'    "{product}": ({entries},),')
    lines.append("}")
    return "\n".join(lines)


def apply_rules(src: str, rules) -> str:
    if OLD_TOX not in src:
        raise RuntimeError("tox block not found")
    if OLD_FILTER_BLOCK not in src:
        raise RuntimeError("filter block not found")
    return src.replace(OLD_TOX, render_rules(rules)).replace(OLD_FILTER_BLOCK, NEW_FILTER_BLOCK)


def matrix_rules(horizon: str, threshold: float, *, include_snack: bool, prefixes=None):
    rules = []
    with open("regime_ev_matrix.csv") as f:
        for row in csv.DictReader(f):
            product = row["product"]
            if (not include_snack) and product in SNACKPACK:
                continue
            if prefixes is not None and not any(product.startswith(p) for p in prefixes):
                continue
            low_s, high_s = row["bucket"].split("-")
            low = float(low_s)
            high = float(high_s)
            n = int(row["n"])
            if n < 100:
                continue
            if float(row[f"buy_{horizon}"]) < -threshold:
                rules.append((product, low, high, "BUY"))
            if float(row[f"sell_{horizon}"]) < -threshold:
                rules.append((product, low, high, "SELL"))
    return rules


def run(label, src, baseline):
    r = run_src(src, label)
    print(f"{label:<42} {r['total']:>10,} delta={r['total'] - baseline:+,} rules={label.count('+')}", flush=True)
    return r["total"]


def main():
    src = best_base()
    base = run_src(src, "best_base")
    baseline = base["total"]
    print(f"{'best_base':<42} {baseline:>10,} days={base['by_day']}")

    variants = []
    for thr in [0, 2, 5, 8, 10]:
        rules = matrix_rules("h50", thr, include_snack=False)
        variants.append((f"h50_lt_-{thr}_non_snack_n{len(rules)}", apply_rules(src, rules)))
    for thr in [2, 5, 8]:
        rules = matrix_rules("h50", thr, include_snack=False, prefixes=("MICROCHIP_",))
        variants.append((f"h50_lt_-{thr}_microchip_n{len(rules)}", apply_rules(src, rules)))
    for thr in [2, 5]:
        rules = matrix_rules("h100", thr, include_snack=False)
        variants.append((f"h100_lt_-{thr}_non_snack_n{len(rules)}", apply_rules(src, rules)))

    manual = [
        ("MICROCHIP_OVAL", 0.20, 0.80, "BUY"),
        ("MICROCHIP_SQUARE", 0.20, 0.40, "SELL"),
        ("MICROCHIP_SQUARE", 0.80, 1.00, "SELL"),
        ("SLEEP_POD_LAMB_WOOL", 0.00, 0.20, "BUY"),
        ("SLEEP_POD_COTTON", 0.60, 0.80, "SELL"),
    ]
    variants.append(("manual_top_markout_filters", apply_rules(src, manual)))

    scored = []
    for label, variant_src in variants:
        scored.append((run(label, variant_src, baseline), label))

    print("\nSorted:")
    for total, label in sorted(scored, reverse=True):
        print(f"{label:<42} {total:>10,} delta={total - baseline:+,}")


if __name__ == "__main__":
    main()
