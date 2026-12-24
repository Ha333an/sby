#!/bin/bash
set -e

# Windows paths can't be used here, so only check which lines are used
files=$(python3 $SBY_MAIN --dumpcfg $SBY_FILE $TASK | tr -d '\r' | sed '1,/\[files\]/d')

if [ "$TASK" = "C" ]; then
    expected='C:\src\first.sv
C:\src\second.sv
d.sv C:\src\fourth.sv
C:\src\fifth.sv'
else
    expected='C:\src\first.sv
C:\src\third.sv'
fi

diff <(echo "$expected") <(echo "$files")
python3 $SBY_MAIN --dumpcfg $SBY_FILE $TASK | grep "read -define TASK_${TASK^^}"
