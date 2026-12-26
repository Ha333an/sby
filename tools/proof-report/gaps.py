"""assertion_gaps: which parts of the design does no assertion check?"""
import glob, collections, json, os, re
import analysis, assertions
from analysis import FF, ANY, Design, kind, places, read, run

core = None                 # core.py


def canonical(d):
    """Names and order of the cells that only depend on the design, not on the assertions: the same seed then makes the same
    changes after an assertion was added."""
    drv = {}
    for n, c in d.m['cells'].items():
        for p in sorted(c['connections']):
            if c.get('port_directions', {}).get(p) == 'output':
                for b in c['connections'][p]:
                    drv[b] = n
    order, seen = [], set()
    todo = [b for n in sorted(d.m['ports']) for b in d.m['ports'][n]['bits'] if d.m['ports'][n]['direction'] != 'input'][::-1]
    while todo:
        n = drv.get(todo.pop())
        if n and n not in seen:
            seen.add(n)
            order.append(n)
            c = d.m['cells'][n]
            todo += [b for p in sorted(c['connections']) if c['port_directions'].get(p) != 'output' for b in c['connections'][p]][::-1]
    old = d.m['cells']
    d.m['cells'] = {('$d%05d' % i if n.startswith(('$', ':')) else n): old[n] for i, n in enumerate(order)}
    d.m['cells'].update({n: c for n, c in old.items() if n not in seen})


def base(e):
    """The signal that a change belongs to."""
    return re.sub(r'\[\d+\]$', '', e['signal']) if e.get('signal') else (e.get('computes') or ['without name'])[0]


def key(e, line):
    """The same change in another run, although lines were added to the file."""
    return [base(e), e.get('signal'), e['change'], line(e)]


class Lines:
    def __init__(self, folders):
        self.folders, self.files = folders, {}

    def __call__(self, e):
        """The source text of the changed logic."""
        for s in e.get('source', [])[:1]:
            m = re.match(r'(.*?):(\d+)', s)
            if m:
                for p in [m.group(1)] + [os.path.join(f, m.group(1)) for f in self.folders]:
                    if p not in self.files and os.path.isfile(p):
                        self.files[p] = core.text_of(p).split('\n')
                    if p in self.files:
                        l = self.files[p]
                        return l[int(m.group(2)) - 1].strip()[:140] if int(m.group(2)) <= len(l) else None
        return None


def origin(d, net, name):
    """(signals that decide NAME, is it a register, do these signals alone decide it)"""
    bits = [b for b in net.names[name]['bits'] if isinstance(b, int)]
    reg, sure = False, True
    for n in {net.drv[b] for b in bits if b in net.drv}:
        c = d.m['cells'][n]
        if FF.match(c['type']):
            reg = True
            sure = sure and not analysis.loads(c, 0)
        elif reg or c['type'] in ANY + ('$initstate', '$mem', '$mem_v2'):
            sure = False
    if reg and any(not FF.match(d.m['cells'][net.drv[b]]['type']) for b in bits if b in net.drv):
        sure = False
    ins = [y for b in bits if b in net.drv for y in net.inputs(b)]
    cells, seen = net.cone(ins, True)
    if any(FF.match(d.m['cells'][n]['type']) or d.m['cells'][n]['type'] in ANY + ('$initstate', '$mem', '$mem_v2') for n in cells):
        sure = False
    return net.signals(seen), reg, sure


def types(d, net, folders):
    """The word of the type in the VHDL declaration of each signal"""
    r = {}
    # GHDL gives no source location for the ports of the top module
    for f in sorted({f for x in folders for e in ('vhd', 'vhdl') for f in glob.glob(os.path.join(glob.escape(x), '**', '*.' + e), recursive=x == folders[0])}):
        m = re.search(r'\bentity\s+%s\s+is\b(.*?)\bend\b' % re.escape(d.top), re.sub(r'--.*', '', core.text_of(f)), re.I | re.S)
        if m:
            port = re.split(r'\bport\s*\(', m.group(1), flags=re.I)[-1]
            for names, t in re.findall(r'(\w+(?:\s*,\s*\w+)*)\s*:\s*(?:(?:in|out|inout|buffer)\s+)?([\w.]+)', port, re.I):
                for n in re.split(r'\s*,\s*', names):
                    r.update({p: t.lower().rpartition('.')[2] for p in d.m['ports'] if p.lower() == n.lower()})
            break
    for n, x in net.names.items():
        t = re.match(r'[\w\s,\\]*:\s*(?:(?:in|out|inout|buffer)\s+)?([\w.]+)', assertions.statement((places(x['attributes'].get('src'), folders) or [None])[0], folders))
        if t and not re.search(r'[.\[]', n[len(n.rpartition('.')[0]):].lstrip('.')):
            r[n] = t.group(1).lower().rpartition('.')[2]
    return r


