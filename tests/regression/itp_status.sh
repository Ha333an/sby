#!/bin/bash
set -e
# Check how the output of the solver is interpreted, using a fake solver
solver=$(mktemp)
trap 'rm -f "$solver"' EXIT
case $TASK in
bounded*) output='echo "Safe up to bound $1"' ;;
fixpoint) output='echo "Fixpoint reached"' ;;
cex) output='echo "Counterexample found"; exit 1' ;;
crash) output='kill -SEGV $$' ;;
esac
printf '#!/bin/sh\n%s\n' "$output" > $solver
chmod +x $solver
ITP_BMC=$solver python3 $SBY_MAIN -f $SBY_FILE $TASK
