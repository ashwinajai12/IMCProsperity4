from r5_experiment import BASE, run_src


HYBRID_ANCHOR = '''                if my_bid >= best_ask:
                    my_bid = best_ask - 1
                if my_ask <= best_bid:
                    my_ask = best_bid + 1
'''

PENNY_ALL = '''                if my_bid >= best_ask:
                    my_bid = best_ask - 1
                if my_ask <= best_bid:
                    my_ask = best_bid + 1
                if padding <= 0:
                    if my_bid <= best_bid:
                        my_bid = best_bid + 1
                    if my_ask >= best_ask:
                        my_ask = best_ask - 1
'''

PENNY_SAFE_FAMILIES = '''                if my_bid >= best_ask:
                    my_bid = best_ask - 1
                if my_ask <= best_bid:
                    my_ask = best_bid + 1
                if padding <= 0 and (
                    product.startswith("SNACKPACK_")
                    or product.startswith("OXYGEN_SHAKE_")
                    or product.startswith("UV_VISOR_")
                    or product in {"GALAXY_SOUNDS_SOLAR_FLAMES", "GALAXY_SOUNDS_SOLAR_WINDS", "GALAXY_SOUNDS_PLANETARY_RINGS"}
                ):
                    if my_bid <= best_bid:
                        my_bid = best_bid + 1
                    if my_ask >= best_ask:
                        my_ask = best_ask - 1
'''

PENNY_SNACK_ONLY = '''                if my_bid >= best_ask:
                    my_bid = best_ask - 1
                if my_ask <= best_bid:
                    my_ask = best_bid + 1
                if padding <= 0 and product.startswith("SNACKPACK_"):
                    if my_bid <= best_bid:
                        my_bid = best_bid + 1
                    if my_ask >= best_ask:
                        my_ask = best_ask - 1
'''


def main():
    base = BASE.read_text()
    variants = [
        ("baseline", base),
        ("hybrid_penny_all", base.replace(HYBRID_ANCHOR, PENNY_ALL)),
        ("hybrid_penny_safe_families", base.replace(HYBRID_ANCHOR, PENNY_SAFE_FAMILIES)),
        ("hybrid_penny_snack_only", base.replace(HYBRID_ANCHOR, PENNY_SNACK_ONLY)),
        ("microchip_clip5_plus_pebbles_skip_xs", base
            .replace('"CLIP_SIZE": 2,', '"CLIP_SIZE": 5,')
            .replace('"PEBBLES_XS": -1,  # Penny', '"PEBBLES_XS": 999, # Skip')
        ),
    ]
    results = []
    for label, src in variants:
        r = run_src(src, label)
        results.append(r)
        print(f"{label:<38} {r['total']:>10,} days={r['by_day']}")
    print("\nSorted:")
    b = results[0]["total"]
    for r in sorted(results, key=lambda x: x["total"], reverse=True):
        print(f"{r['label']:<38} {r['total']:>10,} delta={r['total']-b:+,}")


if __name__ == "__main__":
    main()
