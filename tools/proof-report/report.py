"""proof_report: one short report about a .sby file: can the result be trusted, the result of each assertion, what is open, the most important gaps."""
import collections, os, re, textwrap, threading, time
import analysis, assertions, gaps, ranges

core = None                 # core.py
PARTS = ('a', 'b', 'c', 'd')
TITLE = {'a': 'CAN THE RESULT BE TRUSTED?', 'b': 'RESULT OF EACH ASSERTION', 'c': 'WHAT IS OPEN, AND WHY', 'd': 'WHAT NO ASSERTION NOTICES', 'e': ranges.TITLE}


class Part:
    """A job inside of the job of the report, with its own folder."""
    def __init__(self, job, name):
        self.job, self.dir, self.id, self.kind = job, os.path.join(job.dir, name), job.id, name
        self.procs, self.now, self.progress = job.procs, job.now, lambda: {}
        self.halt = False                       # stop only this part
        os.makedirs(self.dir)

    stop = property(lambda self: self.job.stop or self.halt)


def wrap(s, indent=2, first=None):
    pad = ' ' * indent
    s = re.sub(r'\b(1 \w+)\(s\)', r'\1', str(s)).replace('(s)', 's')
    return textwrap.fill(' '.join(str(s).split()), 100, initial_indent=pad if first is None else first, subsequent_indent=pad, break_long_words=False, break_on_hyphens=False)


def block(values, indent, most=8):
    """A table of values: names in one column"""
    l = [(k, str(x)) for k, x in values.items()]
    w = max(len(k) for k, _ in l[:most + 1])
    r = ['%s%-*s  %s' % (' ' * indent, w, k, x if len(x) <= 110 else '... ' + x[-106:].split(' ', 1)[-1]) for k, x in l[:most + 1]]
    if len(l) > most + 1:
        r.append('%s(%d more signals are in the trace)' % (' ' * indent, len(l) - most - 1))
    return r


def not_checked(c):
    """Statements of the VHDL files that are not part of the proof, one line for each reason"""
    x, r = c.get('not_checked', []), []
    for why in dict.fromkeys(e['why'] for e in x):
        l = [e['source'] for e in x if e['why'] == why]
        r.append('NOT CHECKED, a PASS says nothing about: %s%s. %s' % (', '.join(l[:8]), ' and %d more' % (len(l) - 8) if len(l) > 8 else '', why[0].upper() + why[1:]))
    return r


def hint(c):
    x = c.get('only_comments', [])
    return ['Hint: %s%s: only a comment, because the word psl is missing. If it should be checked, write: -- psl assert ...' % (', '.join(e['source'] for e in x[:6]), ' and %d more' % (len(x) - 6) if len(x) > 6 else '')] if x else []


