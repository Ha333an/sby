#!/bin/bash
set -e
test "$(python3 $SBY_MAIN --dumpfiles $SBY_FILE | tr -d '\r' | xargs)" = "only_a.v only_b.v"
test "$(python3 $SBY_MAIN --dumpfiles $SBY_FILE $TASK | tr -d '\r')" = "only_$TASK.v"
