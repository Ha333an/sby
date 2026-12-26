"""What a running proof is doing now, from its log and its processes."""
import os, re, time
import analysis

core = None                 # core.py
LOG = re.compile(r'^SBY\s+(\d+):(\d+):(\d+) \[.*?\] (engine_\d+)(?:\.(\w+))?: (.*)$')
STEP = re.compile(r'(Checking assertions|Checking assumptions|Checking cover reachability|Trying induction) in step (\d+)')
PAGE = os.sysconf('SC_PAGE_SIZE')
_CHECKS = {}


def memory(sid):
    """(MB of all processes of a session, names of the ones that use the processor most)"""
    mb, l = 0, []
    for p in core.session_members(sid):
        try:
            with open('/proc/%d/stat' % p) as f:
                x = f.read()
            w = x[x.rindex(')') + 2:].split()
            mb += int(w[21]) * PAGE / 1e6
            l.append((int(w[11]) + int(w[12]), x[x.index('(') + 1:x.rindex(')')]))
        except (OSError, ValueError, IndexError):
            pass
    return round(mb), [n for t, n in sorted(l, reverse=True)[:2] if t > 100]


def parts(raw, now, depth, engines):
    """One entry for each engine and part (basecase, induction) in the log of SBY."""
    r = {}
    for l in raw.split('\n'):
        m = LOG.match(core.ANSI.sub('', l))
        if not m:
            continue
        h, mi, s, eng, part, text = m.groups()
        t = int(h) * 3600 + int(mi) * 60 + int(s)
        x = r.setdefault((eng, part), {'steps': [], 'first': t, 'last': t, 'text': '', 'end': None})
        k = STEP.search(text)
        if k:
            x['steps'].append((int(k.group(2)), k.group(1), t))
        x['last'], x['text'] = t, text.strip()
        if re.search(r'finished \(returncode|Status returned by engine|Temporal induction (successful|failed)', text):
            x['end'] = text.strip()
    out = []
    clock = time.localtime(now)
    clock = clock.tm_hour * 3600 + clock.tm_min * 60 + clock.tm_sec
    for (eng, part), x in r.items():
        if not part and any(k == eng and q for k, q in r) and not x['steps']:
            continue
        i = int(eng.split('_')[1])
        e = {'engine': engines[i] if i < len(engines) else eng}
        if part:
            e['part'] = part
        if x['end']:
            e['finished'] = x['end']
            out.append(e)
            continue
        quiet = (clock - x['last']) % 86400
        if x['steps']:
            n, what, t = x['steps'][-1]
            if what == 'Trying induction':
                e['step'] = 'induction over %s steps (up to %s)' % ((depth - n + 0) if depth else '?', depth or 'the depth')
            else:
                e['step'] = '%d of %s (%s)' % (n, depth - 1 if depth else 'the depth', what.lower())
            begin = {}
            for k, _, u in x['steps']:
                begin.setdefault(k, u)
            order = list(begin)
            sec = [(k, (begin[order[j + 1]] - begin[k]) % 86400) for j, k in enumerate(order[:-1])]
            e['seconds_in_this_step'] = (clock - begin[order[-1]]) % 86400
            e['seconds_of_the_last_steps'] = {str(k): u for k, u in sec[-6:]}
            y = [u for _, u in sec if u >= 2][-4:]
            if len(y) >= 3:
                g = (y[-1] / y[0]) ** (1 / (len(y) - 1))
                e['growth'] = 'each step takes about %.1f times as long as the one before' % g if g > 1.05 else 'the steps take about the same time'
        else:
            e['step'] = 'this engine does not say in the log how far it is'
            if x['text']:
                e['last_message'] = x['text'][:160]
        e['seconds_since_last_message'] = quiet
        out.append(e)
    return out


