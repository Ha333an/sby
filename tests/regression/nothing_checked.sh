#!/bin/bash
set -e
# the result is not enough: tell if nothing was checked, or not everything
case $TASK in
	bmc|prove)    expected="The design has no assertions: mode $TASK checks nothing." ;;
	cover)        expected="The design has no cover statements: mode cover checks nothing." ;;
	cover_assert) expected="The design has no cover statements and no assertions: mode cover checks nothing." ;;
	*_live)       expected="The design has no assertions: mode ${TASK%_live} checks nothing.
Mode ${TASK%_live} does not check the liveness properties (1), use mode live for them." ;;
	live_only|bmc_assert) expected="" ;;
	live_assert)  expected="Mode live assumes that the assertions (1) hold, use mode bmc or prove to check them." ;;
esac
python3 $SBY_MAIN -f $SBY_FILE $TASK
test "$(tr -d '\r' < $WORKDIR/logfile.txt | sed -n 's/.*summary: WARNING: //p')" = "$expected"
