#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

sed -i '' 's/^ENABLE_VEV_NARROW_LOGIC.*/ENABLE_VEV_NARROW_LOGIC      = True/' 395824_obiopt.py

for BIAS in 0.0 0.1 0.2 0.3 0.5 0.8 1.0 1.5 2.0; do
    sed -i '' "s/^VEV_NARROW_MID_BIAS.*/VEV_NARROW_MID_BIAS          = $BIAS/" 395824_obiopt.py
    LINE=$(prosperity3bt 395824_obiopt.py 3 --data imc-prosperity-4/data --no-out --no-progress 2>&1 | grep "^Total profit:" | tail -1)
    echo "vev_narrow bias=$BIAS  $LINE"
done

# Reset
sed -i '' 's/^ENABLE_VEV_NARROW_LOGIC.*/ENABLE_VEV_NARROW_LOGIC      = False/' 395824_obiopt.py
sed -i '' 's/^VEV_NARROW_MID_BIAS.*/VEV_NARROW_MID_BIAS          = 0.3/' 395824_obiopt.py
