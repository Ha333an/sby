#
# SBY -- Front-end for Yosys-based formal verification flows
#
# Copyright (C) 2022  Jannis Harder <jix@yosyshq.com> <me@jix.one>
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

"""Views for GTKWave that show the names of enumeration values, like the states of a state machine"""

import json, os, re

# one name of a list: a character literal, an extended identifier or a normal name
VHDL_NAME = re.compile(r"'.'|\\(?:[^\\]|\\\\)*\\|[^,]+")


def value_names(attributes, width):
    """The names of the values of a signal as a dict from binary values, or None"""
    # from the GHDL plugin; with '{' or '[' it describes a record or an array
    vhdl = attributes.get("ghdl_enum")
    if vhdl and vhdl[0] not in "{[":
        names = {format(i, f"0{width}b"): name for i, name in enumerate(VHDL_NAME.findall(vhdl))}
    else:
        names = {key[len("enum_value_"):]: value.lstrip("\\")
            for key, value in attributes.items() if key.startswith("enum_value_")}
    return {value: name for value, name in names.items() if len(value) == width} or None


def trace_name(path):
    # traces use '<' and '>' for the brackets in names
    return ".".join(path).replace("[", "<").replace("]", ">")


def enum_signals(filename, hierarchy):
    """The enumeration signals of the design: hierarchical name -> names of the values"""
    with open(filename, errors="replace") as f:
        modules = json.load(f)["modules"]
    result = {}

    def visit(module):
        path = tuple(name.lstrip("\\") for name in module.path)
        for name, net in modules.get(module.type, {}).get("netnames", {}).items():
            names = value_names(net["attributes"], len(net["bits"]))
            if names and not net.get("hide_name"):
                result[trace_name((*path, *net["attributes"].get("hdlname", name).split()))] = names
        for submodule in module.submodules.values():
            visit(submodule)

    visit(hierarchy)
    return result


def vcd_signals(filename):
    """The signals in the header of a VCD file: (scopes, name, range, width)"""
    scopes = []
    with open(filename, errors="replace") as f:
        for line in f:
            words = line.split()
            if not words:
                continue
            if words[0] == "$enddefinitions":
                break
            elif words[0] == "$scope":
                scopes.append(words[2])
            elif words[0] == "$upscope":
                scopes.pop()
            elif words[0] == "$var" and scopes:
                width = int(words[2])
                name, bits = re.match(r"(.*?)\s*(\[-?\d+(?::-?\d+)?\])?$", " ".join(words[4:-1])).groups()
                yield tuple(scopes), name, bits or (f"[{width - 1}:0]" if width > 1 else ""), width


def write_view(task_dir, vcdfile, signals, filters):
    """Write a view next to the trace: the signals of the top module, then the enumeration signals below it.
    `filters` has the filter files that exist already. Returns the path in the working directory, or None if the trace has no enumeration signals."""
    workdir = os.path.abspath(task_dir)
    top, below, found = [], [], False

    for scopes, name, bits, width in vcd_signals(f"{workdir}/{vcdfile}"):
        full_name = ".".join((*scopes, name))
        names = signals.get(trace_name((*scopes, name)))
        if names and len(next(iter(names))) != width:
            names = None
        found |= names is not None
        lines = top if len(scopes) == 1 else below
        if names:
            text = "".join(f"{value} {name}\n" for value, name in sorted(names.items()))
            if text not in filters:
                filters[text] = f"{workdir}/model/enum_{len(filters)}.txt"
                with open(filters[text], "w") as f:
                    f.write(text)
            # binary, right-justified, translated with a filter file
            filter_id = list(filters).index(text) + 1
            # with '/', because GTKWave shows only the part after the last dot
            label = "/".join((*scopes[1:], name)).replace(".", "/") + bits
            if width == 1:
                # GTKWave draws one bit as a line, without a text
                label += " (" + ", ".join(f"{value}={name}" for value, name in sorted(names.items())) + ")"
            label = re.sub(r"[{}]", "_", label)
            lines += ["@2028", f"^{filter_id} {filters[text]}", f"+{{{label}}} {full_name}{bits}"]
        elif len(scopes) == 1 and not name.startswith(":"): # btorsim: signals without a name
            lines += ["@28" if width == 1 else "@22", full_name + bits]

    if not found:
        return None

    view = os.path.splitext(vcdfile)[0] + ".gtkw"
    with open(f"{workdir}/{view}", "w") as f:
        print("[*] Written by SBY, open it with: gtkwave <this file>", file=f)
        print(f'[dumpfile] "{workdir}/{vcdfile}"', file=f)
        print("\n".join(top + below), file=f)
    return view
