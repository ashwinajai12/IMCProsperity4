from r5_experiment import BASE, run_src


CLIP2_PRODUCTS = [
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_WINDS",
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_TRIANGLE",
    "MICROCHIP_SQUARE",
]


def skip_pebbles_xs(src: str) -> str:
    return src.replace('"PEBBLES_XS": -1,  # Penny', '"PEBBLES_XS": 999, # Skip')


def all_clip2_to(src: str, clip: int) -> str:
    return src.replace('"CLIP_SIZE": 2,', f'"CLIP_SIZE": {clip},')


def remove_default_product(src: str, product: str) -> str:
    start = src.index("        DEFAULT_PRODUCTS = [")
    end = src.index("        for prod in DEFAULT_PRODUCTS:", start)
    block = src[start:end]
    block = block.replace(f'"{product}", ', "")
    block = block.replace(f'"{product}",', "")
    return src[:start] + block + src[end:]


def set_product_clip(src: str, product: str, clip: int) -> str:
    marker = f'            "{product}": {{'
    start = src.index(marker)
    end = src.index("            },", start)
    block = src[start:end]
    if '"CLIP_SIZE":' not in block:
        raise ValueError(f"{product} has no CLIP_SIZE")
    block2 = block.replace('"CLIP_SIZE": 2,', f'"CLIP_SIZE": {clip},')
    if block2 == block:
        raise ValueError(f"{product} did not have CLIP_SIZE 2")
    return src[:start] + block2 + src[end:]


def remove_product_clip(src: str, product: str) -> str:
    marker = f'            "{product}": {{'
    start = src.index(marker)
    end = src.index("            },", start)
    block = src[start:end]
    block2 = block.replace('                "CLIP_SIZE": 2,\n', "")
    return src[:start] + block2 + src[end:]


def main():
    base = BASE.read_text()
    variants = []

    variants.append(("baseline", base))
    variants.append(("all_clip2_to_3", all_clip2_to(base, 3)))
    variants.append(("skip_pebbles_xs", skip_pebbles_xs(base)))

    c = skip_pebbles_xs(all_clip2_to(base, 3))
    variants.append(("clip3_skip_xs", c))
    variants.append(("clip3_skip_xs_skip_panel4x4", remove_default_product(c, "PANEL_4X4")))
    variants.append(("clip3_skip_xs_skip_panel4x4_mint", remove_default_product(remove_default_product(c, "PANEL_4X4"), "OXYGEN_SHAKE_MINT")))

    selective = base
    for product in CLIP2_PRODUCTS:
        if product != "GALAXY_SOUNDS_PLANETARY_RINGS":
            selective = remove_product_clip(selective, product)
    variants.append(("selective_noclip_keep_pr_clip2", selective))
    variants.append(("selective_noclip_skip_xs", skip_pebbles_xs(selective)))
    variants.append(("selective_noclip_skip_xs_no_panel4x4", remove_default_product(skip_pebbles_xs(selective), "PANEL_4X4")))
    variants.append(("selective_noclip_skip_xs_no_panel4x4_mint", remove_default_product(remove_default_product(skip_pebbles_xs(selective), "PANEL_4X4"), "OXYGEN_SHAKE_MINT")))

    pr_clip1 = set_product_clip(base, "GALAXY_SOUNDS_PLANETARY_RINGS", 1)
    variants.append(("only_pr_clip1", pr_clip1))
    variants.append(("selective_noclip_pr_clip1_skip_xs", skip_pebbles_xs(pr_clip1 if False else set_product_clip(selective, "GALAXY_SOUNDS_PLANETARY_RINGS", 1))))

    for product in CLIP2_PRODUCTS:
        variants.append((f"only_{product}_clip3", set_product_clip(base, product, 3)))
    for product in CLIP2_PRODUCTS:
        variants.append((f"only_{product}_noclip", remove_product_clip(base, product)))

    results = []
    for label, src in variants:
        r = run_src(src, label)
        results.append(r)
        print(f"{label:<44} {r['total']:>10,} days={r['by_day']}", flush=True)

    base_total = results[0]["total"]
    print("\nSorted:")
    for r in sorted(results, key=lambda x: x["total"], reverse=True):
        print(f"{r['label']:<44} {r['total']:>10,} delta={r['total'] - base_total:+,}")


if __name__ == "__main__":
    main()
