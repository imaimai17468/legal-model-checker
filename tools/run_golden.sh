#!/usr/bin/env bash
# Regenerate the golden result files under reports/golden/ (offline).
set -euo pipefail
cd "$(dirname "$0")/.."
out=reports/golden
mkdir -p "$out"
uv run lmc check models/synthetic/benefit-adjustment.json --suite checks/synthetic/benefit-adjustment.json --ci --format json --output "$out/synthetic-benefit-adjustment.json" >/dev/null
uv run lmc check models/synthetic/progressive-tax.json --suite checks/synthetic/progressive-tax.json --ci --format json --output "$out/synthetic-progressive-tax.json" >/dev/null
for v in before after; do
  uv run lmc check "models/child-support/$v-2021-03.json" --suite checks/child-support/structural.json --ci --format json --output "$out/child-support-$v-structural.json" >/dev/null
done
for v in before after; do
  uv run lmc check "models/child-support/$v-2021-03.json" --suite checks/child-support/multi-child.json --ci --format json --output "$out/child-support-$v-multi-child.json" >/dev/null
done
uv run lmc check models/child-support/after-2021-03.json --suite checks/child-support/temporal.json --ci --format json --output "$out/child-support-after-temporal.json" >/dev/null
uv run lmc diff models/child-support/before-2021-03.json models/child-support/after-2021-03.json --suite checks/child-support/amendment.json --mode controlled --ci --format json --output "$out/child-support-amendment-controlled.json" >/dev/null
uv run lmc diff models/child-support/before-2021-03.json models/child-support/after-2021-03.json --suite checks/child-support/amendment.json --mode historical --ci --format json --output "$out/child-support-amendment-historical.json" >/dev/null
echo "golden results written to $out"
