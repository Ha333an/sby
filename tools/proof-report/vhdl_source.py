"""Assertions in the VHDL files that are not part of the proof.

GHDL leaves some statements out without a message.  So every assertion of the files is compared with the checks that are in the design."""
import os
import re


TOKEN = re.compile(r'''(?P<comment>--[^\n]*)|(?P<block>/\*.*?\*/)|(?P<string>"(?:[^"\n]|"")*")|(?P<ext>\\(?:[^\\\n]|\\\\)*\\)|(?P<char>'[^\n]'(?!\w*'))|(?P<name>[A-Za-z]\w*)|(?P<nl>\n)|(?P<other>=>|\S)''', re.S)
START = (None, ';', 'then', 'else', 'begin', 'loop', '=>', ':', 'generate', '{', 'postponed', 'is')
CAUSES = {
    'report': 'GHDL ignores a report statement, only assert is checked. Write: assert <condition> report ... severity failure;',
    'fpsl': 'PSL in a comment, but the ghdl command has no -fpsl',
    'block': 'PSL in a block comment is ignored, use -- psl',
    'off': 'between translate_off and translate_on',
    'vunit': 'GHDL uses only one vunit of an entity',
    'formal': 'the ghdl command has --no-formal',
    'assumes': 'the ghdl command has --assert-assumes, so it is an assumption',
    'entity': 'the entity of this vunit is not in the design'}


def scan(text, fpsl):
    """The checks in a VHDL file: dicts with kind, line, last (line), unit, cause, and the units: (kind, name, entity, first line, last line)"""
    checks, units, tokens = [], [], []
    line, off = 1, False
    for m in TOKEN.finditer(text):
        k, s = m.lastgroup, m.group()
        if k == 'nl':
            line += 1
            continue
        if k in ('comment', 'block'):
            c = s[2:]
            d = re.match(r'\s*(?:pragma|synthesis|synopsys)\s+(?:translate|synthesis)_(on|off)\b', c, re.I)
            if d:
                off = d.group(1).lower() == 'off'
            p = re.match(r'\s*psl\s+(.*)', c, re.I | re.S)
            if p:
                for n in re.finditer(r'(?:^|;)\s*(?:\w+\s*:\s*)?(assert|cover)\b', p.group(1), re.I):
                    checks.append({'kind': n.group(1).lower(), 'line': line + (c[:p.start(1) + n.start(1)].count('\n')), 'pos': m.start() + 2 + p.start(1) + n.start(1),
                                   'cause': 'block' if k == 'block' else None if fpsl else 'fpsl', 'off': off})
            line += s.count('\n')
            continue
        tokens.append((s.lower() if k == 'name' else s if k == 'other' else k, line, m.start(), off))
        line += s.count('\n')
    word = lambda i: tokens[i][0] if 0 <= i < len(tokens) else None
    for i, (t, l, pos, o) in enumerate(tokens):
        before = word(i - 1)
        if t == 'assert' or t == 'cover' and word(i + 1) == '{' and before in START or t == 'report' and before in START and before != 'is':
            j = i
            while word(j) not in (';', None):
                j += 1
            if t == 'report':
                v = [word(x + 1) for x in range(i, j) if word(x) == 'severity']
                if not v or v[0] in ('note', 'warning'):
                    continue
            checks.append({'kind': t, 'line': l, 'pos': pos, 'cause': 'report' if t == 'report' else None, 'off': o})
        if before in (None, ';', '}') or i == 0:
            n = tokens[i:i + 6]
            w = [x[0] for x in n] + [None] * 6
            if t in ('entity', 'package', 'vunit') or t == 'architecture' and w[2] == 'of':
                body = t == 'package' and w[1] == 'body'
                units.append([t, w[2] if body else w[1], w[3] if t in ('architecture', 'vunit') else w[1], l, None])
    for a, b in zip(units, units[1:] + [[0, 0, 0, line + 1, 0]]):
        a[4] = b[3] - 1
    lines = text.split('\n')
    for c in checks:
        e = text.find(';', c['pos'])
        c['last'] = c['line'] + (text.count('\n', c['pos'], e) if e >= 0 else 0)
        c['unit'] = next((u for u in units if u[3] <= c['line'] <= u[4]), None)
        c['text'] = lines[c['line'] - 1].strip()[:120]
    return checks, units


