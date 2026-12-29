"""Two reports about what a proof really covers, for proof-report.

value_report: which bits never become 0 or 1.  mutation_check: would the assertions notice an error in the design?
Both work on Yosys' JSON of the flattened design: there every bit has a number, so that cells and signals are connected
by these numbers and never by the order of names.
"""
import pickle
import collections, json, os, re, shlex, sqlite3
import vhdl_source

core = None                 # core.py
FF = re.compile(r'^\$(ff|dff|dffe|adff|adffe|aldff|aldffe|sdff|sdffe|sdffce|dffsr|dffsre|sr|dlatch|adlatch|dlatchsr|_.*(FF|LATCH|SR).*_)$')
ANY = ('$anyseq', '$anyconst', '$allseq', '$allconst')
CHECKS = ('$check', '$assert', '$assume', '$cover', '$live', '$fair')
IGNORED = ('$scopeinfo', '$print')


# ---------------------------------------------------------------- the design

def kind(c):
    if c['type'] == '$check':
        return c['parameters'].get('FLAVOR', '').strip()
    return c['type'][1:] if c['type'] in CHECKS else None


def read(path):
    return 'read_rtlil %s.il; read_json %s' % (path, path)


def literals(text, pos=0):
    """GHDL's list of enumeration literals NAME,NAME... from POS on, up to its end or '>': (names, position after it), or None"""
    r = []
    while True:
        m = re.compile(r"\\(?:[^\\]|\\\\)*\\|'.'|[^,<>{};\\' ]+").match(text, pos)
        if not m:
            return None
        r.append(m.group(0))
        pos = m.end()
        if text[pos:pos + 1] != ',':
            return r, pos
        pos += 1


def fields(text, base, enums=None, integers=None):
    """The elements of a VHDL record or array, from GHDL's --emit-layout: [(name, offset, width)], or None.
    ENUMS gets the names of the values of the elements of an enumeration type, INTEGERS the integers: name -> signed or not."""
    pos, out = 0, []

    def skip(c):
        nonlocal pos
        ok = text[pos:pos + 1] == c
        pos += ok
        return ok

    def find(pattern):
        nonlocal pos
        m = re.compile(pattern).match(text, pos)
        if not m:
            raise ValueError(text)
        pos = m.end()
        return m.group(0)

    def parse(name, offset, emit):
        nonlocal pos
        if skip('{'):
            w = 0
            while True:
                n = find(r'\\(?:[^\\]|\\\\)*\\|[^:]+')
                find(':')
                if int(find('[0-9]+')) != w:
                    raise ValueError(text)
                find('=')
                w += parse(name + '.' + n, offset + w, emit)
                if not skip(';'):
                    find('}')
                    return w
        if skip('['):
            a = int(find('-?[0-9]+'))
            find(':')
            b = int(find('-?[0-9]+'))
            find(r'\]')
            start, n = pos, abs(b - a) + 1
            w = parse(name, 0, False)
            end = pos
            for i in range(n if emit and w else 0):
                if len(out) > 1024:
                    break
                pos = start
                parse('%s[%d]' % (name, a + i if a <= b else a - i), offset + (n - 1 - i) * w, True)
            pos = end
            return n * w
        w = int(find('[0-9]+'))
        if skip('<'):
            l = literals(text, pos)
            if not l:
                raise ValueError(text)
            pos = l[1]
            find('>')
            if emit and enums is not None:
                enums[name] = l[0]
        kind_ = 's' if skip('s') else 'u' if skip('u') else None
        if kind_ and emit and integers is not None:
            integers[name] = kind_ == 's'
        if emit and w:
            out.append((name, offset, w))
        return w
    try:
        w = parse(base, 0, True)
        if pos != len(text) or len(out) > 1024:
            return None
    except ValueError:
        return None
    return [x for x in out] if sum(x[2] for x in out) == w else None


class Design:
    def __init__(self, data):
        self.data = data
        tops = [n for n, m in data['modules'].items() if int(m['attributes'].get('top', '0'), 2)]
        if len(tops) != 1:
            raise ValueError('the design has %d top modules' % len(tops))
        self.top = tops[0]
        self.m = data['modules'][self.top]
        for n in [n for n, c in self.m['cells'].items() if c['type'] in IGNORED]:
            del self.m['cells'][n]
        # records and arrays: the wires that the GHDL plugin makes for the elements are only other names of the same bits
        net, self.layouts, self.enums, self.integers = self.m['netnames'], {}, {}, {}      # enums: signal -> names of its values; integers: signal -> signed
        for n, x in list(net.items()):
            t = x['attributes'].get('ghdl_layout')
            f = fields(str(t).strip(), n) if t and not x['hide_name'] else None
            if f and f[0][0] != n and sum(y[2] for y in f) == len(x['bits']):
                self.layouts[n] = f
                for y in f:
                    net.pop(y[0], None)
            t = str(x['attributes'].get('ghdl_enum') or '').strip()
            if t and not x['hide_name']:
                if t[0] in '{[':
                    fields(t, n, self.enums)
                else:
                    l = literals(t)
                    if l and l[1] == len(t):
                        self.enums[n] = l[0]
            t = str(x['attributes'].get('ghdl_integer') or '').strip()
            if t and not x['hide_name']:
                if t[0] in '{[':
                    fields(t, n, None, self.integers)
                elif t in ('signed', 'unsigned'):
                    self.integers[n] = t == 'signed'

    def copy(self):
        return Design(pickle.loads(pickle.dumps(self.data, -1)))

    def names(self):
        """The signals of the user, with the elements of records and arrays instead of the whole signal."""
        r = {}
        for n, x in self.m['netnames'].items():
            if x['hide_name']:
                continue
            if n not in self.layouts:
                r[n] = x
            for m, off, w in self.layouts.get(n, []):
                r[m] = dict(x, bits=x['bits'][off:off + w], attributes={k: y for k, y in x['attributes'].items() if k not in ('ghdl_layout', 'ghdl_enum', 'ghdl_integer', 'init')})
                r[m].pop('offset', None)
                r[m].pop('upto', None)
        return r

    def state(self, name, value):
        """The name of a value (a string of bits) of an enumeration type, or None"""
        l = self.enums.get(name[8:] if name.startswith('changed.') else name)
        return l[int(value, 2)] if l and value and not re.search('[^01]', value) and int(value, 2) < len(l) else None

    def integer(self, name, value):
        """The value (a string of bits) of a VHDL integer as text, or None"""
        signed = self.integers.get(name[8:] if name.startswith('changed.') else name)
        if signed is None or not value or re.search('[^01]', value):
            return None
        return str(int(value, 2) - (1 << len(value) if signed and value[0] == '1' else 0))

    def element(self, name, bit):
        """(name, bit) of a signal -> the same for the element of a record"""
        for m, off, w in self.layouts.get(name, []):
            if off <= bit < off + w:
                return m, bit - off
        return name, bit

    def new_bit(self):
        if not hasattr(self, 'last'):
            b = [2]
            for x in list(self.m['ports'].values()) + list(self.m['netnames'].values()):
                b += [i for i in x['bits'] if isinstance(i, int)]
            for c in self.m['cells'].values():
                for x in c['connections'].values():
                    b += [i for i in x if isinstance(i, int)]
            self.last = max(b)
        self.last += 1
        return self.last

    def cell(self, name, type_, outputs, params=None, **con):
        assert name not in self.m['cells'], name
        self.m['cells'][name] = {'hide_name': 0, 'type': type_, 'parameters': params or {}, 'attributes': {},
                                 'port_directions': {p: 'output' if p in outputs else 'input' for p in con}, 'connections': con}

    def op(self, name, type_, a, b=None):
        w = lambda n: format(n, '032b')
        y = self.new_bit()
        p = {'A_SIGNED': w(0), 'A_WIDTH': w(len(a)), 'Y_WIDTH': w(1)}
        con = {'A': a, 'Y': [y]}
        if b is not None:
            p.update(B_SIGNED=w(0), B_WIDTH=w(len(b)))
            con['B'] = b
        self.cell(name, type_, ('Y',), p, **con)
        return y

    def check(self, name, type_, a, en='1'):
        self.cell(name, type_, (), None, A=[a], EN=[en])

    def remove(self, *kinds):
        for n in [n for n, c in self.m['cells'].items() if kind(c) in kinds]:
            del self.m['cells'][n]

    def kinds(self):
        return collections.Counter(filter(None, map(kind, self.m['cells'].values())))

    def ffs(self):
        return {n: c for n, c in self.m['cells'].items() if FF.match(c['type']) and 'Q' in c['connections']}

    def inits(self):
        """bit -> '0' or '1' for the bits with a start value"""
        r = {}
        for x in self.m['netnames'].values():
            v = x['attributes'].get('init')
            if isinstance(v, str):
                for b, i in zip(x['bits'], reversed(v.strip())):
                    if isinstance(b, int) and i in '01':
                        r[b] = i
        return r

    def set_inits(self, init):
        """Replace all start values.  Only outputs of registers may have one."""
        for x in self.m['netnames'].values():
            x['attributes'].pop('init', None)
        for k, (b, v) in enumerate(sorted(init.items())):
            self.m['netnames']['$sbydev$init$%d' % k] = {'hide_name': 1, 'bits': [b], 'attributes': {'init': v}}

    def free_starts(self):
        """Register bits without a start value, and memories without complete contents."""
        i = self.inits()
        bits = [b for c in self.ffs().values() for b in c['connections']['Q'] if isinstance(b, int) and b not in i]
        mem = [n for n, c in self.m['cells'].items() if c['type'] in ('$mem', '$mem_v2') and re.search('[xz]', str(c['parameters'].get('INIT', 'x')))]
        return bits, mem

    def write(self, path):
        # the checks get names of our own.  Yosys keeps the old one in hdlname (designs of several languages) and SBY prefers it: then a
        # failure would have a name that is not known here
        for c in self.m['cells'].values():
            if kind(c):
                c['attributes'].pop('hdlname', None)
        with open(path, 'w') as f:
            f.write(json.dumps(self.data))     # json.dump is about ten times slower
        # read_json does not raise Yosys' counter for automatic names: later passes would use a name twice and crash
        n = [int(x) for t in ('cells', 'netnames') for y in self.m[t] for x in re.findall(r'\$(\d{1,9})(?=$|[^\d])', y)]
        with open(path + '.il', 'w') as f:
            f.write('autoidx %d\n' % (max(n + [0]) + 1000))


