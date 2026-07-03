import csv
from pathlib import Path

from r5_experiment import BASE, run_src
from r5_param_sweep_new import parse_takes, patch_const, patch_takes, take_label


SCAN = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"


CANDIDATE_KEYS = [
    ("PEBBLES_XL", "PEBBLES_XS", 100, +1),
    ("PEBBLES_XL", "PEBBLES_XS", 150, +1),
    ("TRANSLATOR_GRAPHITE_MIST", "TRANSLATOR_ECLIPSE_CHARCOAL", 200, +1),
    ("SLEEP_POD_POLYESTER", "SLEEP_POD_NYLON", 200, +1),
    ("OXYGEN_SHAKE_EVENING_BREATH", "OXYGEN_SHAKE_MINT", 200, -1),
    ("MICROCHIP_OVAL", "MICROCHIP_TRIANGLE", 200, +1),
    ("MICROCHIP_OVAL", "MICROCHIP_TRIANGLE", 150, +1),
    ("TRANSLATOR_GRAPHITE_MIST", "TRANSLATOR_ECLIPSE_CHARCOAL", 150, +1),
    ("PEBBLES_S", "PEBBLES_M", 200, -1),
    ("MICROCHIP_SQUARE", "MICROCHIP_TRIANGLE", 200, -1),
    ("PANEL_2X2", "PANEL_4X4", 200, -1),
    ("ROBOT_LAUNDRY", "ROBOT_IRONING", 150, -1),
]


def means():
    out = {}
    with SCAN.open() as f:
        for row in csv.DictReader(f):
            key = (row["leader"], row["follower"], int(row["horizon"]), int(row["eff_sign"]))
            out[key] = float(row["mean"])
    return out


def mk_take(key, m):
    a, b, h, s = key
    return a, b, h, s, m.get(key, 0.0)


def run(label, src, baseline):
    r = run_src(src, label, timeout=260)
    print(f"{label:<72} {r['total']:>10,} delta={r['total'] - baseline:+,} days={r['by_day']}", flush=True)
    return r


def main():
    base_src = BASE.read_text()
    _, _, base_takes = parse_takes(base_src)
    current = run_src(base_src, "current", timeout=260)
    print(f"{'current':<72} {current['total']:>10,} days={current['by_day']}")

    size2_src = patch_const(base_src, "LEADLAG_SIZE", 2)
    size2 = run("size2", size2_src, current["total"])
    run("size3", patch_const(base_src, "LEADLAG_SIZE", 3), current["total"])
    run("size2_z2p1", patch_const(size2_src, "LEADLAG_Z_ENTRY", 2.1), size2["total"])
    run("size2_z2p2", patch_const(size2_src, "LEADLAG_Z_ENTRY", 2.2), size2["total"])
    run("size2_z1p9", patch_const(size2_src, "LEADLAG_Z_ENTRY", 1.9), size2["total"])

    m = means()
    scored = []
    print("\nSingle additions on size2:")
    for key in CANDIDATE_KEYS:
        take = mk_take(key, m)
        trial = patch_takes(size2_src, base_takes + [take])
        r = run("size2_add_" + take_label(take), trial, size2["total"])
        scored.append((r["total"] - size2["total"], take, r))

    print("\nGreedy additions on size2:")
    current_takes = list(base_takes)
    current_total = size2["total"]
    for delta0, take, _ in sorted(scored, key=lambda x: x[0], reverse=True):
        if delta0 <= 0:
            continue
        trial_takes = current_takes + [take]
        r = run("greedy_size2_add_" + take_label(take), patch_takes(size2_src, trial_takes), current_total)
        delta = r["total"] - current_total
        if delta > 0:
            current_takes = trial_takes
            current_total = r["total"]

    final = run_src(patch_takes(size2_src, current_takes), "size2_final", timeout=260)
    print(f"\nsize2_final={final['total']:,} days={final['by_day']} delta_vs_current={final['total'] - current['total']:+,}")
    for take in current_takes:
        print(" ", take)


if __name__ == "__main__":
    main()
