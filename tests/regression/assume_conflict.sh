#!/bin/bash
set -e
python3 $SBY_MAIN -f $SBY_FILE $TASK
conflict="WARNING: The assumptions contradict each other in step 4"
case $TASK in
	pdr|bmc3|btormc)
		grep -q "$conflict" $WORKDIR/logfile.txt
		grep -q "ERROR instead of PASS" $WORKDIR/logfile.txt ;;
	induction)
		grep -q "$conflict" $WORKDIR/logfile.txt ;;
	no_check|no_conflict|no_assume)
		! grep -q "contradict" $WORKDIR/logfile.txt ;;
esac
[ $TASK != no_assume ] || [ ! -e $WORKDIR/assume_check ]
