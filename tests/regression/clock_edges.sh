#!/bin/bash
set -e
case $TASK in
	two|two_cover) edges="2 .*posedge clk_[ab], posedge clk_[ab].*'multiclock on', or" ;;
	edges)         edges="2 .*(posedge clk, negedge clk|negedge clk, posedge clk).*'multiclock on'\.$" ;;
	memory)        edges="2 .*posedge (rd|wr)_clk, posedge (rd|wr)_clk" ;;
	gated)         edges="2 .*(posedge clk, posedge clk_en|posedge clk_en, posedge clk)\)" ;;
	submodule)     edges="2 .*posedge r\.r\.clk" ;;
esac
rc=0
python3 $SBY_MAIN -f $SBY_FILE $TASK || rc=$?
if [ -z "$edges" ]; then
	exit $rc
fi
test $rc = 16
grep -qE "ERROR: The design uses $edges" $WORKDIR/logfile.txt