def literal(d, name, v, vhdl):
    """The value in the language of the design, or None if it has no name there"""
    if vhdl:
        if name in d.enums:
            return d.state(name, v)
        if name in d.integers:
            return d.integer(name, v)
        t = getattr(d, 'types', {}).get(name, '')
        if t == 'boolean' and len(v) == 1:
            return 'true' if v == '1' else 'false'
        if t in ('natural', 'positive'):
            return str(int(v, 2))
        return "'%s'" % v if len(v) == 1 and not (t.endswith('vector') or t in ('unsigned', 'signed')) else '"%s"' % v
    return "%d'd%d" % (len(v), int(v, 2))


def explain(d, net, f, sig, vhdl):
    """From a trace of both designs: where does SIG differ first, and from which values does it come?"""
    rows, ids = assertions.read_vcd(f, d)
    val = lambda k, n: rows[k].get(ids.get(n))
    w = len(net.names[sig]['bits']) if sig in net.names else 0
    if not w or sig not in ids or 'changed.' + sig not in ids:
        return None
    k = next((k for k in range(len(rows)) if val(k, sig) != val(k, 'changed.' + sig)), None)
    if k is None:
        return None
    from_, reg, sure = origin(d, net, sig)
    at = k - 1 if reg else k
    was, now = val(k, sig), val(k, 'changed.' + sig)
    show = assertions.show
    r = {'step': k, 'design': assertions.show_in(d, sig, was), 'changed_design': assertions.show_in(d, sig, now)}
    if len(was) > 32 and len(was) == len(now):
        # the whole value of a record or a wide vector is not readable
        diff = [i for i, (x, y) in enumerate(zip(reversed(was), reversed(now))) if x != y]
        r['bits'] = analysis.ranges(diff)
        x = {b: ''.join(v[len(v) - 1 - i] for i in sorted(diff, reverse=True)) for b, v in (('design', was), ('changed_design', now))}
        r.update({b: show(v) for b, v in x.items()})
    if at < 0 or len(from_) > 8:
        return r
    v = [(n, val(at, n)) for n in from_]
    if any(x is None or re.search('[^01]', x) for _, x in v) or re.search('[^01]', was):
        return r
    # the operands have to be the same in both designs, otherwise they are not the reason
    if any(val(at, n) != val(at, 'changed.' + n) for n in from_ if 'changed.' + n in ids):
        return r
    r['with'] = {n: assertions.show_in(d, n, x) for n, x in v}
    whole = {m: b for b, l in d.layouts.items() for m, _, _ in l}
    inst = lambda n: whole.get(n, n).rpartition('.')[0]
    local = lambda n: re.sub(r'\[(-?\d+)\]', r'(\1)', n[len(inst(n)) + 1:] if inst(n) else n)
    lit = {n: literal(d, n, x, vhdl) for n, x in v + [(sig, was)]}
    if len({inst(n) for n in from_ + [sig]}) == 1 and None not in lit.values():
        eq = ' = ' if vhdl else ' == '
        l = (' and ' if vhdl else ' && ').join(local(n) + eq + (literal(d, n, x, vhdl)) for n, x in v)
        t = local(sig) + eq + literal(d, sig, was, vhdl)
        if not l:
            p = t
        elif vhdl:
            p = 'assert always (%s) -> %s(%s);' % (l, 'next ' if reg else '', t)
        else:
            clocks = {b for c in d.m['cells'].values() for port in analysis.CLOCKS for b in c['connections'].get(port, []) if isinstance(b, int)}
            clock = local(net.name[min(clocks)][0]) if len(clocks) == 1 and min(clocks) in net.name else '<clock>'
            p = 'assert property (@(posedge %s) %s %s %s);' % (clock, l, '|=>' if reg else '|->', t)
        r['proposal'] = {'assertion': p, 'today': 'true for this design, because these signals alone decide %s' % sig if sure else 'seen in one sequence; other signals can matter too'}
        odd = [local(n) for n in dict.fromkeys(from_ + [sig]) if vhdl and n not in d.enums and n not in d.integers and
               not re.match(r'(std_u?logic(_vector)?|(un)?signed|boolean|natural|positive|bit(_vector)?)$', getattr(d, 'types', {}).get(n, '?'))]
        if odd:
            r['proposal']['write_as_its_type'] = 'the value of %s is given in bits; its type may need another form (the name of the state, a number)' % ', '.join(odd)
        if inst(sig):
            r['proposal']['where'] = 'inside of instance ' + inst(sig)
    return r


