#!/usr/bin/env python3
"""Tests of proof-report: python3 tools/proof-report/test.py.  The tools have to be in PATH; VHDL is tested if Yosys has the ghdl plugin."""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

VERILOG = {'stall.sv': '''module stall(input tick, input apple, input wipe, output reg [2:0] fig);
  initial fig = 0;
  always @(posedge tick)
    if (wipe) fig <= 0;
    else if (apple) fig <= fig == 5 ? 0 : fig + 1;
  reg plum = 0;
  always @(posedge tick) plum <= fig == 4;
  always @(posedge tick) begin
    fits: assert (fig <= 5);
    if (fig == 7) over: assert (!apple);
  end
endmodule
''', 'stall.sby': '''[options]
mode prove
[engines]
smtbmc yices
[script]
read -formal stall.sv
prep -top stall
[files]
stall.sv
'''}

VHDL = {'quince.vhd': '''library ieee; use ieee.std_logic_1164.all;
entity quince is port (tick, apple : in std_logic; melon : out std_logic); end;
architecture plum of quince is
  signal basket : std_logic := '0';
  signal lemon : std_logic := '0';
begin
  process (tick) begin
    if rising_edge(tick) then
      basket <= apple; lemon <= not apple;
      if basket = '1' and lemon = '1' then assert apple = '1'; end if;
    end if;
  end process;
  melon <= basket;
  -- psl default clock is rising_edge(tick);
  -- psl trails : assert always apple -> next melon = '1';
  -- psl hollow : assert always (basket = '1' and lemon = '1') -> next melon = '1';
end;
''', 'quince.sby': '''[options]
mode prove
[engines]
smtbmc yices
[script]
ghdl --std=08 -fpsl quince.vhd -e quince
prep -top quince
[files]
quince.vhd
'''}

wrong = 0


def report(files, name, *options):
    with tempfile.TemporaryDirectory() as d:
        for n, t in files.items():
            open(os.path.join(d, n), 'w').write(t)
        return subprocess.run([sys.executable, os.path.join(HERE, 'proof-report'), name, '--workdir', os.path.join(d, 'runs')] + list(options),
                              cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=600)


def check(what, ok, output):
    global wrong
    wrong += not ok
    print('%-5s %s' % ('ok' if ok else 'WRONG', what))
    if not ok:
        print(output)


r = report(VERILOG, 'stall.sby', '--gaps', '3', '--number', '20')
check('SystemVerilog: exit code', r.returncode == 0, r.stdout)
check('the assertion which checks nothing is named', 'nothing is checked: over' in r.stdout, r.stdout)
check('the other one is proven', 'proven    fits' in r.stdout, r.stdout)
check('a gap is found', 'WHAT NO ASSERTION NOTICES' in r.stdout and 'nothing notices' in r.stdout, r.stdout)

with tempfile.TemporaryDirectory() as d:
    for n, t in VERILOG.items():
        open(os.path.join(d, n), 'w').write(t)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, 'proof-report'), 'stall.sby', '--workdir', os.path.join(d, 'runs')], cwd=d,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    p.stdout.readline()
    p.stdout.close()        # like `| head -1`
    try:
        said = p.stderr.read()
        p.wait(timeout=300)
    except subprocess.TimeoutExpired:
        p.kill()
        said = 'it did not end'
    check('the report ends without a traceback if nobody reads it', p.returncode is not None and p.returncode >= 0 and 'Traceback' not in said, said)

HARD = {'fig.sv': '''module fig(input tick, input [31:0] apple, input [31:0] pears);
  reg [2:0] crate = 0;
  always @(posedge tick) crate <= crate == 5 ? 0 : crate + 1;
  wire [63:0] plum = {32'b0, apple} * {32'b0, pears};
  wire [63:0] kiwi = ({32'b0, pears} * {32'b0, apple[31:16]} << 16) + {32'b0, pears} * {48'b0, apple[15:0]};
  always @(posedge tick) begin
    easy: assert (crate <= 5);
    same: assert (plum == kiwi);
  end
endmodule
''', 'fig.sby': VERILOG['stall.sby'].replace('stall', 'fig')}

r = report(HARD, 'fig.sby', '--timeout', '10', '--gaps', '0')
said = ' '.join(r.stdout.split())
check('a proof which does not end: the slow assertion is named', r.returncode == 0 and 'same (fig.sv' in said and 'too slow' in said, r.stdout)
check('the other one is proven alone', 'proven easy' in said, r.stdout)

if subprocess.run(['yosys', '-q', '-m', 'ghdl', '-p', 'help ghdl'], stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode:
    print('skip  VHDL: no ghdl plugin')
else:
    r = report(VHDL, 'quince.sby', '--gaps', '0')
    check('VHDL: exit code', r.returncode == 0, r.stdout)
    said = ' '.join(r.stdout.split())
    check('VHDL: the assertions which check nothing are named', 'nothing is checked: (no name) (quince.vhd' in said and 'hollow (quince.vhd' in said, r.stdout)
    check('VHDL: the assert statement in a branch which is never taken is not called proven', 'proven    (no name)' not in r.stdout, r.stdout)

TWO = {'leaf.sv': '''module leaf(input tick, input apple, output reg melon);
  reg pears = 0;
  always @(posedge tick)
    pears <= apple;
  initial melon = 0;
  always @(posedge tick)
    melon <= !pears;
endmodule
''', 'pair.sv': '''module pair(input tick, input apple, output melon, output reg lemon);
  leaf crate(tick, apple, melon);
  initial lemon = 0;
  always @(posedge tick) lemon <= apple;
  always @(posedge tick) fits: assert (lemon == 0 || lemon == 1);
  always @(posedge tick) if (lemon) same: assert (lemon);
endmodule
''', 'pair.sby': VERILOG['stall.sby'].replace('read -formal stall.sv', 'read -formal leaf.sv pair.sv').replace('prep -top stall', 'prep -top pair').replace('stall.sv', 'leaf.sv\npair.sv')}
r = report(TWO, 'pair.sby', '--number', '12')
check('a gap inside of an instance is shown with its own line', '[leaf.sv:' in r.stdout, r.stdout)
check('the proposed assertion uses the clock of the design', 'posedge tick' in r.stdout and 'posedge clk' not in r.stdout, r.stdout)

SVA = {'fig.sv': '''module fig(input logic tick, wipe, apple);
  logic [2:0] crate = 0;
  always_ff @(posedge tick) if (wipe) crate <= 0; else if (apple) crate <= crate == 5 ? 0 : crate + 1;
  dead: assert property (@(posedge tick) disable iff (wipe) crate == 7 |-> apple);
endmodule
''', 'fig.sby': VERILOG['stall.sby'].replace('read -formal stall.sv', 'read_slang fig.sv --top fig').replace('stall', 'fig')}
if 'read_slang [' not in subprocess.run(['yosys', '-p', 'help read_slang'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True).stdout:
    print('skip  SystemVerilog assertions: no read_slang')
else:
    r = report(SVA, 'fig.sby', '--gaps', '0')
    check('a left side under disable iff which never happens is named', 'nothing is checked: dead' in ' '.join(r.stdout.split()), r.stdout)

print('%d wrong' % wrong)
sys.exit(1 if wrong else 0)
