"""What the report modules need: the tools, the processors, the processes and reading the results of SBY."""
import collections, json, os, re, signal, subprocess, sys, tempfile, threading, time, traceback
import analysis, assertions, gaps, loops, progress, ranges
import report as report_

CFG, JOBS = {}, {}
analysis.core = ranges.core = gaps.core = assertions.core = loops.core = progress.core = report_.core = sys.modules[__name__]


ANSI = re.compile(r'\x1b\[[0-9;]*m')


RUNNING = set()             # processes started by this server


LOCK = threading.RLock()


LINE = re.compile(r'^SBY\s+\d+:\d+:\d+ \[[^\]]*\] (.*)$')


CELL = re.compile(r'^\s*cell (\S+) (\S+)(?:\s+# (.*))?$')


UNDECLARED = re.compile(r"(?:(\S+:\d+)\S*: )?Warning: Identifier `\\?(.+?)' is implicitly declared")


UNDECLARED_TEXT = 'NAMES WITHOUT A DECLARATION became signals with one bit and mostly without a driver, so an assertion can pass although it is wrong (see undeclared_names)'


REMOVED = re.compile(r'remov\w* \d+ assertion|so nothing checks')


FAILED = re.compile(r'^  (failed assertion|failed induction for assertion|violated assumption) (.+?)(?: at (\S+))?(?: steps? ([\d, ]+))?$')


PROPERTY = re.compile(r'^  (\S.*?)(?: at (\S+))?$')


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def full(p):
    return os.path.normpath(os.path.join(CFG['home'], os.path.expanduser(p)))


class Slots:
    def __init__(self, n):
        self.n = self.free = n
        self.c = threading.Condition()

    def take(self, k, job):
        k = max(1, min(k, self.n))
        with self.c:
            while self.free < k:
                if job.stop:
                    return 0
                self.c.wait(1)
            self.free -= k
        return k

    def give(self, k):
        with self.c:
            self.free += k
            self.c.notify_all()


def session_members(sid):
    """All processes of the session SID.  SBY gives its solvers own process groups, but they stay in the session."""
    r = []
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                if os.getsid(int(d)) == sid and os.stat('/proc/' + d).st_uid == os.getuid():
                    s = open('/proc/%s/stat' % d).read()
                    if s[s.rindex(')') + 2:].split()[0] != 'Z':
                        r.append(int(d))
            except (OSError, ValueError, IndexError):
                pass
    return r


def end_session(p, grace=5):
    """Stop the process P, which this server started, and everything that it started."""
    if p.poll() is None:
        try:
            p.terminate()
            p.wait(grace)
        except (subprocess.TimeoutExpired, OSError):
            pass
    for _ in range(20):
        left = session_members(p.pid)
        if not left:
            break
        for q in left:
            try:
                os.kill(q, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.1)
    p.wait()


class Stopped(Exception):
    pass


def execute(cmd, logfile, cwd, env, timeout, job):
    """Run CMD with its output in LOGFILE.  Returns (return code, or None after the time limit; seconds)."""
    t0 = time.time()
    with open(logfile, 'wb') as f:
        with LOCK:
            if job.stop:
                raise Stopped()
            p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                 start_new_session=True)
            RUNNING.add(p)
            job.procs.add(p)
            job.now[p] = (cmd, logfile, t0, timeout)
        try:
            while True:
                try:
                    rc = p.wait(0.2)
                    break
                except subprocess.TimeoutExpired:
                    if job.stop or time.time() - t0 > timeout:
                        rc = None
                        break
        finally:
            end_session(p)
            with LOCK:
                RUNNING.discard(p)
                job.procs.discard(p)
                job.now.pop(p, None)
    if job.stop:
        raise Stopped()
    return rc, round(time.time() - t0, 1)