def trust(c, mode):
    """Part a from the result of check_assertions: (lines, is the rest useless?)"""
    rows, bad, useless = c.get('assertions', []), [], False
    n = collections.Counter(e['verdict'] for e in rows)
    names = lambda v: ', '.join('%s (%s)' % ('(no name)' if re.search(r'(^|\.):?\d+$|^\$', e['name']) else e['name'], e['source']) for e in rows if e['verdict'] == v)
    x = c.get('contradicting_assumptions')
    if x:
        useless = True
        bad.append('NO. The assumptions contradict each other from step %d on. From there on every assertion passes, whatever the design does.' % x['from_step'])
        bad += ['involved: %s (%s)' % (y['name'], y['source']) for y in x['involved']]
    if rows and n['checks_nothing'] == len(rows):
        useless = True
        bad.append('NO. Every assertion is a constant after reading the files, so nothing of the design is checked.')
    if c.get('removed_assertions'):
        bad.append('Assertions were REMOVED from the source files, nothing checks them: ' + '; '.join(c['removed_assertions'][:3]))
    bad += not_checked(c)
    if c.get('undeclared_names'):
        bad.append('Names without a declaration became signals with one bit and mostly without a driver, so an assertion can pass although it is wrong: ' + ', '.join(c['undeclared_names'][:6]))
    if not useless:
        for v, t in (('checks_nothing', 'constant, can never fail'), ('never_triggered', 'the left side never happens, so nothing is checked'),
                     ('independent_of_design', 'true for any values of the signals, so it says nothing about the design')):
            if n[v]:
                bad.append('%s: %s' % (t, names(v)))
        if n['not_triggered']:
            bad.append('the left side was not reached in %s steps (this does not mean that it is impossible): %s' % (c.get('depth'), names('not_triggered')))
    live = [e for e in rows if e['verdict'] in ('live_holds', 'live_fails', 'needs_mode_live')]
    safe = [e for e in rows if e not in live]
    if mode in ('bmc', 'prove') and live:
        bad.append('mode %s of the file does not check promises without a time limit (like eventually!, until!, before!), here %d. This report examined them with mode live.' % (mode, len(live)))
    if mode == 'live' and safe:
        bad.append('mode live of the file only supposes the %d other assertions. This report examined them with bmc and a proof.' % len(safe))
    if mode == 'cover' and rows:
        bad.append('mode cover of the file does not check the %d assertions. This report examined them on its own.' % len(rows))
    if mode == 'bmc':
        bad.append('mode bmc of the file only looks some steps far: its PASS is not a proof.')
    bad += [y for y in c.get('attention', []) if re.search('only checked up to|ended with|means little|could not be assigned', y)]
    k = c.get('checks', {})
    ok = '%d assertion(s), %d assumption(s).' % (len(rows), k.get('assume', 0))
    y = c.get('no_check_in_design', [])
    if y:
        ok += ' Not counted, because constant and true or in code that is not used: %s%s.' % (', '.join(e['source'] for e in y[:6]), ' and %d more' % (len(y) - 6) if len(y) > 6 else '')
    if not useless:
        ok += ' ' + ('The rest of this report is about the other assertions.' if n['checks_nothing'] or n['never_triggered'] or n['independent_of_design'] else 'No other problem found.' if bad else 'No problem found.')
    if c.get('assumptions') and not c.get('contradicting_assumptions'):
        ok += ' The assumptions do not contradict each other within %s steps; whether they match reality is not checked.' % c.get('depth')
    odd = [e['name'] for e in rows if 'caution' in e]
    if odd:
        bad.append('%s: %s' % (', '.join(odd[:8]), next(e['caution'] for e in rows if 'caution' in e)))
    if any('trigger' in e for e in rows):
        t = [e['name'] for e in rows if 'trigger' in e]
        ok += ' NOT KNOWN: does the left side of the implication ever happen in %s%s? If not, they check nothing. A cover statement for it tells.' % (', '.join(t[:8]), ' and %d more' % (len(t) - 8) if len(t) > 8 else '')
    return [wrap(y, 4, '  - ') for y in bad] + [wrap(ok)] + [wrap(y) for y in hint(c)], useless


WORD = {'fails': 'WRONG', 'live_fails': 'WRONG', 'proven': 'proven', 'open': 'open', 'live_holds': 'kept', 'needs_mode_live': 'open', 'checks_nothing': 'EMPTY',
        'independent_of_design': 'EMPTY', 'never_triggered': 'EMPTY', 'not_triggered': 'NOT USED'}
SAYS = {'proven': '', 'live_holds': 'if the other assertions hold', 'checks_nothing': 'constant, see above', 'independent_of_design': 'independent of the design, see above',
        'never_triggered': 'left side never happens, see above', 'not_triggered': 'left side not reached, see above', 'open': 'not decided yet, see c)', 'needs_mode_live': 'not decided, see c)'}


