#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

run() {
    OUT=$(prosperity3bt 493709_vefnudge.py 4 --data imc-prosperity-4/data --no-out --no-progress 2>&1)
    HG=$(echo "$OUT" | grep "^HYDROGEL_PACK:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    VEF=$(echo "$OUT" | grep "^VELVETFRUIT_EXTRACT:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    TOTAL=$(echo "$OUT" | grep "^Total profit:" | tail -1 | awk -F: '{gsub(/[, ]/,"",$2); print $2}')
    echo "  $1  HG=${HG}  VEF=${VEF}  Total=${TOTAL}"
}

echo "baseline (combo):                  HG=185,060  VEF=107,843  Total=356,489"
echo

echo "=== Disabled (sanity) ==="
sed -i '' "s/^ENABLE_VEF_FOLLOW = .*/ENABLE_VEF_FOLLOW = False/" 493709_vefnudge.py
run "disabled"
sed -i '' "s/^ENABLE_VEF_FOLLOW = .*/ENABLE_VEF_FOLLOW = True/" 493709_vefnudge.py

echo
echo "=== Sweep VEF_FOLLOW_SCALE (cap=200, size=25) ==="
for SCALE in 0.05 0.1 0.2 0.3 0.5 1.0; do
    sed -i '' "s/^VEF_FOLLOW_SCALE = .*/VEF_FOLLOW_SCALE = ${SCALE}/" 493709_vefnudge.py
    run "scale=${SCALE}"
done

echo
echo "=== Sweep VEF_FOLLOW_SIZE (scale=0.1, cap=200) ==="
sed -i '' "s/^VEF_FOLLOW_SCALE = .*/VEF_FOLLOW_SCALE = 0.1/" 493709_vefnudge.py
for SIZE in 5 10 25 50; do
    sed -i '' "s/^VEF_FOLLOW_SIZE  = .*/VEF_FOLLOW_SIZE  = ${SIZE}/" 493709_vefnudge.py
    run "size=${SIZE}"
done

echo
echo "=== Sweep VEF_FOLLOW_CAP (scale=0.1, size=25) ==="
sed -i '' "s/^VEF_FOLLOW_SIZE  = .*/VEF_FOLLOW_SIZE  = 25/" 493709_vefnudge.py
for CAP in 25 50 100 200; do
    sed -i '' "s/^VEF_FOLLOW_CAP   = .*/VEF_FOLLOW_CAP   = ${CAP}/" 493709_vefnudge.py
    run "cap=${CAP}"
done

echo
echo "=== Restore defaults ==="
sed -i '' "s/^VEF_FOLLOW_SCALE = .*/VEF_FOLLOW_SCALE = 0.1/" 493709_vefnudge.py
sed -i '' "s/^VEF_FOLLOW_SIZE  = .*/VEF_FOLLOW_SIZE  = 25/" 493709_vefnudge.py
sed -i '' "s/^VEF_FOLLOW_CAP   = .*/VEF_FOLLOW_CAP   = 200/" 493709_vefnudge.py
echo "  defaults: scale=0.1, size=25, cap=200"
