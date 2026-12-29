"""The trace of a broken promise (eventually!, s_eventually): start, state X, and back to the same state X.

The solver of mode live says only that a promise is broken.  Here bmc searches such a loop, and Yosys' simulator, which does not
know the logic added for the search, repeats the loop: only a loop that it confirms is shown."""
import collections, json, os, re
import analysis, assertions
from analysis import CLOCKS, FF, Design, kind, places, read, run

core = None                 # core.py
BIG = 2048                  # bits of a memory that are still compared one by one
W1 = {'WIDTH': format(1, '032b')}


def prepare(x, job, v, env, name, multi):
    """The design as SBY models it, with registers and small memories as single bits, checks without $check cells."""
    path = os.path.join(job.dir, name)
    big = []
    for n, c in x.m['cells'].items():
        if c['type'] in ('$mem', '$mem_v2') and int(c['parameters']['SIZE'], 2) * int(c['parameters']['WIDTH'], 2) > BIG:
            c['attributes']['loop_big'] = format(1, '032b')
            big.append(n)
    x.write(path + '_in.json')
    analysis.yosys(job, v, env, name + '_prepare', '%s; %s; chformal -lower; chformal -cover -remove; chformal -assert2assume; memory_nordff; '
                   'memory_map t:$mem_v2 a:loop_big %%d; opt_clean; write_json %s_base.json' % (read(path + '_in.json'), 'clk2fflogic' if multi else 'async2sync', path))
    return Design(json.load(open(path + '_base.json')))


def add_search(x, stop_at_init=True):
    """Adds the search to the design.  Returns (live cell, fair cells, state bits, big memories in the cone)."""
    m = x.m['cells']
    net = assertions.Net(x)
    live = [n for n, c in m.items() if kind(c) == 'live']
    fair = [n for n, c in m.items() if kind(c) == 'fair']
    if len(live) != 1:
        raise ValueError('the promise is not in the prepared design')
    # only what the promise and the assumptions depend on has to come back: everything else can go on as it likes
    cone, bits = net.cone([b for n, c in m.items() if kind(c) for b in assertions.inputs_of(c)])
    state = sorted({b for n in cone if FF.match(m[n]['type']) for b in m[n]['connections'].get('Q', []) if b in bits})
    mems = sorted(n for n in cone if m[n]['type'] in ('$mem', '$mem_v2'))
    count = [0]
    init = x.inits()

    def op(t, a, b=None):
        count[0] += 1
        return x.op('$loop$%d' % count[0], t, a, b)

    def reg(start):
        count[0] += 1
        q = x.new_bit()
        init[q] = start
        return q

    def drive(q, d):
        count[0] += 1
        x.cell('$loop$%d' % count[0], '$ff', ('Q',), W1, D=[d], Q=[q])

    def const(b):
        return [b if isinstance(b, int) or b in '01' else '0']
    both = lambda a, b: op('$logic_and', [a], [b])
    either = lambda a, b: op('$logic_or', [a], [b])
    no = lambda a: op('$logic_not', [a])
    first, want = x.new_bit(), x.new_bit()
    x.cell('$loop$first', '$initstate', ('Y',), None, Y=[first])
    x.cell('$loop$want', '$anyseq', ('Y',), W1, Y=[want])
    saved = reg('0')
    start = both(both(want, no(saved)), no(first))
    drive(saved, either(saved, start))

    def seen(b):
        """B was 1 in a step of the loop"""
        q = reg('0')
        drive(q, either(both(q, no(start)), b))
        return q

    def pending(c):
        """EN was 1 and A was not 1 since then: as write_aiger defines $live and $fair for mode live"""
        a, en = (const(c['connections'][p][0])[0] for p in ('A', 'EN'))
        q = reg('0')
        drive(q, both(either(q, en), no(a)))
        return a, en, q
    a, en, open_ = pending(m[live[0]])
    good = [saved, open_, no(seen(a))]
    see = collections.OrderedDict(loop_promise=[a, en])
    for i, n in enumerate(fair):
        a, en, q = pending(m[n])
        good.append(either(seen(a), no(q)))
        see['loop_fair%d' % i] = [a, en]
    if state:
        n = len(state)
        old, new = [x.new_bit() for _ in state], [x.new_bit() for _ in state]
        x.cell('$loop$old', '$ff', ('Q',), {'WIDTH': format(n, '032b')}, D=new, Q=old)
        x.cell('$loop$mux', '$mux', ('Y',), {'WIDTH': format(n, '032b')}, A=old, B=state, S=[start], Y=new)
        good.append(op('$eq', state, old))
    for n in mems:
        good.append(no(seen(op('$reduce_or', m[n]['connections']['WR_EN'] or ['0']))))
    del m[live[0]]
    for n in fair:
        del m[n]
    x.set_inits(init)
    x.check('loop_found', '$assert', op('$logic_not', [op('$reduce_and', good)]))
    see.update(loop_start=[start], loop_state=state)
    for n, b in see.items():
        if b:
            x.m['netnames'][n] = {'hide_name': 0, 'bits': b, 'attributes': {'keep': format(1, '032b')}}
    return len(fair), state, mems