def merge(rows, run):
    """The run of the file can know a failure that the separate runs did not find."""
    if not run or run['status'] != 'FAIL':
        return                                      # only `failed` counts, not `not_proven_by_induction`
    for f in run.get('failed', []):
        e = next((e for e in rows if f['name'] == e['name'] or f['name'].endswith('.' + e['name'])), None)
        if e and e['verdict'] not in ('fails', 'live_fails'):
            e.update(verdict='fails', step=f['step'], only_in_the_file_run=True)


def short(rows):
    """Names without the part that is the same for all, like the name of the vunit"""
    n = [e['name'] for e in rows if not re.match(r':?\d+$|\$', e['name'])]
    p = os.path.commonprefix(n).rpartition('.')[0] + '.' if len(n) > 1 and '.' in os.path.commonprefix(n) else ''
    for e in rows:
        e['label'] = '(no name)' if re.match(r':?\d+$|\$', e['name']) else e['name'][len(p):]
    return p


def alone(rows, times):
    """The second look at open assertions, each one alone: a proof there is a proof, with the same assumptions.  Returns the decided ones."""
    r = []
    for x in (times or {}).get('assertions', []):
        e = next((e for e in rows if e['name'] == x['name']), None)
        if e and e['verdict'] == 'open' and x.get('alone') in ('passes', 'fails'):
            if x['alone'] == 'passes':
                e.update(verdict='proven', proven_alone=True)
            else:
                e.update({k: x[k] for k in ('step', 'values', 'trace') if x.get(k) is not None}, verdict='fails')
            r.append(e)
    return r


def results(c, run, only=None):
    """ONLY: the assertions that were decided after part b)"""
    rows, r = c.get('assertions', []), []
    every = rows + c.get('covers', [])
    p = short(every)
    if only is not None:
        rows = only
    elif p:
        r.append('  All names begin with %s' % p)
    w = min(48, max([len(e['label']) for e in every] + [4]))
    order = [('fails', 'live_fails'), ('open', 'needs_mode_live'), ('checks_nothing', 'independent_of_design', 'never_triggered', 'not_triggered'), ('proven', 'live_holds')]
    for group in order:
        for e in [e for e in rows if e['verdict'] in group]:
            v = e['verdict']
            t = 'in a second try, with this assertion alone' if e.get('proven_alone') else SAYS.get(v)
            if v == 'fails':
                t = 'fails in step %s' % e['step'] if 'step' in e else e.get('note', 'fails')
            if v == 'live_fails':
                t = 'never kept in an endless loop from step %d on' % e['loop']['from_step'] if 'loop' in e else e.get('no_trace', 'the promise is broken')
            r.append(('  %-8s  %-*s  %s: %s' % (WORD[v], w, e['label'], e['source'], t)).rstrip(' :'))
            if e.get('values'):
                r += block(e['values'], 14)
            if e.get('caution') and v in ('fails', 'live_fails'):
                r.append(wrap('Caution: ' + e['caution'], 14))
            if e.get('loop', {}).get('clocks_that_stop'):
                r.append(wrap('clock without an edge in the loop: ' + e['loop']['clocks_that_stop'], 14))
            for k in ('trace',):
                if e.get(k):
                    r.append('%strace: %s' % (' ' * 14, e[k]))
    for x in c.get('covers', []) if only is None else []:
        r.append('  %-8s  %-*s  %s: %s' % ('cover', w, x['label'], x['source'], 'reached in step %d' % x['reached_in_step'] if x['reached_in_step'] is not None else
                                               'NOT reached in %s; this does not mean that it is impossible' % x.get('searched')))
    if run:
        s = {'PASS': 'PASS', 'FAIL': 'FAIL', 'TIMEOUT': 'no result in %d s, then stopped' % run['seconds'], 'UNKNOWN': 'UNKNOWN: neither a proof nor a failure' + (' within its depth of %s steps' % run['depth'] if isinstance(run.get('depth'), int) else '')}.get(run['status'], run['status'])
        n = {'bmc': 'no failure in the first %s steps, not a proof' % (run['depth'] if isinstance(run['depth'], int) else 'default number of'), 'cover': 'cover statements only', 'live': 'supposes the other assertions'}.get(run['mode']) if run['status'] == 'PASS' else None
        r.append(wrap('Run of the file as it is (mode %s, %s): %s%s%s' % (run['mode'], ', '.join(run['engines']), s, ' in %.0f s' % run['seconds'] if run['status'] in ('PASS', 'FAIL') else '', ' (%s)' % n if n else ''), 4, '  '))
        steps = [e['step'] for e in rows if e['verdict'] == 'fails' and 'step' in e]
        if run['status'] in ('PASS', 'UNKNOWN') and run['mode'] in ('bmc', 'prove') and isinstance(run.get('depth'), int) and steps and min(steps) >= run['depth']:
            r.append(wrap('The depth of the file is too small to see the failure: it needs `depth %d` or more.' % (min(steps) + 1), 4))
        if run['status'] not in ('PASS', 'FAIL', 'TIMEOUT', 'UNKNOWN') and run.get('errors'):
            r.append(wrap('error: ' + str(run['errors'][-1]), 6))
        bad = [e['name'] for e in c['assertions'] if e['verdict'] == 'fails' and not e.get('only_in_the_file_run')]
        if run['status'] == 'PASS' and bad and run['mode'] in ('bmc', 'prove'):
            r.append(wrap('Note: the file passes, but %s: do not trust its PASS.' % (', '.join(bad[:5]) + ' fails' + (' later than its depth' if run['mode'] == 'bmc' else ' in the separate run')), 4, '  '))
    if only is None and any(e['verdict'] == 'proven' for e in rows):
        r.append('  proven: for all time, under the assumptions.')
    r.append('  Values: one per step; the assertion is wrong in the last one. A loop is in [ ].' if any(e.get('values') for e in rows) else '')
    return [x for x in r if x]


