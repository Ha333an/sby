#!/bin/bash
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK
view=$WORKDIR/engine_0/trace.gtkw
if [ $TASK = none ]; then
    if [ -e $view ] || grep -q "names of enumeration" $WORKDIR/FAIL; then exit 1; fi
    exit 0
fi
grep -qF "with the names of enumeration values: engine_0/trace.gtkw" $WORKDIR/FAIL
grep -qF "[dumpfile] \"$PWD/$WORKDIR/engine_0/trace.vcd\"" $view
grep -qxF "top.data[3:0]" $view
# both states with the same file, translated from binary
[ $(grep -A2 -xF "@2028" $view | grep -cxF "^1 $PWD/$WORKDIR/model/enum_0.txt") = 2 ]
grep -qxF "+{u/state[1:0]} top.u.state[1:0]" $view
grep -qxF "+{v/state[1:0]} top.v.state[1:0]" $view
printf '00 IDLE\n10 LOAD\n11 RUN\n' | cmp - $WORKDIR/model/enum_0.txt