def confirm(rows, ids, s, t, fairs, steps):
    """Is it really a loop from step S to T, in the values of the simulator?  Returns None, or what is wrong."""
    n = t - s
    val = lambda name, i: rows[i].get(ids[name]) if name in ids else ''
    if len(rows) < steps:
        return 'the simulation has only %d of %d steps' % (len(rows), steps)
    if 'loop_promise' not in ids:
        return 'the promise is missing in the simulation'
    for i in range(s, steps - n):
        if val('loop_state', i) != val('loop_state', i + n) or re.search('[^01]', val('loop_state', i) or ''):
            return 'the state of step %d is not the one of step %d' % (i + n, i)
    # value of a pair: EN, A
    pair = lambda name, i: (val(name, i) or '').rjust(2, '0')
    if any(re.search('[^01]', pair('loop_promise', i)) for i in range(steps)):
        return 'the promise has unknown values'
    if any(pair('loop_promise', i)[1] == '1' for i in range(s, steps)):
        return 'the promise is kept in the loop'
    last = max([i for i in range(steps) if pair('loop_promise', i)[1] == '1'] + [-1])
    if not any(pair('loop_promise', i)[0] == '1' for i in range(last + 1, steps)):
        return 'the promise was not open'
    for k in range(fairs):
        p = [pair('loop_fair%d' % k, i) for i in range(steps)]
        open_ = False
        for i in range(s):
            open_ = (open_ or p[i][0] == '1') and p[i][1] != '1'
        if (open_ or any(x[0] == '1' for x in p[s:t])) and not any(x[1] == '1' for x in p[s:t]):
            return 'a fairness assumption is not fulfilled in the loop'
    return None