def why(c, run, times):
    rows, r, same = c.get('assertions', []), [], collections.OrderedDict()
    each = {e['name']: e for e in (times or {}).get('assertions', [])}
    for e in [e for e in rows if e['verdict'] in ('open', 'needs_mode_live')]:
        x, t = each.get(e['name'], {}), None
        k = x.get('alone')
        if e['verdict'] == 'needs_mode_live':
            t = 'a promise without a time limit; the solver of mode live gave no result: %s' % e.get('mode_live')
        elif k == 'timeout' and x.get('induction_starts_from'):
            k = 'not_inductive'
            t = 'no failure found, but the induction fails: it starts from the state below, which may be impossible. Then an assertion that excludes this state is missing. The engine abc pdr did not end in %.0f s' % x['seconds']
        elif k == 'timeout':
            y = (x.get('reached') or [{}])[0]
            t = 'too slow: alone, %s in %.0f s%s' % ('it reached step %s' % y['step'] if re.match(r'\d', str(y.get('step', ''))) else 'no result', x['seconds'], ', ' + y['growth'] if y.get('growth') else '')
        elif k == 'not_inductive':
            t = 'no failure found, but the induction fails: it starts from the state below, which may be impossible. Then an assertion that excludes this state is missing'
        elif k == 'passes':
            t = 'no failure within the depth, but no proof: mode %s cannot prove it, and a try with an induction did not work' % c.get('mode')
        elif k:
            t = '%s: %s' % (k, x.get('error') or x.get('note') or '')
        else:
            t = 'neither a failure nor a proof within the time limit' + ('; not tried alone, because there are too many' if (times or {}).get('assertions') else '')
        if e.get('no_failure_up_to_step') is not None:
            t += '. No failure up to step %d' % e['no_failure_up_to_step']
        if k != 'not_inductive':
            same.setdefault(t, []).append(e)
        else:
            r.append(wrap('%s (%s): %s.' % (e['label'], e['source'], t), 4, '  - '))
            r += block(x.get('induction_starts_from', {}), 6, 6)
            r += block({k: y for k, y in x.get('registers_in_this_state', {}).items() if k != 'steps'}, 6, 6) if x.get('registers_in_this_state') else []
            if str(x.get('with_the_other_assertions', '')).startswith('proven'):
                r.append(wrap('Together with the other assertions it is proven' + (', but some of them have no proof: ' + ', '.join(x['others_without_proof'][:5]) if x.get('others_without_proof') else '') + '.', 6))
    for t, l in same.items():
        r.append(wrap('%s: %s.' % (', '.join('%s (%s)' % (e['label'], e['source']) for e in l), t), 4, '  - '))
    if r and c.get('mode') in ('bmc', 'prove') and any(e['verdict'] == 'open' for e in rows):
        s = [e['no_failure_up_to_step'] for e in rows if e['verdict'] == 'open' and e.get('no_failure_up_to_step') is not None]
        t = ['the file has a depth of %d steps' % run['depth']] if run and isinstance(run.get('depth'), int) else []
        t += ['this report searched up to step %d' % min(s)] if s else []
        slow = s and run and isinstance(run.get('depth'), int) and min(s) + 1 < run['depth']
        r.append(wrap('OPEN does not mean correct%s. %s' % (': ' + ', '.join(t) if t else '', 'The search did not reach the depth of the file: more time (--timeout) or a smaller design is needed.' if slow else
                                                         'A real failure can be later: a greater depth may show it.')))
    if not r and run and run['mode'] == 'prove' and run['status'] == 'UNKNOWN':
        return [wrap('Each assertion has a result here, but the run of the file is UNKNOWN: its own induction does not succeed, which often comes from an assertion about a state that is never reached '
                     '(see part a).', 4, '  ')]
    return r or ['  Nothing: each assertion has a result.' if rows else '  Nothing.']


