"""The checks of VHDL that end a simulation: a value outside the range of its type, an index outside of an array.

GHDL adds an assertion for each of them with --assert-range.  They are examined in a file of their own, without the assertions of the user,
and never counted as assertions of the user.  The assumptions of the user stay.
"""
import json, os, re
import analysis, assertions

core = None                 # core.py
NAME = re.compile(r'(range|index)_check_(m?\d+)_to_(m?\d+)_(\d+)$')
TITLE = 'VALUES OUT OF RANGE'
ONLY = 'chformal -assert -cover -live -fair -remove */t:$check */t:$assert */t:$cover */t:$live */t:$fair %u %u %u %u */n:*range_check_* */n:*index_check_* %u %d'
NOT_FOUND = 'Not examined by this part: overflow of the type integer (the value after it can be within the range and look right), slices with variable bounds, and VHDL files that were compiled before into a library.'


def own_file(text):
    """The .sby file (of one task, from SBY itself) with the checks: (text, is there a ghdl command?)"""
    r, part, found, done = [], None, False, False
    # A top entity in VHDL has free inputs: assume that they are values of their type.  Below a design in another language this would
    # restrict that design and could prove something wrong, so there the inputs are checked.
    lines = text.split('\n')
    other = any(re.match(r'\s*(yosys\s+)?(read\w*|verific|synlig|import\w*|uhdm\w*|techmap|design)\b', l) for l in lines)
    single = [l for l in lines if re.match(r'\s*(yosys\s+)?ghdl\s', l)]
    alone = not other and len(single) == 1 and not re.search(r'\s--?read\b', single[0])
    option = '--assert-range' + (' --assume-input-range' if alone else '')
    for l in lines:
        m = re.match(r'\s*\[(\w+)', l)
        if m:
            if part == 'script':
                r.append(ONLY)
                done = True
            part = m.group(1)
        elif part == 'script' and re.match(r'\s*(yosys\s+)?ghdl\s', l):
            l, found = re.sub(r'^(\s*(?:yosys\s+)?ghdl(?:\s+--?read)?)(?=\s)', r'\1 ' + option, re.sub(r'\s--(no-formal|assert-assumes)\b', '', l)), True
        elif part == 'options' and re.match(r'\s*(expect|timeout|skip|append)\b', l):
            continue
        elif part == 'options' and re.match(r'\s*mode\s', l):
            l = 'mode prove'
        r.append(l)
    if part == 'script' and not done:
        r.append(ONLY)
    return '\n'.join(r) + '\n', found


def number(s):
    return -int(s[1:]) if s[0] == 'm' else int(s)


class NoLayouts:
    layouts = {}


def registered(m, name):
    """Is the check of clocked code?  Then its result goes through a register, and the value was wrong one step before the failure."""
    by = {b: c for c in m['cells'].values() for p, l in c['connections'].items() if c.get('port_directions', {}).get(p) == 'output' for b in l if isinstance(b, int)}
    num = NAME.search(name).group(4)
    val = {b for n, x in m['netnames'].items() if re.search(r'_check_m?\d+_to_m?\d+_(signed\d+|value)_%s$' % num, n) for b in x['bits']}
    c = next(x for n, x in m['cells'].items() if n == name or n.endswith(NAME.search(name).group(0)) and x['type'] in analysis.CHECKS)
    todo, seen = [b for p in ('A', 'EN') for b in c['connections'].get(p, [])], set()
    while todo:
        b = todo.pop()
        if b in seen or not isinstance(b, int):
            continue
        seen.add(b)
        if b in val:
            return False
        x = by.get(b)
        if x and not analysis.FF.match(x['type']):
            todo += [y for p, l in x['connections'].items() if x['port_directions'].get(p) == 'input' for y in l]
    return True


def value(trace, row_name, step):
    """The value that was checked, in this step.  A trace leaves out zeros on the left, and Yosys removes bits that are always 0, so the sign needs the width of GHDL in the name."""
    try:
        rows, keys = assertions.read_vcd(trace, NoLayouts)
    except (OSError, ValueError, IndexError):
        return None
    num = NAME.search(row_name).group(4)
    end = re.compile(r'(?:range|index)_check_m?\d+_to_m?\d+_(signed|value)(\d*)_%s$' % num)
    for n, i in keys.items():
        k = end.search(n)
        if k and 0 <= step < len(rows) and re.match('[01]+$', rows[step].get(i) or ''):
            x, w = int(rows[step][i], 2), int(k.group(2) or 0)
            return x - (1 << w) if w and x >> (w - 1) else x


def no_start_value(data, names):
    """Registers among NAMES that can start with any value"""
    m, r = data['modules'][next(iter(data['modules']))], []
    q = {b for c in m['cells'].values() if analysis.FF.match(c['type']) for b in c['connections'].get('Q', []) if isinstance(b, int)}
    for n in names:
        x = m['netnames'].get(n)
        if x and any(b in q for b in x['bits']) and not re.search('[01]', str(x['attributes'].get('init', ''))):
            r.append(n)
    return r


