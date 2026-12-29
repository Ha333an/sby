"""check_assertions: what is known about each assertion before a long run."""
import collections, json, os, re
import analysis
from analysis import CLOCKS, FF, ANY, Design, kind, places, read, run

core = None                 # core.py
EDGE = CLOCKS


# ---------------------------------------------------------------- structure

class Net:
    """Who drives a bit, and the names that the user gave."""

    def __init__(self, d):
        self.d, self.drv, self.pos, self.name = d, {}, {}, {}
        for n, c in d.m['cells'].items():
            for p, bits in c['connections'].items():
                if c.get('port_directions', {}).get(p) == 'output':
                    for i, b in enumerate(bits):
                        self.drv[b], self.pos[b] = n, (p, i)
        checks = {n for n, c in d.m['cells'].items() if kind(c)}
        self.names = d.names()
        for n, x in sorted(self.names.items(), key=lambda y: (y[0].count('.'), y[0])):
            if n not in checks:
                for i, b in enumerate(x['bits']):
                    if isinstance(b, int):
                        self.name.setdefault(b, (n, i))

    def inputs(self, b, clocks=False):
        """The input bits that decide the output bit B of its cell."""
        c = self.d.m['cells'][self.drv[b]]
        x, t, (port, i) = c['connections'], c['type'], self.pos[b]
        all_ = lambda *skip: [y for p, l in x.items() if c['port_directions'].get(p) != 'output' and p not in skip and (clocks or p not in EDGE) for y in l]
        if t in ('$mux', '$bwmux', '$_MUX_'):
            r = [x['A'][i], x['B'][i]] + (x['S'][i:i + 1] if t == '$bwmux' else x['S'])
        elif t == '$pmux':
            r = [x['A'][i]] + x['B'][i::len(x['A'])] + x['S']
        elif t in ('$and', '$or', '$xor', '$xnor', '$not', '$pos'):
            r = []
            for p in 'AB':
                if p in x:
                    sign = int(c['parameters'].get(p + '_SIGNED', '0'), 2)
                    r += [x[p][i]] if i < len(x[p]) else x[p][-1:] if sign else []
        elif FF.match(t) and port == 'Q':
            wide = [p for p in ('D', 'AD', 'SET', 'CLR') if len(x.get(p, [])) == len(x['Q'])]
            r = all_(*wide) + [x[p][i] for p in wide]
        else:
            r = all_()
        return [y for y in r if isinstance(y, int)]

    def cone(self, bits, stop=False, clocks=False):
        """(cells, bits) that BITS depend on, through registers.  STOP: only up to the first signals with a name."""
        todo, cells, seen = [b for b in bits if isinstance(b, int)], set(), set()
        while todo:
            b = todo.pop()
            if b in seen:
                continue
            seen.add(b)
            if stop and b in self.name:
                continue
            if b in self.drv:
                cells.add(self.drv[b])
                todo += self.inputs(b, clocks)
        return cells, seen

    def used(self, bits):
        r = collections.defaultdict(set)
        for b in bits:
            if b in self.name:
                r[self.name[b][0]].add(self.name[b][1])
        return r

    def signals(self, bits):
        return sorted({self.name[b][0] for b in bits if b in self.name})


def inputs_of(c):
    """The bits that a check looks at."""
    return [b for p in ('A', 'EN') for b in c['connections'].get(p, [])]


def size(d, cells, bits):
    m = d.m['cells']
    r = collections.OrderedDict(register_bits=sum(1 for n in cells if FF.match(m[n]['type']) for b in m[n]['connections'].get('Q', []) if b in bits))
    mem = [int(m[n]['parameters']['SIZE'], 2) * int(m[n]['parameters']['WIDTH'], 2) for n in cells if m[n]['type'] in ('$mem', '$mem_v2')]
    if mem:
        r['memories'], r['memory_bits'] = len(mem), sum(mem)
    r['multipliers_dividers'] = sum(1 for n in cells if m[n]['type'] in ('$mul', '$div', '$mod', '$divfloor', '$modfloor', '$macc', '$macc_v2'))
    if not r['multipliers_dividers']:
        del r['multipliers_dividers']
    return r


# ---------------------------------------------------------------- traces

def read_vcd(path, d):
    """(signal -> value (a string of bits) at the start of each step; signal -> key), with the elements of the records of D"""
    ids, scope, val, rows, t = collections.defaultdict(list), [], {}, [], None
    with open(path) as f:
        head = True
        for l in f:
            w = l.split()
            if not w:
                continue
            if head:
                if w[0] == '$scope':
                    scope.append(w[2])
                elif w[0] == '$upscope':
                    scope.pop()
                elif w[0] == '$var':
                    ids[w[3]].append('.'.join(scope[1:] + [w[4]]).replace('\\', ''))
                elif w[0] == '$enddefinitions':
                    head = False
            elif w[0][0] == '#':
                if t is not None and t % 10 == 0:
                    rows.append(dict(val))
                t = int(w[0][1:])
            elif w[0][0] == 'b':
                val[w[1]] = w[0][1:]
            elif w[0][0] in '01xz':
                val[w[0][1:]] = w[0][0]
    if t is not None and t % 10 == 0 and len(rows) <= t // 10:
        rows.append(dict(val))
    keys = {n: i for i, l in ids.items() for n in l}
    for n, f in d.layouts.items():
        for pre in ('', 'changed.'):
            i = keys.get(pre + n)
            for m, off, w in f if i is not None else []:
                keys[pre + m] = pre + m
                for r in rows:
                    v = r.get(i)
                    if v is not None:
                        v = v if len(v) >= sum(y[2] for y in f) else v.rjust(sum(y[2] for y in f), v[0] if v[0] in 'xz' else '0')
                        r[pre + m] = v[len(v) - off - w:len(v) - off]
    return rows, keys


