#!/bin/bash
# the option vacuity names assertions whose condition is never true
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK > $WORKDIR.log || { cat $WORKDIR.log; exit 1; }
cat $WORKDIR.log
found() { grep -q "summary: *$1 at vacuity.sv:[0-9.-]*: $2\$" $WORKDIR.log; }
if [ $TASK = error ]; then
	grep -q "vacuity: FAIL instead of PASS" $WORKDIR.log
fi
case $TASK in
warn|error)
	found never_seven "its condition can never be true"
	found ruled_out "its condition can never be true, because of the assumptions"
	grep -q "vacuity: 5 assertions, 2 with a reachable condition, 1 without a condition to examine, 2 which may check nothing" $WORKDIR.log ;;
clean)
	grep -q "vacuity: 3 assertions, 2 with a reachable condition, 1 without a condition to examine$" $WORKDIR.log ;;
contra)
	! grep -q "with a reachable condition, [0-9]* without a condition to examine$" $WORKDIR.log ;;
off)
	! grep -q vacuity $WORKDIR.log
	[ ! -e $WORKDIR/vacuity ] ;;
esac