def range_report(a, job, v, env, res):
    """res: checks (list), not_checked (places GHDL names), note"""
    wd, lf = os.path.join(job.dir, 'setup'), os.path.join(job.dir, 'setup.log')
    rc, _ = core.execute([v['sby'], '--yosys', v['command'], '--setup', '-d', wd, a['_path']] + ([a['task']] if a.get('task') else []), lf, a['_cwd'], env, 120, job)
    if rc != 0:
        raise ValueError('SBY cannot prepare the file: ' + core.text_of(lf).strip()[-600:])
    text, found = own_file(core.text_of(os.path.join(wd, 'config.sby')))
    if not found:
        raise ValueError('the script has no ghdl command; only VHDL has these checks')
    path = os.path.join(job.dir, 'ranges.sby')
    with open(path, 'w') as f:
        f.write(text)
    c, none = {}, False
    b = {k: x for k, x in a.items() if k != 'task'}
    try:
        assertions.check_assertions(dict(b, _path=path, timeout=min(a.get('timeout', 40), 40)), job, v, env, c)
    except ValueError as e:
        if re.search(r"unknown command option.*assert-range", str(e) + core.text_of(os.path.join(job.dir, 'design.log'))):
            raise ValueError('this GHDL does not know the option --assert-range, which makes the checks')
        none = '0 assertions' in str(e)
        if not none:
            raise
    log = core.text_of(os.path.join(job.dir, 'design.log'))
    if 'assert-range' not in core.text_of(os.path.join(job.dir, 'design.ys')):
        raise ValueError('the option --assert-range did not reach GHDL')
    src = os.path.join(job.dir, 'design', 'src') + os.sep
    res['not_checked'] = [{'source': p.replace(src, ''), 'why': w} for p, w in dict.fromkeys(re.findall(r'^(\S+?:\d+:\d+):warning: range is not checked: (.*?)(?: \[.*)?$', log, re.M))]
    if 'elements of an input may be out of their range' in log:
        res['note'] = 'Elements of an input of the top entity (array or record) can have values out of their range in this proof, so a failure that starts with them is not real.'
    if c.get('contradicting_assumptions'):
        raise ValueError('the assumptions contradict each other, so a result would mean nothing')
    x = [y for y in c.get('attention', []) if 'could not be assigned' in y]
    if x:
        raise ValueError(x[0])
    res['checks'] = l = []
    data = json.loads(core.text_of(os.path.join(job.dir, 'design.json'))) if c.get('assertions') else None
    for e in c.get('assertions', []):
        m = NAME.search(e['name'])
        if not m:
            raise ValueError('%s is not a check of a range' % e['name'])
        x = {'kind': m.group(1), 'source': e['source'], 'low': number(m.group(2)), 'high': number(m.group(3)), 'verdict':
             'fails' if e['verdict'] == 'fails' else 'proven' if e['verdict'] in ('proven', 'independent_of_design', 'never_triggered', 'checks_nothing') else 'open'}
        for k in ('step', 'note', 'values', 'trace', 'no_failure_up_to_step'):
            if k in e:
                x[k] = {n: y for n, y in e[k].items() if not re.search('_check_', n)} if k == 'values' else e[k]
        if x['verdict'] == 'fails':
            if e.get('trace'):
                m = data['modules'][next(iter(data['modules']))]
                x['step'] -= registered(m, e['name'])
                y = value(e['trace'], e['name'], x['step'])
                if y is not None:
                    x['value'] = y
            s = no_start_value(data, e.get('looks_at', []))
            if s:
                x['any_start_value'] = s
        l.append(x)
    # one place can have several checks, for example a function that is called twice
    l.sort(key=lambda x: (('fails', 'open', 'proven').index(x['verdict']), [int(y) if y.isdigit() else y for y in re.split(r'(\d+)', x['source'])]))
    return res


def lines(r, wrap, block):
    """The part of the report as text"""
    if r.get('error'):
        return [wrap('Not examined: ' + r['error'] + '.')]
    t, l = [], r['checks']
    n = {k: sum(x['verdict'] == k for x in l) for k in ('fails', 'open', 'proven')}
    if not l:
        t.append('  No place in the VHDL needs a check: no value can leave its range.' if not r['not_checked'] else '  No checks were made.')
    else:
        t.append(wrap('%d place(s) where a simulation would check: %d with an error, %d open, %d proven. They are not assertions of the file and not counted above.' % (len(l), n['fails'], n['open'], n['proven'])))
    for x in [x for x in l if x['verdict'] == 'fails']:
        what = 'index %s, the array has %d to %d' if x['kind'] == 'index' else 'value %s, the range is %d to %d'
        t.append(wrap('ERROR   %s: %s, %s.' % (x['source'], what % (x.get('value', 'too large or too small'), x['low'], x['high']), 'in step %s' % x['step'] if 'step' in x else x.get('note', 'step not known')), 10, '  '))
        t += block(x['values'], 10) if x.get('values') else []
        if x.get('any_start_value'):
            t.append(wrap('%s without a start value in the VHDL: a simulation starts with the leftmost value, the proof with any value. The error may only come from there.' % ', '.join(x['any_start_value']), 10))
        if x.get('trace'):
            t.append('          trace: ' + x['trace'])
    for x in [x for x in l if x['verdict'] == 'open']:
        t.append(wrap('OPEN    %s: %s %d to %d, %s' % (x['source'], x['kind'], x['low'], x['high'], 'no error up to step %d, not a proof' % x['no_failure_up_to_step'] if 'no_failure_up_to_step' in x else 'no result'), 10, '  '))
    ok = [x for x in l if x['verdict'] == 'proven']
    if ok:
        p = list(dict.fromkeys(x['source'] for x in ok))
        t.append(wrap('proven  %s%s' % (', '.join(p[:12]), ' and %d more' % (len(p) - 12) if len(p) > 12 else ''), 10, '  '))
    for w in dict.fromkeys(x['why'] for x in r['not_checked']):
        t.append(wrap('NOT CHECKED: %s: %s.' % (', '.join([x['source'] for x in r['not_checked'] if x['why'] == w][:8]), w), 10, '  '))
    if r.get('note'):
        t.append(wrap(r['note']))
    t.append(wrap(NOT_FOUND))
    return t
