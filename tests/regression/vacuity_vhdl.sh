#!/bin/bash
# vacuity for VHDL: unnamed assertions, assert statements in processes, eventually!
set -e
if ! yosys -q -m ghdl -p 'help ghdl' > /dev/null 2>&1; then
	echo "SKIPPING vacuity_vhdl: no ghdl plugin"
	exit 0
fi
python3 $SBY_MAIN -f $SBY_FILE $TASK > $WORKDIR.log || { cat $WORKDIR.log; exit 1; }
cat $WORKDIR.log
found() { grep -q "summary: *$1 at quince.vhd:[0-9.-]*: its condition can never be true\$" $WORKDIR.log; }
found assertion
case $TASK in
prove)
	grep -q "vacuity: 2 assertions, 0 with a reachable condition, 0 without a condition to examine, 2 which may check nothing" $WORKDIR.log ;;
live)
	found stall
	grep -q "vacuity: 3 assertions, 0 with a reachable condition, 0 without a condition to examine, 3 which may check nothing" $WORKDIR.log ;;
esac
