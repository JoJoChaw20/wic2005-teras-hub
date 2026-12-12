#!/bin/sh
# C1 tests: every intent example goes through automation/validate.py (YANG + preflight).
# good*.yaml must be accepted, bad-*.yaml rejected. Run from anywhere:
#     sh tests/run_c1_tests.sh
cd "$(dirname "$0")/.."
fail=0
for f in intent/examples/*.yaml; do
  python3 automation/validate.py "$f" > /tmp/c1-verdict.txt 2>&1
  got=$?
  case "$(basename "$f")" in
    good*) want=0 ;;
    *)     want=1 ;;
  esac
  if [ "$got" -eq "$want" ]; then result=ok; else result=WRONG; fail=1; fi
  why=$(grep -m1 -E 'libyang err|preflight:' /tmp/c1-verdict.txt | sed 's/libyang err : //' | cut -c1-90)
  printf '%-5s %-34s %s\n' "$result" "$(basename "$f")" "$why"
done
python3 tests/test_fingerprint.py || fail=1
[ "$fail" -eq 0 ] && echo "All C1 tests behaved as expected." || echo "Some C1 tests did NOT behave as expected."
exit $fail
