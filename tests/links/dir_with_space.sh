#!/bin/bash
set -e
testdir=$(mktemp -d)
trap 'rm -rf "$testdir"' EXIT
mkdir "$testdir/a dir"
cp $SBY_FILE "$testdir/a dir"
python3 $SBY_MAIN -f "$testdir/a dir/$SBY_FILE" $TASK
test -e "$testdir/a dir/$WORKDIR/engine_0/trace.vcd"
