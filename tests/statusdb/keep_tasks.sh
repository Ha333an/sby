#!/bin/bash
# running a task again keeps the results of the other tasks of the file
set -e
# all runs in a folder of their own: the tasks have a common database
[ "$TASK" = a ] || exit 0
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
cp $SBY_FILE $DIR; cd $DIR
# separate runs at the same time: each one finds its own results afterwards
for i in 1 2 3; do
	pids=
	for t in a b c; do
		(python3 $SBY_MAIN -f $SBY_FILE $t > log_$t; [ $(python3 $SBY_MAIN $SBY_FILE $t --statusfmt csv --latest | wc -l) = 2 ]) &
		pids="$pids $!"
	done
	for p in $pids; do wait $p; done
done
run() { python3 $SBY_MAIN -f $SBY_FILE "$@" > log || { cat log; exit 1; }; }
entries() { python3 $SBY_MAIN $SBY_FILE --statusfmt csv | tail -n +2 | cut -d, -f2 | sort | tr '\n' ' '; }
check() { [ "$(entries)" = "$1" ] || { echo "line ${BASH_LINENO[0]}: expected '$1', got '$(entries)'"; exit 1; }; }

mkdir second; cp $SBY_FILE second; cd second
run a; check "a "
run b; check "a b "
run b; check "a b "
# the earlier run of b is gone
[ "$(python3 -c 'import sqlite3; print(*sqlite3.connect("keep_tasks/status.sqlite").execute("SELECT count(*) FROM task").fetchone())')" = 2 ]
run b c; check "a b c "
# without a task all of them run, and nothing old is kept
run; [ "$(entries | sed 's/stop //')" = "a b c " ]
# old results must not cancel a new run
run stop --statuscancels; check "stop "
grep -q "DONE (PASS" log
# a file that is no database
echo "no database" > keep_tasks/status.sqlite
run a; check "a "