def section(text, name):
    r, on = [], False
    for l in text.split('\n'):
        if re.match(r'^\[.*\]\s*$', l.strip()):
            on = l.strip()[1:-1].split()[:1] == [name]
        elif on:
            r.append(l)
    return r


def not_optimized(script):
    """`prep` optimizes the design together with the assertions: with `busy <= not idle` an assertion about busy then looks at idle
    directly, and an error in busy seems to be unnoticed.  Only the steps of prep that are needed to read the design."""
    r = []
    for l in script:
        m = re.match(r'\s*prep((?:\s+-(?:top\s+\S+|auto-top|flatten|ifx|memx|nomem|nordff|rdff|nokeepdc))*)\s*(#.*)?$', l)
        t = m and re.search(r'-top\s+\S+|-auto-top', m.group(1))
        r += ['hierarchy -check ' + (t.group(0) if t else ''), 'proc -noopt' + (' -ifx' if '-ifx' in m.group(1) else '')] if m else [re.sub(r'^\s*proc\s*$', 'proc -noopt', l)]
    return r


# The design (what reaches an output) and the assertions are optimized, but each in its own module: nothing is moved over the border
BORDER = 'logic_of_the_checks'
APART = 'select -set design o:* %%ci*\nsubmod -name %s c:* @design %%d\nopt -noff -keepdc\nflatten\ndelete */t:$scopeinfo\nhierarchy -purge_lib\nopt_clean\n' % BORDER


def together(data):
    """After APART: the cells and signals of the assertions get their names back."""
    for m in data['modules'].values():
        for t in ('cells', 'netnames'):
            r = {}
            for n, x in m[t].items():
                k = n[len(BORDER) + 1:] if n.startswith(BORDER + '.') else n
                if k != n:
                    x['attributes'].pop('hdlname', None)
                if k == n or k not in m[t] and k not in r:
                    r[k] = x
                elif t == 'cells':
                    r[n] = x
            m[t] = r
    return data