def show(v):
    if v is None or len(v) == 1 or re.search('[^01]', v):
        return v
    return str(int(v, 2)) if len(v) < 16 else '0x%0*x' % ((len(v) + 3) // 4, int(v, 2))


def show_in(d, name, v):
    """The value of a signal: the name of the state for an enumeration type, integers in decimal, otherwise a number"""
    return d.state(name, v) or d.integer(name, v) or show(v)


def table(path, d, signals, last=None, steps=6, used=None):
    """The values of SIGNALS in the last STEPS steps up to step LAST.  USED: signal -> bits of interest, for wide ones like records."""
    rows, ids = read_vcd(path, d)
    last = len(rows) - 1 if last is None else min(last, len(rows) - 1)
    first = max(0, last - steps + 1)
    r = collections.OrderedDict(steps='%d to %d' % (first, last))
    for s in signals:
        if s in ids:
            v, n = [rows[i].get(ids[s]) for i in range(first, last + 1)], s
            b = (used or {}).get(s)
            if b and all(v) and len(v[0]) > 32 and max(b) - min(b) + 1 < len(v[0]):
                n, v = '%s[%d:%d]' % (s, max(b), min(b)), [x[len(x) - 1 - max(b):len(x) - min(b)] for x in v]
            r[n] = ' '.join(str(show_in(d, s, x)) for x in v)
    return r


# ---------------------------------------------------------------- check_assertions

VERDICT = collections.OrderedDict([
    ('fails', 'there is a sequence of inputs where the assertion is wrong: an error in the design or in the assertion'),
    ('checks_nothing', 'the assertion is a constant after reading the files, so it can never fail'),
    ('independent_of_design', 'proven to be true for ANY values of the signals: it says nothing about the design'),
    ('never_triggered', 'proven: the left side of the implication never happens (under the assumptions), so the assertion never checks anything'),
    ('not_triggered', 'the left side of the implication was not reached within the depth; this does NOT mean that it is impossible'),
    ('proven', 'proven for all time, under the assumptions'),
    ('open', 'neither a failure nor a proof within the time limit'),
    ('live_fails', 'the promise (eventually!, s_eventually) is broken: there is an endless sequence of inputs where it is never kept'),
    ('live_holds', 'the promise is always kept, IF the other assertions hold: `mode live` supposes them. A run with mode prove or bmc is needed as well'),
    ('needs_mode_live', 'a promise without a time limit (eventually!, until!, before!, next_event!, s_eventually; not next!): only `mode live` examines it, prove and bmc do not. '
                        'mode live alone is not enough either, because it supposes that the other assertions hold. Not decided here'),
])
BAD = ('fails', 'live_fails', 'checks_nothing', 'independent_of_design', 'never_triggered', 'not_triggered')


def reached(r):
    """name -> step of the reached cover statements, last complete step (or None: all of them)"""
    log = core.text_of(r['log'])
    hit = {m.group(2): int(m.group(1)) for m in re.finditer(r'Reached cover statement (?:in|at) step (\d+) at \S+: (?:\S*\.)?(\w+)', log)}
    s = [int(m) for m in re.findall(r'Checking cover reachability in step (\d+)', log)]
    return hit, None if r['status'] in ('PASS', 'FAIL') else (max(s) - 1 if s else -1)


def traces(r):
    """name -> (trace file, step) from the summary of SBY"""
    st = core.text_of(os.path.join(r['workdir'], 'status')).split()
    comp = core.text_of(os.path.join(r['workdir'], st[0])) if st else ''
    out, cur = {}, None
    for l in comp.split('\n') + core.text_of(r['log']).split('\n'):
        m = re.search(r'counterexample trace.*?: (\S+\.vcd)', l)
        if m:
            cur = m.group(1)
        m = re.search(r'failed assertion (?:\S*\.)?(\w+)(?: at \S+)? (?:in )?step (\d+)', l)
        if m and m.group(1) not in out:
            p = cur and [q for q in (cur, os.path.join(os.path.dirname(r['workdir']), cur), os.path.join(r['workdir'], cur)) if os.path.isfile(q)]
            out[m.group(1)] = (p[0] if p else None, int(m.group(2)))
    return out


def source_of(c, folders):
    """The place of an assertion.  After flattening, a cell can also have the place of the instance: prefer the one with a statement."""
    l = places(c['attributes'].get('src'), folders)
    for p in l if len(l) > 1 else []:
        if re.search(r'\b(assert|assume|cover|report|restrict|property)\b', statement(p, folders), re.I):
            return p
    vhdl = [p for p in l if re.search(r'\.(vhdl?|psl):', p, re.I)]
    return (vhdl or l or [None])[0]


def statement(source, folders):
    """The text of an assertion from FILE:LINE.COLUMN on up to its ';', without comments; '' if it cannot be read"""
    m = re.match(r'(.*):(\d+)(?:\.(\d+))?', str(source or ''))
    f = m and next((p for p in [os.path.join(x, m.group(1)) for x in folders] if os.path.isfile(p)), None)
    if not f:
        return ''
    l = core.text_of(f).split('\n')[int(m.group(2)) - 1:][:60]
    if not l:
        return ''
    psl = re.match(r'\s*--\s*psl\b', l[0], re.I)
    r = [l[0][int(m.group(3) or 1) - 1:]] + ([re.sub(r'^\s*--(\s*psl\b)?', '', x, flags=re.I) for x in l[1:]] if psl else l[1:])
    return re.sub(r'--.*' if f.lower().endswith(('.vhd', '.vhdl', '.psl')) else r'//.*', '', '\n'.join(r)).split(';')[0]


def only_checks(d, net, names):
    """The checks NAMES with free signals: every signal with a name can have any value in every step."""
    x = d.copy()
    cells, bits = net.cone([b for n in names for b in inputs_of(d.m['cells'][n])], True)
    init = d.inits()
    x.m['cells'] = {n: c for n, c in x.m['cells'].items() if n in cells or n in names}
    ports = {b for p in d.m['ports'].values() if p['direction'] == 'input' for b in p['bits']}
    clk = {b for n in list(cells) + list(names) for p in EDGE for b in x.m['cells'][n]['connections'].get(p, []) if isinstance(b, int)}
    x.m['ports'] = {n: p for n, p in x.m['ports'].items() if p['direction'] == 'input'}
    out = {b for n in cells for p, l in x.m['cells'][n]['connections'].items() if x.m['cells'][n]['port_directions'].get(p) == 'output' for b in l}
    free = sorted((bits | clk) - out - ports)
    # a named signal can be the output of a cell that the cone has for another bit
    for n in cells:
        c = x.m['cells'][n]
        for p, l in c['connections'].items():
            if c['port_directions'].get(p) == 'output':
                for i, b in enumerate(l):
                    if b in net.name and b in bits:
                        l[i] = x.new_bit()
                        if b not in ports:
                            free.append(b)
    for i, b in enumerate(sorted(set(free))):
        x.cell('$free$%d' % i, '$anyseq', ('Y',), {'WIDTH': format(1, '032b')}, Y=[b])
    q = {b for c in x.ffs().values() for b in c['connections']['Q']}
    x.set_inits({b: v for b, v in init.items() if b in q})
    return x


def check_assertions(a, job, v, env, res):
    import loops
    limit = core.number(a, 'timeout', 40, 5, 86400)
    loop_depth, loop_limit = core.number(a, 'loop_depth', 50, 2, 100000), core.number(a, 'loop_timeout', limit, 5, 86400)
    d, opts, _, info = analysis.load(a, job, v, env)
    folders, att = info.pop('_src'), info['attention']
    depth = core.number(a, 'depth', 20, 2, 100000)
    multi = {'multiclock': opts['multiclock']} if 'multiclock' in opts else {}
    path = lambda n: os.path.join(job.dir, n)
    net = Net(d)
    res.update(info, depth=depth)
    if multi:
        att.append('several clocks: a step is not a clock cycle but one change of the inputs')

    # plain names for the solvers, the names of the user for the result
    old, d.m['cells'] = d.m['cells'], {}
    who = collections.OrderedDict()                # new name -> (kind, name of the user)
    for n, c in old.items():
        k = kind(c)
        new = '%s%03d' % (k, sum(1 for y in who.values() if y[0] == k)) if k else n
        if k:
            who[new] = (k, n)
        d.m['cells'][new] = c
    net = Net(d)
    cells = d.m['cells']
    by_name = {n: x for x, (k, n) in who.items()}
    names = [x for x, (k, _) in who.items() if k in ('assert', 'live')]
    # GHDL makes two checks for a strong operator: x for the part with a time limit and x.live for the promise.
    # If the first one is empty, only the promise is left.
    promise = lambda x: who[x][0] == 'live' and who[x][1].endswith('.live') and by_name.get(who[x][1][:-5])
    empty = {promise(x): x for x in names if promise(x) and cells[promise(x)]['connections']['A'] == ['1']}
    names = [x for x in names if x not in empty]
    if not names:
        raise ValueError('the design has 0 assertions: every run passes and checks NOTHING. ' + ' '.join(att))
    trigger = {}                                   # assertion -> cover statement of its left side
    for x in names:
        c = by_name.get(who[x][1] + '.cover') or (promise(x) and by_name.get(who[x][1][:-5] + '.cover'))
        if c and who[c][0] == 'cover':
            trigger[x] = c
        elif who[x][0] == 'assert' and cells[x]['connections']['EN'] not in (['1'], ['0']):
            trigger[x] = None                      # an immediate assertion: the condition around it
    def driven(b, types, port='A'):
        c = cells.get(net.drv.get(b))
        return c['connections'] if c and c['type'] in types and len(c['connections'][port]) == 1 else None

    def left_side(x):
        """The left side from the form of the assertion: g in a register of !g || y (an assert statement inside of an
        if of a clocked process, GHDL), x in !(x && !y) (read_slang for x |-> y)"""
        a = cells[x]['connections']['A'][0]
        register = driven(a, ('$dff',), 'D')
        inner = register and driven(register['D'][0], ('$or', '$logic_or'))
        if inner:
            n = [driven(inner[p][0], ('$not', '$logic_not')) for p in ('A', 'B')]
            if bool(n[0]) != bool(n[1]):
                return (n[0] or n[1])['A'][0]
        outer = driven(a, ('$logic_not',))
        inner = outer and driven(outer['A'][0], ('$logic_and',))
        if inner:
            for p, q in (('A', 'B'), ('B', 'A')):
                if driven(inner[q][0], ('$logic_not',)) and not driven(inner[p][0], ('$logic_not',)):
                    return inner[p][0]
        return None

    told = set()                                   # their left side was found in the form of the assertion
    # the bits which all are true when an immediate assertion is looked at
    when = {x: cells[x]['connections']['EN'][:1] for x, c in trigger.items() if c is None}
    for x in names:
        en = cells[x]['connections']['EN']
        if not trigger.get(x) and who[x][0] == 'assert' and en != ['0']:
            g = left_side(x)
            if g is not None:
                trigger[x], when[x] = None, [g] if en == ['1'] else [g, en[0]]
                told.add(x)
    both = lambda y, x: when[x][0] if len(when[x]) == 1 else y.op('$when$' + x, '$logic_and', when[x][:1], when[x][1:])
    # a plain implication `a -> b` has no cover statement for its left side: say so
    unknown = {}
    for x in [x for x in names if not trigger.get(x) and x not in told]:
        place = source_of(cells[x], folders)
        text = statement(place, folders)
        if not text:
            unknown[x] = 'not known if this is an implication whose left side never happens: its source text was not found'
        elif re.search(r'->|\|=>' if re.search(r'\.(vhdl?|psl):', str(place), re.I) else r'->|=>', text):
            unknown[x] = 'not known whether the left side of the implication ever happens: there is no cover statement for it'
    own = [x for x, (k, _) in who.items() if k == 'cover' and x not in trigger.values()]
    assume = [x for x, (k, _) in who.items() if k == 'assume']
    label = lambda x: who[x][1][:-5] if x in empty.values() else who[x][1]
    src = lambda x: source_of(cells[x], folders)
    row = {x: collections.OrderedDict(name=label(x), source=src(x)) for x in names}
    done, loop = {}, {}
    job.progress = lambda: {'checks': info['checks'], 'finished_parts': sorted(done)}
    const = [x for x in names if cells[x]['connections']['A'] == ['1'] or cells[x]['connections']['EN'] == ['0']]
    test = [x for x in names if who[x][0] == 'assert' and x not in const]

    def alive(x, n):
        """Cover statements for: there are inputs that satisfy the assumptions in the steps 0 to K."""
        b = x.new_bit()
        x.cell('$alive$0', '$initstate', ('Y',), None, Y=[b])
        init = x.inits()
        for k in range(n):
            if k:
                q = x.new_bit()
                x.cell('$alive$%d' % k, '$ff', ('Q',), {'WIDTH': format(1, '032b')}, D=[b], Q=[q])
                init[q], b = '0', q
            x.check('alive%d' % k, '$cover', b)
        x.set_inits(init)

    def job_cover():
        x = d.copy()
        x.remove('assert', 'live', 'fair')
        if assume:
            alive(x, depth)
        for t, c in trigger.items():
            if c is None:
                x.check('on_' + t, '$cover', both(x, t))
        if not x.kinds().get('cover'):
            done['cover'] = ({}, None)
            return
        x.write(path('cover.json'))
        r = run(job, v, env, 'cover', dict(multi, mode='cover', depth=depth, vcd='off'), ['smtbmc yices'], [read(path('cover.json'))], limit)
        if r['status'] not in ('PASS', 'FAIL', 'TIMEOUT') and 'ssumptions are unsatisfiable' not in core.text_of(r['log']):
            raise ValueError('the search for the left sides ended with %s: %s; log: %s' % (r['status'], r.get('errors'), r['log']))
        done['cover'] = reached(r)

    def job_bmc():
        x = d.copy()
        x.remove('cover', 'live', 'fair')
        x.write(path('bmc.json'))
        r = run(job, v, env, 'bmc', dict(multi, mode='bmc', depth=depth), ['smtbmc --keep-going yices'], [read(path('bmc.json'))], limit)
        done['bmc'] = r

    def job_pdr():
        x = d.copy()
        x.remove('cover', 'live', 'fair')
        x.write(path('proof.json'))
        r = run(job, v, env, 'proof', dict(multi, mode='prove', vcd='off'), ['abc --keep-going pdr -T %d' % limit], [read(path('proof.json'))], limit + 5)
        done['proof'] = r

    def job_free():
        x = only_checks(d, net, test)
        x.write(path('free.json'))
        r = run(job, v, env, 'free', dict(multi, mode='prove', vcd='off'), ['abc --keep-going pdr -T %d' % min(limit, 20)], [read(path('free.json'))], min(limit, 20) + 5)
        done['independent'] = r

    def job_live(p):
        # one run for each promise: SBY gives only one result for all of them
        x = d.copy()
        x.remove('cover')
        for n in [n for n in x.m['cells'] if n != p and (n in const or n in empty or who.get(n, ('',))[0] == 'live')]:
            del x.m['cells'][n]
        x.write(path(p + '.json'))
        done[p] = run(job, v, env, p, dict(multi, mode='live'), ['aiger suprove'], [read(path(p + '.json'))], limit)
        if done[p]['status'] == 'PASS':
            return
        # the solver gives no trace, or no result at all
        near = net.cone(inputs_of(cells[p]), True)[1]
        need = net.cone([b for n in x.m['cells'] if kind(x.m['cells'][n]) for b in inputs_of(x.m['cells'][n])])[1]
        regs = {b for n in net.cone(inputs_of(cells[p]))[0] if FF.match(cells[n]['type']) for b in cells[n]['connections'].get('Q', [])}
        # what the promise looks at, all inputs that matter, then registers
        groups = [net.signals(near), net.signals({b for y in d.m['ports'].values() if y['direction'] == 'input' for b in y['bits']} & need), net.signals(regs)]
        ticks = net.signals({b for c in d.m['cells'].values() for q in EDGE for b in c['connections'].get(q, []) if isinstance(b, int)}) if multi else []
        looks = ticks[:6]
        for l, most in zip(groups, (16, 24, 16)):
            l = [n for n in l if n not in looks and n not in ticks]
            looks, cut = looks + l[:most], l[most:]
            if cut:
                att.append('%s: %d more signals are only in the trace: %s' % (label(p), len(cut), ', '.join(cut[:8]) + (' ...' if len(cut) > 8 else '')))
        try:
            loop[p] = loops.search(x, p, looks, job, v, env, bool(multi), loop_depth, loop_limit, ticks)
        except ValueError as e:
            loop[p] = {'error': 'the search for the loop did not work: %s' % e}

    live = [x for x in names if who[x][0] == 'live' and x not in const]
    parts = [job_cover] + [lambda p=p: job_live(p) for p in live] + ([job_bmc, job_pdr, job_free] if test else [])
    core.parallel(parts, lambda f: f(), min(len(parts), a['_jobs']))

    def states(r):
        if r['status'] not in ('PASS', 'FAIL', 'UNKNOWN', 'TIMEOUT'):
            att.append('the part "%s" ended with %s, its result is missing: %s; log: %s' % (r['task'], r['status'], (r.get('errors') or [''])[-1], r['log']))
            return {}
        st = analysis.property_states(r['workdir'])
        return {x: 'PASS' if r['status'] == 'PASS' else st.get(x) for x in test}

    # assumptions that contradict each other
    hit, end = done['cover']
    dead = None
    if assume:
        res['assumptions'] = [{'name': label(x), 'source': src(x)} for x in assume][:40]
        k = next((k for k in range(depth) if 'alive%d' % k not in hit), None)
        if k is not None and (end is None or k <= end):
            dead = k
        elif k is not None:
            att.append('it was only checked up to step %d that the assumptions do not contradict each other' % (k - 1))
    if dead is not None:
        guilty = []

        def without(x):
            y = d.copy()
            y.remove('assert', 'live', 'fair', 'cover')
            del y.m['cells'][x]
            alive(y, dead + 1)
            for k in range(dead):
                del y.m['cells']['alive%d' % k]
            y.write(path('without_%s.json' % x))
            r = run(job, v, env, 'without_' + x, dict(multi, mode='cover', depth=dead + 1, vcd='off'), ['smtbmc yices'], [read(path('without_%s.json' % x))], limit)
            if r['status'] == 'PASS':
                guilty.append(x)
        core.parallel(assume[:16], without, a['_jobs'])
        res['contradicting_assumptions'] = {'from_step': dead, 'involved': [{'name': label(x), 'source': src(x)} for x in assume if x in guilty],
                                            'means': 'no inputs satisfy the assumptions %s: from there on every assertion passes, whatever the design does. "involved": without this one alone there is no contradiction' %
                                            ('at all' if dead == 0 else 'in step %d and later' % dead)}
        att.insert(0, 'THE ASSUMPTIONS CONTRADICT EACH OTHER from step %d on: no proof with them means anything' % dead)

    bmc, fail, proof, free, clean = done.get('bmc'), {}, {}, {}, None
    if test:
        fail, proof, free = traces(bmc), states(done['proof']), states(done['independent'])
        log = core.text_of(bmc['log'])
        s = [int(m) for m in re.findall(r'Checking assertions in step (\d+)', log)]
        if bmc['status'] in ('PASS', 'FAIL') and dead is None:
            clean = depth - 1
        elif s and dead is None:
            clean = max(s) - 1
        # a failure must never get lost, whatever its name is
        lost = [n for n in fail if n not in row] or bmc['status'] == 'FAIL' and not fail and ['without a name']
        if lost:
            clean = None
            att.append('the solver found a failure that could not be assigned to an assertion (%s), so do not trust "open" or "proven" here; log: %s' % (', '.join(lost[:5]), bmc['log']))
        if done['proof']['status'] == 'FAIL' and 'FAIL' not in proof.values():
            att.append('the proof found a failure that could not be assigned to an assertion, so do not trust "open" or "proven" here; log: %s' % done['proof']['log'])
        if bmc['status'] not in ('PASS', 'FAIL', 'TIMEOUT') and dead is None:
            att.append('the search for failures ended with %s: %s; log: %s' % (bmc['status'], (bmc.get('errors') or [''])[-1], bmc['log']))

    # failures that are later than the depth: the step and the values help more than "it fails"
    late = [x for x in test if proof.get(x) == 'FAIL' and x not in fail]
    if late and clean is not None:
        y = d.copy()
        y.remove('cover', 'live', 'fair')
        for x in [x for x in test if x not in late]:
            del y.m['cells'][x]
        y.write(path('later.json'))
        r = run(job, v, env, 'later', dict(multi, mode='bmc', depth=5000, skip=clean + 1), ['smtbmc --keep-going yices'], [read(path('later.json'))], min(limit, a.get('_later', 20)))
        fail.update(traces(r))

    # left sides that were not reached: is it impossible?
    left = [x for x in trigger if (trigger[x] or 'on_' + x) not in hit]
    never = set()
    if left and dead is None:
        y = d.copy()
        y.remove('assert', 'live', 'fair', 'cover')
        for x in left:
            c = cells[trigger[x]]['connections'] if trigger[x] else None
            b = y.op('$act$' + x, '$logic_and', c['A'], c['EN']) if c else both(y, x)
            y.check('never_' + x, '$assert', y.op('$not$' + x, '$not', [b]))
        y.write(path('never.json'))
        r = run(job, v, env, 'never', dict(multi, mode='prove', vcd='off'), ['abc --keep-going pdr -T %d' % min(limit, a.get('_never', limit))], [read(path('never.json'))], min(limit, a.get('_never', limit)) + 5)
        st = analysis.property_states(r['workdir'])
        never = {x for x in left if r['status'] == 'PASS' or (r['status'] in ('FAIL', 'UNKNOWN', 'TIMEOUT') and st.get('never_' + x) == 'PASS')}

    for x in names:
        e, c = row[x], cells[x]
        cone, bits = net.cone(inputs_of(c))
        near = net.cone(inputs_of(c), True)[1]
        looks = net.signals(near)
        t = trigger.get(x, False)
        verdict = None
        if x in const:
            verdict = 'checks_nothing'
        elif who[x][0] == 'live':
            z, y = done.get(x) or {}, loop.get(x) or {}
            if z.get('status') == 'FAIL' or 'loop' in y:
                verdict = 'live_fails'
                e['decided_by'] = ('the solver suprove' if z.get('status') == 'FAIL' else 'the loop alone; the solver suprove ended with %s' % z.get('status'))
                if 'loop' not in y:
                    e['no_trace'] = 'FAIL from suprove, no trace found up to depth %s' % y.get('searched_up_to_step', 'unknown')
                e.update(y)
            elif dead is None and z.get('status') == 'PASS':
                verdict = 'live_holds'
            else:
                verdict = 'needs_mode_live'
                e.update({k: y[k] for k in y if k != 'searched_up_to_step'})
                e['mode_live'] = 'the run here ended with %s%s' % (z.get('status'), ': ' + (z.get('errors') or [''])[-1] if z.get('errors') else '')
        elif x in fail or proof.get(x) == 'FAIL':
            verdict = 'fails'
            f, step = fail.get(x, (None, None))
            if step is None:
                e['note'] = 'it fails after more than %s steps' % (clean + 1) if clean is not None else 'the step is not known'
            else:
                e['step'] = step
            if f:
                e['values'] = table(f, d, looks, step, used=net.used(near))
                e['trace'] = f
        elif free.get(x) == 'PASS':
            verdict = 'independent_of_design'
        elif dead is not None:
            verdict = 'open'
            e['note'] = 'not judged, because the assumptions contradict each other'
        elif x in never:
            verdict = 'never_triggered'
        elif x in left:
            verdict = 'not_triggered'
            e['searched'] = '%d steps' % (depth if end is None else end + 1)
            e['proof'] = 'proven' if proof.get(x) == 'PASS' else 'open'
        elif proof.get(x) == 'PASS':
            verdict = 'proven'
        else:
            verdict = 'open'
            e['no_failure_up_to_step'] = clean
        e['verdict'] = verdict
        e.move_to_end('verdict', last=False)
        e['looks_at'] = looks[:12]
        e['size'] = size(d, cone, bits)
        if t and t in hit:
            e['first_triggered_in_step'] = hit[t]
        elif t is None and 'on_' + x in hit:
            e['first_triggered_in_step' if x in told else 'first_examined_in_step'] = hit['on_' + x]
        if x in unknown and verdict in ('proven', 'open', 'live_holds'):
            e['trigger'] = unknown[x]
        if v.get('async_abort_wrong') and re.search(r'\basync_abort\b', statement(src(x), folders), re.I):
            e['caution'] = 'this GHDL has an error with async_abort: a failure while the abort condition is true is not real, and the left side may only have been reached there' 
    # mode live supposes the assertions
    if live:
        other = collections.OrderedDict((k, [row[y]['name'] for y in test if row[y]['verdict'] == k][:20]) for k in VERDICT)
        for x in live:
            e = row[x]
            e['assumes_other_assertions'] = dict({k: l for k, l in other.items() if l}, means=
                                                 'the loop shown is one where all of them hold, so it is a real failure whatever their own result is' if 'loop' in e else
                                                 'mode live supposes that all of them hold') if test else 'none: there are no other assertions'
            if e['verdict'] == 'live_holds' and other['fails']:
                att.append('%s: live_holds means little here, because it supposes assertions that fail: %s' % (e['name'], ', '.join(other['fails'][:5])))
    order = list(VERDICT)
    rows = sorted(row.values(), key=lambda e: order.index(e['verdict']))
    c = collections.Counter(e['verdict'] for e in rows)
    res['result'] = ', '.join('%d %s' % (c[k], k) for k in VERDICT if c.get(k))
    res['problems'] = sum(c[k] for k in BAD) + (dead is not None)
    res['meaning'] = {k: VERDICT[k] for k in VERDICT if c.get(k)}
    res['assertions'] = rows[:100]
    if len(rows) > 100:
        att.append('%d more assertions are only in assertions.json' % (len(rows) - 100))
    json.dump(rows, open(path('assertions.json'), 'w'), indent=1)
    res['values_are'] = 'one value per step; vectors as unsigned decimal numbers, from 16 bits on in hexadecimal'
    if live:
        att.append('%d promises without a time limit (eventually!, s_eventually): mode prove and bmc do not examine them; use mode live AND prove or bmc' % len(live))
    if own:
        res['covers'] = [{'name': label(x), 'source': src(x), 'reached_in_step': hit[x]} if x in hit else
                         {'name': label(x), 'source': src(x), 'reached_in_step': None, 'searched': '%d steps' % (depth if end is None else end + 1)} for x in own][:60]
    res['note'] = 'each assertion was examined alone with other engines than in the file; the run of the file itself can take longer'


# ---------------------------------------------------------------- assertion_times

ALONE = collections.OrderedDict([
    ('timeout', 'no result within the time limit: this one is slow'),
    ('not_inductive', 'no failure up to the depth, but the induction fails: from the state in `induction_starts_from`. If the design can never be in this state, '
                      'the assertion can be right and another assertion that excludes the state is missing; if it can, the depth is too small to see the failure'),
    ('fails', 'wrong for a sequence of inputs from the start'),
    ('unknown', 'the engine gave up'),
    ('tool_error', 'the run did not work, see `error`'),
    ('passes', 'the engines of the file prove it alone (mode bmc: no failure up to the depth)'),
])


def assertion_times(a, job, v, env, res):
    limit = core.number(a, 'timeout', 40, 2, 86400)
    d, opts, engines, info = analysis.load(a, job, v, env)
    folders, att = info.pop('_src'), info['attention']
    want = re.compile(a['only']) if a.get('only') else None
    res.update(info)
    if info['mode'] not in ('bmc', 'prove'):
        raise ValueError('mode %s: only bmc and prove examine assertions' % info['mode'])
    o = {k: x for k, x in opts.items() if k not in ('expect', 'timeout')}
    if a.get('_engines'):
        # a second look of the report: other engines, and a real proof also for a file with mode bmc
        engines, info['mode'], res['mode'], res['engines'] = a['_engines'], 'prove', 'prove', a['_engines']
        o = {k: x for k, x in o.items() if k in ('multiclock', 'depth')}
        o['mode'] = 'prove'
    net, cells = Net(d), d.m['cells']
    names = [n for n, c in cells.items() if kind(c) == 'assert']
    if any(kind(c) == 'live' for c in cells.values()):
        att.append('liveness assertions are not examined here')
    if want:
        names = [n for n in names if want.search(n)]
    if not names:
        raise ValueError('no assertions' + (' match %r' % a['only'] if want else ' in the design'))
    most = core.number(a, 'number', 60, 1, 10000)
    if len(names) > most:
        att.append('%d assertions were NOT examined: more than number (%d). Select with `only`' % (len(names) - most, most))
        names = names[:most]
    depth = int(o['depth']) if o.get('depth', '').isdigit() else 20
    rows = {}

    def summary():
        l = sorted(rows.values(), key=lambda e: (list(ALONE).index(e['alone']), -e['seconds']))
        c = collections.Counter(e['alone'] for e in l)
        return l, dict({k: c[k] for k in ALONE if c.get(k)}, not_finished=len(names) - len(l))
    job.progress = lambda: {'results': summary()[1], 'finished': [{k: e.get(k) for k in ('name', 'alone', 'seconds')} for e in summary()[0]][:40]}

    def design(x, others=()):
        y = d.copy()
        y.remove('cover', 'live', 'fair')
        for n, c in list(y.m['cells'].items()):
            if kind(c) == 'assert' and n != x:
                del y.m['cells'][n]
                if n in others:
                    y.cell('$other$' + n, '$assume', (), None, A=c['connections']['A'], EN=c['connections']['EN'])
        y.m['cells']['target'] = y.m['cells'].pop(x)
        return y

    def one(i):
        x = names[i]
        n = 'a%03d' % i
        near = net.cone(inputs_of(cells[x]), True)[1]
        looks = net.signals(near)
        cone, bits = net.cone(inputs_of(cells[x]))
        e = collections.OrderedDict(name=x, source=source_of(cells[x], folders), alone=None)
        design(x).write(os.path.join(job.dir, n + '.json'))
        r = run(job, v, env, n, o, engines, [read(os.path.join(job.dir, n + '.json'))], limit, len(engines) if a.get('_engines') else 1)
        e['seconds'] = r['seconds']
        raw = core.text_of(r['log'])
        ind = os.path.join(r['workdir'], 'engine_0', 'trace_induct.vcd')
        induct = info['mode'] == 'prove' and re.search(r'emporal induction failed', raw)
        if r['status'] == 'PASS':
            e['alone'] = 'passes'
        elif r['status'] == 'FAIL':
            e['alone'] = 'fails'
            f, step = traces(r).get('target', (None, None))
            e['step'] = step
            if f:
                e['values'], e['trace'] = table(f, d, looks, step, used=net.used(near)), f
        elif r['status'] == 'UNKNOWN' and induct:
            e['alone'] = 'not_inductive'
        elif r['status'] in ('TIMEOUT', 'UNKNOWN'):
            e['alone'] = 'timeout' if r['status'] == 'TIMEOUT' else 'unknown'
        else:
            e['alone'], e['error'] = 'tool_error', (r.get('errors') or [r['status']])[-2:]
        if e['alone'] == 'timeout':
            e['reached'] = [{k: y[k] for k in ('engine', 'part', 'step', 'finished', 'growth') if k in y} for y in core.progress.parts(raw, 0, depth, engines)]
        if e['alone'] == 'not_inductive' or induct and e['alone'] == 'timeout':
            if os.path.isfile(ind):
                e['induction_starts_from'] = table(ind, d, looks, None, min(depth + 1, 8), net.used(near))
                q = [b for m in cone if FF.match(cells[m]['type']) for b in cells[m]['connections'].get('Q', [])]
                q = [b for b in q if b in bits]
                more = [n for n in net.signals(q) if n not in looks]
                if more:
                    e['registers_in_this_state'] = table(ind, d, more[:12], None, min(depth + 1, 8), net.used(q))
                e['trace'] = ind
        e['looks_at'], e['size'] = looks[:12], size(d, cone, bits)
        rows[x] = e

    def together(i):
        """An induction that fails alone: with the other assertions as assumptions?  Not with wrong ones: they would prove anything."""
        x, e = names[i], rows[names[i]]
        others = [n for n, c in cells.items() if kind(c) == 'assert' and n != x and rows.get(n, {}).get('alone') != 'fails']
        if not others:
            return
        n = 'a%03d_with' % i
        design(x, others).write(os.path.join(job.dir, n + '.json'))
        r = run(job, v, env, n, o, engines, [read(os.path.join(job.dir, n + '.json'))], limit)
        e['with_the_other_assertions'] = {'PASS': 'proven, if the others are true: they help, keep them in the same run', 'UNKNOWN': 'also not inductive',
                                          'TIMEOUT': 'no result within the time limit'}.get(r['status'], r['status'])
        open_ = [n for n in others if rows.get(n, {}).get('alone') != 'passes']
        if r['status'] == 'PASS' and open_:
            e['others_without_proof'] = open_[:20]
    try:
        core.parallel(range(len(names)), one, a['_jobs'])
        core.parallel([i for i, n in enumerate(names) if 'induction_starts_from' in rows[n]], together, a['_jobs'])
    finally:
        l, c = summary()
        res['result'] = ', '.join('%d %s' % (n, k) for k, n in c.items() if n)
        res['meaning'] = {k: ALONE[k] for k in ALONE if k in c}
        res['slowest'] = [{'name': e['name'], 'seconds': e['seconds'], 'alone': e['alone']} for e in sorted(l, key=lambda e: -e['seconds'])][:10]
        res['assertions'] = l[:100]
        if len(l) > 100:
            att.append('%d more results are only in times.json' % (len(l) - 100))
        json.dump(l, open(os.path.join(job.dir, 'times.json'), 'w'), indent=1)
        res['note'] = 'measured with other runs at the same time and a limit of %d s for each; together in one run the assertions can be faster or slower' % limit
