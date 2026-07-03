import csv
from pathlib import Path

from r5_experiment import BASE, run_src
from r5_param_sweep_new import parse_takes, patch_const, patch_takes, take_label


SCAN = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"


CANDIDATE_KEYS = [
    ("SLEEP_POD_POLYESTER", "PEBBLES_XL", 200, -1),
    ("PANEL_2X4", "ROBOT_DISHES", 150, +1),
    ("PANEL_1X2", "ROBOT_MOPPING", 150, +1),
    ("ROBOT_IRONING", "MICROCHIP_CIRCLE", 200, -1),
    ("TRANSLATOR_ECLIPSE_CHARCOAL", "SLEEP_POD_SUEDE", 150, +1),
    ("OXYGEN_SHAKE_MINT", "TRANSLATOR_GRAPHITE_MIST", 150, +1),
    ("GALAXY_SOUNDS_SOLAR_WINDS", "PEBBLES_L", 200, +1),
    ("PANEL_2X4", "TRANSLATOR_GRAPHITE_MIST", 150, -1),
    ("GALAXY_SOUNDS_BLACK_HOLES", "SLEEP_POD_LAMB_WOOL", 200, +1),
    ("MICROCHIP_CIRCLE", "PANEL_2X2", 200, -1),
    ("PANEL_1X2", "UV_VISOR_YELLOW", 200, +1),
]


def candidate_map():
    out = {}
    with SCAN.open() as f:
        for row in csv.DictReader(f):
            key = (row["leader"], row["follower"], int(row["horizon"]), int(row["eff_sign"]))
            out[key] = float(row["mean"])
    return out


def mk_take(key, means):
    leader, follower, horizon, sign = key
    return leader, follower, horizon, sign, means.get(key, 0.0)


def run(label, src, baseline):
    r = run_src(src, label, timeout=260)
    print(f"{label:<72} {r['total']:>10,} delta={r['total'] - baseline:+,} days={r['by_day']}", flush=True)
    return r


def main():
    base_src = BASE.read_text()
    _, _, base_takes = parse_takes(base_src)
    means = candidate_map()

    base = run_src(base_src, "base", timeout=260)
    baseline = base["total"]
    print(f"{'base':<72} {baseline:>10,} days={base['by_day']}")

    late_src = patch_const(base_src, "EOD_BT_TS", 999_900)
    late = run("eod_999900", late_src, baseline)

    current_src = late_src
    current_takes = list(base_takes)
    current_total = late["total"]
    scored = []

    print("\nSingle additions on late EOD:")
    for key in CANDIDATE_KEYS:
        take = mk_take(key, means)
        if (take[0], take[1], take[2], take[3]) in {(a, b, h, s) for a, b, h, s, _ in current_takes}:
            continue
        trial_src = patch_takes(late_src, base_takes + [take])
        r = run("late_add_" + take_label(take), trial_src, current_total)
        scored.append((r["total"] - current_total, take, r))

    print("\nSingle removals on late EOD:")
    removals = []
    for i, take in enumerate(base_takes):
        trial = base_takes[:i] + base_takes[i + 1:]
        r = run(f"late_remove_{i:02d}_{take_label(take)}", patch_takes(late_src, trial), current_total)
        removals.append((r["total"] - current_total, i, take, r))

    print("\nGreedy additions on late EOD:")
    for delta0, take, _ in sorted(scored, key=lambda x: x[0], reverse=True):
        if delta0 <= 0:
            continue
        trial_takes = current_takes + [take]
        r = run("greedy_add_" + take_label(take), patch_takes(late_src, trial_takes), current_total)
        delta = r["total"] - current_total
        if delta > 0:
            current_takes = trial_takes
            current_total = r["total"]
            current_src = patch_takes(late_src, current_takes)

    print("\nGreedy removals after additions:")
    changed = True
    while changed:
        changed = False
        best = None
        for i, take in enumerate(current_takes):
            trial = current_takes[:i] + current_takes[i + 1:]
            r = run_src(patch_takes(late_src, trial), "remove_probe", timeout=260)
            delta = r["total"] - current_total
            if best is None or delta > best[0]:
                best = (delta, i, take, r)
        if best and best[0] > 0:
            delta, i, take, r = best
            print(f"REMOVE {take_label(take):<60} new_total={r['total']:,} step={delta:+,}", flush=True)
            current_takes = current_takes[:i] + current_takes[i + 1:]
            current_total = r["total"]
            changed = True

    print("\nFinal combo:")
    final = run_src(patch_takes(late_src, current_takes), "final_combo", timeout=260)
    print(f"final_total={final['total']:,} days={final['by_day']} delta_vs_base={final['total'] - baseline:+,}")
    print("takes:")
    for take in current_takes:
        print(" ", take)


if __name__ == "__main__":
    main()
