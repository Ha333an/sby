#!/bin/bash
set -e
# All tasks are run at once, so only do this for one of the test targets
if [ "$TASK" != good ]; then exit 0; fi

# fake solver that never finishes
solver=$(mktemp)
trap 'rm -f "$solver"' EXIT
printf '#!/bin/sh\nexec sleep 60\n' > $solver
chmod +x $solver

for mode in "" --sequential; do
    rc=0
    output=$(ITP_BMC=$solver python3 $SBY_MAIN $mode --prefix report_all -f $SBY_FILE 2>&1) || rc=$?
    echo "$output"
    test $rc != 0
    ! echo "$output" | grep "sby.*Traceback" || exit 1
    overview=$(echo "$output" | sed -n '/Overview of all tasks:/,$p')
    # an error in one task doesn't prevent the others from running
    echo "$overview" | grep -qE ' good +PASS +[0-9:]+$'
    echo "$overview" | grep -qE ' bad +FAIL +[0-9:]+  failed: t\.a_(lim|two) \(step [0-9]+\)'
    echo "$overview" | grep -qE ' badsyntax +ERROR +[0-9:]+  base: test.sv:[0-9]+: syntax error'
    echo "$overview" | grep -qE ' broken +ERROR +[0-9:]+  Unused option: foo$'
    echo "$overview" | grep -qE ' badcover +FAIL +[0-9:]+  unreached: t\.c_no$'
    echo "$overview" | grep -qE ' unproven +UNKNOWN +[0-9:]+  no counterexample found, but the induction failed$'
    echo "$overview" | grep -qE ' slowone +TIMEOUT +[0-9:]+$'
    echo "$overview" | grep -qE ' nosolver +ERROR +[0-9:]+  engine_0: Engine terminated without status: .+'
    echo "$overview" | grep -qE ' err_ok +ERROR \(expected\) +[0-9:]+  Unused option: foo$'
    echo "$output" | grep -qE '\[report_all_broken\] summary: ERROR: Unused option: foo'
done

status=$(python3 $SBY_MAIN --taskstatus report_all)
echo "$status" | grep -q "slowone TIMEOUT"
echo "$status" | grep -q "badsyntax ERROR"
