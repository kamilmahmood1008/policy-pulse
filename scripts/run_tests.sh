#!/bin/bash
# Run every test file; print FAIL lines and the tail of failing output.
cd "$(dirname "$0")/.." || exit 1
rc=0
for t in tests/test_*.py; do
  out=$(.venv/bin/python "$t" 2>&1) && echo "ok   $t" || { echo "FAIL $t"; echo "$out" | tail -15; rc=1; }
done
.venv/bin/python scripts/secret_scan.py || rc=1
exit $rc