def missing(g, most):
    m, r = g.get('mutation_check', {}), []
    k = m.get('classes', {})
    r.append(wrap('%d small errors were put into the design, one at a time. %d were noticed by an assertion, %d were not although they change an output%s%s%s. This is a sample: it shows gaps, '
                  'not how much is verified.' % (m.get('changes', {}).get('made', 0), k.get('noticed', 0), k.get('missed', 0), ', %d were not noticed and it was not decided whether they change an output' % k['effect_not_checked'] if k.get('effect_not_checked') else '',
                                                 ', %d do not change any output' % k['no_effect'] if k.get('no_effect') else '',
                                                 ', %d without a clear result' % sum(k.get(x, 0) for x in ('unknown', 'timeout', 'tool_error', 'not_run'))
                                                 if any(k.get(x) for x in ('unknown', 'timeout', 'tool_error', 'not_run')) else '')))
    l = g.get('gaps', [])
    for i, x in enumerate(l[:most]):
        c = x['cases'][0]
        r.append(wrap('%s [%s]' % (c['what'], c['source']), 5, '  %d. ' % (i + 1)))
        if c.get('line'):
            r.append('       ' + c['line'][:110])
        if c.get('proposal'):
            p = c['proposal']
            r.append('     Idea: %s%s' % (p['assertion'], ' (%s)' % p['where'] if p.get('where') else ''))
            if p.get('write_as_its_type'):
                r.append(wrap('Note: ' + p['write_as_its_type'], 5))
    if any(x['cases'][0].get('proposal') for x in l[:most]):
        r.append(wrap('An idea describes what the design does today, for one case. Decide if this is what it should do, and make it general.'))
    if len(l) > most:
        r.append('  %d more signals with gaps.' % (len(l) - most))
    un = collections.OrderedDict()
    for x in g.get('no_assertion_depends_on', []):
        b = re.match(r'(.*)\[-?\d+\]$', x['signal'])
        n = b.group(1) if b else x['signal'] + ('[%s]' % x['bits'] if 'bits' in x else '')
        un[n] = un.get(n, 0) + bool(b)
    un = [n + (' (%d elements)' % i if i else '') for n, i in un.items()]
    if un:
        r.append(wrap('No assertion depends on: ' + ', '.join(un[:12]) + (' and %d more' % (len(un) - 12) if len(un) > 12 else '') + '.'))
    if not l and not un:
        r.append('  No gap found in this sample.')
    r += [wrap(y, 4, '  - ') for y in g.get('attention', []) if re.search('did not end|not part of the sample|not examined', y)]
    return r


