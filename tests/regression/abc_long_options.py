import sys

sys.path.insert(0, sys.argv[1])
from sby_engine_abc import abc_getopt

long = ["flag", "value="]

for args, expected in [
    (["--flag", "pdr"], (["pdr"], [("--flag", "")])),
    (["--value=3", "pdr"], (["pdr"], [("--value", "3")])),
    (["--value=a=b", "pdr"], (["pdr"], [("--value", "a=b")])),
    (["--value", "3", "pdr"], (["pdr"], [("--value", "3")])),
    # anything invalid is passed on, so that it gets reported or handled by abc
    (["--flag=3", "pdr"], (["--flag=3", "pdr"], [])),
    (["--other=3", "pdr"], (["--other=3", "pdr"], [])),
    (["pdr", "--value"], (["pdr", "--value"], [])),
]:
    output, parsed, _ = abc_getopt(args, long)
    assert (output, parsed) == expected, (args, output, parsed)