def load(a, job, v, env, sync=False, optimized=True):
    """The flattened design of a .sby file, as SBY would see it.  SYNC: asynchronous resets as SBY models them with one clock.  Returns (Design, options, engines, info)."""
    path, cwd, task = a['_path'], a['_cwd'], a.get('task')
    wd = os.path.join(job.dir, 'design')
    lf = os.path.join(job.dir, 'design_setup.log')
    rc, _ = core.execute([v['sby'], '--yosys', v['command'], '--setup', '-d', wd, path] + ([task] if task else []), lf, cwd, env, 120, job)
    if rc != 0:
        raise ValueError('SBY cannot prepare the file: ' + core.text_of(lf).strip()[-800:])
    opts, engines = core.config_of(wd)
    script = section(core.text_of(os.path.join(wd, 'config.sby')), 'script')
    own = []                                       # commands of the user that optimize
    if not optimized:
        script = not_optimized(script)
        own = [l.strip() for l in script if re.match(r'\s*(opt(_\w+)?|synth(_\w+)?|share|abc9?|fsm)\b', l) and not re.match(r'\s*opt_clean\b', l)]
    out = os.path.join(job.dir, 'design.json')
    lf = os.path.join(job.dir, 'design.log')

    def read_design(script):
        with open(os.path.join(job.dir, 'design.ys'), 'w') as f:
            f.write('\n'.join(script) + '\nhierarchy -check\nproc%s\nsetattr -mod -unset keep_hierarchy\nsetattr -unset keep_hierarchy\n'
                    'flatten\ndelete */t:$scopeinfo\nhierarchy -purge_lib\nmemory -nomap\n%ssetundef -undriven -anyseq\nopt_clean\n%swrite_json %s\n'
                    % ('' if optimized else ' -noopt', 'async2sync\n' if sync and opts.get('multiclock') != 'on' else '', '' if optimized else APART, out))
        return core.execute(v['command'].split() + ['-T', os.path.join(job.dir, 'design.ys')], lf, os.path.join(wd, 'src'), env, 600, job)[0]
    # VHDL: names for the elements of records and arrays, if this GHDL can do it
    ext = [re.sub(r'^(\s*ghdl(?:\s+--?read)?)(?=\s)', r'\1 --emit-layout', l) if '--emit-layout' not in l else l for l in script]
    rc = read_design(ext)
    if rc != 0 and ext != script:
        rc = read_design(script)
    log = core.text_of(lf)
    if rc != 0:
        raise ValueError('Yosys cannot read the design: ' + '\n'.join(list(dict.fromkeys(l for l in log.split('\n') if re.search(r'ERROR|:\d+:\d+:error:|: error:', l)))[:6] or [log[-500:]]))
    warn = list(dict.fromkeys(l.strip() for l in log.split('\n') if re.search(r'\bwarning\b', l, re.I)))
    rem = [w for w in warn if core.REMOVED.search(w)]
    d = Design(json.load(open(out)) if optimized else together(json.load(open(out))))
    info = collections.OrderedDict()
    att = info['attention'] = []
    if rem:
        att.append('ASSERTIONS WERE REMOVED from the source files, so nothing checks them (see removed_assertions)')
        info['removed_assertions'] = rem
    und = core.undeclared(warn)
    if und:
        att.append(core.UNDECLARED_TEXT)
        info['undeclared_names'] = und[:20]
    if own:
        att.append('the script of the file optimizes the design together with the assertions (%s): an error in an output can then look unnoticed although an assertion uses this output. Leave these commands out' % ', '.join(own[:4]))
    lost, others = vhdl_source.not_in_proof(script, os.path.join(wd, 'src'), d.m['cells'], d.m['netnames'])
    if lost:
        att.insert(0, 'NOT CHECKED: %d statement(s) of the VHDL files are not part of the proof, a PASS says nothing about them (see not_checked)' % len(lost))
        info['not_checked'] = lost[:40]
    if others:
        info['no_check_in_design'] = others[:40]
    only = vhdl_source.only_comments(script, os.path.join(wd, 'src'))
    if only:
        info['only_comments'] = only[:20]
    k = d.kinds()
    info['checks'] = {x: k.get(x, 0) for x in ('assert', 'cover', 'assume')}
    info['mode'], info['engines'] = opts.get('mode'), engines
    info['warnings'] = core.group_warnings([w for w in warn if w not in rem])[:20]
    info['_src'] = (os.path.join(wd, 'src'), cwd)
    return d, opts, engines, info


def places(src, folders):
    """Source locations of a src attribute, without the copies in the work folder in the names."""
    r = []
    for s in str(src or '').split('|'):
        s = s.strip()
        if s:
            x = core.absolute(s, *folders)
            for f in folders:
                if x.startswith(f + os.sep):
                    x = os.path.relpath(x, f)
            r.append(x)
    return list(dict.fromkeys(r))


def run(job, v, env, name, options, engines, script, limit, slots=1):
    """One SBY run in the folder of the job."""
    k = core.CFG['slots'].take(slots, job)
    if not k:
        raise core.Stopped()
    try:
        p = os.path.join(job.dir, name + '.sby')
        with open(p, 'w') as f:
            f.write('[options]\n%s\n[engines]\n%s\n[script]\n%s\n' % ('\n'.join('%s %s' % o for o in options.items()), '\n'.join(engines), '\n'.join(script)))
        wd, lf = os.path.join(job.dir, name), os.path.join(job.dir, name + '.log')
        rc, sec = core.execute([v['sby'], '--yosys', v['command'], '-j', str(k), '-d', wd, p], lf, job.dir, env, limit, job)
        return core.read_task(name, wd, lf, rc, sec, job.dir, limit)
    finally:
        core.CFG['slots'].give(k)


def ranges(bits):
    """[0,1,2,5] -> '5, 2:0'"""
    r, bits = [], sorted(set(bits), reverse=True)
    while bits:
        i = 0
        while i + 1 < len(bits) and bits[i + 1] == bits[i] - 1:
            i += 1
        r.append('%d:%d' % (bits[0], bits[i]) if i else str(bits[0]))
        bits = bits[i + 1:]
    return ', '.join(r)


# ---------------------------------------------------------------- value report

MEANING = {
    'constant': 'driven by a constant in the design',
    'proven_never': 'proven for all time, under the assumptions of the design',
    'only_as_start_value': 'only seen as the arbitrary value of a register or memory that has no start value; the design does not produce it within the depth',
    'reachable_later': 'reachable, but only after more than `depth` steps',
    'not_reached': 'not reached within `depth` steps; this does NOT mean unreachable',
    'undecided': 'the time limit ended the search before `depth`',
}