def proof_report(a, job, v, env, res, say=lambda text: None):
    limit, most = core.number(a, 'timeout', 120, 5, 86400), core.number(a, 'gaps', 8, 0, 50)
    part, lines = {}, []

    def show(p, l):
        part[p] = l
        t = '\n'.join(['%s) %s' % (p, TITLE[p])] + l) + '\n'
        lines.append(t)
        res['text'] = '\n'.join(lines)
        job.progress = lambda: {'text': res['text'], 'next': (TITLE.get(PARTS[len(part)]) if len(part) < 4 else None)}
        say(t)

    def attempt(name, function, args):
        r = collections.OrderedDict()
        try:
            function(dict(a, **args), Part(job, name), v, env, r)
        except ValueError as e:
            r['error'] = str(e)
        return r
    rc, tasks, err = core.capture([v['sby'], '--dumptasks', a['_path']], env, a['_cwd'])
    if rc != 0:
        raise ValueError('SBY cannot read the file: ' + (tasks + err).strip()[-600:])
    if tasks.split() and not a.get('task'):
        raise ValueError('the file has several tasks, choose one with task: ' + ', '.join(tasks.split()))
    head = '%s%s' % (a.get('file') or 'design.sby', ' ' + a['task'] if a.get('task') else '')
    lines.append(head + '\n')
    say(head + '\n')
    job.progress = lambda: {'text': head, 'next': TITLE['a']}

    got, file_part = {}, Part(job, 'file')
    n = a['_jobs']

    def the_file():
        k = core.CFG['slots'].take(2 if n > 2 else 1, file_part)
        if not k:
            raise core.Stopped()
        try:
            wd, lf = os.path.join(job.dir, 'proof'), os.path.join(job.dir, 'proof.log')
            code, sec = core.execute([v['sby'], '--yosys', v['command'], '-j', str(k), '-d', wd, a['_path']] + ([a['task']] if a.get('task') else []), lf, a['_cwd'], env, limit, file_part)
            got['run'] = core.read_task(a.get('task'), wd, lf, code, sec, a['_cwd'], limit)
        finally:
            core.CFG['slots'].give(k)

    def leave_out(text):
        file_part.halt = True
        res['useless'] = True
        lines.append(text)
        res['text'] = '\n'.join(lines)
        say(text)

    def main():
        """First a) and b) from the quick check, then the slow things side by side"""
        c = attempt('check', assertions.check_assertions, {'timeout': min(limit, 25), '_never': 12, '_jobs': max(1, n - 1)})
        if c.get('error'):
            none = '0 assertions' in c['error']
            show('a', [wrap(l) for l in ['NO. The design has no assertions, so nothing is checked.'] + not_checked(c) + hint(c)] if none else ['  There is no result, because the design cannot be read:'] + [wrap(l, 6, '    ') for l in c['error'].split('\n')[:12]])
            if none:
                return leave_out('The other parts are left out.\n')
            file_part.halt = res['useless'] = True
            res['error'] = 'the design cannot be read, see part a'
            return
        l, useless = trust(c, c.get('mode'))
        show('a', l)
        if useless:
            return leave_out('The other parts are left out: they would mean nothing. Correct this first.\n')
        rows, mode = c['assertions'], c.get('mode')
        early = got.get('run')
        merge(rows, early)
        show('b', results(c, early))
        first = {e['name']: e['verdict'] for e in rows}
        left = [e['name'] for e in rows if e['verdict'] == 'open']
        engines = list(c.get('engines') or [])
        # a proof for files with mode bmc too; other engines have a chance where the ones of the file have none
        engines = ['abc pdr', 'smtbmc yices'] if mode == 'bmc' else engines + ([] if any('pdr' in e for e in engines) else ['abc pdr'])
        look, gap = left and mode in ('bmc', 'prove'), most and mode in ('bmc', 'prove') and not any(e['verdict'] == 'fails' for e in rows)
        free = max(1, n - (0 if early else 2))
        share = max(1, free // 2) if look and gap else free
        gap_part, late = Part(job, 'gaps'), threading.Event()

        def looks():
            try:
                if look:
                    # most proofs that work alone need a few seconds: first a short try for all, then a longer one for some of the rest
                    par, t0 = max(1, share // len(engines)), time.time()
                    again = lambda name, l, sec: attempt(name, assertions.assertion_times, {'only': '^(%s)$' % '|'.join(map(re.escape, l)), 'timeout': min(limit, sec), '_engines': engines, '_jobs': par, 'number': 60})
                    x = got['times'] = again('times', left[:60], max(3, min(6, 120 * par // len(left))))
                    rest = [e['name'] for e in x.get('assertions', []) if e.get('alone') in ('timeout', 'unknown')]
                    rest = rest[:par * int(max(60, (0 if file_done.is_set() else 120) - (time.time() - t0)) // 30)]
                    if rest and not job.stop:
                        y = {e['name']: e for e in again('times_long', rest, 30).get('assertions', [])}
                        x['assertions'] = [y.get(e['name'], e) for e in x['assertions']]
                file_done.wait()
                if job.stop:
                    return
                run = got.get('run')
                alone(rows, got.get('times'))
                merge(rows, run)
                new = [e for e in rows if first[e['name']] != e['verdict']]
                l = ['  Decided after part b):'] + results(c, None if early else run, new) if new else [] if early else results(c, run, [])
                show('c', l + why(c, run, got.get('times')))
                if any(e['verdict'] == 'fails' for e in rows):
                    gap_part.halt = True
            finally:
                late.set()

        def search():
            g = collections.OrderedDict()
            if gap:
                try:
                    gaps.assertion_gaps(dict(a, number=core.number(a, 'number', 60, 1, 5000), timeout=20, effect_timeout=20, original_timeout=min(limit, 40), explain=most, _jobs=min(10, max(1, free - share) if look else share)), gap_part, v, env, g)
                except ValueError as e:
                    g['error'] = str(e)
                except core.Stopped:
                    pass
            late.wait()
            if job.stop:
                return
            fails = [e['name'] for e in rows if e['verdict'] == 'fails']
            if fails:
                show('d', [wrap('Not examined: an error in the design can only be noticed if the assertions pass without it. First solve: ' + ', '.join(fails[:8]))])
            elif mode not in ('bmc', 'prove'):
                show('d', ['  Not examined: this needs a file with mode bmc or prove.'])
            elif not most:
                show('d', ['  Not examined: gaps is 0.'])
            else:
                show('d', [wrap('Not examined: ' + g['error'])] if g.get('error') else missing(g, most))
        core.parallel([looks, search], lambda f: f(), 2)

    file_done = threading.Event()

    def with_file():
        try:
            the_file()
        except core.Stopped:
            if not file_part.halt:
                raise
        finally:
            file_done.set()
    core.parallel([with_file, main], lambda f: f(), 2)
    if a.get('ranges') and not job.stop:
        # after the rest: it does not depend on the assertions of the user, so it is also useful without them
        job.progress = lambda: {'text': res['text'], 'next': TITLE['e']}
        x = res['ranges'] = attempt('ranges', ranges.range_report, {'timeout': min(limit, 40)})
        show('e', ranges.lines(x, wrap, block))
    # no summary in one word: the four parts are the result
