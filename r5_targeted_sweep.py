from r5_candidate_sweep import (
    CLIP2_PRODUCTS,
    all_clip2_to,
    remove_default_product,
    remove_product_clip,
    set_product_clip,
    skip_pebbles_xs,
)
from r5_experiment import BASE, run_src


def run(label: str, src: str, baseline: int) -> int:
    r = run_src(src, label)
    print(f"{label:<48} {r['total']:>10,} delta={r['total'] - baseline:+,} days={r['by_day']}", flush=True)
    return r["total"]


def main():
    base = BASE.read_text()
    baseline = run_src(base, "baseline")["total"]
    print(f"{'baseline':<48} {baseline:>10,}")

    clip3_skip_xs = skip_pebbles_xs(all_clip2_to(base, 3))
    selective = base
    for product in CLIP2_PRODUCTS:
        if product != "GALAXY_SOUNDS_PLANETARY_RINGS":
            selective = remove_product_clip(selective, product)

    variants = [
        ("clip3_skip_xs", clip3_skip_xs),
        ("clip3_skip_xs_no_panel4x4", remove_default_product(clip3_skip_xs, "PANEL_4X4")),
        ("clip3_skip_xs_no_panel4x4_mint", remove_default_product(remove_default_product(clip3_skip_xs, "PANEL_4X4"), "OXYGEN_SHAKE_MINT")),
        ("selective_noclip_keep_pr_clip2", selective),
        ("selective_noclip_skip_xs", skip_pebbles_xs(selective)),
        ("selective_noclip_skip_xs_no_panel4x4", remove_default_product(skip_pebbles_xs(selective), "PANEL_4X4")),
        ("selective_noclip_skip_xs_no_panel4x4_mint", remove_default_product(remove_default_product(skip_pebbles_xs(selective), "PANEL_4X4"), "OXYGEN_SHAKE_MINT")),
        ("only_pr_clip1", set_product_clip(base, "GALAXY_SOUNDS_PLANETARY_RINGS", 1)),
        ("selective_noclip_pr_clip1_skip_xs", skip_pebbles_xs(set_product_clip(selective, "GALAXY_SOUNDS_PLANETARY_RINGS", 1))),
        ("skip_panel4x4_mint_only", remove_default_product(remove_default_product(base, "PANEL_4X4"), "OXYGEN_SHAKE_MINT")),
    ]

    scored = []
    for label, src in variants:
        scored.append((run(label, src, baseline), label))

    print("\nSorted:")
    for total, label in sorted(scored, reverse=True):
        print(f"{label:<48} {total:>10,} delta={total - baseline:+,}")


if __name__ == "__main__":
    main()