def value_report(a, job, v, env, res):
    limit, prove = core.number(a, 'timeout', 120, 5, 86400), core.number(a, 'prove_timeout', 60, 0, 86400)
    # an active asynchronous reset decides the output of a register in step 0: a start value on the output would contradict it
    d, opts, _, info = load(a, job, v, env, True)
    folders = info.pop('_src')
    depth = core.number(a, 'depth', int(opts['depth']) if opts.get('depth', '').isdigit() else 20, 1, 100000)
    most = core.number(a, 'max_bits', 2000, 1, 100000)
    att = info['attention']
    info.pop('checks'), info.pop('mode'), info.pop('engines')
    res.update(info, depth=depth, what='values 0 and 1 of each bit, not the change between them; under the assumptions of the design')
    if d.kinds().get('assume'):
        res['assumptions'] = d.kinds()['assume']
    want = re.compile(a['signals']) if a.get('signals') else None
    # with one clock, SBY does not model it: a step is a clock cycle, and the clock signal has no meaningful value
    clocks = set() if opts.get('multiclock') == 'on' else {b for c in d.m['cells'].values() if c['type'].startswith('$') and kind(c) in (None, 'cover')
                                                           for p in CLOCKS for b in c['connections'].get(p, []) if isinstance(b, int)}
    clk = []
    sig, seen, const, alias, undef = [], set(), collections.OrderedDict(), 0, 0
    known = d.names()
    names = [(n, x) for n, x in known.items() if not want or want.search(n)]
    for n, x in sorted(names, key=lambda y: (y[0] not in d.m['ports'], y[0].count('.'), y[0])):
        off = int(x.get('offset', 0))
        num = (lambda i, w=len(x['bits']), o=off, u=x.get('upto'): o + (w - 1 - i if u else i))
        for i, b in enumerate(x['bits']):
            if b in ('0', '1'):
                const.setdefault((n, '1' if b == '0' else '0'), []).append(num(i))
            elif not isinstance(b, int):
                undef += 1
            elif b in clocks:
                clk.append(n)
            elif b in seen:
                alias += 1
            else:
                seen.add(b)
                sig.append((n, num(i), b))
    if not sig and not const:
        raise ValueError('no signals' + (' match %r' % a['signals'] if want else ' in the design'))
    if len(sig) > most:
        att.append('%d bits were NOT examined: more than max_bits (%d). Select with `signals` or raise max_bits' % (len(sig) - most, most))
        res['bits_not_examined'] = len(sig) - most
        sig = sig[:most]
    d.remove('assert', 'cover', 'live', 'fair')
    multi = {'multiclock': opts['multiclock']} if 'multiclock' in opts else {}
    free, mem = d.free_starts()
    todo = [(i, val) for i in range(len(sig)) for val in '01']
    state, steps = {}, {}

    def cover(name, points, twin, slots=1):
        """Which of the points are reached?  TWIN: only count a value if a second copy of the design, with the opposite
        unknown start values, has it in the same step: then it does not come from these start values."""
        if not points:
            return None
        x, t = d.copy(), None
        if twin:
            y = d.copy()
            for z, start in ((x, '0'), (y, '1')):
                for n in mem:
                    p = z.m['cells'][n]['parameters']
                    i = str(p.get('INIT', 'x'))
                    p['INIT'] = re.sub('[xz]', start, i) if len(i) > 1 else start * (int(p['SIZE'], 2) * int(p['WIDTH'], 2))
            x, _, t = pair(x, y, True)
        for k, val in points:
            b = sig[k][2]
            y = [b] if not t or t(b) == b else [b, t(b)]
            y = [i if val == '1' else x.op('$n%d_%d' % (k, j), '$not', [i]) for j, i in enumerate(y)]
            x.check('p%d_%s' % (k, val), '$cover', y[0] if len(y) == 1 else x.op('$both%d_%s' % (k, val), '$and', y[:1], y[1:]))
        x.write(os.path.join(job.dir, name + '.json'))
        r = run(job, v, env, name, dict(multi, mode='cover', depth=depth, vcd='off'), [a.get('engine') or 'smtbmc yices'],
                [read(os.path.join(job.dir, name + '.json'))], limit, slots)
        if r['status'] not in ('PASS', 'FAIL', 'TIMEOUT'):
            raise ValueError('the search ended with %s: %s; log: %s' % (r['status'], r.get('errors'), r['log']))
        log, hit = core.text_of(r['log']), {}
        for m in re.finditer(r'Reached cover statement (?:in|at) step (\d+) at \S+: \S*?p(\d+)_([01])\b', log):
            hit[int(m.group(2)), m.group(3)] = int(m.group(1))
        if r['status'] == 'PASS' and len(hit) != len(points):
            raise ValueError('SBY reports PASS, but %d of %d points were found in its log' % (len(hit), len(points)))
        s = [int(m) for m in re.findall(r'Checking cover reachability in step (\d+)', log)]
        return hit, None if r['status'] != 'TIMEOUT' else (max(s) - 1 if s else -1)

    ended = {}
    twin = bool(free or mem)
    if twin and any(p['direction'] == 'inout' for p in d.m['ports'].values()):
        twin = False
        att.append('inout ports: arbitrary start values of registers also count as reached')
    c = cover('values', todo, twin)
    for p in todo:
        if p in c[0]:
            state[p], steps[p] = 'reached', c[0][p]
        elif c[1] is not None:
            ended[p] = c[1]
    if not state:
        att.append('NOTHING was reached: the assumptions may contradict each other, then the result means nothing')
    left = [p for p in todo if p not in state]
    if free or mem:
        res['without_start_value'] = {'register_bits': len(free), 'memories': len(mem)}
    if twin:
        c = cover('values_free', left, False)
        for p in left:
            if c and p in c[0]:
                state[p] = 'only_as_start_value'
            elif c and c[1] is not None:
                ended[p] = min(c[1], ended.get(p, depth))
        left = [p for p in todo if p not in state]
    if left and prove and state:
        x = d.copy()
        for k, val in left:
            b = sig[k][2]
            x.check('p%d_%s' % (k, val), '$assert', b if val == '0' else x.op('$n%d' % k, '$not', [b]))
        x.write(os.path.join(job.dir, 'never.json'))
        r = run(job, v, env, 'never', dict(multi, mode='prove', vcd='off'), ['abc --keep-going pdr -T %d' % prove], [read(os.path.join(job.dir, 'never.json'))], prove + 60)
        st = property_states(r['workdir'])
        for p in left:
            s = st.get('p%d_%s' % p)
            if s == 'PASS' or r['status'] == 'PASS':
                state[p] = 'proven_never'
            elif s == 'FAIL':
                # the proof has free start values, so this can also be a late effect of one of them
                state[p] = 'reachable_later' if p not in ended else 'reachable'
        if r['status'] not in ('PASS', 'FAIL', 'UNKNOWN', 'TIMEOUT'):
            att.append('the proof of the missing values ended with %s, so none are called proven; log: %s' % (r['status'], r['log']))
    elif left and not prove:
        att.append('prove_timeout is 0: it was not tried to prove that the missing values are impossible')
    for p in left:
        if p not in state:
            state[p] = 'undecided' if p in ended else 'not_reached'
    if ended:
        att.append('the time limit ended the search at step %d of %d' % (max(0, min(ended.values()) + 1), depth))

    rows = collections.OrderedDict(((n, val, 'constant'), b) for (n, val), b in const.items())
    for (k, val) in todo:
        s = state[k, val]
        if s not in ('reached', 'reachable'):
            rows.setdefault((sig[k][0], val, s), []).append(sig[k][1])
    res['bits'] = {'examined': len(sig), 'both_values_reached': sum(1 for k in range(len(sig)) if all(state[k, x] in ('reached', 'reachable') for x in '01')),
                   'constant': sum(map(len, const.values())), 'other_names_of_the_same_bits': alias}
    if clk:
        res['clocks_left_out'] = clk[:10]
    if undef:
        res['bits']['undefined'] = undef
    c = collections.Counter(state.values())
    res['missing_values'] = {k: c[k] for k in MEANING if c.get(k)}
    out = []
    for (n, val, s), bits in rows.items():
        x = known[n]
        e = {'signal': n, 'never': int(val), 'class': s, 'source': places(x['attributes'].get('src'), folders)[:2]}
        if len(x['bits']) > 1:
            e['bits'] = ranges(bits)
        out.append(e)
    out.sort(key=lambda e: list(MEANING).index(e['class']) if e['class'] != 'constant' else 99)
    res['signals'] = out[:150]
    if len(out) > 150:
        att.append('%d more lines are only in result_all.json' % (len(out) - 150))
        json.dump(out, open(os.path.join(job.dir, 'result_all.json'), 'w'), indent=1)
    res['meaning'] = {k: x for k, x in MEANING.items() if any(e['class'] == k for e in out)}


def property_states(workdir):
    """name -> PASS, FAIL or INDUCTION, from SBY's database.  INDUCTION: only an induction failed, no real failure is known."""
    r = {}
    p = os.path.join(workdir, 'status.sqlite')
    real, ind = set(), set()                        # what the log says, for failures without a trace
    for part, n in re.findall(r'\] engine_\d+(\.\w+)?: .*Assert failed in \S+: (\S+)', core.text_of(os.path.join(workdir, 'logfile.txt'))):
        (ind if part == '.induction' else real).add(n.split('.')[-1].lstrip('\\'))
    if os.path.exists(p):
        db = sqlite3.connect('file:%s?mode=ro' % p, uri=True)
        try:
            q = 'select p.name, s.status, %s from task_property p join task_property_status s on s.task_property = p.id %s order by s.id'
            try:
                rows = db.execute(q % ('t.engine_case', 'left join task_trace t on t.id = s.task_trace')).fetchall()
            except sqlite3.OperationalError:        # an older SBY
                rows = db.execute(q % ('null', '')).fetchall()
            for n, s, part in rows:
                n = (json.loads(n)[-1] if n.startswith('[') else n.split('.')[-1]).lstrip('\\')
                if s in ('FAIL', 'UNKNOWN') and part == 'induction' or s == 'FAIL' and part is None and n in ind and n not in real:
                    s = 'INDUCTION'
                if s in ('PASS', 'FAIL') and r.get(n) != 'FAIL' or s == 'INDUCTION' and n not in r:
                    r[n] = s
        finally:
            db.close()
    return r


