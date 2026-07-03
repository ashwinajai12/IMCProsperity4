from r5_experiment import BASE, run_src


def replace_block(src: str, start_marker: str, end_marker: str, replacement: str) -> str:
    start = src.index(start_marker)
    end = src.index(end_marker, start)
    return src[:start] + replacement + src[end:]


def remove_dict_entries(src: str, entries: list[str]) -> str:
    out = src
    for entry in entries:
        out = out.replace(entry, "")
    return out


def main():
    base = BASE.read_text()
    variants = []

    variants.append(("baseline", base))

    no_tox = base.replace(
        '''TOXICITY_FILTERS = {
    # regime_ev_matrix.csv: bid-heavy SQUARE fills are great on buys, toxic on sells.
    "MICROCHIP_SQUARE": {"PULL_SELL_ABOVE": 0.80},
}''',
        "TOXICITY_FILTERS = {}",
    )
    variants.append(("no_square_toxicity", no_tox))

    no_default_padding = replace_block(
        base,
        "        DEFAULT_PADDING = {",
        "        DEFAULT_PRODUCTS = [",
        "        DEFAULT_PADDING = {}\n",
    )
    variants.append(("no_default_padding", no_default_padding))

    unskip_bleeders = remove_dict_entries(
        base,
        [
            '            "ROBOT_MOPPING": 999,\n',
            '            "TRANSLATOR_SPACE_GRAY": 999,\n',
            '            "ROBOT_VACUUMING": 999,\n',
            '            "TRANSLATOR_GRAPHITE_MIST": 999,\n',
        ],
    )
    variants.append(("unskip_bleeders_keep_soft_padding", unskip_bleeders))

    remove_soft_padding = remove_dict_entries(
        base,
        [
            '            "PANEL_1X2": 1,\n',
            '            "SLEEP_POD_LAMB_WOOL": 1,\n',
            '            "UV_VISOR_MAGENTA": 1,\n',
            '            "GALAXY_SOUNDS_SOLAR_FLAMES": 3,\n',
        ],
    )
    variants.append(("remove_soft_padding_keep_skips", remove_soft_padding))

    # PEBBLES variants.
    variants.append(("pebbles_quote_m_l_pad2_clip3", base
        .replace('"PEBBLES_M":  999, # Skip', '"PEBBLES_M":  2,   # Quote')
        .replace('"PEBBLES_L":  999, # Skip', '"PEBBLES_L":  2,   # Quote')
        .replace("PEBBLES_CLIP_SIZE = 10", "PEBBLES_CLIP_SIZE = 3")
    ))
    variants.append(("pebbles_quote_m_l_pad2_clip10", base
        .replace('"PEBBLES_M":  999, # Skip', '"PEBBLES_M":  2,   # Quote')
        .replace('"PEBBLES_L":  999, # Skip', '"PEBBLES_L":  2,   # Quote')
    ))
    variants.append(("pebbles_all_zero_clip10", base
        .replace('"PEBBLES_XS": -1,  # Penny', '"PEBBLES_XS":  0,  # Join')
        .replace('"PEBBLES_S":  -1,  # Penny', '"PEBBLES_S":   0,  # Join')
        .replace('"PEBBLES_M":  999, # Skip', '"PEBBLES_M":   0,  # Join')
        .replace('"PEBBLES_L":  999, # Skip', '"PEBBLES_L":   0,  # Join')
    ))
    variants.append(("pebbles_skip_xs", base.replace('"PEBBLES_XS": -1,  # Penny', '"PEBBLES_XS": 999, # Skip')))

    # Microchip and Galaxy clip/trend variants.
    variants.append(("microchip_no_clip", base
        .replace('                "CLIP_SIZE": 2,\n', '')
    ))
    variants.append(("microchip_clip5", base
        .replace('"CLIP_SIZE": 2,', '"CLIP_SIZE": 5,')
    ))
    variants.append(("raspberry_no_clip", base.replace('                "CLIP_SIZE": 5,\n', '')))

    results = []
    for label, src in variants:
        r = run_src(src, label)
        results.append(r)
        print(f"{label:<34} {r['total']:>10,}  days={r['by_day']}")

    print("\nSorted:")
    for r in sorted(results, key=lambda x: x["total"] if x["total"] is not None else -10**18, reverse=True):
        delta = r["total"] - results[0]["total"]
        print(f"{r['label']:<34} {r['total']:>10,}  delta={delta:+,}")


if __name__ == "__main__":
    main()
