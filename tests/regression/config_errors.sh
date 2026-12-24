#!/bin/bash
set -e
# fake solver that claims to have a proof, does not depend on its arguments
solver=$(mktemp)
trap 'rm -f "$solver"' EXIT
printf '#!/bin/sh\necho "Fixpoint reached"\n' > $solver
chmod +x $solver

if [ "$TASK" = makeflags ]; then
    # like `make X="it's"`
    export MAKEFLAGS=" -- X=it's"
fi

rc=0
output=$(ITP_BMC=$solver python3 $SBY_MAIN -f $SBY_FILE $TASK 2>&1) || rc=$?
echo "$output"
case $TASK in
depth_zero) error="depth option must be at least 1, but is 0" ;;
depth_negative) error="depth option must be at least 1, but is -3" ;;
skip_all) error="skip option (5) must be less than depth (5)" ;;
*_option) error="Invalid engine options '--unknown " ;;
conflict) error="Conflicting engine results" ;;
expect_spaces|makeflags) test $rc = 0; exit ;;
esac
test $rc != 0
echo "$output" | grep -qF "ERROR: $error"
! echo "$output" | grep "Traceback" || exit 1