# ---------------------------------------------------------------- mutation check

CLOCKS = ('CLK', 'TRG', 'RD_CLK', 'WR_CLK', 'C')
CHANGE = {'inv': 'inverted', 'const0': 'always 0', 'const1': 'always 1', 'cnot0': 'inverted while another bit of the port is 0', 'cnot1': 'inverted while another bit of the port is 1'}


def design_cells(d, files):
    """Cells of the design itself: they reach an output of the top module.  The logic that only computes the assertions does not."""
    drv = {}
    for n, c in d.m['cells'].items():
        for p, bits in c['connections'].items():
            if c.get('port_directions', {}).get(p) == 'output':
                for b in bits:
                    drv[b] = n
    out = [b for p in d.m['ports'].values() if p['direction'] != 'input' for b in p['bits']]
    if out:
        todo, seen = list(out), set()
        while todo:
            n = drv.get(todo.pop())
            if n and n not in seen:
                seen.add(n)
                c = d.m['cells'][n]
                todo += [b for p, x in c['connections'].items() if c['port_directions'].get(p) != 'output' for b in x]
    elif files:
        seen = set(d.m['cells'])
    else:
        raise ValueError('the top module has no outputs, so the logic of the design cannot be told from the logic of the assertions: '
                         'use --files with a regular expression for the source files of the design')
    ok = [n for n in seen if not kind(d.m['cells'][n]) and d.m['cells'][n]['type'] not in ANY + ('$initstate',)]
    if files:
        f = re.compile(files)
        ok = [n for n in ok if f.search(str(d.m['cells'][n]['attributes'].get('src', '')))]
    return sorted(ok), bool(out)


def nearest(d):
    """For a changed bit of a cell the first named signals that depend on it, for sources without line numbers for logic (GHDL)."""
    name, use, cells = {}, collections.defaultdict(list), d.m['cells']
    for n, x in sorted(d.names().items(), key=lambda y: (y[0].count('.'), y[0])):
        for b in x['bits']:
            name.setdefault(b, n)
    for n, c in cells.items():
        for p, x in c['connections'].items():
            if c['port_directions'].get(p) != 'output':
                for i, b in enumerate(x):
                    if isinstance(b, int):
                        use[b].append((n, p, i))

    def after(n, p, i):
        """The outputs of cell N that depend on bit I of port P"""
        c = cells[n]
        if c['port_directions'].get(p) == 'output':
            return [c['connections'][p][i]]
        out = [x for q, x in c['connections'].items() if c['port_directions'].get(q) == 'output']
        if re.match(r'\$(mux|_?and|_?or|xor|xnor|not|pos|.*dffe?|.*ff)$', c['type']) and p in ('A', 'B', 'D') and len(out) == 1 and len(c['connections'][p]) == len(out[0]):
            return [out[0][i]]
        return [b for x in out for b in x]

    def find(cell, port, bit):
        now, seen = after(cell, port, bit), set()
        while now:
            hit = sorted({name[b] for b in now if b in name})
            if hit:
                return hit[:3]
            seen.update(now)
            now = [b for b in dict.fromkeys(o for b in now for u in use.get(b, []) for o in after(*u)) if b not in seen]
        return []
    return find


def fix_inits(mut, base):
    """mutate leaves a start value on the old wire of a changed register: there it would contradict the changed logic, and
    a proof with a contradiction passes.  Give the start values to the outputs of the same registers again."""
    old, new, b_ffs = base.inits(), {}, base.ffs()
    for n, c in mut.ffs().items():
        q = b_ffs[n]['connections']['Q'] if n in b_ffs else []
        for b, o in zip(c['connections']['Q'], q):
            if isinstance(b, int) and o in old:
                new[b] = old[o]
    mut.set_inits(new)


def order_pmux(d):
    """$pmux is only defined for at most one active select input; a change can make several active, and the solvers then see
    different designs.  Replace it by $mux cells where the highest input wins: the first branch of the case statement."""
    k = 0
    for n, c in list(d.m['cells'].items()):
        if c['type'] != '$pmux':
            continue
        del d.m['cells'][n]
        x = c['connections']
        a, w = x['A'], len(x['A'])
        for i, s in enumerate(x['S']):
            y = x['Y'] if i == len(x['S']) - 1 else [d.new_bit() for _ in range(w)]
            k += 1
            d.cell('$sbydev$order$%s$%d' % (n, k), '$mux', ('Y',), {'WIDTH': format(w, '032b')}, A=a, B=x['B'][i * w:(i + 1) * w], S=[s], Y=y)
            a = y


def loads(c, j):
    """The (signal, active level) that decide bit J of a register or latch without a clock edge."""
    r = []
    for p in ('ARST', 'ALOAD', 'SET', 'CLR') + (('EN',) if 'latch' in c['type'] else ()):
        if p in c['connections']:
            x = c['connections'][p]
            r.append((x[j] if p in ('SET', 'CLR') else x[0], str(int(c['parameters'].get(p + '_POLARITY', '1'), 2))))
    return r


def same_cells(gold, gate):
    """The cells of GATE that a change cannot reach: the same type, parameters, start values and drivers of all inputs as the cell with
    this name in GOLD, and their drivers are such cells too.  In every step they have the same values in both designs.
    Returns {name}.  Names alone decide nothing: a cell with another name only counts as changed."""
    def drivers(d):
        r = {}
        for n, p in d.m['ports'].items():
            if p['direction'] == 'input':
                r.update({b: ('', n, i) for i, b in enumerate(p['bits']) if isinstance(b, int)})
        for n, c in d.m['cells'].items():
            for p, x in c['connections'].items():
                if c['port_directions'].get(p) == 'output':
                    for i, b in enumerate(x):
                        if isinstance(b, int):
                            r[b] = None if b in r else (n, p, i)          # two drivers: nothing is known
        return r

    def shape(d):
        drv, init, r = drivers(d), d.inits(), {}
        for n, c in d.m['cells'].items():
            con, ok = [], True
            for p, x in sorted(c['connections'].items()):
                if c['port_directions'].get(p) == 'output':
                    con.append((p, len(x), [init.get(b) if isinstance(b, int) else b for b in x]))
                    ok = ok and all(drv.get(b) == (n, p, i) for i, b in enumerate(x) if isinstance(b, int))
                else:
                    k = [drv.get(b) if isinstance(b, int) else b for b in x]
                    con.append((p, len(x), k))
                    ok = ok and None not in k
            r[n] = (c['type'], c['parameters'], con) if ok else None
        return r
    a, b = shape(gold), shape(gate)
    use = collections.defaultdict(set)
    for n, s in b.items():
        for _, _, k in s[2] if s else []:
            for y in k:
                if isinstance(y, tuple) and y[0]:
                    use[y[0]].add(n)
    same = {n for n, s in b.items() if s and s == a.get(n)}
    todo = [n for n in b if n not in same]
    while todo:
        for n in use[todo.pop()]:
            if n in same:
                same.discard(n)
                todo.append(n)
    return same