def unwatched(d, net, folders):
    """Signals that no assertion depends on."""
    cells = d.m['cells']
    chk = [c for c in cells.values() if kind(c) in ('assert', 'live')]
    _, seen = net.cone([b for c in chk for b in assertions.inputs_of(c)])
    clk = {b for c in cells.values() for p in analysis.CLOCKS for b in c['connections'].get(p, [])}
    r, done = [], set()
    for n, x in sorted(net.names.items(), key=lambda y: (d.m['ports'].get(y[0], {}).get('direction') != 'output', y[0].count('.'), y[0])):
        bits = [b for b in x['bits'] if isinstance(b, int) and b not in clk]
        out = [b for b in bits if b not in seen and b not in done]
        if not out or n in cells:
            continue
        done.update(out)
        p = d.m['ports'].get(n, {}).get('direction')
        e = {'signal': n, 'kind': p or ('register' if any(b in net.drv and FF.match(cells[net.drv[b]]['type']) for b in out) else 'signal'),
             'source': (places(x['attributes'].get('src'), folders) or [None])[0]}
        if len(out) < len(x['bits']):
            e['bits'] = analysis.ranges([i for i, b in enumerate(x['bits']) if b in set(out)])
        r.append(e)
    return r


def assertion_gaps(a, job, v, env, res):
    old = None
    if a.get('previous'):
        if not re.match(r'^\w+$', a['previous']):
            raise ValueError('previous has to be the job of an earlier assertion_gaps')
        p = os.path.join(core.CFG['scratch'], a['previous'], 'gaps.json')
        if not os.path.isfile(p):
            raise ValueError('job %s has no gaps.json' % a['previous'])
        old = json.load(open(p))
        a['_replay'] = old['lines']
        for k in ('number', 'seed', 'files'):
            if a.get(k) is None and old.get(k) is not None:
                a[k] = old[k]
    a['number'] = core.number(a, 'number', 100, 1, 5000)
    keep = {}
    m = res['mutation_check'] = collections.OrderedDict()

    def first(d, folders):
        # helper signals of a separate PSL file are not signals of the design
        for n, x in list(d.m['netnames'].items()):
            if n not in d.m['ports'] and not x['hide_name'] and re.search(r'\.psl:', str(x['attributes'].get('src')), re.I):
                d.m['netnames']['$psl$' + n] = dict(d.m['netnames'].pop(n), hide_name=1)      # not removed: it has the start value
        keep.update(d=d, folders=folders, net=assertions.Net(d), line=Lines(folders))
        d.types = types(d, keep['net'], folders)
        res['no_assertion_depends_on'] = keep['un'] = unwatched(d, keep['net'], folders)[:100]
        res['no_assertion_depends_on_means'] = 'found from the structure. The reverse is not true: a signal that an assertion depends on is not necessarily checked'
    try:
        analysis.mutation_check(dict(a, _first=first, _names=True, _line=lambda src: keep['line']({'source': places(src, keep['folders'])})), job, v, env, m)
    except ValueError as e:
        m['error'] = str(e)
    att = res['attention'] = m.pop('attention', [])
    for k in ('gaps_by_place', 'not_noticed_or_unclear', 'warnings', 'noticed_by_means', 'classes_by_file', 'effect'):
        m.pop(k, None)
    if m.get('error'):
        raise ValueError(m['error'])
    d, net, folders = keep['d'], keep['net'], keep['folders']
    line = keep['line']
    rows = json.load(open(m['all_changes']))
    for e in rows:
        e['key'] = key(e, line)
    # with `files` the lines of the assertions can be among the ones of the design: they are no gaps
    rows = [e for e in rows if not re.search(r'\b(assert|assume|cover|restrict)\b\s*(final\s*)?(\(|property\b|always\b)', line(e) or '')]
    vhdl = bool(re.search(r'^\s*ghdl\s', core.text_of(os.path.join(job.dir, 'design.ys')), re.M))
    group = collections.OrderedDict()
    for e in rows:
        group.setdefault(base(e), []).append(e)
    dead = {e['signal'] for e in keep['un'] if 'bits' not in e}
    path = lambda n: os.path.join(job.dir, n)
    out = []
    for s, l in group.items():
        c = collections.Counter(e['class'] for e in l)
        n = c['missed'] + c['effect_not_checked']
        if not n:
            continue
        g = collections.OrderedDict(signal=s, not_noticed=c['missed'], changes_with_effect=c['missed'] + c['noticed'])
        x = net.names.get(s)
        g['source'] = (places(x['attributes'].get('src'), folders) or [None])[0] if x else None
        if c['effect_not_checked']:
            g['not_noticed_with_unclear_effect'] = c['effect_not_checked']
        if s in dead:
            g['structure'] = 'no assertion depends on it at all'
        g['_miss'] = [e for e in l if e['class'] == 'missed'] or [e for e in l if e['class'] == 'effect_not_checked']
        out.append(g)
    out.sort(key=lambda g: (-g['not_noticed'], -g.get('not_noticed_with_unclear_effect', 0), g['signal']))

    def trace(g):
        """One change of each case in a trace; prefer one that is seen at the signal itself."""
        best = None
        for e in g['_miss'][:4]:
            f = path(e['id'] + '_eq.json')
            if e['class'] != 'missed' or not os.path.isfile(f):
                continue
            r = run(job, v, env, e['id'] + '_trace', {'mode': 'bmc', 'depth': 30}, ['smtbmc yices'], [read(f)], 60)
            t = next(iter(assertions.traces(r).values()), None) if r['status'] == 'FAIL' else None
            if not t or not t[0]:
                continue
            x = explain(d, net, t[0], g['signal'], vhdl)
            if best is None or x and not best[2] or x and x.get('proposal') and not best[2].get('proposal'):
                best = e, t, x
            if x and x.get('proposal'):
                break
        g['_best'] = best

    # one case for each signal and each line of the source
    every = []
    for g in out:
        h = collections.OrderedDict()
        for e in g.pop('_miss'):
            h.setdefault(line(e), []).append(e)
        g['cases'] = [{'signal': g['signal'], '_miss': l} for l in sorted(h.values(), key=lambda l: -len(l))]
        every += g['cases']
    # the biggest case of each signal first, then the other ones
    most = core.number(a, 'explain', 16, 0, 200)
    turn = sorted((k, i) for i, g in enumerate(out) for k in range(len(g['cases'])))[:most]
    core.parallel([out[i]['cases'][k] for k, i in turn], trace, a['_jobs'])
    for c in every:
        s, miss, best = c.pop('signal'), c.pop('_miss'), c.pop('_best', None)
        e = best[0] if best else miss[0]
        t = line(e)
        w = '%s: nothing notices an error in the logic of this line (tried: one bit %s)' % (s, e['change'].split(': bit ')[0])
        x = best[2] if best else None
        from_, reg = origin(d, net, s)[:2] if s in net.names else ([], False)
        if x:
            w = '%s: nothing notices if %s %s instead of %s' % (s, 'bits %s become' % x['bits'] if 'bits' in x else 'it becomes', x['changed_design'], x['design'])
            if x.get('with'):
                w += (' in the step after ' if reg else ' with ') + ', '.join('%s = %s' % y for y in x['with'].items())
        if all(y['class'] == 'effect_not_checked' for y in miss):
            w += '. It was not decided whether this changes an output at all'
        c['what'], c['not_noticed'] = w, len(miss)
        c['source'], c['line'] = (e['source'] or [None])[0], t
        if x and x.get('proposal'):
            c['proposal'] = x['proposal']
        if best:
            outs = [n for n, p in d.m['ports'].items() if p['direction'] == 'output' and re.sub(r'\W', '_', n) in e.get('changes_outputs', [])]
            sig = [s] + [n for n in outs if n != s][:3]
            show = [n for n in from_[:8] if n not in sig] + [y for n in sig for y in (n, 'changed.' + n)]
            c['values'], c['trace'] = assertions.table(best[1][0], d, show, best[1][1]), best[1][0]
        c['ids'] = [z['id'] for z in miss][:20]
    if len(every) > most:
        att.append('%d of %d cases are shown without a trace: raise explain' % (len(every) - most, len(every)))
    json.dump(out, open(path('gaps_all.json'), 'w'), indent=1)
    for g in out:
        if len(g['cases']) > 5:
            g['more_cases'] = len(g['cases']) - 5
            g['cases'] = g['cases'][:5]
    res['gaps'] = out[:60]
    if len(out) > 60:
        att.append('%d more signals with gaps are only in gaps_all.json' % (len(out) - 60))
    if any('proposal' in c for g in out for c in g['cases']):
        res['proposal_means'] = 'only a PROPOSAL from what the design does today in one case. Compare it with the specification: if the design is wrong, the proposal is wrong too. Types may need other literals'
    # signals without any change: nothing is known about them
    tried = {base(e) for e in rows if e['class'] in ('noticed', 'missed', 'effect_not_checked')}
    bits = {b for n in tried if n in net.names for b in net.names[n]['bits']}
    rest = [n for n, x in sorted(net.names.items()) if n not in tried and n not in dead and any(b in net.drv and FF.match(d.m['cells'][net.drv[b]]['type']) for b in x['bits'])
            and not bits & set(x['bits'])]
    if rest:
        res['registers_without_a_change'] = rest[:40]
        att.append('%d register(s) not part of the sample, so nothing is known about them: raise --number' % len(rest))
    if old:
        now = {json.dumps(e['key']): e for e in rows}
        z = collections.defaultdict(list)
        for k in old['gaps']:
            e = now.get(json.dumps(k))
            z['closed' if e and e['class'] == 'noticed' else 'remaining' if e and e['class'] == 'missed' else 'without_effect_now' if e and e['class'] == 'no_effect' else 'unclear' if e else 'not_repeated'].append((k, e))
        before = {json.dumps(k) for k in old['gaps']}
        new = [e for k, e in now.items() if e['class'] == 'missed' and k not in before]
        r = res['compared_with_previous'] = {'previous': a['previous']}
        for n in ('closed', 'remaining', 'without_effect_now', 'unclear', 'not_repeated'):
            r[n] = {'changes': len(z[n]), 'signals': dict(collections.Counter(k[0] for k, _ in z[n]).most_common(20))}
        r['closed']['noticed_by'] = dict(collections.Counter(x for _, e in z['closed'] for x in e.get('noticed_by', [])))
        r['new'] = {'changes': len(new), 'signals': dict(collections.Counter(map(base, new)).most_common(20))}
        if z['not_repeated']:
            att.append('%d earlier gaps were not tried again (the logic or the sample is different), so it is not known if they are closed' % len(z['not_repeated']))
    def cell_line(t):
        w = t.split()
        return line({'source': places(d.m['cells'][w[w.index('-cell') + 1].lstrip('\\')]['attributes'].get('src'), folders)})
    json.dump({'number': a['number'], 'seed': a.get('seed'), 'files': a.get('files'), 'gaps': [e['key'] for e in rows if e['class'] == 'missed'],
               'lines': [[e['mutate'], e['type'], cell_line(e['mutate'])] for e in rows]}, open(path('gaps.json'), 'w'), indent=1)
    res['result'] = '%d signals with gaps, %d signals that no assertion depends on; %s' % (len(out), len(keep['un']), m.get('result'))
