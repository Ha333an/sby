#!/bin/bash
set -e
# "a, b : in bit" in a file is no task specifier
python3 $SBY_MAIN -f $SBY_FILE $TASK

# several tasks before a colon: an error that says what to do
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
for names in "a,b" "a, b" "a b" "~a b"; do
    printf '[tasks]\na\nb\n[options]\n%s: mode bmc\n[engines]\nsmtbmc\n[script]\nread_verilog x.v\n' "$names" > "$dir/x.sby"
    rc=0
    output=$(python3 $SBY_MAIN -f "$dir/x.sby" $TASK 2>&1) || rc=$?
    test $rc != 0
    echo "$output" | grep -qF "ERROR: Invalid task specifier \"$names:\": only one name is possible"
done
