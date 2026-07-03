from r5_experiment import BASE, run_src


ANCHOR = '''            # SNACKPACK pair fair-shift injection (alpha signal, no-op for non-SNACK).
            target_center += pair_fair_shifts.get(product, 0.0)
'''


def tape_src(coef: float, families: str) -> str:
    src = BASE.read_text()
    if families == "all":
        gate = "True"
    elif families == "snack":
        gate = 'product.startswith("SNACKPACK_")'
    elif families == "default":
        gate = 'not (product.startswith("MICROCHIP_") or product.startswith("GALAXY_SOUNDS_") or product.startswith("SNACKPACK_"))'
    else:
        gate = families
    block = ANCHOR + f'''            if {gate}:
                tape_qty = 0
                tape_sum = 0.0
                for tr in (state.market_trades or {{}}).get(product, []):
                    q = getattr(tr, "quantity", 0)
                    px = getattr(tr, "price", touch_mid)
                    if px > touch_mid:
                        tape_sum += q
                        tape_qty += q
                    elif px < touch_mid:
                        tape_sum -= q
                        tape_qty += q
                if tape_qty:
                    target_center += {coef!r} * (tape_sum / tape_qty)
'''
    return src.replace(ANCHOR, block)


def main():
    base = BASE.read_text()
    variants = [("baseline", base)]
    for fam in ["all", "default", "snack"]:
        for coef in [-6.0, -3.0, -1.5, 1.5, 3.0, 6.0]:
            variants.append((f"tape_{fam}_{coef:+g}", tape_src(coef, fam)))
    results = []
    for label, src in variants:
        r = run_src(src, label)
        results.append(r)
        print(f"{label:<24} {r['total']:>10,} days={r['by_day']}", flush=True)
    print("\nSorted:")
    b = results[0]["total"]
    for r in sorted(results, key=lambda x: x["total"], reverse=True):
        print(f"{r['label']:<24} {r['total']:>10,} delta={r['total']-b:+,}")


if __name__ == "__main__":
    main()
