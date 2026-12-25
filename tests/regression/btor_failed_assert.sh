#!/bin/bash
# the summary names the failed assertions, also with one bad property for all of them (pono)
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK
FAILED=$(grep "failed assertion" $WORKDIR/FAIL)
echo "$FAILED"
[ $(echo "$FAILED" | wc -l) = 2 ]
echo "$FAILED" | grep -q "top\.s0\..* at btor_failed_assert.sv:5\..* step 6"
echo "$FAILED" | grep -q "top\.x\.y\..* at btor_failed_assert.sv:5\..* step 6"
[ $(python3 $SBY_MAIN $SBY_FILE $TASK --statusfmt csv --latest | grep -c ",ASSERT,FAIL,.*trace.vcd,6") = 2 ]