def capture(cmd, env=None, cwd=None, timeout=60):
    try:
        r = subprocess.run(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
        return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, '', str(e)


def text_of(path):
    try:
        return ANSI.sub('', open(path, 'rb').read().decode('utf-8', 'replace'))
    except OSError:
        return ''


def for_file(v, path):
    """Many .sby files use the command ghdl without loading its plugin: their users start `sby --yosys "yosys -m ghdl"`"""
    t = text_of(path)
    if re.search(r'^\s*(\S+:\s*)?ghdl\s', t, re.M) and not re.search(r'^\s*(\S+:\s*)?plugin\s+-i\s+\S*ghdl', t, re.M):
        v = dict(v, command=v['yosys'] + ' -m ghdl')
    return v


class Job:
    def __init__(self, kind):
        os.makedirs(CFG['scratch'], exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix=time.strftime('%m%d_%H%M%S_') + kind + '_', dir=CFG['scratch'])
        self.id, self.kind = os.path.basename(self.dir), kind
        self.stop, self.done, self.procs, self.t0, self.end = False, threading.Event(), set(), time.time(), None
        self.result, self.progress, self.now = {}, lambda: {}, {}
        with LOCK:
            JOBS[self.id] = self

    def start(self, f):
        def body():
            try:
                f()
            except Exception as e:
                log(traceback.format_exc())
                self.result['tool_error'] = '%s: %s; the result is incomplete' % (type(e).__name__, e)
            self.end = time.time()
            if self.stop:
                self.result['stopped'] = 'stopped before the end; the result is incomplete'
            try:
                json.dump(self.view(), open(os.path.join(self.dir, 'result.json'), 'w'), indent=1)
            except OSError:
                pass
            self.done.set()
        threading.Thread(target=body, daemon=True).start()

    def view(self):
        return dict(self.result, folder=self.dir)


def parallel(items, f, workers):
    """f(item) for all items with WORKERS threads; the first exception is raised at the end."""
    items, errs = collections.deque(items), []

    def body():
        while True:
            try:
                x = items.popleft()
            except IndexError:
                return
            try:
                f(x)
            except Exception as e:
                errs.append(e)
    ts = [threading.Thread(target=body, daemon=True) for _ in range(max(1, workers))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    errs = [e for e in errs if not isinstance(e, Stopped)]
    if errs:
        raise errs[0]


def number(a, key, default, low, high):
    x = a.get(key)
    x = default if x is None else int(x)
    if not low <= x <= high:
        raise ValueError('%s has to be between %d and %d' % (key, low, high))
    return x


def count_checks(il):
    """Checks of design.il, for each instance.  Returns (kinds, places) or None if it cannot be counted."""
    mods, src, top, cur, cell, attr = {}, {}, None, None, None, {}
    try:
        f = open(il, errors='replace')
    except OSError:
        return None
    with f:
        for l in f:
            s = l.strip()
            if s.startswith('attribute '):
                m = re.match(r'attribute (\S+) (.*)$', s)
                if m:
                    attr[m.group(1)] = m.group(2)
                continue
            if s.startswith('module '):
                cur = s.split()[1]
                mods[cur] = []
                if '\\top' in attr:
                    top = cur
            elif s.startswith('cell ') and cur:
                m = CELL.match(s)
                if m:
                    t, name = m.group(1), (m.group(3) or m.group(2)).lstrip('\\')
                    a = attr.get('\\src', '')
                    a = a.split('# ', 1)[1] if '# ' in a else a.strip('"')
                    cell = {'type': t, 'name': name, 'src': a, 'kind': t[1:] if t in ('$assert', '$assume', '$cover', '$live', '$fair') else None}
                    mods[cur].append(cell)
            elif cell is not None:
                if s == 'end':
                    cell = None
                elif cell['type'] == '$check' and s.startswith('parameter \\FLAVOR'):
                    cell['kind'] = s.split('"')[1]
                elif s.startswith('connect \\A ') and re.match(r"connect \\A 1'1\b", s) or re.match(r"connect \\EN 1'0\b", s):
                    cell['const'] = True
            attr = {}
    if top is None:
        if len(mods) != 1:
            return None
        top = next(iter(mods))
    kinds, places = collections.Counter(), {}

    def walk(m, path, depth):
        if depth > 200:
            raise ValueError('recursive design')
        for c in mods[m]:
            if c['kind']:
                kinds[c['kind']] += 1
                if c.get('const'):
                    kinds['constant ' + c['kind']] += 1
                places[path + c['name']] = c['src']
            elif c['type'] in mods:
                walk(c['type'], path + c['name'] + '.', depth + 1)
    walk(top, '', 0)
    return kinds, places


def config_of(workdir):
    opts, engines, sec = {}, [], None
    for l in text_of(os.path.join(workdir, 'config.sby')).split('\n'):
        l = l.strip()
        if re.match(r'^\[.*\]$', l):
            sec = l[1:-1].split()[0] if l[1:-1].split() else None
        elif l and not l.startswith('#'):
            if sec == 'options':
                k = l.split(None, 1)
                opts[k[0]] = k[1] if len(k) > 1 else ''
            elif sec == 'engines':
                engines.append(l)
    return opts, engines


def absolute(loc, *folders):
    """file:line of a source location; the path is absolute if the file is found."""
    if not loc:
        return None
    m = re.match(r'^(.*?):(\d+)(.*)$', loc)
    if m:
        for d in folders:
            p = os.path.normpath(os.path.join(d, m.group(1)))
            if os.path.isfile(p):
                return '%s:%s%s' % (p, m.group(2), m.group(3))
    return loc


def group_warnings(lines):
    """Equal warnings, and those which only differ in a bit index or signal name of an undriven bit, become one line."""
    g = collections.OrderedDict()
    for w in lines:
        k = re.sub(r'(undriven bit ).*( like)', r'\1*\2', w)
        k = re.sub(r'\[\d+\]', '[*]', k)
        g.setdefault(k, []).append(w)
    return [{'count': len(x), 'text': x[0][:600]} if len(x) > 1 else x[0][:600] for x in g.values()]


def undeclared(warn):
    """Names without a declaration: Yosys makes signals with one bit of them, often without a driver"""
    m = [UNDECLARED.search(l) for l in warn]
    return list(dict.fromkeys('%s (%s)' % (x.group(2), x.group(1)) if x.group(1) else x.group(2) for x in m if x))


def read_task(task, workdir, logfile, rc, sec, cwd, limit):
    raw = text_of(logfile)
    lines = [m.group(1) for m in map(LINE.match, raw.split('\n')) if m]
    opts, engines = config_of(workdir)
    st = text_of(os.path.join(workdir, 'status')).split()
    att, status = [], st[0] if st else None
    if rc is None:
        status = 'TIMEOUT'
        att.append('stopped after the time limit of %d s of this tool; nothing is proven' % limit)
    elif status is None:
        status = 'ERROR'
        att.append('SBY did not write a status')
    mode = opts.get('mode')
    depth = opts.get('depth')
    r = collections.OrderedDict(task=task, status=status, returncode=rc, seconds=sec, mode=mode,
                                depth=int(depth) if depth and depth.isdigit() else depth or 'default of SBY', engines=engines)
    r['engine_results'] = [m.group(1) for m in (re.match(r'^summary: (engine_\d+.* returned .*)$', l) for l in lines) if m]
    want = opts.get('expect')
    if want:
        r['expect'], r['as_expected'] = want, None if rc is None else rc == 0
        att.append('the file expects %s, so return code 0 means "as expected" and not PASS' % want)
    done = [l for l in lines if l.startswith('DONE (')]
    if rc is not None and done and st and not done[-1].startswith('DONE (%s,' % st[0]):
        att.append('the log and the status file disagree: ' + done[-1])
    if status == 'PASS' and rc not in (0, None) and not want:
        r['status'] = 'ERROR'
        att.append('SBY reported PASS, but its return code is %s' % rc)

    folders = (os.path.join(workdir, 'src'), cwd, os.path.join(workdir, 'model'))
    try:
        checks = count_checks(os.path.join(workdir, 'model', 'design.il'))
    except (ValueError, IndexError, RecursionError):
        checks = None
    if checks is None:
        r['checks'] = None
        if status != 'ERROR':
            att.append('the number of assertions is not known')
    else:
        kinds, places = checks
        r['checks'] = {k: kinds.get(k, 0) for k in ('assert', 'cover', 'assume')}
        r['checks'].update({k: n for k, n in kinds.items() if k not in r['checks']})
        kind = {'cover': 'cover', 'live': 'live'}.get(mode, 'assert')
        n, const = kinds.get(kind, 0), kinds.get('constant ' + kind, 0)
        if n == 0:
            att.append('0 %s statements in the design: this run checks NOTHING, whatever its status is' % kind)
        elif n == const:
            att.append('all %d %s statements are constant: this run checks nothing that depends on the design' % (n, kind))
    if status == 'PASS' and mode == 'bmc':
        att.append('bmc: no failure up to the depth, this is not a proof for all time')

    # SBY's log shows only the first five failures; the complete summary is in the file with the name of the status
    comp = text_of(os.path.join(workdir, st[0])).split('\n') if st else []
    if not any(comp):
        comp = [l[9:] for l in lines if l.startswith('summary: ')]
        if any(' further ' in l for l in comp):
            att.append('SBY left out failures or traces, see the log')
    fails, assumptions, group, before = [], [], [], ''
    known = None
    for l in comp:
        g = re.match(r'^\S.*trace(?: \[([^\]]*)\])?: ', l)
        if g:
            group = (group if before == 'trace' else []) + [g.group(1)]
            before = 'trace'
        m = FAILED.match(l)
        if m:
            what, name, loc, step = m.groups()
            if not loc and checks:
                hit = [s for p, s in checks[1].items() if s and (name == p or name.endswith('.' + p))]
                loc = hit[0] if len(set(hit)) == 1 else None
            x = {'name': name, 'source': absolute(loc, *folders), 'step': int(step.split(',')[0]) if step else None}
            if what == 'failed induction for assertion':      # newer SBY
                x['_ind'], what = True, 'failed assertion'
            elif what == 'failed assertion':
                # after the traces of an induction: this is no failure of the design
                if group and len(set(group)) == 1:
                    x['_ind'] = group[0] == 'induction'
                else:
                    if known is None:
                        known = analysis.property_states(workdir)
                    x['_ind'] = known.get(name.split('.')[-1]) == 'INDUCTION'
            before = 'failed'
            to = fails if what == 'failed assertion' else assumptions
            if x not in to:
                to.append(x)
    if assumptions:
        r['violated_assumptions'] = assumptions[:50]
    real = [x for x in fails if not x['_ind']]
    names = {x['name'] for x in real}
    ind = list(collections.OrderedDict((x['name'], x) for x in fails if x['_ind'] and x['name'] not in names).values())
    for x in fails:
        del x['_ind']
    fails = real
    if ind and status != 'PASS':
        r['not_proven_by_induction'] = [{k: y for k, y in x.items() if k != 'step'} for x in ind[:50]]
        att.append('"not_proven_by_induction": only the induction failed for these assertions. That is no failure of the design, they are open')
    if fails:
        r['failed'] = fails[:50]
        if len(fails) > 50:
            att.append('%d failed assertions, 50 are shown' % len(fails))
    elif status == 'FAIL' and mode != 'cover':
        att.append('SBY did not name the failed assertion, see the log')
    un = []
    if 'unreached cover statements:' in comp:
        for l in comp[comp.index('unreached cover statements:') + 1:]:
            m = PROPERTY.match(l)
            if not m:
                break
            un.append(m.groups())
    if un:
        r['unreached_covers'] = [{'name': n, 'source': absolute(s, *folders)} for n, s in un[:50]]
        if len(un) > 50:
            att.append('%d cover statements were not reached, 50 are shown' % len(un))
    elif mode == 'cover' and status == 'FAIL':
        att.append('cover statements were not reached, see the log for their names')
    tr = []
    for l in comp:
        m = re.match(r'^\S.*trace(?: \[[^\]]*\])?: ([^<].*\.(?:vcd|fst))$', l)
        if m:
            p = os.path.join(workdir, m.group(1))
            p = os.path.normpath(p if os.path.exists(p) else os.path.join(cwd, m.group(1)))
            if p not in tr:
                tr.append(p)
                if not os.path.exists(p):
                    att.append('the trace %s does not exist' % p)
    r['traces'] = tr[:20]
    if len(tr) > 20:
        att.append('%d traces, 20 are shown' % len(tr))
    warn = [l for l in lines if re.search(r'\bwarning\b', l, re.I)]
    rem = list(dict.fromkeys(re.sub(r'^\w+: ', '', l) for l in warn if REMOVED.search(l)))
    if rem:
        r['removed_assertions'] = rem
        att.insert(0, 'ASSERTIONS WERE REMOVED from the source files, so nothing checks them (see removed_assertions)')
    und = undeclared(warn)
    if und:
        r['undeclared_names'] = und[:20]
        att.insert(0, UNDECLARED_TEXT)
    g = group_warnings([l for l in warn if not REMOVED.search(l)])
    r['warnings'] = g[:40]
    if len(g) > 40:
        att.append('%d more kinds of warnings are only in the log' % (len(g) - 40))
    errs = list(dict.fromkeys(l[:600] for l in lines if re.search(r'\bERROR\b', l) and not l.startswith(('DONE', 'summary'))))
    if errs or r['status'] == 'ERROR':
        r['errors'] = errs[:15] or [l[:300] for l in raw.strip().split('\n')[-10:]]
    r['attention'], r['workdir'], r['log'] = att, workdir, logfile
    return r


def write_text(job, a):
    for n, t in dict(a.get('sources') or {}, **{'design.sby': a['text']}).items():
        p = os.path.normpath(os.path.join(job.dir, n))
        if not p.startswith(job.dir + os.sep):
            raise ValueError('bad file name %r' % n)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w').write(t)


def start_report(kind, function, a):
    v = version(a.get('version'))
    if bool(a.get('file')) == bool(a.get('text')):
        raise ValueError('give either file or text')
    a = dict(a, _jobs=number(a, 'jobs', min(CFG['jobs'], CFG['max_jobs']), 1, CFG['max_jobs']))
    if a.get('file') and (not os.path.isfile(full(a['file'])) or a.get('sources')):
        raise ValueError('sources is only for text' if a.get('sources') else '%s does not exist' % full(a['file']))
    job, env = Job(kind), environment(v)
    if a.get('text'):
        write_text(job, a)
    a['_path'] = full(a['file']) if a.get('file') else os.path.join(job.dir, 'design.sby')
    a['_cwd'] = full(a['cwd']) if a.get('cwd') else os.path.dirname(a['_path'])
    v = for_file(v, a['_path'])
    res = job.result = {'version': tool_versions(v), 'file': a['_path']}

    def body():
        try:
            function(a, job, v, env, res)
        except ValueError as e:
            res['error'] = str(e)
        res['ok'] = 'error' not in res and not job.stop
    job.start(body)
    return job

def setup(tools, scratch, jobs):
    """TOOLS: paths of yosys and sby.  SCRATCH: folder for the files of the runs."""
    CFG.update(tools=tools, scratch=os.path.abspath(scratch), home=os.path.expanduser('~'), slots=Slots(jobs), jobs=jobs, max_jobs=max(jobs, os.cpu_count() or 1), known={})


def version(name=None):
    t = CFG['tools']
    return {'name': 'tools from PATH', 'yosys': t['yosys'], 'sby': t['sby'], 'command': t['yosys']}


def environment(v, before=(), after=(), **more):
    e = dict(os.environ, **more)
    e['PATH'] = ':'.join(list(before) + [os.path.dirname(v['yosys']), e.get('PATH', os.defpath)] + list(after))
    return e


def tool_versions(v):
    e = environment(v)
    return {'name': v['name'], 'yosys': capture([v['yosys'], '--version'], e)[1].strip()[:60], 'sby': capture([v['sby'], '--version'], e)[1].strip() or None}


def run_report(a, say=lambda t: None):
    return start_report('report', lambda *x: report_.proof_report(*x, say=say), a)