def search(x, name, looks, job, v, env, multi, depth, limit, clocks=()):
    """Searches the loop for the only $live cell of X.  Returns {'searched_up_to_step': ...} and, if found, the trace."""
    path = os.path.join(job.dir, name)
    d = prepare(x, job, v, env, name, multi)
    fairs, state, mems = add_search(d)
    d.write(path + '_loop.json')
    r = run(job, v, env, name + '_loop', dict({'multiclock': 'on' if multi else 'off'}, mode='bmc', depth=depth), ['smtbmc yices'], [read(path + '_loop.json')], limit)
    log = core.text_of(r['log'])
    steps = [int(i) for i in re.findall(r'Checking assertions in step (\d+)', log)]
    res = collections.OrderedDict()
    if mems:
        res['not_searched'] = 'loops that write to the big memories: ' + ', '.join(mems[:5])
    if r['status'] != 'FAIL':
        res['searched_up_to_step'] = depth - 1 if r['status'] == 'PASS' else max(steps + [0]) - 1
        if 'ssumptions are unsatisfiable' in log:
            k = max([int(i) for i in re.findall(r'Checking assumptions in step (\d+)', log)] + [0])
            res['searched_up_to_step'] = k - 1
            res['no_endless_run'] = 'no inputs fulfil the assumptions and the other assertions in step %d, so there is no endless run at all and no loop to find' % k
        elif r['status'] not in ('PASS', 'TIMEOUT'):
            res['error'] = 'the search ended with %s: %s; log: %s' % (r['status'], (r.get('errors') or [''])[-1], r['log'])
        return res
    wd = os.path.join(r['workdir'], 'engine_0')
    rows, ids = assertions.read_vcd(os.path.join(wd, 'trace.vcd'), d)
    t = max(steps)
    s = next((i for i in range(t) if rows[i].get(ids.get('loop_start')) == '1'), None)
    if s is None:
        res['error'] = 'a loop was found, but its start is missing in the trace, so it is not shown: ' + wd
        return res
    # the simulator repeats the loop two times more
    yw = json.load(open(os.path.join(wd, 'trace.yw')))
    yw['steps'] = yw['steps'][:t] + yw['steps'][s:t] * 2
    n = len(yw['steps'])
    out = path + '_trace'
    json.dump(yw, open(out + '.yw', 'w'))
    analysis.yosys(job, v, env, name + '_simulate', 'read_rtlil %s; sim -hdlname -summary %s.json -append 0 -r %s.yw -vcd %s.vcd' %
                   (os.path.join(r['workdir'], 'model', 'design_prep.il'), out, out, out))
    rows, ids = assertions.read_vcd(out + '.vcd', d)
    wrong = confirm(rows, ids, s, t, fairs, n)
    bad = [y for y in json.load(open(out + '.json'))['assertions'] if y['type'] == '$assume']
    if bad:
        wrong = 'the assumption at %s is not fulfilled in step %s' % (bad[0].get('src'), bad[0].get('step'))
    if wrong:
        res['error'] = 'a loop was found, but the simulation did not confirm it, so it is not shown: %s; files: %s.*' % (wrong, out)
        return res
    res['loop'] = collections.OrderedDict(
        from_step=s, to_step=t - 1, means='after step %d everything that the promise and the assumptions depend on is again as in step %d. So %s can repeat for ever, and the promise is never kept' %
        (t - 1, s, 'step %d' % s if t - s == 1 else 'steps %d to %d' % (s, t - 1)),
        confirmed='by simulation: the loop was repeated 3 times with the same states, and all assumptions hold')
    if fairs:
        res['loop']['fairness_assumptions'] = '%d, fulfilled in each round of the loop' % fairs
    still = [n for n in clocks if n in ids and len({rows[i].get(ids[n]) for i in range(s, t)}) == 1]
    if still:
        res['loop']['clocks_that_stop'] = '%s: no edge in the loop. If this cannot happen in reality, the assumption is missing that the clock always ticks again' % ', '.join(still)
    res['values'] = values(d, rows, ids, looks, s, t)
    res['trace'] = out + '.vcd'
    res['loop']['in_trace'] = 'signal loop_start is 1 at the start of the loop; the loop is there 3 times'
    return res


def values(d, rows, ids, signals, s, t, most=24):
    """One value per step, the loop in [ ]"""
    first = max(0, s - 6)
    end = min(t, max(s, first) + most)
    r = collections.OrderedDict(steps='%s%d to %d, the loop is in [ ]' % ('... ' if first else '', first, end - 1) + (' (cut, it goes on to step %d)' % (t - 1) if end < t else ''))
    for n in signals:
        if n in ids:
            l = [str(assertions.show_in(d, n, rows[i].get(ids[n]))) for i in range(first, end)]
            r[n] = ' '.join(l[:s - first] + ['['] + l[s - first:] + ([']'] if end == t else ['...']))
    return r
