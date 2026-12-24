#!/bin/bash
set -e
if [ "$TASK" = "invalid" ]; then
    ! python3 $SBY_MAIN -f $SBY_FILE $TASK
    grep "Unexpected ABC engine option '--keep-going=1'" $WORKDIR/logfile.txt
else
    python3 $SBY_MAIN -f $SBY_FILE $TASK
fi
python3 abc_long_options.py "$(dirname "$SBY_MAIN")"
