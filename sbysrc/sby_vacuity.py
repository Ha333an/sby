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
"""Search assertions which check nothing, because their condition is never true.

The condition of an assertion is, in this order:
  - the cover statement NAME.cover which GHDL adds for an implication
  - the enable signal (if, case, or the sequence before |-> and |=>)
  - x in the form !(x && !y), which read_slang uses for x |-> y
  - g in the registered form !g || y, which GHDL builds for an assert statement
    inside of an if or case of a clocked process
Other assertions have no condition. They are counted, not examined.

A cover run of SBY searches the conditions up to a depth. For the ones which
are not reached, PDR tries to prove that they are never true. Only then they
are reported as impossible.
"""

import copy, json, os, re, sqlite3, subprocess, sys

def unnamed(name):
    """GHDL calls statements without a label :12"""
    return re.search(r"(^|\.|\$):\d+$", name) is not None

def flavor(cell):
    if cell["type"] == "$check":
        return cell["parameters"].get("FLAVOR")
    if cell["type"] in ("$assert", "$assume", "$cover", "$live", "$fair"):
        return cell["type"][1:]
    return None

class Netlist:
    def __init__(self, design):
        self.design = design
        tops = [m for m in design["modules"].values() if int(m.get("attributes", {}).get("top", "0"), 2)]
        if len(tops) != 1:
            raise ValueError("the design has no single top module")
        self.top = tops[0]
        self.cells = self.top["cells"]
        self.drivers = {}
        for cell in self.cells.values():
            for port, bits in cell["connections"].items():
                if cell.get("port_directions", {}).get(port) == "output":
                    for bit in bits:
                        self.drivers[bit] = cell
        used = [bit for net in self.top["netnames"].values() for bit in net["bits"]]
        used += [bit for cell in self.cells.values() for bits in cell["connections"].values() for bit in bits]
        self.next_bit = max([bit for bit in used if isinstance(bit, int)] + [1]) + 1

    def gate(self, type, *inputs):
        """A new one bit gate, returns its output."""
        output, self.next_bit = self.next_bit, self.next_bit + 1
        ports = ["A", "B"][:len(inputs)]
        parameters = {name: "0" * 31 + "1" for name in [p + "_WIDTH" for p in ports] + ["Y_WIDTH"]}
        parameters.update({p + "_SIGNED": "0" * 32 for p in ports})
        self.cells["$vacuity$%d" % output] = {
            "hide_name": 1, "type": type, "parameters": parameters, "attributes": {},
            "port_directions": dict({p: "input" for p in ports}, Y="output"),
            "connections": dict({p: [bit] for p, bit in zip(ports, inputs)}, Y=[output])}
        return output

    def operand(self, bit, types):
        cell = self.drivers.get(bit)
        if cell and cell["type"] in types and all(len(b) == 1 for b in cell["connections"].values()):
            return [cell["connections"][p][0] for p in ("A", "B") if p in cell["connections"]]
        return None

    def cover_of(self, name, cell):
        if not unnamed(name):
            return self.cells.get(name + ".cover")
        # the cover statement of an unnamed one has its own number, but the same place
        place = cell.get("attributes", {}).get("src")
        for other, cover in self.cells.items():
            if (place and unnamed(other) and flavor(cover) == "cover"
                    and other.rsplit(":", 1)[0] == name.rsplit(":", 1)[0]
                    and cover.get("attributes", {}).get("src") == place):
                return cover
        return None

    def guard(self, bit):
        """g if BIT is a register of !g || y"""
        register = self.drivers.get(bit)
        if not register or register["type"] != "$dff" or len(register["connections"]["D"]) != 1:
            return None
        inner = self.operand(register["connections"]["D"][0], ("$or", "$logic_or"))
        if inner:
            negated = [self.operand(x, ("$not", "$logic_not")) for x in inner]
            if bool(negated[0]) != bool(negated[1]):
                return (negated[0] or negated[1])[0]
        return None

    def condition(self, name, cell):
        """(cell which tells when, its condition as a bit, is it the whole condition), or None"""
        cover = self.cover_of(name, cell)
        if cover and flavor(cover) == "cover":
            a, en = cover["connections"]["A"][0], cover["connections"]["EN"][0]
            return cover, a if en == "1" else self.gate("$logic_and", a, en), True
        a, en = cell["connections"]["A"][0], cell["connections"]["EN"][0]
        left = None
        inner = self.operand(a, ("$logic_not",))
        inner = inner and self.operand(inner[0], ("$logic_and",))
        if inner:
            for x, not_y in (inner, inner[::-1]):
                if self.operand(not_y, ("$logic_not",)) and not self.operand(x, ("$logic_not",)):
                    left = x
                    break
        if left is None:
            left = self.guard(a)
        # both have to hold: with 'disable iff' the enable signal is not the left side
        if left is not None:
            return cell, left if en == "1" else self.gate("$logic_and", left, en), True
        if en != "1":
            return cell, en, False
        return None

