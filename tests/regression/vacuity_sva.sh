#!/bin/bash
# vacuity for SystemVerilog: |-> together with 'disable iff', and what can't be examined is listed
set -e
if ! yosys -q -p 'help read_slang' 2> /dev/null | grep -q . && ! yosys -p 'help read_slang' | grep -q 'read_slang \['; then
	echo "SKIPPING vacuity_sva: yosys has no read_slang"
	exit 0
fi
python3 $SBY_MAIN -f $SBY_FILE $TASK > $WORKDIR.log || { cat $WORKDIR.log; exit 1; }
cat $WORKDIR.log
grep -q "summary: *deep_dead at vacuity_sva.sv:[0-9.-]*: its condition can never be true\$" $WORKDIR.log
grep -q "summary: *until_it at vacuity_sva.sv:[0-9.-]*: NOT CHECKED, its left side could not be told from the rest\$" $WORKDIR.log
grep -q "vacuity: 3 assertions, 1 with a reachable condition, 0 without a condition to examine, 2 which may check nothing" $WORKDIR.log
