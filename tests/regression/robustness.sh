#!/bin/bash
set -e
rc=0
python3 $SBY_MAIN -f $SBY_FILE $TASK || rc=$?
log=$WORKDIR/logfile.txt
case $TASK in
bad_int)
    test $rc != 0
    grep -q "ERROR: Invalid value 'abc' for integer option depth" $log
    ;;
bad_option)
    test $rc != 0
    grep -qF 'ERROR: Unused option: caf\' $log
    grep -qF 'ERROR: Unused option: caf' $WORKDIR/ERROR
    ;;
early_timeout)
    # timeout before the properties of the design are known
    test $rc = 0
    test -e $WORKDIR/TIMEOUT
    ;;
step0)
    test $rc = 0
    grep -q "failed assertion .* step 0" $WORKDIR/FAIL
    python3 $SBY_MAIN --statusfmt jsonl $WORKDIR | grep -q '"depth": 0'
    ;;
xml_names)
    test $rc = 0
    python3 -c 'import sys, xml.dom.minidom as m; m.parse(sys.argv[1])' $WORKDIR/$WORKDIR.xml
    ;;
encoding)
    test $rc = 0
    # the bytes are kept in the files and escaped in the log
    printf 'caf\351\n' | cmp -n 5 - $WORKDIR/src/latin1.txt
    grep -qF 'caf\xe9' $log
    # the last line doesn't end with a newline
    grep -q 'base: last line' $log
    ;;
esac