def only_comments(script, folder):
    """Lines like `-- assert always ...`: PSL without the word psl, so a comment for every tool.  Perhaps on purpose."""
    r = []
    for files, _ in commands(script):
        for f in files:
            p, more = os.path.join(folder, f), False
            if not os.path.isfile(p):
                continue
            for n, l in enumerate(open(p, encoding='utf-8', errors='replace'), 1):
                m = re.match(r'\s*--(.*)', l)
                c = m.group(1).strip() if m else ''
                if m and re.match(r'psl\b', c, re.I) or more and m:
                    more = not c.endswith(';')      # the statement continues in the next comment line
                    continue
                more = False
                if re.match(r'(\w+\s*:\s*)?(assert|assume|cover)\s*(always\b|never\b|eventually!|\{)', c, re.I):
                    r.append({'source': '%s:%d' % (f, n), 'text': l.strip()[:120]})
    return r


def commands(script):
    """The ghdl commands of a script: (files, options)"""
    for l in script:
        w = re.sub(r'^\s*yosys\s+', '', l).split('#')[0].split()
        if w and w[0] == 'ghdl':
            yield [x.strip('"') for x in w[1:] if re.search(r'\.(vhdl?|psl)"?$', x, re.I)], w[1:]


def not_in_proof(script, folder, cells, nets):
    """Checks of the VHDL files without a check in the design.  Returns (lost, others): lost has a known cause and should be repaired,
    others are constant or in code that is not used."""
    places, used = {}, {}
    for kind, items in (('check', [c for c in cells.values() if c['type'] in ('$check', '$assert', '$cover', '$live')]), ('all', list(cells.values()) + list(nets.values()))):
        for c in items:
            for s in re.split(r'[| ]', c.get('attributes', {}).get('src', '')):
                m = re.match(r'(.*?):(\d+)\b', s)
                if m:
                    f = os.path.realpath(os.path.join(folder, m.group(1)))
                    (places if kind == 'check' else used).setdefault(f, set()).add(int(m.group(2)))
    lost, others, vunits, found = [], [], {}, []
    for files, options in commands(script):
        for f in files:
            p = os.path.realpath(os.path.join(folder, f))
            if not os.path.isfile(p):
                continue
            checks, units = scan(open(p, encoding="utf-8", errors="replace").read(), any(x == '-fpsl' for x in options))
            for u in units:
                if u[0] == 'vunit':
                    vunits.setdefault(u[2], []).append(u[1])
            found += [(f, p, c, options) for c in checks]
    for f, p, c, options in found:
        if any(c['line'] <= l <= c['last'] for l in places.get(p, ())):
            continue
        u = c['unit']
        cause = 'off' if c['off'] else 'formal' if '--no-formal' in options else c['cause'] or ('assumes' if '--assert-assumes' in options else None)
        if not cause and u and u[0] == 'vunit' and len(vunits[u[2]]) > 1 and not any(u[3] <= l <= u[4] for l in places.get(p, ())):
            cause = 'vunit'
        unused = u and not any(u[3] <= l <= u[4] for l in used.get(p, ()))
        if not cause and unused and u[0] == 'vunit':
            cause = 'entity'
        e = {'source': '%s:%d' % (f, c['line']), 'text': c['text']}
        if cause:
            lost.append(dict(e, why=CAUSES[cause]))
        else:
            others.append(dict(e, why='%s %s is not used in the design' % (u[0], u[1]) if unused else 'constant condition that is true, or code that is never used'))
    return lost, others

