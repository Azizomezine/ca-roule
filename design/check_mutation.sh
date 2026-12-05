#!/bin/bash
# Mutation proof for the display check: break data.js in a temp copy and require check_screens.sh to FAIL.
# usage: bash design/check_mutation.sh     exit 0 when every mutant is caught
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
CAUGHT=0
for mut in 's/"hits":446/"hits":111/' 's/"mean_per_origin":47.1/"mean_per_origin":0/'; do
  T=$(mktemp -d)
  cp "$HERE/wireframe.html" "$HERE/wireframe.js" "$HERE/data.js" "$HERE/paris.js" "$T/"
  sed -i '' "$mut" "$T/data.js"
  if cmp -s "$HERE/data.js" "$T/data.js"; then echo "mutation $mut changed nothing"; rm -rf "$T"; exit 1; fi
  if bash "$HERE/check_screens.sh" "$T" > "$T/out.txt" 2>&1; then echo "NOT CAUGHT  $mut"; else echo "caught      $mut: $(grep -m1 FAIL "$T/out.txt" | cut -c1-140)"; CAUGHT=$((CAUGHT + 1)); fi
  rm -rf "$T"
done
echo "$CAUGHT of 2 mutants caught"
[ "$CAUGHT" -eq 2 ]
