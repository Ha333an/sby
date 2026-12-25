#!/bin/bash
# An assertion whose induction fails is open, not failed
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK
xml=$WORKDIR/$(basename $WORKDIR).xml
status() {
    python3 $SBY_MAIN --statusfmt jsonl $WORKDIR | python3 -c '
import json, sys
last = {}
for line in sys.stdin:
    row = json.loads(line)
    # both tasks use the same database
    if row["task_name"] == sys.argv[2]:
        last[row["name"].split(".")[-1].strip("\"]\\")] = row["status"]
print(last.get(sys.argv[1]))' $1 $TASK
}
none() {
    if grep "$1" $2; then exit 1; fi
}
none "failed assertion .*a_ind" $WORKDIR/logfile.txt
none "<failure .*top.sv:10" $xml
case $TASK in
fail)
    # the induction may be stopped before it has a result
    grep -q "failed assertion .*a_real" $WORKDIR/FAIL
    [ "$(status a_real)" = FAIL ]
    [ "$(status a_ind)" != FAIL ]
    ;;
unknown)
    grep -q "failed induction for assertion .*a_ind" $WORKDIR/UNKNOWN
    none "failed assertion" $WORKDIR/logfile.txt
    [ "$(status a_ind)" = UNKNOWN ]
    ;;
esac
