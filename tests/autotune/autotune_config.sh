#!/bin/bash
set -e
config=$(mktemp)
trap 'rm -f "$config"' EXIT
# The file takes precedence over the [autotune] section
echo "presat off" > $config
python3 $SBY_MAIN --autotune --autotune-config $config -f $SBY_FILE
grep -q -- "smtbmc --nopresat boolector" $WORKDIR/logfile.txt
! grep "(smtbmc boolector)" $WORKDIR/logfile.txt || exit 1

echo "wait abc" > $config
! python3 $SBY_MAIN --autotune --autotune-config $config -f $SBY_FILE || exit 1
grep -q "ERROR: autotune configuration file: invalid value 'abc' for autotune option wait" $WORKDIR/logfile.txt
