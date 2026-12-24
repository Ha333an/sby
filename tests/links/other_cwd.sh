#!/bin/bash
set -e

# Start SBY in a different directory than the one of the .sby file. A file in
# the current directory has to take precedence.
testdir=$(mktemp -d)
trap 'rm -rf "$testdir"' EXIT
mkdir $testdir/run $testdir/empty
cp $SBY_FILE other_cwd.sv $testdir
echo "module sub(input a); wrong_file wrong_file (); endmodule" > $testdir/local.sv
echo "module sub(input a); endmodule" > $testdir/run/local.sv

cd $testdir/run
python3 $SBY_MAIN -f ../$SBY_FILE
cmp local.sv ../$WORKDIR/src/local.sv
cmp ../other_cwd.sv ../$WORKDIR/src/other_cwd.sv
cmp ../other_cwd.sv ../$WORKDIR/src/top.sv
python3 $SBY_MAIN --dumpfiles ../$SBY_FILE | LC_ALL=C sort > files.txt
printf "../other_cwd.sv\nlocal.sv\n" | diff - files.txt

# Report missing files without printing a stack trace
rm ../local.sv
cd ../empty
! python3 $SBY_MAIN -f ../$SBY_FILE > output.txt 2>&1
cat output.txt
grep "ERROR: source file not found: local.sv" output.txt
! grep "Traceback" output.txt