def has_left_side(src, folder):
    """Does the text of a SystemVerilog assertion contain |-> or |=>?"""
    for place in src.split("|"):
        m = re.match(r"(.+\.s?vh?):(\d+)\.(\d+)-(\d+)\.(\d+)$", place)
        if not m:
            continue
        try:
            with open(os.path.join(folder, m.group(1)), errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        first, col, last, end = [int(x) for x in m.groups()[1:]]
        text = lines[first - 1:last]
        if text:
            text[-1] = text[-1][:end - 1]
            text[0] = text[0][col - 1:]
        if re.search(r"\|->|\|=>", re.sub(r"//.*|/\*.*?\*/", "", "\n".join(text))):
            return True
    return False

def check_cell(like, kind, bit):
    """A statement of the given kind for BIT, sampled like the cell LIKE."""
    cell = copy.deepcopy(like)
    # SBY would report the statement under this name instead of its own one
    cell.get("attributes", {}).pop("hdlname", None)
    if cell["type"] == "$check":
        cell["parameters"]["FLAVOR"] = kind
    else:
        cell["type"] = "$" + kind
    cell["connections"]["A"] = [bit]
    cell["connections"]["EN"] = ["1"]
    return cell

def analyse(design, mode="prove"):
    """The netlist without statements except the assumptions, and the assertions of the design."""
    netlist = Netlist(design)
    found = []
    for name, cell in list(netlist.cells.items()):
        if flavor(cell) != "assert":
            continue
        item = {"name": name, "src": cell.get("attributes", {}).get("src", ""), "result": None}
        # for eventually! and friends GHDL adds NAME.live, the assertion itself is then constant
        live = netlist.cells.get(name + ".live", {})
        live = flavor(live) == "live" if live else False
        if live and mode != "live":
            continue
        if cell["connections"]["EN"] == ["0"] or cell["connections"]["A"] == ["1"] and not live:
            item["result"] = "constant"
        else:
            condition = netlist.condition(name, cell)
            if condition is None:
                item["result"] = "no condition"
            else:
                item["cell"], item["bit"], item["whole"] = condition
        found.append(item)
    for name, cell in list(netlist.cells.items()):
        if flavor(cell) not in (None, "assume"):
            del netlist.cells[name]
    return netlist, found

def write_netlist(netlist, path, statements, assumptions=True):
    design = copy.deepcopy(netlist.design)
    cells = [m for m in design["modules"].values() if int(m.get("attributes", {}).get("top", "0"), 2)][0]["cells"]
    if not assumptions:
        for name in [n for n, c in cells.items() if flavor(c) == "assume"]:
            del cells[name]
    cells.update(statements)
    with open(path, "w") as f:
        json.dump(design, f)

class Search:
    def __init__(self, args):
        self.args = args
        self.dir = args["dir"]

    def sby(self, name, mode, engine):
        """Run SBY on NAME.json, returns (status of the run, {statement: PASS or FAIL})"""
        options = ["mode " + mode, "assume_check off", "timeout %d" % self.args["timeout"]]
        if mode == "cover":
            options.append("depth %d" % self.args["depth"])
        options.append("multiclock " + ("on" if self.args["multiclock"] else "off"))
        with open(os.path.join(self.dir, name + ".sby"), "w") as f:
            print("[options]", *options, "[engines]", engine, "[script]", "read_json %s.json" % name,
                  "[files]", name + ".json", sep="\n", file=f)
        command = [sys.executable, self.args["sby"], "-f", name + ".sby"]
        for tool, path in self.args["exe_paths"].items():
            command += ["--" + tool, path]
        run = subprocess.run(command, cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True, errors="replace")
        status = re.findall(r"DONE \((\w+), rc=\d+\)", run.stdout)
        results, known = {}, set()
        database = os.path.join(self.dir, name, "status.sqlite")
        if os.path.exists(database):
            con = sqlite3.connect(database)
            for path, result in con.execute(
                    "SELECT p.name, s.status FROM task_property p JOIN task_property_status s ON s.task_property = p.id"):
                name = json.loads(path)[-1].lstrip("\\")
                known.add(name)
                if result in ("PASS", "FAIL"):
                    results[name] = result
            con.close()
        return status[-1] if status else "ERROR", results, known

    def reached(self, netlist, items, name, assumptions=True):
        """(the run is complete, indexes of the items whose condition is reached)"""
        statements = {"vac%d" % i: check_cell(item["cell"], "cover", item["bit"]) for i, item in items}
        write_netlist(netlist, os.path.join(self.dir, name + ".json"), statements, assumptions)
        status, results, known = self.sby(name, "cover", "smtbmc yices")
        hit = {i for i, _ in items if results.get("vac%d" % i) == "PASS"}
        # a result which can't be found is not the same as "not reached"
        return status in ("PASS", "FAIL") and known.issuperset(statements), hit

    def never(self, netlist, items):
        """indexes of the items whose condition is proven to be never true"""
        netlist = copy.deepcopy(netlist)
        statements = {"vac%d" % i: check_cell(item["cell"], "assert", netlist.gate("$logic_not", item["bit"]))
                      for i, item in items}
        write_netlist(netlist, os.path.join(self.dir, "never.json"), statements)
        status, results, _ = self.sby("never", "prove", "abc --keep-going pdr")
        return {i for i, _ in items if status == "PASS" or results.get("vac%d" % i) == "PASS"}

    def run(self):
        with open(os.path.join(self.dir, "design.json"), errors="replace") as f:
            netlist, found = analyse(json.load(f), self.args["mode"])
        todo = [(i, item) for i, item in enumerate(found) if item["result"] is None]
        if todo:
            complete, hit = self.reached(netlist, todo, "cover")
            missed = [(i, item) for i, item in todo if i not in hit]
            never = self.never(netlist, missed) if missed else set()
            free = set()
            if missed and any(flavor(c) == "assume" for c in netlist.cells.values()):
                free = self.reached(netlist, missed, "free", assumptions=False)[1]
            for i, item in todo:
                if i in hit:
                    item["result"] = "reached"
                elif i in never:
                    item["result"] = "never"
                else:
                    item["result"] = "not reached" if complete else "not checked"
                item["assumptions"] = i in free
        # only the enable signal was found, and it is reached: that says nothing about a left side
        for item in found:
            if (item["result"] in ("no condition", "reached") and not item.get("whole")
                    and has_left_side(item["src"], os.path.join(self.dir, "..", "src"))):
                item["result"] = "not examined"
        return [{k: item[k] for k in ("name", "src", "result", "assumptions") if k in item} for item in found]

def report(items, depth):
    """The lines for the summary of SBY."""
    texts = {
        "never": "its condition can never be true",
        "constant": "it is a constant after reading the files",
        "not reached": "its condition is not reached within %d steps (NOT proven impossible)" % depth,
        "not checked": "NOT CHECKED, the search did not finish",
        "not examined": "NOT CHECKED, its left side could not be told from the rest",
    }
    lines = []
    for item in items:
        if item["result"] not in texts:
            continue
        name = item["name"]
        if name.startswith("$") or "_witness_" in name or unnamed(name):
            name = "assertion"
        src = "|".join(os.path.basename(s) for s in item["src"].split("|") if s)
        text = texts[item["result"]]
        if item.get("assumptions"):
            text += ", because of the assumptions"
        lines.append("  %s at %s: %s" % (name, src or "?", text))
    count = {r: sum(item["result"] == r for item in items) for r in ("reached", "no condition")}
    head = "vacuity: %d assertions, %d with a reachable condition, %d without a condition to examine" % (
        len(items), count["reached"], count["no condition"])
    if lines:
        head += ", %d which may check nothing:" % len(lines)
    return [head] + lines

if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        arguments = json.load(f)
    os.environ.pop("MAKEFLAGS", None)
    result = Search(arguments).run()
    with open(os.path.join(arguments["dir"], "result.json"), "w") as f:
        json.dump(result, f)
