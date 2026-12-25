#!/bin/bash
# No solver may be left behind if sby is terminated, even with the option wait
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
printf '#!/bin/sh\necho $$ > "%s/pid"\nexec sleep 60\n' "$dir" > $dir/solver
chmod +x $dir/solver
ITP_BMC=$dir/solver python3 $SBY_MAIN -f $SBY_FILE &
sby=$!
for i in $(seq 200); do
    if [ -s $dir/pid ]; then break; fi
    sleep 0.1
done
solver=$(cat $dir/pid) || exit 1
kill -TERM $sby
wait $sby
for i in $(seq 50); do
    if ! kill -0 $solver 2>/dev/null; then exit 0; fi
    sleep 0.1
done
kill $solver
echo "The solver is still running"
exit 1
