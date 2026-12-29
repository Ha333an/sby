#
# SBY -- Front-end for Yosys-based formal verification flows
#
# Permission to use, copy, modify, and/or distribute this software for any
# purpose with or without fee is hereby granted, provided that the above
# copyright notice and this permission notice appear in all copies.
#
# THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
# WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
# MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
# ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
# WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
# ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
# OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
#
"""Find the clock edges used by a design, for designs without the option multiclock.

Without ``multiclock on`` all registers change in the same step, whatever their clock is. That is
only right if there is a single clock edge."""

import json, re

# everything with a clock, what can sit between a clock and its registers, and the submodules
SELECT = ("select i:* o:* t:$*dff* t:$_*DFF* t:$check t:$mem* t:$not t:$_NOT_ t:$pos t:$buf t:$_BUF_ "
          "t:$paramod* t:* t:$* %d t:$*dff* %ci1:+[CLK] t:$_*DFF* %ci1:+[C] t:$mem* %ci1:+[CLK] t:$mem* %ci1:+[RD_CLK] t:$mem* %ci1:+[WR_CLK]")

def param(cell, name):
    """The bits of a parameter, starting with bit 0"""
    value = cell["parameters"].get(name, "0")
    return bin(value)[2:][::-1] if isinstance(value, int) else value[::-1]

def cell_clocks(cell):
    """The (bit, polarity) of the clock edges of a cell"""
    kind, conn = cell["type"], cell["connections"]
    def port(name, polarity, enable=None):
        for i, bit in enumerate(conn.get(name, [])):
            if enable is None or param(cell, enable)[i:i+1] == "1":
                yield bit, param(cell, polarity)[i:i+1] == "1"
    if kind.startswith("$_") and "DFF" in kind:
        match = re.match(r"\$_\w*DFF[A-Z]*_([PN])", kind)
        if match:
            for bit in conn.get("C", []):
                yield bit, match[1] == "P"
    elif re.match(r"\$\w*dff\w*$", kind):
        yield from port("CLK", "CLK_POLARITY")
    elif kind == "$check":
        # async2sync does not accept more than one edge here
        if param(cell, "TRG_ENABLE")[0] == "1" and len(conn.get("TRG", [])) == 1:
            yield from port("TRG", "TRG_POLARITY")
    elif kind in ("$mem", "$mem_v2"):
        yield from port("RD_CLK", "RD_CLK_POLARITY", "RD_CLK_ENABLE")
        yield from port("WR_CLK", "WR_CLK_POLARITY", "WR_CLK_ENABLE")
    elif kind.startswith("$mem"):
        yield from port("CLK", "CLK_POLARITY", "CLK_ENABLE")

def find_clocks(design):
    """The clock edges of the top module: a list of (name, polarity)"""
    modules, known = design["modules"], {}
    inner_names = {}    # {(module, bit): name of the port of a submodule}

    def drivers(module):
        result = {}
        for cell in module["cells"].values():
            if cell["type"] in ("$not", "$_NOT_", "$pos", "$buf", "$_BUF_"):
                for a, y in zip(cell["connections"].get("A", []), cell["connections"].get("Y", [])):
                    result[y] = a, "not" in cell["type"].lower()
        return result

    def clocks(name):
        """{(bit, or path of a signal in a submodule; polarity)}, in the order they are found"""
        if name in known:
            return known[name]
        known[name] = {}
        module, found = modules[name], {}
        driver = drivers(module)
        def add(bit, polarity):
            seen = set()
            while bit in driver and bit not in seen:
                seen.add(bit)
                bit, inverted = driver[bit]
                polarity ^= inverted
            if not isinstance(bit, str):    # a constant clock never has an edge
                found[bit, polarity] = None
        for cell_name, cell in module["cells"].items():
            if cell["type"] not in modules:
                for bit, polarity in cell_clocks(cell):
                    add(bit, polarity)
                continue
            child = modules[cell["type"]]
            outer = {}
            for port, data in child["ports"].items():
                outer.update(zip(data["bits"], cell["connections"].get(port, [])))
            for bit, polarity in clocks(cell["type"]):
                if isinstance(bit, tuple):
                    found[(cell_name,) + bit, polarity] = None
                elif bit in outer:
                    inner_names.setdefault((name, outer[bit]), f"{cell_name}.{signal_name(cell['type'], bit)}")
                    add(outer[bit], polarity)
                elif any(bit in data["bits"] for data in child["ports"].values()):
                    pass    # not connected, so there is no edge
                else:
                    found[(cell_name, signal_name(cell["type"], bit)), polarity] = None
        known[name] = found
        return found

    def signal_name(module_name, bit):
        module = modules[module_name]
        names = [(name, data["bits"]) for name, data in module["ports"].items()]
        names += [(name, data["bits"]) for name, data in
                  sorted(module["netnames"].items(), key=lambda item: item[1].get("hide_name", 0))]
        for name, bits in names:
            if bit in bits:
                return name if len(bits) == 1 else f"{name}[{bits.index(bit)}]"
        return inner_names.get((module_name, bit), "a signal without a name")

    tops = [name for name, module in modules.items() if int(module["attributes"].get("top", "0"), 2)]
    if not tops:
        return []
    return [(".".join(bit) if isinstance(bit, tuple) else signal_name(tops[0], bit), polarity)
            for bit, polarity in clocks(tops[0])]

def problem(filename):
    """The text of the error if the design has more than one clock edge, or None"""
    with open(filename, errors="replace") as f:
        found = find_clocks(json.load(f))
    if len(found) < 2:
        return None
    names = [("posedge " if polarity else "negedge ") + name for name, polarity in found]
    if len(names) > 6:
        names[5:] = [f"{len(names) - 5} more"]
    text = f"The design uses {len(found)} different clock edges ({', '.join(names)}), but the option multiclock is not set. "
    if len({name for name, polarity in found}) < len(found):
        # both edges of a signal are always an error without clk2fflogic
        return text + "Use 'multiclock on'."
    return text + "Use 'multiclock on', or 'multiclock off' if all registers are meant to change in the same step."
