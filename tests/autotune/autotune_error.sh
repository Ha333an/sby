#!/bin/bash
set -e
# An error has to be reported without a stack trace
if python3 $SBY_MAIN --autotune -f $SBY_FILE > autotune_error.txt 2>&1; then
    cat autotune_error.txt
    exit 1
fi
output=$(cat autotune_error.txt)
rm autotune_error.txt
echo "$output"
echo "$output" | grep -q "ERROR: cannot autotune a task with option 'expect timeout'"
if echo "$output" | grep -q "Traceback"; then exit 1; fi