def pair(gold, gate, opposite=False):
    """One design with both copies: same inputs, same free values, same unknown start values; the assertions compare all
    outputs.  Only the assumptions of the original are kept.  Returns (Design, reason why a difference is not certain,
    function from a bit to the same bit of the second copy).  OPPOSITE: opposite unknown start values, no assertions."""
    d, unsure = gold.copy(), set()
    d.remove('assert', 'cover', 'live', 'fair')
    m = gate.copy()
    m.remove('assert', 'cover', 'live', 'fair', 'assume')
    d.new_bit()
    off, same = d.last + 10, {}
    for n, p in m.m['ports'].items():
        if p['direction'] == 'input':
            same.update(zip(p['bits'], d.m['ports'][n]['bits']))
        elif p['direction'] == 'inout':
            raise ValueError('the design has inout ports')
    # logic that the change cannot reach exists only once
    one = set() if opposite else same_cells(d, m)
    for n in one:
        for p, x in m.m['cells'][n]['connections'].items():
            if m.m['cells'][n]['port_directions'].get(p) == 'output':
                same.update((y, z) for y, z in zip(x, d.m['cells'][n]['connections'][p]) if isinstance(y, int))
    t = lambda b: same.get(b, b + off) if isinstance(b, int) else b
    m.new_bit()
    d.last = off + m.last
    once = {n: m.m['cells'].pop(n) for n in one}
    for n, c in m.m['cells'].items():
        c['connections'] = {p: [t(b) for b in x] for p, x in c['connections'].items()}
        d.m['cells']['$gate$' + n] = c
    i = d.inits()
    i.update({t(b): x for b, x in m.inits().items()})
    d.set_inits(i)
    key = lambda n: re.sub(r'\$\d+$', '', n) if n.startswith('$memory') else n
    g = collections.defaultdict(list)
    for n, c in m.m['cells'].items():
        g[key(n)].append(c)
    # equal start values
    d.cell('$pair$first', '$initstate', ('Y',), None, Y=[d.new_bit()])
    first, k = d.m['cells']['$pair$first']['connections']['Y'][0], 0
    for n, c in gold.m['cells'].items():
        ff, any_ = bool(FF.match(c['type'])) and 'Q' in c['connections'], c['type'] in ANY
        if n not in once and c['type'] in ('$mem', '$mem_v2') and re.search('[xz]', str(c['parameters'].get('INIT', 'x'))):
            unsure.add('memories without start value can start differently in both copies')
        if not ff and not any_:
            continue
        if n in once:
            continue
        port = 'Q' if ff else 'Y'
        q = c['connections'][port]
        o = g.get(key(n), [])
        if len(o) != 1 or len(o[0]['connections'][port]) != len(q):
            unsure.add('a register exists only in one copy')
            continue
        z = [(j, x, y) for j, (x, y) in enumerate(zip(q, o[0]['connections'][port])) if isinstance(x, int) and isinstance(y, int) and (any_ or not (x in i and y in i))]
        if any_:
            if z:
                k += 1
                d.check('$pair$same%d' % k, '$assume', d.op('$pair$eq%d' % k, '$eq', [x for _, x, _ in z], [y for _, _, y in z]))
            continue
        # bits with the same asynchronous inputs together
        g2 = collections.OrderedDict()
        for j, x, y in z:
            g2.setdefault(tuple(loads(c, j) + loads(o[0], j)), []).append((x, y))
        for act, l in g2.items():
            for l in [[xy] for xy in l] if opposite else [l]:
                k += 1
                y = d.op('$pair$cmp%d' % k, '$ne' if opposite else '$eq', [x for x, _ in l], [y for _, y in l])
                if act:
                    # an active reset decides the output already in step 0
                    y = d.op('$pair$or%d' % k, '$reduce_or', [y] + [d.op('$pair$act%d_%d' % (k, h), '$eq', [w], [lev]) for h, (w, lev) in enumerate(dict.fromkeys(act))])
                d.check('$pair$start%d' % k, '$assume', y, first)
    for n, p in gold.m['ports'].items():
        if p['direction'] == 'output' and not opposite and p['bits'] != [t(b) for b in m.m['ports'][n]['bits']]:
            d.check('same_' + re.sub(r'\W', '_', n), '$assert', d.op('$pair$out$' + n, '$eq', p['bits'], [t(b) for b in m.m['ports'][n]['bits']]))
    if not opposite:
        same_undefined(d, [n for n in gold.m['cells'] if n not in once and n in d.m['cells']], unsure)
    return d, sorted(unsure), t


def same_undefined(d, names, unsure):
    """An undefined value (a constant or a reset value `x`) is any value, but the same one in both copies.  Otherwise two equal designs differ."""
    k = [0]

    def free():
        k[0] += 1
        return d.cell('$pair$undefined%d' % k[0], '$anyseq', ('Y',), {'WIDTH': format(1, '032b')}, Y=[d.new_bit()]) or d.m['cells']['$pair$undefined%d' % k[0]]['connections']['Y'][0]
    for n in names:
        two = [c for c in (d.m['cells'][n], d.m['cells'].get('$gate$' + n)) if c]
        bits = {}
        for c in two:
            for p, x in c['connections'].items():
                if c['port_directions'].get(p) != 'output':
                    c['connections'][p] = [(bits.get((p, i)) or bits.setdefault((p, i), free())) if b in ('x', 'z') else b for i, b in enumerate(x)]
        value = {}
        for c in two:
            v = str(c['parameters'].get('ARST_VALUE', ''))
            if c['type'] in ('$adff', '$adffe') and re.search('[xz]', v):
                w = len(c['connections']['Q'])
                v = v.rjust(w, '0')[::-1][:w]
                c['connections']['AD'] = [(value.get(i) or value.setdefault(i, free())) if b in 'xz' else b for i, b in enumerate(v)]
                c['connections']['ALOAD'] = c['connections'].pop('ARST')
                c['port_directions'].update(AD='input', ALOAD='input')
                del c['port_directions']['ARST'], c['parameters']['ARST_VALUE']
                c['parameters']['ALOAD_POLARITY'] = c['parameters'].pop('ARST_POLARITY')
                c['type'] = c['type'].replace('$adff', '$aldff')
            elif re.search('[xz]', v + str(c['parameters'].get('SRST_VALUE', ''))):
                unsure.add('a register with an undefined reset value can differ in both copies')


def yosys(job, v, env, name, script):
    """Yosys on a design of this job; returns its output."""
    lf = os.path.join(job.dir, name + '.log')
    k = core.CFG['slots'].take(1, job)
    if not k:
        raise core.Stopped()
    try:
        rc, _ = core.execute([v['yosys'], '-T', '-p', script], lf, job.dir, env, 300, job)
    finally:
        core.CFG['slots'].give(k)
    if rc != 0:
        raise ValueError('Yosys failed, see ' + lf)
    return core.text_of(lf)


