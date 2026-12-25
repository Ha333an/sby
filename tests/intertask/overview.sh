#!/bin/bash
set -e
# All tasks are run at once, so only do this for one of the test targets
if [ "$TASK" != good ]; then exit 0; fi

for mode in "" --sequential; do
    rc=0
    output=$(python3 $SBY_MAIN $mode --prefix overview_all -f $SBY_FILE) || rc=$?
    echo "$output"
    test $rc = 3
    overview=$(echo "$output" | sed -n '/Overview of all tasks:/,$p')
    echo "$overview" | grep -qE ' good +PASS +[0-9]+:[0-9]{2}:[0-9]{2}$'
    echo "$overview" | grep -qE ' known_bug +FAIL \(expected\) +[0-9]+:'
    echo "$overview" | grep -qE ' bad +FAIL +[0-9]+:'
    echo "$overview" | grep -qE ' surprise +PASS \(unexpected\) +[0-9]+:'
    echo "$overview" | grep -q "The following tasks failed: \['bad', 'surprise'\]"
done

# no overview for a single task
output=$(python3 $SBY_MAIN --prefix overview_all -f $SBY_FILE good)
! echo "$output" | grep "Overview of all tasks" || exit 1
