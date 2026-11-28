#!/bin/bash
# Capture README screenshots with headless Edge. Usage: bash scripts/capture_screenshots.sh (API and frontend must be running; edit E and the forecast id to your own runs)
EDGE="/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/docs/images"
PROFILE="$ROOT/storage/edge_profile"
B=http://localhost:5173
shot() { # name url height
  "$EDGE" --headless=new --disable-gpu --hide-scrollbars --user-data-dir="$PROFILE" \
    --window-size=1600,$3 --virtual-time-budget=25000 --screenshot="$OUT/$1.png" "$B$2" >/dev/null 2>&1
  echo "$1 $(stat -c %s "$OUT/$1.png" 2>/dev/null)"
}
E=e_5fd3408b
shot home / 1250
shot data_map "/data/builtin?tab=map" 1000
shot data_patterns "/data/builtin?tab=patterns" 1350
shot data_load "/data/builtin?tab=load" 1200
shot data_effects "/data/builtin?tab=effects" 1200
shot data_quality "/data/builtin?tab=quality" 1150
shot new_experiment /experiments/new 1000
shot results_overview "/experiments/$E" 1400
shot results_errors "/experiments/$E?tab=errors" 1500
shot results_uncertainty "/experiments/$E?tab=uncertainty" 1200
shot results_robustness "/experiments/$E?tab=robustness" 1500
shot results_cost "/experiments/$E?tab=cost" 1100
shot results_explain "/experiments/$E?tab=explain" 1500
shot compare "/compare?ids=e_72303fff,e_5fd3408b" 1500
shot forecast /forecast/f_9e4fd9cb 1400
shot capacity /capacity 1500
shot anomalies /anomalies 1400
shot methodology "/methodology?tab=data" 1100
shot methodology_eval "/methodology?tab=eval" 1300
shot methodology_models "/methodology?tab=models" 1300
