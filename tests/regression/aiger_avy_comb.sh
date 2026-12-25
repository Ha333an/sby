#!/bin/bash
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK
if [ $TASK = comb ]; then
    grep -q "The solver avy crashed" $WORKDIR/ERROR
fi
