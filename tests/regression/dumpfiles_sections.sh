#!/bin/bash
set -e
# all [files] sections are used
test "$(python3 $SBY_MAIN --dumpfiles $SBY_FILE $TASK | tr -d '\r' | xargs)" = "first.v second.v$(test $TASK = b && echo ' only_b.v')"
# only the information of the given tasks
tasks() { python3 -c 'import json, sys; print(*json.load(sys.stdin))' | tr -d '\r'; }
test "$(python3 $SBY_MAIN --dumptaskinfo $SBY_FILE $TASK | tasks)" = "$TASK"
test "$(python3 $SBY_MAIN --dumptaskinfo $SBY_FILE c a | tasks)" = "c a"
test "$(python3 $SBY_MAIN --dumptaskinfo $SBY_FILE | tasks)" = "a b c"