def mutation_check(a, job, v, env, res):
    number, seed = core.number(a, 'number', 50, 1, 5000), core.number(a, 'seed', 1, 0, 2 ** 31 - 1)
    limit, eq_limit = core.number(a, 'timeout', 60, 1, 86400), core.number(a, 'effect_timeout', 60, 0, 86400)
    d, opts, engines, info = load(a, job, v, env, optimized=False)
    folders = info.pop('_src')
    att = info['attention']
    res.update(info)
    if info['mode'] not in ('bmc', 'prove'):
        raise ValueError('mode %s: only bmc and prove can notice an error' % info['mode'])
    if not info['checks']['assert']:
        raise ValueError('the design has 0 assertions: nothing could notice an error. ' + ' '.join(att))
    o = {k: x for k, x in opts.items() if k not in ('expect', 'timeout', 'vcd', 'fst')}      # with traces: some engines only name the failed assertion with them
    if info['mode'] == 'bmc':
        att.append('bmc: "not noticed" is only true up to depth %s' % o.get('depth', '20 (default)'))
    if a.get('_first'):
        core.gaps.canonical(d)
        a['_first'](d, folders)
    path = lambda n: os.path.join(job.dir, n)
    base = path('base.json')
    d.write(base)
    first = max(limit, core.number(a, 'original_timeout', 300, 1, 86400))
    r = run(job, v, env, 'original', o, engines, [read(base)], first)
    if a.get('_first') and r['status'] in ('UNKNOWN', 'TIMEOUT'):
        # not provable: look for the errors up to a depth that needs a third of the time limit
        why = {'UNKNOWN': 'the engines of the file do not prove the original', 'TIMEOUT': 'the proof of the original did not end in %d s' % first}[r['status']]
        o = {k: x for k, x in o.items() if k != 'skip'}
        o.update(mode='bmc', depth=int(o['depth']) if o.get('depth', '').isdigit() else 20)
        engines, info['mode'], lim = ['smtbmc yices'], 'bmc', max(3, limit // 3)
        r = run(job, v, env, 'original_bmc', o, engines, [read(base)], lim)
        s = [int(x) for x in re.findall(r'Checking assertions in step (\d+)', core.text_of(r['log']))]
        if r['status'] == 'TIMEOUT' and s and max(s) > 1:
            o['depth'] = max(s)
            r = run(job, v, env, 'original_short', o, engines, [read(base)], limit)
        res['mode'], res['engines'] = 'bmc', engines
        att.append('%s, so all runs here only look %d steps far (bmc): an error that shows later is counted as not noticed' % (why, o['depth']))
    res['original'] = {k: r.get(k) for k in ('status', 'seconds', 'depth')}
    if r['status'] != 'PASS':
        res['original']['failed'] = r.get('failed')
        raise ValueError('the original design does not pass (%s), so nothing can be said about errors; log: %s' % (r['status'], r['log']))
    if r['seconds'] * 2 > limit:
        att.append('the original needs %s s; the time limit of %d s for a changed design may be too short' % (r['seconds'], limit))

    cells, outputs = design_cells(d, a.get('files'))
    if not cells:
        raise ValueError('no logic of the design to change' + (' matches files' if a.get('files') else ''))
    with open(path('cells.txt'), 'w') as f:
        f.write(''.join('%s/%s\n' % (d.top, n) for n in cells))
    # without -module etc. mutate looks at the selected cells only
    todo = base
    if any(not d.m['cells'][n]['attributes'].get('src') for n in cells):
        # `mutate` can run forever if there are cells without source line: give them one
        x, todo = d.copy(), path('list.json')
        for n in cells:
            x.m['cells'][n]['attributes'].setdefault('src', '$none$' + n)
        x.write(todo)
    yosys(job, v, env, 'list', '%s; select -read %s; mutate -list %d -seed %d -o %s' % (read(todo), path('cells.txt'), number, seed, path('mutations.txt')))
    muts, clocks, ok = [], 0, set(cells)
    if a.get('_replay') is not None:
        # the changes of an earlier run, in the cells that are still the same
        l = []
        for t, ty, text in a['_replay']:
            w = t.split()
            c = d.m['cells'].get(w[w.index('-cell') + 1].lstrip('\\'))
            if c and c['type'] == ty and int(w[w.index('-portbit') + 1]) < len(c['connections'].get(w[w.index('-port') + 1].lstrip('\\'), [])) and a['_line'](c['attributes'].get('src')) == text:
                l.append(t)
        with open(path('mutations.txt'), 'w') as f:
            f.write('\n'.join(l))
        number = len(l)
        if not l:
            raise ValueError('none of the earlier changes fits to this design any more: start again without previous')
    for l in core.text_of(path('mutations.txt')).split('\n'):
        w = l.split()
        if not w:
            continue
        x = collections.defaultdict(list)
        for k, y in zip(w[1::2], w[2::2]):
            if not (k == '-src' and y.lstrip('\\').startswith('$none$')):
                x[k[1:]].append(y)
        if x['cell'][0].lstrip('\\') not in ok:
            raise ValueError('mutate chose the cell %s, which was not selected' % x['cell'][0])
        if x['port'][0].lstrip('\\') in CLOCKS:
            clocks += 1
            continue
        muts.append((l, x))
    if not muts:
        raise ValueError('mutate found no changes')
    res['changes'] = {'asked': number, 'made': len(muts), 'seed': seed, 'cells_of_the_design': len(cells), 'cells_total': len(d.m['cells'])}
    if len(muts) + clocks < number:
        att.append('the design has only %d different changes of the kind that mutate makes' % len(muts))
    if clocks:
        res['changes']['clock_changes_left_out'] = clocks
    sizes = [int(c['parameters']['SIZE'], 2) * int(c['parameters']['WIDTH'], 2) for c in d.m['cells'].values() if c['type'] in ('$mem', '$mem_v2')]
    small = 'memory_map; opt_clean; ' if sizes and sum(sizes) <= 4096 else ''
    why = 'the top module has no outputs to compare' if not outputs else 'multiclock is not supported here' if o.get('multiclock') == 'on' else \
        'effect_timeout is 0' if not eq_limit else 'inout ports are not supported here' if any(p['direction'] == 'inout' for p in d.m['ports'].values()) else None
    if why:
        att.append('it was not checked whether the changes have an effect: ' + why)
    else:
        x = d.copy()
        order_pmux(x)
        if small:
            x.write(path('gold_in.json'))
            yosys(job, v, env, 'gold', '%s; %swrite_json %s' % (read(path('gold_in.json')), small, path('gold.json')))
            x = Design(json.load(open(path('gold.json'))))
        gold = x
    rows, near = [None] * len(muts), nearest(d)

    def one(i):
        line, x = muts[i]
        n = 'm%03d' % i
        c = d.m['cells'][x['cell'][0].lstrip('\\')]
        # first the logic, then the declaration of the signal; for a register the other way, its line is only `if rising_edge(clk)`; the text of the standard packages does not help
        w = d.m['netnames'].get(x['wire'][0].lstrip('\\'), {}) if x['wire'] else {}
        src = places('|'.join(str(y['attributes']['src']) for y in ((w, c) if re.match(r'\$.*ff', c['type']) else (c, w)) if y and y['attributes'].get('src')) or '|'.join(x['src']), folders)
        src.sort(key=lambda y: bool(re.search(r'(^|/)(ieee|std|synopsys)[^/]*/[^/]*:\d', y)))
        if a.get('_first'):
            y = line.split()
            e0 = {'type': c['type'], 'mutate': ' '.join(z for i, z in enumerate(y) if z != '-src' and y[i - 1] != '-src')}
        else:
            e0 = {}
        e = {'id': n, 'source': src[:3], 'change': '%s: bit %s of %s of %s' % (CHANGE.get(x['mode'][0], x['mode'][0]), x['portbit'][0], x['port'][0], c['type'])}
        e.update(e0)
        if x['wire']:
            e['signal'] = '%s[%s]' % d.element(x['wire'][0].lstrip('\\'), int(x['wirebit'][0]))
        else:
            e['computes'] = near(x['cell'][0].lstrip('\\'), x['port'][0].lstrip('\\'), int(x['portbit'][0]))
        try:
            yosys(job, v, env, n + '_make', '%s; %s; write_json %s' % (read(base), ' '.join(line.split()), path(n + '.json')))
            m = Design(json.load(open(path(n + '.json'))))
            fix_inits(m, d)
            order_pmux(m)
            m.write(path(n + '.json'))
            # The original passes, so an assertion that the change cannot reach still holds, if the assumptions are not touched
            same = same_cells(d, m)
            if all(q in same for q, y in m.m['cells'].items() if kind(y) in ('assume', 'fair')):
                still = [q for q, y in m.m['cells'].items() if kind(y) == 'assert' and q in same]
                x = m.copy() if still else m
                for q in still:
                    y = x.m['cells'].pop(q)
                    if y['type'] == '$assert' and any('smtbmc' in g for g in engines):
                        x.m['cells'][q] = dict(y, type='$assume')         # an induction can need them
                if still:
                    x.write(path(n + '.json'))
                if not x.kinds().get('assert'):
                    e['class'] = 'effect_not_checked'
                    if not why:
                        m.write(path(n + '.json'))
                        effect(e, n, m)
                    rows[i] = e
                    return
            r = run(job, v, env, n, o, engines, [read(path(n + '.json'))], limit)
            s = r['status']
            if s == 'PASS':
                m.write(path(n + '.json'))
            if s == 'FAIL' and r['returncode'] == 2 and r['mode'] == info['mode']:
                e['class'], e['noticed_by'] = 'noticed', sorted({f['name'] for f in r.get('failed', [])}) or ['not named by SBY']
            elif s == 'PASS':
                e['class'] = 'effect_not_checked'
                if not why:
                    effect(e, n, m)
            else:
                e['class'] = {'TIMEOUT': 'timeout', 'UNKNOWN': 'unknown'}.get(s, 'tool_error')
                if e['class'] == 'tool_error':
                    e['error'] = (r.get('errors') or [s])[-3:]
        except core.Stopped:
            raise
        except (ValueError, KeyError, OSError) as x:
            e['class'], e['error'] = 'tool_error', '%s: %s' % (type(x).__name__, x)
        rows[i] = e

    def effect(e, n, m):
        """Not noticed: does the change have an effect on the outputs at all?"""
        if small:
            yosys(job, v, env, n + '_map', '%s; %swrite_json %s' % (read(path(n + '.json')), small, path(n + '_map.json')))
            m = Design(json.load(open(path(n + '_map.json'))))
        both, unsure, t = pair(gold, m)
        if not both.kinds().get('assert'):
            e['class'] = 'no_effect'                # the change cannot reach an output
            return
        if a.get('_names'):
            for k, y in m.m['netnames'].items():
                if not y['hide_name']:
                    both.m['netnames']['changed.' + k] = {'hide_name': 0, 'bits': [t(b) for b in y['bits']], 'attributes': {}}
        both.write(path(n + '_eq.json'))
        r = run(job, v, env, n + '_eq', {'mode': 'prove', 'depth': 20, 'vcd': 'off'}, ['abc pdr', 'smtbmc yices'], [read(path(n + '_eq.json'))], eq_limit, 2)
        if r['status'] == 'PASS':
            e['class'] = 'no_effect'
        elif r['status'] == 'FAIL' and not unsure:
            e['class'] = 'missed'
            e['changes_outputs'] = sorted({f['name'].split('.')[-1][5:] for f in r.get('failed', [])})
        else:
            e['effect'] = '; '.join(unsure) if r['status'] == 'FAIL' else 'the comparison ended with ' + r['status']

    def summary():
        x = [e for e in list(rows) if e]
        c = collections.Counter(e['class'] for e in x)
        z = {k: c.get(k, 0) for k in ('noticed', 'missed', 'effect_not_checked', 'no_effect', 'unknown', 'timeout', 'tool_error')}
        z['not_run'] = len(muts) - len(x)
        return x, z
    job.progress = lambda: {'changes': res['changes'], 'classes': summary()[1]}
    try:
        core.parallel(range(len(muts)), one, a['_jobs'])
    finally:
        x, z = summary()
        res['classes'] = z
        res['result'] = ('%(noticed)d noticed, %(missed)d missed (they change an output), %(effect_not_checked)d not noticed with unclear effect, '
                         '%(no_effect)d without effect on the outputs, %(unknown)d unknown, %(timeout)d timeout, %(tool_error)d tool errors, %(not_run)d not run' % z)
        res['meaning'] = 'a sample of single changes; it shows gaps, it does not show how much of the design is verified'
        if z['effect_not_checked'] and not why:
            att.append('"effect_not_checked": the comparison with the original was not decided, see `effect`')
        bad = [e for e in x if e['class'] in ('missed', 'effect_not_checked')]
        g = collections.Counter(re.sub(r'(:\d+)[.:].*$', r'\1', s) for e in bad for s in e['source'][:1] or ['signal ' + ', '.join([re.sub(r'\[\d+\]$', '', e['signal'])] if e.get('signal') else e.get('computes') or ['without name'])])
        res['gaps_by_place'] = dict(g.most_common(40))
        f = collections.defaultdict(collections.Counter)
        for e in x:
            f[re.sub(r':\d.*$', '', e['source'][0]) if e['source'] else 'no source line'][e['class']] += 1
        if len(f) > 1:
            res['classes_by_file'] = {n: dict(c) for n, c in sorted(f.items(), key=lambda y: -sum(y[1].values()))[:60]}
        by = collections.Counter(n for e in x for n in e.get('noticed_by', []))
        res['noticed_by'] = dict(by.most_common(40))
        res['noticed_by_means'] = 'the first assertion that failed; others may notice the same change'
        order = ('missed', 'effect_not_checked', 'tool_error', 'timeout', 'unknown')
        rest = sorted((e for e in x if e['class'] in order), key=lambda e: order.index(e['class']))
        res['not_noticed_or_unclear'] = rest[:60]
        json.dump(x, open(path('mutations.json'), 'w'), indent=1)
        res['all_changes'] = path('mutations.json')
        if len(rest) > 60:
            att.append('%d more changes are only in all_changes' % (len(rest) - 60))
