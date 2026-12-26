# proof-report

One short report about the assertions of a `.sby` file:

    a) can the result be trusted? (assertions which check nothing, contradicting assumptions, ...)
    b) the result of each assertion
    c) what is open, and why
    d) what no assertion notices: small errors are put into the design, one at a time,
       and the ones which change an output without failing an assertion are listed

It needs `sby`, `yosys` and the solvers which SBY uses (`yices`, `abc`) in `PATH`, and
Python 3.9 or later. VHDL with PSL needs GHDL and the ghdl-yosys-plugin.

## How to use it

    tools/proof-report/proof-report FILE.sby [task]

| Option | |
|---|---|
| `--gaps N` | how many gaps are shown, default 8; 0 does not search them |
| `--number N` | how many small errors are tried, default 60 |
| `--timeout S` | seconds for the run of the file, default 120 |
| `--jobs N` | processors, default up to 8 |
| `--workdir DIR` | keep the files of the runs in DIR |
| `--files REGEX` | source files of the design, if the report asks for it |
| `--yosys`, `--sby` | the tools, default the ones in `PATH` |
| `--ranges` | VHDL: values outside of their range; needs a GHDL with `--assert-range` |

## Example

    vunit lantern_checks(lantern) {
      default clock is rising_edge(tick);
      calm : assume always wipe = '1' -> apple = '0';
      over : assert always (fig = 7 and apple = '1') -> next (fig = 0);
    }

The report says that `over` checks nothing, and lists for example:

    basket: nothing notices if it becomes 5 instead of 1 in the step after apple = 1, ...
    Idea: assert always (apple = '1' and basket = "000" and ...) -> next (basket = "001");

An idea describes what the design does today, for one case. Decide whether this is what
it should do, and make it general before you add it.

## Limits

- The small errors are a sample. No gap found does not mean that everything is checked.
- "Not reached within N steps" does not mean impossible.
- For VHDL the line of a gap is sometimes only the one of the nearest named signal.

## Test

    python3 tools/proof-report/test.py