def checks(wd, mode):
    """The assertions of the run, and which ones have a result already."""
    il = os.path.join(wd, 'model', 'design.il')
    if wd not in _CHECKS:
        if not os.path.exists(il) or time.time() - os.path.getmtime(il) < 1:
            return None
        try:
            _CHECKS[wd] = core.count_checks(il)
        except (ValueError, IndexError, RecursionError, OSError):
            _CHECKS[wd] = None
    c = _CHECKS[wd]
    if not c:
        return None
    what = 'cover' if mode == 'cover' else 'assert'
    r = {what + 's': c[0].get(what, 0)}
    try:
        st = analysis.property_states(wd)
    except Exception:       # SBY is just writing it
        st = {}
    good = sorted(n for n, s in st.items() if s == 'PASS')
    bad = sorted(n for n, s in st.items() if s == 'FAIL')
    if good:
        r['proven' if what == 'assert' else 'reached'] = good[:40]
    if bad:
        r['failed'] = bad[:40]
    ind = sorted(n for n, s in st.items() if s == 'INDUCTION')
    if ind:
        r['not_proven_by_induction'] = ind[:40]            # no failure: they are open
    r['open'] = max(0, r[what + 's'] - len(good) - len(bad))
    return r


def view(job):
    """For all running processes of a job."""
    out = []
    for p, (cmd, logfile, t0, limit) in list(job.now.items()):
        e = {'run': os.path.basename(logfile)[:-4], 'seconds': round(time.time() - t0), 'time_limit': limit}
        e['memory_mb'], busy = memory(p.pid)
        if busy:
            e['busiest_programs'] = busy
        if '-d' in cmd and '--setup' not in cmd:
            wd = cmd[cmd.index('-d') + 1]
            opts, engines = core.config_of(wd)
            depth = int(opts['depth']) if opts.get('depth', '').isdigit() else 20
            raw = core.text_of(logfile)
            e['mode'] = opts.get('mode')
            e['engines'] = parts(raw, time.time(), depth, engines)
            if not e['engines']:
                m = re.findall(r'\] (\w+): (?:starting process|finished)', raw)
                e['engines'] = 'not started yet; now: ' + (m[-1] if m else 'reading the files')
            c = checks(wd, opts.get('mode'))
            if c:
                e['checks'] = c
                one = [x for x in engines if x.startswith('smtbmc')]
                if one and c['open'] > 1 and opts.get('mode') != 'cover':
                    e['note'] = 'smtbmc examines all %d open assertions in one solver call: it is not known which one takes the time. assertion_times examines them separately' % c['open']
        out.append(e)
    return out


def summary(r):
    """The answer of a running job in a few lines that a person can read."""
    runs = r.get('running') or []
    out = ['%s has run for %d s.%s' % (os.path.basename(str(r.get('file') or r['job'])), r['seconds'], '' if runs else ' No solver runs at this moment.')]
    some = lambda l: ', '.join(l[:5]) + (' and %d more' % (len(l) - 5) if len(l) > 5 else '')
    for e in runs[:3]:
        name = '%s%s' % (e['run'], ', mode ' + e['mode'] if e.get('mode') else '')
        if not isinstance(e.get('engines'), list):
            out.append('%s: %s' % (name, e.get('engines') or 'running for %d s' % e['seconds']))
        for x in (e['engines'] if isinstance(e.get('engines'), list) else [])[:3]:
            t = '%s: %s%s: ' % (name, x['engine'], ' ' + x['part'] if x.get('part') else '')
            if x.get('finished'):
                out.append(t + 'finished, ' + x['finished'])
            else:
                out.append(t + x['step'] + (', %d s in this step' % x['seconds_in_this_step'] if 'seconds_in_this_step' in x else '') + (', ' + x['growth'] if x.get('growth') else ''))
        c = e.get('checks')
        if c:
            n = c.get('asserts', c.get('covers', 0))
            t = '%d %s: ' % (n, 'cover statements' if 'covers' in c else 'assertions')
            t += '; '.join(['%s: %s' % (w, some(c[k])) for k, w in (('failed', 'FAILED'), ('proven', 'proven'), ('reached', 'reached')) if c.get(k)] + ['%d open' % c['open']])
            if c.get('not_proven_by_induction'):
                t += ' (not proven by induction, which is no failure: %s)' % some(c['not_proven_by_induction'])
            out.append(t)
    if len(runs) > 3:
        out.append('%d more programs of this job run at the same time.' % (len(runs) - 3))
    grows = any('longer' in str(x.get('growth')) or 'times' in str(x.get('growth')) for e in runs for x in (e['engines'] if isinstance(e.get('engines'), list) else []))
    out.append('Next: ask again with job_status' + ('; the steps get slower, assertion_times shows which assertion takes the time' if grows else '') + '; stop_job ends it.')
    return out
