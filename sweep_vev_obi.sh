#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

for SCALE in 0.0 0.1 0.2 0.3 0.4 0.6 1.0 1.5; do
    sed -i '' "s/^VEV_OBI_DELTA_SCALE = .*/VEV_OBI_DELTA_SCALE = $SCALE/" 395824_obiopt.py
    TOTAL=$(prosperity3bt 395824_obiopt.py 3 --data imc-prosperity-4/data --no-out --no-progress 2>&1 | grep "^Total profit:" | tail -1)
    echo "scale=$SCALE  $TOTAL"
done
