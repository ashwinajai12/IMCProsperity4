#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

run() {
    OUT=$(prosperity3bt 493709_hgpair.py 4 --data imc-prosperity-4/data --no-out --no-progress 2>&1)
    HG=$(echo "$OUT" | grep "^HYDROGEL_PACK:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    TOTAL=$(echo "$OUT" | grep "^Total profit:" | tail -1 | awk -F: '{gsub(/[, ]/,"",$2); print $2}')
    echo "  $1  HG=${HG}  Total=${TOTAL}"
}

echo "baseline (combo, no pair):  HG=185,060  Total=356,489"
echo

echo "=== Disabled (sanity = baseline) ==="
sed -i '' "s/^ENABLE_HG_PAIR_AGGRO.*/ENABLE_HG_PAIR_AGGRO = False/" 493709_hgpair.py
run "disabled"

sed -i '' "s/^ENABLE_HG_PAIR_AGGRO.*/ENABLE_HG_PAIR_AGGRO = True/" 493709_hgpair.py
echo
echo "=== Sweep HG_PAIR_SCALE (entry=1.5, dev=0.04, size=50) ==="
for SCALE in 0.5 1.0 1.5 2.5 5.0; do
    sed -i '' "s/^HG_PAIR_SCALE.*/HG_PAIR_SCALE        = ${SCALE}/" 493709_hgpair.py
    run "scale=${SCALE}"
done

echo
echo "=== Sweep HG_AGGRO_ENTRY (scale=1.5, dev=0.04, size=50) ==="
sed -i '' "s/^HG_PAIR_SCALE.*/HG_PAIR_SCALE        = 1.5/" 493709_hgpair.py
for ENTRY in 0.5 1.0 1.5 2.0 3.0; do
    sed -i '' "s/^HG_AGGRO_ENTRY.*/HG_AGGRO_ENTRY       = ${ENTRY}/" 493709_hgpair.py
    run "entry=${ENTRY}"
done

echo
echo "=== Sweep HG_DEV_SCALE (pair-only when 0, scale=1.5, entry=1.5, size=50) ==="
sed -i '' "s/^HG_AGGRO_ENTRY.*/HG_AGGRO_ENTRY       = 1.5/" 493709_hgpair.py
for DEV in 0.0 0.02 0.04 0.08; do
    sed -i '' "s/^HG_DEV_SCALE.*/HG_DEV_SCALE         = ${DEV}/" 493709_hgpair.py
    run "dev=${DEV}"
done

echo
echo "=== Reset to defaults ==="
sed -i '' "s/^HG_DEV_SCALE.*/HG_DEV_SCALE         = 0.04/" 493709_hgpair.py
sed -i '' "s/^HG_PAIR_SCALE.*/HG_PAIR_SCALE        = 1.5/" 493709_hgpair.py
sed -i '' "s/^HG_AGGRO_ENTRY.*/HG_AGGRO_ENTRY       = 1.5/" 493709_hgpair.py
sed -i '' "s/^HG_AGGRO_SIZE.*/HG_AGGRO_SIZE        = 50/" 493709_hgpair.py
echo "  defaults restored"
